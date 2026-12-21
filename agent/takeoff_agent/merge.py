"""Merge a fresh agent run into a project the estimator has been working on.

The estimator's work always wins:
- their own measurements, and agent items they accepted, edited or rejected, are kept as they are;
- agent items still only proposed are replaced by the fresh run's proposals;
- a fresh proposal is dropped when the estimator already dealt with the same item: same lineage key
  (however far an edit moved it), an item they deleted (project["dismissed"]), or a kept item of
  the same condition, floor and plot within a few points of it;
- the scale they set by hand, their conditions and the door setting stay.

Ids that collide are renamed, and flags pointing at renamed or dropped proposals follow them."""
from __future__ import annotations

from shapely.geometry import LineString, Point, Polygon

SAME_TOL_PT = 3.0


def _shape(m: dict):
    pts = [tuple(p) for p in m["points"]]
    if m["kind"] == "polygon" and len(pts) >= 3:
        return Polygon(pts).exterior
    return LineString(pts) if len(pts) > 1 else Point(pts[0])


def same_place(a: dict, b: dict, tol_pt: float = SAME_TOL_PT) -> bool:
    if (a["conditionId"], a.get("floor"), a.get("plot"), a["kind"]) != (b["conditionId"], b.get("floor"), b.get("plot"), b["kind"]):
        return False
    try:
        return _shape(a).hausdorff_distance(_shape(b)) <= tol_pt
    except Exception:  # noqa: BLE001 - malformed geometry never matches
        return False


def merge(current: dict, fresh: dict) -> dict:
    keep = [m for m in current.get("measurements", []) if m.get("source") == "manual" or m.get("status") != "proposed"]
    handled_keys = {m["agentKey"] for m in keep if m.get("agentKey")} | set(current.get("dismissed", []))
    taken = {m["id"] for m in keep}
    rename: dict[str, str | None] = {}
    new = []
    for m in fresh["measurements"]:
        twin = next((k for k in keep if (m.get("agentKey") and k.get("agentKey") == m.get("agentKey")) or same_place(m, k)), None)
        if m.get("agentKey") in handled_keys or twin is not None:
            rename[m["id"]] = twin["id"] if twin is not None else None
            continue
        mid = m["id"]
        while mid in taken:
            mid = "a" + mid
        if mid != m["id"]:
            rename[m["id"]] = mid
            m = dict(m, id=mid)
        taken.add(mid)
        new.append(m)
    merged = dict(fresh)
    merged["measurements"] = keep + new
    agent = dict(fresh.get("agent") or {})
    agent["flags"] = [dict(f, measurementIds=[rename.get(i, i) for i in f.get("measurementIds", []) if rename.get(i, i)])
                      for f in agent.get("flags", [])]
    agent["log"] = list(agent.get("log", [])) + [
        f"kept {len(keep)} reviewed or hand-drawn measurement(s); {len(fresh['measurements']) - len(new)} proposal(s) "
        "already dealt with were not proposed again"]
    merged["agent"] = agent
    merged["conditions"] = current.get("conditions") or fresh["conditions"]
    merged["dismissed"] = list(current.get("dismissed", []))
    merged["checkedFlags"] = list(current.get("checkedFlags", []))
    merged["settings"] = {**fresh.get("settings", {}), **current.get("settings", {})}
    if current.get("scale") and current["scale"].get("method") == "manual":
        merged["scale"] = current["scale"]
    merged["name"] = current.get("name", fresh.get("name"))
    return merged
