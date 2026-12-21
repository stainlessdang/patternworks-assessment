"""Stair flights: a run of five or more parallel treads of equal width at a regular going
(180-320 mm). On the ground floor the estimator's ceiling stops at the drawn flight, because
the flight sits under the open stairwell."""
from __future__ import annotations

from dataclasses import dataclass

from shapely.geometry import Polygon, box

from .geom import cluster_1d
from .pdfvec import PageVectors


@dataclass
class Flight:
    polygon: Polygon
    treads: int
    going_m: float
    width_m: float


def find_flights(pv: PageVectors, region: Polygon, m_per_pt: float, wall_style=None) -> list[Flight]:
    """wall_style: lines of the wall-face layer are never treads or stringers (a stair built against
    a wall would otherwise stretch along the whole wall face)."""
    found: list[Flight] = []
    for orient in ("h", "v"):
        cand = []
        for st, ss in pv.segments_by_style.items():
            if st == wall_style:
                continue
            for s in ss:
                if orient == "h" and abs(s.y0 - s.y1) < 0.05:
                    pos, lo, hi = s.y0, min(s.x0, s.x1), max(s.x0, s.x1)
                elif orient == "v" and abs(s.x0 - s.x1) < 0.05:
                    pos, lo, hi = s.x0, min(s.y0, s.y1), max(s.y0, s.y1)
                else:
                    continue
                if 0.6 <= (hi - lo) * m_per_pt <= 1.3:
                    mid = ((lo + hi) / 2, pos) if orient == "h" else (pos, (lo + hi) / 2)
                    if region.contains(box(mid[0] - 0.01, mid[1] - 0.01, mid[0] + 0.01, mid[1] + 0.01)):
                        cand.append((lo, hi, pos))
        # treads of one flight share their ends (within a point); group them by both ends
        groups: list[list[tuple[float, float, float]]] = []
        for c in sorted(cand):
            g = next((g for g in groups if abs(g[0][0] - c[0]) <= 1.0 and abs(g[0][1] - c[1]) <= 1.0), None)
            if g is None:
                groups.append([c])
            else:
                g.append(c)
        for g in groups:
            lo = sum(c[0] for c in g) / len(g)
            hi = sum(c[1] for c in g) / len(g)
            ps = [sum(c) / len(c) for c in cluster_1d([c[2] for c in g], 0.1)]
            # longest chain with regular spacing
            best: list[float] = []
            chain: list[float] = [ps[0]] if ps else []
            for a, b in zip(ps, ps[1:]):
                g = (b - a) * m_per_pt
                if 0.18 <= g <= 0.32 and (len(chain) < 2 or abs((b - a) - (chain[-1] - chain[-2])) < 1.0):
                    chain.append(b)
                else:
                    if len(chain) > len(best):
                        best = chain
                    chain = [b]
            if len(chain) > len(best):
                best = chain
            if len(best) >= 5:
                going = (best[-1] - best[0]) / (len(best) - 1) * m_per_pt
                a, b = best[0], best[-1]
                # carry the flight on to where it is bounded on BOTH sides by stringers (the lines
                # along its sides). One side line running on alone is a wall, balustrade or cut line.
                tol = 0.035 / m_per_pt
                spans = {"lo": [], "hi": []}
                for (slo, shi, spos) in _stringers(pv, orient, lo, hi, wall_style=wall_style, tol=tol):
                    if slo <= b and shi >= a:
                        spans["lo" if abs(spos - lo) <= abs(spos - hi) else "hi"].append((slo, shi))
                if spans["lo"] and spans["hi"]:
                    a = min(a, max(min(x for x, _ in spans["lo"]), min(x for x, _ in spans["hi"])))
                    b = max(b, min(max(y for _, y in spans["lo"]), max(y for _, y in spans["hi"])))
                poly = box(lo, a, hi, b) if orient == "h" else box(a, lo, b, hi)
                found.append(Flight(poly, len(best), going, (hi - lo) * m_per_pt))
    return found


def _stringers(pv: PageVectors, orient: str, lo: float, hi: float, tol: float = 1.0, wall_style=None):
    """Lines perpendicular to the treads that run along either side of the flight."""
    out = []
    for st, ss in pv.segments_by_style.items():
        if st == wall_style:
            continue
        for s in ss:
            if orient == "h" and abs(s.x0 - s.x1) < 0.05 and (abs(s.x0 - lo) <= tol or abs(s.x0 - hi) <= tol):
                out.append((min(s.y0, s.y1), max(s.y0, s.y1), s.x0))
            elif orient == "v" and abs(s.y0 - s.y1) < 0.05 and (abs(s.y0 - lo) <= tol or abs(s.y0 - hi) <= tol):
                out.append((min(s.x0, s.x1), max(s.x0, s.x1), s.y0))
    return [o for o in out if o[1] - o[0] > 5]
