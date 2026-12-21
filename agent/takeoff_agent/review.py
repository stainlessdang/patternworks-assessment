"""The model review stage: Claude looks at the takeoff drawn on the drawing and answers in typed
actions; deterministic admission rules decide what each action may do.

What Claude can do                     What admission does with it
-------------------------------------  ---------------------------------------------------------
room verdict, rules know the name      agree: nothing. Disagree: a review flag. Never a change.
room verdict, rules don't know it      wet: the room's MR candidates (built by the geometry) are
                                       added as proposals marked as Claude's, for the estimator to
                                       accept. Dry: an info flag.
issue on a condition                   a flag linked to the measurements it names (unknown ids are
                                       dropped). With an estimate of the total, the flag states
                                       the difference; under 2% it becomes info.

Claude never measures, never edits or removes a measurement, and nothing it says changes a
quantity unless the estimator accepts a proposal. contracts.check_review_boundary enforces this
after the stage.

Calls are recorded. The cache key is a hash of everything sent (model, prompt version, effort,
system prompt, schema, facts and image bytes), so the same takeoff gives the same review:
  off     no model call
  replay  recorded answers only; a miss skips the review (tests, CI, demos offline)
  live    recorded answer if there is one, else call and record
  record  always call, and overwrite the record (to re-measure consistency)
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from .quantities import summary
from .rules import CONDITIONS, Rules

MODEL = "claude-opus-5-5"
PROMPT_VERSION = "review-4"
MAX_IMAGE_PX = 2400          # stay under the model's high-resolution limit, so nothing is downscaled
ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CACHE = ROOT / "data" / "llm-cache"
COND_IDS = [c[0] for c in CONDITIONS]


@dataclass
class ReviewConfig:
    mode: str = "live"                       # off | replay | live | record
    cache_dir: Path = DEFAULT_CACHE
    model: str = MODEL
    effort: str = "high"
    client: object | None = None             # injected in tests


@dataclass
class ReviewResult:
    mode: str
    status: str = "skipped"                  # done | skipped | failed
    cache_hit: bool = False
    key: str = ""
    model_served: str | None = None
    usage: dict = field(default_factory=dict)
    admitted: list[str] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)
    flags: int = 0
    notes: list[str] = field(default_factory=list)

    def summary(self) -> dict:
        return {"mode": self.mode, "status": self.status, "cacheHit": self.cache_hit, "model": self.model_served,
                "flags": self.flags, "admitted": len(self.admitted), "rejected": len(self.rejected), "usage": self.usage}


SCHEMA = {
    "type": "object",
    "properties": {
        "rooms": {"type": "array", "items": {
            "type": "object",
            "properties": {"room_id": {"type": "string"}, "wet": {"type": "boolean"}, "reason": {"type": "string"}},
            "required": ["room_id", "wet", "reason"], "additionalProperties": False}},
        "issues": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "severity": {"type": "string", "enum": ["info", "review", "warn"]},
                "condition": {"type": "string", "enum": COND_IDS + ["general"]},
                "measurement_ids": {"type": "array", "items": {"type": "string"}},
                "message": {"type": "string"},
                "expected_total": {"anyOf": [{"type": "number"}, {"type": "null"}]},
            },
            "required": ["severity", "condition", "measurement_ids", "message", "expected_total"],
            "additionalProperties": False}},
        "summary": {"type": "string"},
    },
    "required": ["rooms", "issues", "summary"],
    "additionalProperties": False,
}

SYSTEM = """You are a senior estimator for a UK drylining and screed subcontractor. You are checking an
automated takeoff of a house-type drawing before it is priced. The measuring was done by geometry
code; your job is to judge what geometry cannot, and to catch mistakes an estimator would see.

Conditions, per plot (one house of the mirrored pair):
- gf_ceiling: ground floor ceiling, whole floor inside the wall faces, through partitions, less the
  stair flight as drawn on the ground floor plan (the treads below the cut line, between the two
  stringers). This is the client's convention; the rest of the stairwell is not deducted.
- tf_ceiling: top floor ceiling, whole floor inside the wall faces, through partitions.
- mr_gf_ceiling / mr_tf_ceiling: moisture-resistant ceiling over wet rooms on those floors.
- gf_screed / gf_screed_perimeter: whole ground floor outline (screed goes down before partitions).
- partitions: timber stud partitions on their centreline, wall face to wall face, through doors.
- partitions_mr: the wet-room faces of partitions.
- external_walls: inside face of the external walls; party_walls: inside face of the party wall.
House rule: wet rooms are bathrooms, en-suites, showers, WCs, utilities and kitchens; in an
open-plan kitchen only the fitted back wall needs MR board.

The images show plot 1 of each floor with the takeoff drawn on it. Every measurement carries its
id (m12, ...) and every room its id (GF-1-R3, ...): refer to them by id. Fills are areas, lines are
lengths. The facts JSON gives each measurement's quantity and how it was derived. Trust the
geometry for sizes; your value is judgement: room use, missing or extra items, wrong extents.

Answer with:
- rooms: one verdict per room in the facts, wet or not, with a short reason from what the drawing
  shows (sanitaryware, worktops, the name).
- issues: only things an estimator should act on before pricing. Name the condition and the
  measurement ids. If you can estimate what the condition's total should be, give expected_total
  in its unit, else null. Do not report a difference you can explain from the stated rules.
- summary: two or three sentences."""


# --- request ---------------------------------------------------------------------------------------

def _rgb(hexcol: str) -> tuple[float, float, float]:
    return tuple(int(hexcol[i:i + 2], 16) / 255 for i in (1, 3, 5))


def overlay_images(project: dict, pdf_path: str) -> list[tuple[str, bytes, float]]:
    """(floor, png, pixels per metre) for plot 1 of each floor, with ids drawn on (set-of-mark)."""
    colors = {c["id"]: _rgb(c["color"]) for c in project["conditions"]}
    m_per_pt = project["scale"]["mmPerPt"] / 1000
    out = []
    for floor in project["floors"]:
        ms = [m for m in project["measurements"] if m["plot"] == "1" and m["floor"] == floor and m["status"] != "rejected"]
        if not ms:
            continue
        doc = pymupdf.open(pdf_path)
        page = doc[project["drawing"].get("page", 0)]
        for m in sorted(ms, key=lambda m: m["kind"] != "polygon"):
            col = colors.get(m["conditionId"], (1, 0, 0))
            pts = [pymupdf.Point(*p) for p in m["points"]]
            sh = page.new_shape()
            if m["kind"] == "polygon":
                sh.draw_polyline(pts + [pts[0]])
                for h in m.get("holes", []):
                    hp = [pymupdf.Point(*p) for p in h]
                    sh.draw_polyline(hp + [hp[0]])
                sh.finish(color=col, fill=col, fill_opacity=0.15, width=0.5, even_odd=True, closePath=True)
            elif m["kind"] == "polyline":
                sh.draw_polyline(pts + ([pts[0]] if m.get("closed") else []))
                sh.finish(color=col, width=1.4, stroke_opacity=0.9, closePath=False)
            else:
                sh.draw_circle(pts[0], 2)
                sh.finish(color=col, fill=col)
            sh.commit()
        for m in ms:  # labels last, on top
            p = m["points"][len(m["points"]) // 2] if m["kind"] != "polygon" else _label_point(m["points"])
            page.insert_text(pymupdf.Point(p[0] + 1, p[1] - 1), m["id"], fontsize=3.2, color=colors.get(m["conditionId"], (1, 0, 0)))
        for r in project["agent"]["rooms"]:
            if r["floor"] == floor and r.get("labelAt"):
                x, y = r["labelAt"]
                page.insert_text(pymupdf.Point(x - 8, y + 7), r["id"], fontsize=3.6, color=(0.75, 0, 0.55))
        xs = [p[0] for m in ms for p in m["points"]]
        ys = [p[1] for m in ms for p in m["points"]]
        clip = pymupdf.Rect(min(xs) - 25, min(ys) - 25, max(xs) + 25, max(ys) + 25)
        long_pt = max(clip.width, clip.height)
        dpi = min(300, MAX_IMAGE_PX / (long_pt / 72))
        png = page.get_pixmap(dpi=dpi, clip=clip).tobytes("png")
        out.append((floor, png, (dpi / 72) / m_per_pt))
        doc.close()
    return out


def _label_point(pts):
    from shapely.geometry import Polygon
    p = Polygon(pts).representative_point()
    return (p.x, p.y)


def facts(project: dict) -> dict:
    m_per_pt = project["scale"]["mmPerPt"] / 1000
    through = project["settings"]["partitionsThroughDoors"]
    from .quantities import measurement_quantity
    return {
        "rooms": [{k: r[k] for k in ("id", "floor", "room", "areaM2")} | {"rules_say": "wet" if r["wet"] else ("dry" if r.get("known", True) else "unknown")}
                  for r in project["agent"]["rooms"]],
        "totals_plot1": {c: round(v["total"], 2) for c, v in summary(project, "1").items()},
        "measurements_plot1": [{"id": m["id"], "condition": m["conditionId"], "floor": m["floor"],
                                "quantity": round(measurement_quantity(m, m_per_pt, through), 2), "how": m.get("note", "")}
                               for m in project["measurements"] if m["plot"] == "1" and m["status"] != "rejected"],
        "self_checks": [{"name": c["name"], "status": c["status"], "detail": c["detail"]} for c in project["agent"]["checks"]],
        "partitions_through_doors": through,
    }


def build_request(project: dict, pdf_path: str, cfg: ReviewConfig) -> tuple[dict, str]:
    """The exact request body and its cache key."""
    content: list[dict] = []
    image_hashes = []
    for floor, png, px_per_m in overlay_images(project, pdf_path):
        content.append({"type": "text", "text": f"Floor {floor}, plot 1, takeoff drawn on ({px_per_m:.0f} px = 1 m):"})
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                     "data": base64.standard_b64encode(png).decode()}})
        image_hashes.append(hashlib.sha256(png).hexdigest())
    f = facts(project)
    content.append({"type": "text", "text": "Facts (JSON):\n" + json.dumps(f, indent=1)})
    body = {"model": cfg.model, "max_tokens": 16000, "system": SYSTEM,
            "messages": [{"role": "user", "content": content}],
            "output_config": {"effort": cfg.effort, "format": {"type": "json_schema", "schema": SCHEMA}}}
    keyed = {"promptVersion": PROMPT_VERSION, "model": cfg.model, "effort": cfg.effort, "system": SYSTEM,
             "schema": SCHEMA, "facts": f, "images": image_hashes}
    key = hashlib.sha256(json.dumps(keyed, sort_keys=True).encode()).hexdigest()[:24]
    return body, key


# --- call, with record/replay ---------------------------------------------------------------------

def _client(cfg: ReviewConfig):
    if cfg.client is not None:
        return cfg.client
    import anthropic
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    return anthropic.Anthropic()


def has_credentials() -> bool:
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    d = Path.home() / ".config" / "anthropic"
    return d.exists() and any(d.glob("**/credentials*"))


def call(body: dict, key: str, cfg: ReviewConfig) -> tuple[dict | None, bool, str]:
    """(record, cache_hit, note). A record holds the model's parsed output and call metadata."""
    path = Path(cfg.cache_dir) / f"{key}.json"
    if cfg.mode in ("replay", "live") and path.exists():
        return json.loads(path.read_text(encoding="utf-8")), True, f"replayed recorded review {key}"
    if cfg.mode == "replay":
        return None, False, f"no recorded review for this takeoff ({key}); run with review mode 'live' to make one"
    if cfg.client is None and not has_credentials():
        return None, False, "no ANTHROPIC_API_KEY in .env and no `ant auth login` profile"
    client = _client(cfg)
    t0 = time.perf_counter()
    resp = client.beta.messages.create(**body, betas=["server-side-fallback-2026-07-01"], fallbacks="default")
    ms = round((time.perf_counter() - t0) * 1000)
    if resp.stop_reason == "refusal":
        return None, False, "the model declined to review this drawing"
    if resp.stop_reason == "max_tokens":
        return None, False, "the review was cut off (max_tokens); no review added"
    text = next((b.text for b in resp.content if getattr(b, "type", "") == "text"), "")
    output = json.loads(text)
    u = resp.usage
    rec = {"key": key, "created": dt.datetime.now().isoformat(timespec="seconds"), "promptVersion": PROMPT_VERSION,
           "model": cfg.model, "modelServed": getattr(resp, "model", cfg.model), "effort": cfg.effort,
           "stopReason": resp.stop_reason, "latencyMs": ms,
           "usage": {"input": getattr(u, "input_tokens", 0), "output": getattr(u, "output_tokens", 0)},
           "output": output}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rec, indent=1), encoding="utf-8")
    return rec, False, f"called {rec['modelServed']} in {ms / 1000:.0f}s"


def validate_output(out: dict) -> list[str]:
    """Problems with the model's answer against SCHEMA (structured outputs should prevent these,
    but recorded answers and fakes are checked the same way)."""
    errs = []
    if not isinstance(out, dict):
        return ["answer is not an object"]
    for k in ("rooms", "issues", "summary"):
        if k not in out:
            errs.append(f"missing {k}")
    for r in out.get("rooms", []):
        if not (isinstance(r, dict) and isinstance(r.get("room_id"), str) and isinstance(r.get("wet"), bool)):
            errs.append(f"bad room verdict {r!r}")
    for i in out.get("issues", []):
        if not isinstance(i, dict) or i.get("severity") not in ("info", "review", "warn") or i.get("condition") not in COND_IDS + ["general"]:
            errs.append(f"bad issue {i!r}")
        elif not (i.get("expected_total") is None or isinstance(i.get("expected_total"), (int, float))):
            errs.append(f"bad expected_total {i!r}")
    return errs


# --- admission ---------------------------------------------------------------------------------------

def admit(project: dict, output: dict, rules: Rules, res: ReviewResult) -> None:
    """Turn the model's typed actions into flags and proposals, by fixed rules."""
    a = project["agent"]
    flags = a["flags"]
    rooms = {r["id"]: r for r in a["rooms"]}
    ids = {m["id"] for m in project["measurements"]}

    def flag(sev, msg, mids=(), cond=None):
        flags.append({"severity": sev, "source": "claude", "message": msg, "conditionId": cond,
                      "measurementIds": [i for i in mids if i in ids]})
        res.flags += 1

    for v in output.get("rooms", []):
        r = rooms.get(v["room_id"])
        if r is None:
            res.rejected.append(f"room verdict for unknown room {v['room_id']}")
            continue
        label = f"{r['floor']} {r['room']}"
        if r.get("known", True):
            if v["wet"] != r["wet"]:
                flag("review", f"{label}: Claude thinks it is {'wet' if v['wet'] else 'dry'} ({v['reason']}); the rules say "
                               f"{'wet' if r['wet'] else 'dry'}. Check, and add the name to the rules if Claude is right.")
            continue
        if not v["wet"]:
            flag("info", f"{label}: name not in the rules; Claude says dry ({v['reason']}). No MR proposed.")
            continue
        added = _admit_candidates(project, r, v["reason"])
        if added:
            res.admitted += added
            ids.update(added)
            flag("review", f"{label}: name not in the rules; Claude says wet ({v['reason']}). MR ceiling and partition faces "
                           f"proposed for both plots; accept or reject them.", added)
        else:
            res.rejected.append(f"wet verdict for {label}: no MR candidates were built for it")

    # issues are judged against the takeoff as it stands after the room verdicts were admitted
    ids = {m["id"] for m in project["measurements"]}
    totals = summary(project, "1")
    for i in output.get("issues", []):
        mids = [m for m in i.get("measurement_ids", []) if m in ids]
        dropped = [m for m in i.get("measurement_ids", []) if m not in ids]
        if dropped:
            res.rejected.append(f"issue named unknown measurements {dropped}")
        sev = i["severity"]
        msg = i["message"]
        exp = i.get("expected_total")
        if isinstance(exp, (int, float)) and i["condition"] in totals and totals[i["condition"]].get("total"):
            have = totals[i["condition"]]["total"]
            d = (have / exp - 1) * 100 if exp else 0
            msg += f" Claude estimates {exp:.2f}; the takeoff has {have:.2f} ({d:+.1f}%)."
            if abs(d) < 2:
                sev = "info"
        cond = dict((c[0], c[1]) for c in CONDITIONS).get(i["condition"], "General")
        flag(sev, f"{cond}: {msg}", mids, i["condition"] if i["condition"] in COND_IDS else None)


def _admit_candidates(project: dict, room: dict, reason: str) -> list[str]:
    """Add the MR candidates of this room, and of the same room in the other plot."""
    a = project["agent"]
    cands = [c for c in a.get("candidates", []) if c["roomId"] == room["id"]]
    if not cands:
        return []
    twin = [c for c in a["candidates"] if c["plot"] != room["id"].split("-")[1] and c["floor"] == room["floor"]
            and c["room"] == room["room"]]
    added = []
    n = len(project["measurements"])
    for c in cands + twin[:1]:
        for k, m in enumerate(c["measurements"]):
            mid = f"c{n + len(added) + 1}"
            project["measurements"].append({"id": mid, "floor": c["floor"], "plot": c["plot"], **m, "source": "claude",
                                            "status": "proposed", "confidence": 0.6, "roomId": c["roomId"],
                                            "note": f"{m.get('note', '')}. Claude: {reason}"})
            added.append(mid)
    return added


def review_project(project: dict, pdf_path: str, cfg: ReviewConfig, rules: Rules | None = None) -> ReviewResult:
    """Run the review stage on a project in place. Never raises for model or network trouble:
    the takeoff stands without the review, and the reason is noted."""
    rules = rules or Rules(**{k: v for k, v in project.get("rules", {}).items() if k in Rules.__dataclass_fields__})
    res = ReviewResult(mode=cfg.mode)
    if cfg.mode == "off":
        res.notes.append("model review off")
        return res
    try:
        body, key = build_request(project, pdf_path, cfg)
        res.key = key
        rec, hit, note = call(body, key, cfg)
        res.notes.append(f"Claude review: {note}")
        if rec is None:
            return res
        errs = validate_output(rec["output"])
        if errs:
            res.status = "failed"
            res.notes.append("Claude review answer rejected: " + "; ".join(errs[:3]))
            return res
        res.cache_hit, res.model_served, res.usage = hit, rec.get("modelServed"), rec.get("usage", {})
        admit(project, rec["output"], rules, res)
        project["agent"]["claude"] = {"model": rec.get("modelServed"), "promptVersion": rec.get("promptVersion"),
                                      "key": key, "summary": rec["output"].get("summary", ""),
                                      "rooms": rec["output"].get("rooms", [])}
        res.status = "done"
        res.notes.append(f"Claude review: {res.flags} flag(s), {len(res.admitted)} proposal(s) admitted, "
                         f"{len(res.rejected)} action(s) rejected")
    except Exception as e:  # noqa: BLE001 - the takeoff must survive any review failure
        res.status = "failed"
        res.notes.append(f"Claude review failed: {type(e).__name__}: {e}")
    return res
