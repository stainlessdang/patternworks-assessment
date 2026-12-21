"""Local server for the takeoff app: stores projects on disk and runs the agent.

    python -m uvicorn server.app:app --port 8000     (from the repo root)

Each project is a folder under $TAKEOFF_DATA (default data/projects) holding drawing.pdf and
project.json. The agent runs as a background job per project; the app polls its stage."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import sys
import threading
import time
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "agent"))

from takeoff_agent import contracts  # noqa: E402
from takeoff_agent.merge import merge  # noqa: E402
from takeoff_agent.project import SCHEMA  # noqa: E402
from takeoff_agent.rules import CONDITIONS, Rules  # noqa: E402

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:
    pass

DATA = Path(os.environ.get("TAKEOFF_DATA") or ROOT / "data" / "projects")
DATA.mkdir(parents=True, exist_ok=True)
MAX_UPLOAD = 60 * 1024 * 1024
app = FastAPI(title="Takeoff")
_lock = threading.Lock()
_jobs: dict[str, dict] = {}

STAGE_LABEL = {
    "queued": "Starting", "ingest": "Reading the drawing", "scale": "Finding the scale",
    "layout": "Finding the floor plans", "doors": "Finding doors",
    "houses": "Tracing walls, partitions, rooms and stairs", "measure": "Measuring", "checks": "Checking the takeoff",
    "review": "Claude is reviewing the takeoff (about a minute)", "finalize": "Finishing",
}


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:60] or "drawing"


def _dir(slug: str) -> Path:
    d = DATA / slug
    if not re.fullmatch(r"[a-z0-9-]+", slug) or not d.is_dir():
        raise HTTPException(404, "No such project")
    return d


def _read(slug: str) -> dict:
    try:
        return json.loads((_dir(slug) / "project.json").read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        raise HTTPException(500, "This project's file is damaged")


def _write(slug: str, project: dict) -> None:
    p = _dir(slug) / "project.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(project, indent=1), encoding="utf-8")
    for attempt in range(5):  # Windows refuses to replace a file another request has open
        try:
            tmp.replace(p)
            return
        except PermissionError:
            time.sleep(0.05 * (attempt + 1))
    tmp.replace(p)


def _blank(name: str, width: float, height: float) -> dict:
    return {
        "schema": SCHEMA, "name": name,
        "drawing": {"file": "drawing.pdf", "page": 0, "widthPt": width, "heightPt": height},
        "scale": None,
        "conditions": [{"id": c, "name": n, "style": s, "unit": u, "color": col, "visible": True}
                       for c, n, s, u, col in CONDITIONS],
        "plots": ["1", "2"], "floors": ["GF", "FF"],
        "settings": {"partitionsThroughDoors": True},
        "measurements": [], "dismissed": [], "agent": None,
    }


def _review_mode() -> str:
    mode = os.environ.get("TAKEOFF_REVIEW")
    if mode:
        return mode
    from takeoff_agent.review import has_credentials
    return "live" if has_credentials() else "off"


@app.get("/api/health")
def health():
    return {"ok": True, "review": _review_mode()}


@app.get("/api/projects")
def list_projects():
    out = []
    for d in DATA.iterdir():
        pj = d / "project.json"
        if not pj.exists():
            continue
        updated = dt.datetime.fromtimestamp(pj.stat().st_mtime).isoformat(timespec="seconds")
        try:
            p = json.loads(pj.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            out.append({"slug": d.name, "name": d.name, "updated": updated, "measurements": 0, "toReview": 0,
                        "agentRan": False, "damaged": True})
            continue
        ms = p.get("measurements", [])
        out.append({"slug": d.name, "name": p.get("name", d.name), "updated": updated, "measurements": len(ms),
                    "toReview": sum(1 for m in ms if m.get("status") == "proposed"), "agentRan": bool(p.get("agent"))})
    return sorted(out, key=lambda x: x["updated"], reverse=True)


@app.post("/api/projects")
async def create_project(name: str = Form(...), drawing: UploadFile = File(...)):
    import pymupdf
    data = bytearray()
    while chunk := await drawing.read(1 << 20):
        data += chunk
        if len(data) > MAX_UPLOAD:
            raise HTTPException(413, "That drawing is over 60 MB")
    try:  # check it in memory, so nothing is written for a file that is not a PDF
        doc = pymupdf.open(stream=bytes(data), filetype="pdf")
        r = doc[0].rect
        doc.close()
    except Exception:
        raise HTTPException(400, "That file is not a readable PDF")
    base = _slug(name)
    n = 1
    while True:
        d = DATA / (base if n == 1 else f"{base}-{n}")
        try:
            d.mkdir(parents=True, exist_ok=False)
            break
        except FileExistsError:
            n += 1
    (d / "drawing.pdf").write_bytes(data)
    project = _blank(name, r.width, r.height)
    (d / "project.json").write_text(json.dumps(project, indent=1), encoding="utf-8")
    return {"slug": d.name}


@app.get("/api/projects/{slug}")
def get_project(slug: str):
    return _read(slug)


@app.put("/api/projects/{slug}")
def save_project(slug: str, project: dict):
    _dir(slug)
    if project.get("schema") != SCHEMA:
        raise HTTPException(422, "Unexpected project format")
    if _jobs.get(slug, {}).get("running"):
        raise HTTPException(409, "The agent is measuring this drawing; edits wait until it finishes")
    try:
        contracts.check_project(project)
    except contracts.ContractError as e:
        raise HTTPException(422, str(e))
    with _lock:
        _write(slug, project)
    return {"ok": True}


@app.delete("/api/projects/{slug}")
def delete_project(slug: str):
    d = _dir(slug)
    if _jobs.get(slug, {}).get("running"):
        raise HTTPException(409, "The agent is still running on this drawing")
    shutil.rmtree(d)
    return {"ok": True}


@app.get("/api/projects/{slug}/drawing.pdf")
def drawing(slug: str):
    return FileResponse(_dir(slug) / "drawing.pdf", media_type="application/pdf")


@app.get("/api/projects/{slug}/export.xlsx")
def export_xlsx(slug: str, plot: str = "1"):
    """One plot (`plot=1`) or the sum of several (`plot=1,2`)."""
    from takeoff_agent.export import to_xlsx
    p = _read(slug)
    label = f"plot {plot}" if "," not in plot else "plots " + "+".join(plot.split(","))
    fname = re.sub(r"[^A-Za-z0-9 +._-]+", "", f"{p.get('name', slug)} - quantities {label}.xlsx")
    return Response(to_xlsx(p, plot), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{fname}"'})


def _run_job(slug: str, review_mode: str) -> None:
    from takeoff_agent.pipeline import StageFailed, run
    from takeoff_agent.review import ReviewConfig
    job = _jobs[slug]
    try:
        current = _read(slug)
        rules = Rules(partitions_through_doors=current.get("settings", {}).get("partitionsThroughDoors", True))

        def on_stage(s):
            job.update(stage=s, label=STAGE_LABEL.get(s, s))
        cache = os.environ.get("TAKEOFF_LLM_CACHE")
        cfg = ReviewConfig(mode=review_mode, **({"cache_dir": Path(cache)} if cache else {}))
        res = run(DATA / slug / "drawing.pdf", rules, name=current.get("name", slug), review=cfg, on_stage=on_stage)
        with _lock:  # merge with the project as it is now, not as it was when the run started
            _write(slug, merge(_read(slug), res.project))
        job.update(running=False, stage="done", label="Done", error=None, finished=time.time())
    except StageFailed as e:
        job.update(running=False, stage="failed", label="Stopped", finished=time.time(),
                   error=f"The agent stopped while {STAGE_LABEL.get(e.stage, e.stage).lower()}: {e.message}")
    except Exception as e:  # noqa: BLE001 - report, never crash the server
        job.update(running=False, stage="failed", label="Stopped", finished=time.time(),
                   error=f"The agent could not measure this drawing: {type(e).__name__}: {e}")


@app.post("/api/projects/{slug}/agent")
def start_agent(slug: str, review: bool = True, wait: bool = False):
    """Start the agent on the project's drawing. Proposals nobody has touched are replaced; the
    estimator's own measurements and anything they accepted, edited, rejected or deleted stay."""
    _dir(slug)
    with _lock:
        if _jobs.get(slug, {}).get("running"):
            return _jobs[slug]
        mode = _review_mode() if review else "off"
        _jobs[slug] = {"running": True, "stage": "queued", "label": STAGE_LABEL["queued"], "error": None,
                       "started": time.time(), "review": mode}
    t = threading.Thread(target=_run_job, args=(slug, mode), daemon=True)
    t.start()
    if wait:
        t.join()
    return _jobs[slug]


@app.get("/api/projects/{slug}/agent")
def agent_status(slug: str):
    _dir(slug)
    return _jobs.get(slug, {"running": False, "stage": "idle", "label": "", "error": None})


class _WebFiles(StaticFiles):
    """The built app. index.html must be revalidated on every load, or a browser keeps showing an
    old build; the hashed files under assets/ can be cached."""

    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        if not path.startswith("assets/"):
            resp.headers["Cache-Control"] = "no-cache"
        return resp


WEB = ROOT / "web" / "dist"
if WEB.exists():
    app.mount("/", _WebFiles(directory=WEB, html=True), name="web")
