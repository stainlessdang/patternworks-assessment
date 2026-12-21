"""Quantities from a project document. The web app has a line-for-line TypeScript twin
(web/src/quantities.ts); keep the two in step."""
from __future__ import annotations

import math
from collections import defaultdict


def _shoelace(pts) -> float:
    n = len(pts)
    return abs(sum(pts[i][0] * pts[(i + 1) % n][1] - pts[(i + 1) % n][0] * pts[i][1] for i in range(n))) / 2


def _length(pts, closed=False) -> float:
    L = sum(math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))
    if closed and len(pts) > 2:
        L += math.dist(pts[-1], pts[0])
    return L


GAP_TOL_PT = 1.5


def _seg_dist(p, a, b) -> float:
    ax, ay = a; bx, by = b; px, py = p
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _on_line(p, pts) -> bool:
    return any(_seg_dist(p, pts[i], pts[i + 1]) <= GAP_TOL_PT for i in range(len(pts) - 1))


def measurement_quantity(m: dict, m_per_pt: float, through_doors: bool) -> float:
    kind = m["kind"]
    if kind == "polygon":
        a = _shoelace(m["points"]) - sum(_shoelace(h) for h in m.get("holes", []))
        return a * m_per_pt ** 2
    if kind == "polyline":
        L = _length(m["points"], m.get("closed", False))
        if not through_doors:
            # a gap counts only while it still lies on the line (an edited line may have moved off it)
            L -= sum(_length(g) for g in m.get("doorGaps", []) if all(_on_line(p, m["points"]) for p in g))
        return L * m_per_pt
    if kind == "point":
        return 1.0
    raise ValueError(kind)


def plots_of(project: dict, plot: str | list[str] | None) -> list[str]:
    """One plot ("1"), several ("1,2" or a list), or the first plot when none is given."""
    if not plot:
        return [project.get("plots", ["1"])[0]]
    return [p for p in (plot.split(",") if isinstance(plot, str) else plot) if p]


def summary(project: dict, plot: str | list[str] | None = None) -> dict[str, dict[str, float]]:
    """{condition_id: {floor: qty, ..., "total": qty}} for one plot, or the sum of several
    (default: the first plot)."""
    plots = set(plots_of(project, plot))
    if not project.get("scale"):
        return {}
    m_per_pt = project["scale"]["mmPerPt"] / 1000
    through = project.get("settings", {}).get("partitionsThroughDoors", True)
    out: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for m in project["measurements"]:
        if m.get("plot") not in plots or m.get("status") == "rejected":
            continue
        q = measurement_quantity(m, m_per_pt, through)
        out[m["conditionId"]][m.get("floor") or "-"] += q
        out[m["conditionId"]]["total"] += q
    return {k: dict(v) for k, v in out.items()}
