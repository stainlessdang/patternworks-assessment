"""The agent as a fixed sequence of stages.

    ingest -> scale -> layout -> doors -> houses -> measure -> checks -> review -> finalize

Each stage is a plain function with one job and typed inputs and outputs. The runner records
what every stage did (timing, a summary of its output, its notes) in a trace, and checks the
stage's contract before the next stage starts (contracts.py), so a bad intermediate result stops
the run with the stage's name rather than turning into a wrong quantity three stages later.

Everything up to and including `checks` is deterministic: the same drawing and rules give the
same project, byte for byte apart from the timestamp, and the same fingerprint. The `review`
stage is the only one that calls a model. It cannot edit measurements; it can add flags, and it
can pick from candidates the geometry already built (review.py, admission rules), and its calls
are recorded so a run can be replayed exactly.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import contracts
from .measure import DrawingMeasure, HouseFloor, measure_house
from .partitions import find_doors
from .pdfvec import load_page
from .plans import choose_wall_style, find_plans
from .project import build_project, run_checks
from .rules import Rules
from .scale import detect_scale

AGENT_VERSION = "0.4.0"
STAGES = ("ingest", "scale", "layout", "doors", "houses", "measure", "checks", "review", "finalize")


class StageFailed(Exception):
    def __init__(self, stage: str, message: str):
        super().__init__(f"{stage}: {message}")
        self.stage = stage
        self.message = message


@dataclass
class StageRecord:
    stage: str
    status: str                     # ok | failed | skipped
    ms: float
    summary: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    error: str | None = None


@dataclass
class RunResult:
    project: dict
    trace: list[StageRecord]
    fingerprint: str
    dm: DrawingMeasure | None = None


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def fingerprint(project: dict) -> str:
    """Hash of everything the deterministic stages decide: scale, plans, measurements, rooms,
    rule-based flags and checks. Excludes the timestamp, timings and anything from the model."""
    a = project.get("agent") or {}
    core = {
        "scale": project.get("scale"),
        "plans": project.get("plans"),
        "settings": project.get("settings"),
        "measurements": [m for m in project.get("measurements", []) if m.get("source") == "agent"],
        "rooms": a.get("rooms"),
        "candidates": a.get("candidates"),
        "flags": [f for f in a.get("flags", []) if f.get("source", "agent") == "agent"],
        "checks": a.get("checks"),
    }
    return hashlib.sha256(canonical(core).encode()).hexdigest()[:16]


class _Runner:
    def __init__(self, on_stage: Callable[[str], None] | None = None):
        self.trace: list[StageRecord] = []
        self.on_stage = on_stage

    def stage(self, name: str, fn: Callable[[], Any], summarize: Callable[[Any], dict] | None = None,
              notes: Callable[[Any], list[str]] | None = None, contract: Callable[[Any], None] | None = None):
        t0 = time.perf_counter()
        if self.on_stage:
            self.on_stage(name)
        try:
            out = fn()
            if contract:
                contract(out)
        except StageFailed:
            raise
        except Exception as e:  # noqa: BLE001 - every failure is reported with its stage
            self.trace.append(StageRecord(name, "failed", _ms(t0), error=f"{type(e).__name__}: {e}"))
            raise StageFailed(name, f"{type(e).__name__}: {e}") from e
        self.trace.append(StageRecord(name, "ok", _ms(t0), summarize(out) if summarize else {},
                                      notes(out) if notes else []))
        return out


def _ms(t0: float) -> float:
    return round((time.perf_counter() - t0) * 1000, 1)


def run(pdf_path: str | Path, rules: Rules | None = None, *, name: str = "drawing",
        drawing_file: str = "drawing.pdf", review=None, now: str | None = None,
        on_stage: Callable[[str], None] | None = None) -> RunResult:
    """Run the agent on one drawing. `review` is a review.ReviewConfig (or None for no model)."""
    rules = rules or Rules()
    path = str(pdf_path)
    R = _Runner(on_stage)

    pv = R.stage("ingest", lambda: load_page(path),
                 lambda pv: {"widthPt": round(pv.width, 1), "heightPt": round(pv.height, 1),
                             "segments": sum(len(v) for v in pv.segments_by_style.values()),
                             "styles": len(pv.segments_by_style), "curves": len(pv.curves), "words": len(pv.words)},
                 contract=contracts.check_page)
    sc = R.stage("scale", lambda: detect_scale(pv),
                 lambda s: {"mmPerPt": round(s.mm_per_pt, 5), "method": s.method, "samples": s.samples,
                            "titleRatio": s.title_ratio},
                 lambda s: s.notes, contract=contracts.check_scale)
    K = sc.m_per_pt

    def layout():
        style, snotes = choose_wall_style(pv, K)
        plans, pnotes = find_plans(pv, style, K)
        return style, plans, snotes + pnotes
    style, plans, lnotes = R.stage("layout", layout,
                                   lambda o: {"wallStyle": o[0].label(),
                                              "plans": [{"floor": p.floor, "title": p.title, "axisScore": round(p.axis_score, 2)} for p in o[1]]},
                                   lambda o: o[2], contract=lambda o: contracts.check_layout(o[1]))
    doors = R.stage("doors", lambda: find_doors(pv, K),
                    lambda d: {"doors": sum(x.certain for x in d), "uncertain": sum(not x.certain for x in d) // 2})

    def houses():
        out: dict[tuple[str, str], HouseFloor] = {}
        for p in plans:
            for side in ("left", "right"):
                try:
                    out[(p.floor, side)] = measure_house(pv, p, side, K, doors, rules, style)
                except Exception as e:  # name the house that failed
                    raise ValueError(f"{p.floor} {side} house: {e}") from e
        return out
    hs = R.stage("houses", houses,
                 lambda h: {f"{f} {s}": {"runs": len(v.runs), "rooms": len(v.rooms), "flights": len(v.flights),
                                         "studMm": round(v.thickness_pt * K * 1000)} for (f, s), v in h.items()},
                 lambda h: [n for v in h.values() for n in v.notes], contract=contracts.check_houses)

    log = []
    for r in R.trace:
        log += r.notes
    dm = DrawingMeasure(path, pv, sc, plans, doors, hs, log)
    project = R.stage("measure", lambda: build_project(dm, rules, name, drawing_file, with_checks=False),
                      lambda p: {"measurements": len(p["measurements"]), "flags": len(p["agent"]["flags"]),
                                 "candidates": len(p["agent"].get("candidates", []))},
                      contract=contracts.check_project)
    project["agent"]["checks"] = R.stage("checks", lambda: run_checks(project, dm),
                                         lambda c: {x["name"]: x["status"] for x in c})

    det_fp = fingerprint(project)
    if review is not None and getattr(review, "mode", "off") != "off":
        from .review import review_project
        before = contracts.measurement_snapshot(project)
        res = R.stage("review", lambda: review_project(project, path, review, rules),
                      lambda r: r.summary(), lambda r: r.notes)
        try:
            contracts.check_review_boundary(before, project)
        except contracts.ContractError as e:  # fail closed: drop everything the review did
            import json as _json
            project["measurements"] = _json.loads(before)
            project["agent"]["flags"] = [f for f in project["agent"]["flags"] if f.get("source") != "claude"]
            project["agent"].pop("claude", None)
            res.status, res.notes = "failed", res.notes + [f"review discarded: {e}"]
        project["agent"]["review"] = res.summary() | {"notes": res.notes}
    else:
        R.trace.append(StageRecord("review", "skipped", 0.0, notes=["model review off"]))
        project["agent"]["review"] = {"mode": "off", "status": "skipped", "notes": ["model review off"]}

    def finalize():
        a = project["agent"]
        a["version"] = AGENT_VERSION
        a["ranAt"] = now or dt.datetime.now().isoformat(timespec="seconds")
        a["inputs"] = {"drawingSha256": sha256_file(path), "rules": asdict(rules)}
        a["fingerprint"] = det_fp
        return a
    R.stage("finalize", finalize, lambda a: {"fingerprint": a["fingerprint"]})
    project["agent"]["trace"] = [asdict(r) for r in R.trace]
    project["agent"]["log"] = log + [n for r in R.trace if r.stage in ("review",) for n in r.notes]
    return RunResult(project, R.trace, det_fp, dm)
