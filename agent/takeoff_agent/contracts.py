"""Contracts between stages, and validation of project documents.

A contract is a set of facts the next stage relies on. When one does not hold, the run stops
with ContractError and the stage's name, instead of measuring on top of a broken result. These
are deliberately about plausibility of the drawing, not about matching Sample A."""
from __future__ import annotations

import json
import math

CONDITION_IDS = None  # filled lazily from rules.CONDITIONS
KINDS = {"polygon": 3, "polyline": 2, "point": 1}
STATUSES = {"proposed", "accepted", "edited", "rejected"}
SOURCES = {"agent", "manual", "claude"}
MIN_AXIS_SCORE = 0.6


class ContractError(ValueError):
    pass


def _cond_ids() -> set[str]:
    global CONDITION_IDS
    if CONDITION_IDS is None:
        from .rules import CONDITIONS
        CONDITION_IDS = {c[0] for c in CONDITIONS}
    return CONDITION_IDS


def check_page(pv) -> None:
    n = sum(len(v) for v in pv.segments_by_style.values())
    if n < 50:
        where = f"page {pv.page_no + 1}, the page with the most line work," if pv.page_no else "the page"
        raise ContractError(f"only {n} vector lines on {where}; this looks like a scanned or raster drawing, "
                            "which the agent cannot measure")


def check_scale(sc) -> None:
    ratio = sc.mm_per_pt / (25.4 / 72)
    if not (10 <= ratio <= 1000):
        raise ContractError(f"scale 1:{ratio:.0f} is not a plausible drawing scale")


def check_layout(plans) -> None:
    if not plans:
        raise ContractError("no floor plans found (no wall linework with a '... floor plan' title)")
    floors = [p.floor for p in plans]
    if len(set(floors)) != len(floors):
        raise ContractError(f"two plans share a floor: {floors}")
    for p in plans:
        if p.axis_score < MIN_AXIS_SCORE:
            raise ContractError(f"{p.title}: no mirror line between two houses (match {p.axis_score:.0%}); "
                                "the agent measures mirrored pairs only")


def check_houses(houses: dict) -> None:
    for (floor, side), hf in houses.items():
        if not hf.rooms:
            raise ContractError(f"{floor} {side}: no rooms")
        if hf.envelope.polygon.is_empty or not hf.envelope.polygon.is_valid:
            raise ContractError(f"{floor} {side}: house outline is not a valid polygon")


def check_measurement(m: dict, floors=None, plots=None) -> None:
    where = f"measurement {m.get('id', '?')}"
    for k in ("id", "conditionId", "kind", "points", "floor", "plot", "source", "status"):
        if k not in m:
            raise ContractError(f"{where}: missing '{k}'")
    if m["kind"] not in KINDS:
        raise ContractError(f"{where}: unknown kind {m['kind']!r}")
    pts = m["points"]
    if not isinstance(pts, list) or len(pts) < KINDS[m["kind"]]:
        raise ContractError(f"{where}: a {m['kind']} needs at least {KINDS[m['kind']]} points")
    for p in pts + [q for h in m.get("holes", []) for q in h] + [q for g in m.get("doorGaps", []) for q in g]:
        if not (isinstance(p, (list, tuple)) and len(p) == 2 and all(isinstance(v, (int, float)) and math.isfinite(v) for v in p)):
            raise ContractError(f"{where}: bad point {p!r}")
    if m["status"] not in STATUSES:
        raise ContractError(f"{where}: unknown status {m['status']!r}")
    if m["source"] not in SOURCES:
        raise ContractError(f"{where}: unknown source {m['source']!r}")
    if floors is not None and m["floor"] not in floors:
        raise ContractError(f"{where}: floor {m['floor']!r} is not one of {floors}")
    if plots is not None and m["plot"] not in plots:
        raise ContractError(f"{where}: plot {m['plot']!r} is not one of {plots}")


def check_project(p: dict) -> None:
    """Structure of a project document (used after the measure stage and on every save)."""
    for k in ("schema", "name", "drawing", "conditions", "plots", "floors", "measurements"):
        if k not in p:
            raise ContractError(f"project: missing '{k}'")
    cond_ids = {c["id"] for c in p["conditions"]}
    ids = set()
    for m in p["measurements"]:
        check_measurement(m, p["floors"], p["plots"])
        if m["conditionId"] not in cond_ids:
            raise ContractError(f"measurement {m['id']}: unknown condition {m['conditionId']!r}")
        if m["id"] in ids:
            raise ContractError(f"duplicate measurement id {m['id']!r}")
        ids.add(m["id"])
    sc = p.get("scale")
    if sc is not None and not (isinstance(sc.get("mmPerPt"), (int, float)) and sc["mmPerPt"] > 0):
        raise ContractError("scale.mmPerPt must be a positive number")


def measurement_snapshot(p: dict) -> str:
    return json.dumps(p["measurements"], sort_keys=True)


def check_review_boundary(before: str, p: dict) -> None:
    """The model review may append measurements (admitted candidates) but never change or remove
    one that was there before it ran."""
    old = json.loads(before)
    now = p["measurements"]
    if now[:len(old)] != old:
        raise ContractError("review stage changed existing measurements; its output was discarded")
    for m in now[len(old):]:
        if m.get("source") != "claude" or m.get("status") != "proposed":
            raise ContractError("review stage may only add proposals marked as Claude's")
