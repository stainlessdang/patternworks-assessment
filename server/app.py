"""The takeoff app's server: stores projects and runs the agent.

    python -m uvicorn server.app:app --port 8000     (from the repo root)

Projects live in a store (server/store.py): a folder per project under $TAKEOFF_DATA, or a private
Vercel Blob store on Vercel. The agent runs as a background job per project and the app polls its
stage; on a serverless host it runs inside the request that starts it (see INLINE)."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "agent"))

from takeoff_agent import contracts  # noqa: E402
from takeoff_agent.merge import merge  # noqa: E402
from takeoff_agent.project import SCHEMA  # noqa: E402
from takeoff_agent.rules import CONDITIONS, Rules  # noqa: E402

from server import store as stores  # noqa: E402

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:
    pass

ON_VERCEL = stores.on_vercel()
STORE = stores.from_env(ROOT / "data" / "projects")
# On a serverless host a thread does not outlive its request, so the run happens inside it.
INLINE = os.environ.get("TAKEOFF_INLINE_AGENT", "1" if ON_VERCEL else "0") == "1"
# Vercel refuses request bodies over 4.5 MB before they reach the app.
MAX_UPLOAD_MB = float(os.environ.get("TAKEOFF_MAX_UPLOAD_MB") or (4.5 if ON_VERCEL else 60))
MAX_UPLOAD = int(MAX_UPLOAD_MB * 1024 * 1024)
# A run still marked running after this long was cut off by its host.
STALE_RUN_S = 900
app = FastAPI(title="Takeoff")
_lock = threading.Lock()

STAGE_LABEL = {
    "queued": "Starting", "ingest": "Reading the drawing", "scale": "Finding the scale",
    "layout": "Finding the floor plans", "doors": "Finding doors",
    "houses": "Tracing walls, partitions, rooms and stairs", "measure": "Measuring", "checks": "Checking the takeoff",
    "review": "Claude is reviewing the takeoff (about a minute)", "finalize": "Finishing",
}


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:60] or "drawing"


def _check(slug: str) -> None:
    if not re.fullmatch(r"[a-z0-9-]+", slug) or not STORE.exists(slug):
        raise HTTPException(404, "No such project")


def _read(slug: str) -> dict:
    _check(slug)
    try:
        return json.loads(STORE.read(slug))
    except FileNotFoundError:
        raise HTTPException(404, "No such project")
    except json.JSONDecodeError:
        raise HTTPException(500, "This project's file is damaged")


def _write(slug: str, project: dict) -> None:
    STORE.write(slug, json.dumps(project, indent=1))


IDLE = {"running": False, "stage": "idle", "label": "", "error": None}


def _job(slug: str) -> dict:
    job = STORE.job_get(slug)
    if not job:
        return dict(IDLE)
    if job.get("running") and time.time() - job.get("started", 0) > STALE_RUN_S:
        job = {**job, "running": False, "stage": "failed", "label": "Stopped",
               "error": "The agent's run was cut off before it finished. Run it again."}
    return job


@app.exception_handler(stores.StoreNotSetUp)
def _store_not_set_up(request: Request, e: stores.StoreNotSetUp):
    return JSONResponse({"detail": str(e)}, status_code=503)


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
    return {"ok": True, "review": _review_mode(), "store": STORE.kind, "maxUploadMb": MAX_UPLOAD_MB}


@app.get("/api/projects")
def list_projects():
    out = []
    for slug, text, mtime in STORE.listing():
        updated = dt.datetime.fromtimestamp(mtime).isoformat(timespec="seconds")
        try:
            p = json.loads(text) if text is not None else None
        except json.JSONDecodeError:
            p = None
        if p is None:
            out.append({"slug": slug, "name": slug, "updated": updated, "measurements": 0, "toReview": 0,
                        "agentRan": False, "damaged": True})
            continue
        ms = p.get("measurements", [])
        out.append({"slug": slug, "name": p.get("name", slug), "updated": updated, "measurements": len(ms),
                    "toReview": sum(1 for m in ms if m.get("status") == "proposed"), "agentRan": bool(p.get("agent"))})
    return sorted(out, key=lambda x: x["updated"], reverse=True)


@app.post("/api/projects")
async def create_project(name: str = Form(...), drawing: UploadFile = File(...)):
    import pymupdf
    data = bytearray()
    while chunk := await drawing.read(1 << 20):
        data += chunk
        if len(data) > MAX_UPLOAD:
            raise HTTPException(413, f"That drawing is over {MAX_UPLOAD_MB:g} MB, the most this server accepts")
    try:  # check it in memory, so nothing is written for a file that is not a PDF
        doc = pymupdf.open(stream=bytes(data), filetype="pdf")
        r = doc[0].rect
        doc.close()
    except Exception:
        raise HTTPException(400, "That file is not a readable PDF")
    project = json.dumps(_blank(name, r.width, r.height), indent=1)
    return {"slug": await run_in_threadpool(_create, _slug(name), bytes(data), project)}


def _create(base: str, pdf: bytes, project: str) -> str:
    n = 1
    while True:
        slug = base if n == 1 else f"{base}-{n}"
        try:
            STORE.create(slug, pdf, project)
            return slug
        except FileExistsError:
            n += 1


@app.get("/api/projects/{slug}")
def get_project(slug: str):
    return _read(slug)


@app.put("/api/projects/{slug}")
def save_project(slug: str, project: dict):
    _check(slug)
    if project.get("schema") != SCHEMA:
        raise HTTPException(422, "Unexpected project format")
    if _job(slug).get("running"):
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
    _check(slug)
    if _job(slug).get("running"):
        raise HTTPException(409, "The agent is still running on this drawing")
    STORE.delete(slug)
    return {"ok": True}


@app.get("/api/projects/{slug}/drawing.pdf")
def drawing(slug: str):
    _check(slug)  # streamed: Vercel caps a function's whole response at 4.5 MB, but not a stream
    return StreamingResponse(STORE.drawing_chunks(slug), media_type="application/pdf",
                             headers={"Cache-Control": "private, no-store"})


@app.get("/api/projects/{slug}/export.xlsx")
def export_xlsx(slug: str, plot: str = "1"):
    """One plot (`plot=1`) or the sum of several (`plot=1,2`)."""
    from takeoff_agent.export import to_xlsx
    p = _read(slug)
    label = f"plot {plot}" if "," not in plot else "plots " + "+".join(plot.split(","))
    fname = re.sub(r"[^A-Za-z0-9 +._-]+", "", f"{p.get('name', slug)} - quantities {label}.xlsx")
    return Response(to_xlsx(p, plot), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{fname}"'})


def _run_job(slug: str, job: dict) -> None:
    from takeoff_agent.pipeline import StageFailed, run
    from takeoff_agent.review import ReviewConfig

    def update(**kw):
        job.update(kw)
        STORE.job_put(slug, job)
    try:
        current = _read(slug)
        rules = Rules(partitions_through_doors=current.get("settings", {}).get("partitionsThroughDoors", True))

        def on_stage(s):
            update(stage=s, label=STAGE_LABEL.get(s, s))
        # the code folder is read-only on Vercel; /tmp is the only place a recorded review can go
        cache = os.environ.get("TAKEOFF_LLM_CACHE") or (str(Path(tempfile.gettempdir()) / "takeoff-llm-cache")
                                                       if ON_VERCEL else None)
        cfg = ReviewConfig(mode=job["review"], **({"cache_dir": Path(cache)} if cache else {}))
        with STORE.drawing_path(slug) as pdf:
            res = run(pdf, rules, name=current.get("name", slug), review=cfg, on_stage=on_stage)
        with _lock:  # merge with the project as it is now, not as it was when the run started
            _write(slug, merge(_read(slug), res.project))
        update(running=False, stage="done", label="Done", error=None, finished=time.time())
    except StageFailed as e:
        update(running=False, stage="failed", label="Stopped", finished=time.time(),
               error=f"The agent stopped while {STAGE_LABEL.get(e.stage, e.stage).lower()}: {e.message}")
    except Exception as e:  # noqa: BLE001 - report, never crash the server
        update(running=False, stage="failed", label="Stopped", finished=time.time(),
               error=f"The agent could not measure this drawing: {type(e).__name__}: {e}")


@app.post("/api/projects/{slug}/agent")
def start_agent(slug: str, review: bool = True, wait: bool = False):
    """Start the agent on the project's drawing. Proposals nobody has touched are replaced; the
    estimator's own measurements and anything they accepted, edited, rejected or deleted stay.
    With INLINE set, the run finishes before this returns, and the app follows it by polling."""
    _check(slug)
    with _lock:
        current = _job(slug)
        if current.get("running"):
            return current
        job = {"running": True, "stage": "queued", "label": STAGE_LABEL["queued"], "error": None,
               "started": time.time(), "review": _review_mode() if review else "off"}
        STORE.job_put(slug, job)
    if INLINE or wait:
        _run_job(slug, job)
    else:
        threading.Thread(target=_run_job, args=(slug, job), daemon=True).start()
    return job


@app.get("/api/projects/{slug}/agent")
def agent_status(slug: str):
    _check(slug)
    return _job(slug)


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
