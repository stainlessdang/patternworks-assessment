"""Geometry helpers for plan drawings, which are almost entirely orthogonal."""
from __future__ import annotations

import math
from dataclasses import dataclass

from shapely.geometry import LineString, MultiPolygon, Polygon
from shapely.ops import unary_union


def as_polygons(g) -> list[Polygon]:
    if g is None or g.is_empty:
        return []
    if isinstance(g, Polygon):
        return [g]
    if isinstance(g, MultiPolygon):
        return list(g.geoms)
    return [p for p in getattr(g, "geoms", []) if isinstance(p, Polygon)]


def largest(g) -> Polygon | None:
    polys = as_polygons(g)
    return max(polys, key=lambda p: p.area) if polys else None


def fill_holes(p: Polygon) -> Polygon:
    return Polygon(p.exterior.coords)


def closing(p, r: float):
    """Morphological closing with a square element: fills slots narrower than 2r."""
    return p.buffer(r, join_style="mitre", cap_style="square").buffer(-r, join_style="mitre", cap_style="square")


def _clean_ring(coords: list[tuple[float, float]], tol: float) -> list[tuple[float, float]]:
    """Drop duplicate and collinear vertices."""
    pts = [c for i, c in enumerate(coords) if i == 0 or math.dist(c, coords[i - 1]) > tol]
    if len(pts) > 1 and math.dist(pts[0], pts[-1]) <= tol:
        pts.pop()
    changed = True
    while changed and len(pts) > 3:
        changed = False
        for i in range(len(pts)):
            a, b, c = pts[i - 1], pts[i], pts[(i + 1) % len(pts)]
            cross = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
            if abs(cross) <= tol * max(math.dist(a, c), 1e-9) or math.dist(a, b) <= tol:
                pts.pop(i)
                changed = True
                break
    return pts


def _unit(a, b):
    d = math.dist(a, b)
    return ((b[0] - a[0]) / d, (b[1] - a[1]) / d) if d else (0.0, 0.0)


def flatten_excursions(p: Polygon, max_depth: float, tol: float = 0.3) -> Polygon:
    """Remove shallow rectangular bumps and notches from a ring (window and door reveals,
    small jogs). An excursion a-b-c-d has short legs ab and cd that point opposite ways and
    are both perpendicular to bc. It is replaced by a straight run (or a single step when the
    legs differ in length)."""
    pts = _clean_ring(list(p.exterior.coords), tol)
    changed = True
    guard = 0
    while changed and len(pts) > 4 and guard < 500:
        changed = False
        guard += 1
        n = len(pts)
        for i in range(n):
            a, b, c, d = pts[i], pts[(i + 1) % n], pts[(i + 2) % n], pts[(i + 3) % n]
            ab, cd, bc = math.dist(a, b), math.dist(c, d), math.dist(b, c)
            if ab > max_depth or cd > max_depth or ab < tol or cd < tol:
                continue
            u_ab, u_cd, u_bc = _unit(a, b), _unit(c, d), _unit(b, c)
            if abs(u_ab[0] * u_bc[0] + u_ab[1] * u_bc[1]) > 0.05:
                continue
            if u_ab[0] * u_cd[0] + u_ab[1] * u_cd[1] > -0.95:
                continue
            # keep wide features that are deeper than they are wide only if real rooms; here bc is the
            # mouth of the excursion and may be any width.
            if abs(ab - cd) <= tol:
                new = [a, d]
            else:
                t = (d[0] - a[0]) * u_bc[0] + (d[1] - a[1]) * u_bc[1]
                q = (a[0] + u_bc[0] * t, a[1] + u_bc[1] * t)
                new = [a, q, d]
            idx = [(i + k) % n for k in range(4)]
            # rebuild ring with b, c replaced
            out = []
            for j in range(n):
                if j == idx[1] or j == idx[2]:
                    if j == idx[1] and len(new) == 3:
                        out.append(new[1])
                    continue
                out.append(pts[j])
            cand = Polygon(out)
            if cand.is_valid and cand.area > 0:
                pts = _clean_ring(out, tol)
                changed = True
                break
    return Polygon(pts)


@dataclass
class Seg:
    """Axis-aligned or general segment with helpers."""
    a: tuple[float, float]
    b: tuple[float, float]

    @property
    def length(self) -> float:
        return math.dist(self.a, self.b)

    @property
    def horizontal(self) -> bool:
        return abs(self.a[1] - self.b[1]) <= 0.05 * max(self.length, 1e-9)

    @property
    def vertical(self) -> bool:
        return abs(self.a[0] - self.b[0]) <= 0.05 * max(self.length, 1e-9)

    def line(self) -> LineString:
        return LineString([self.a, self.b])


def merge_intervals(iv: list[tuple[float, float]], gap: float) -> list[tuple[float, float]]:
    iv = sorted((min(a, b), max(a, b)) for a, b in iv)
    out: list[list[float]] = []
    for a, b in iv:
        if out and a <= out[-1][1] + gap:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def union(gs):
    return unary_union([g for g in gs if g is not None and not g.is_empty])


def cluster_1d(values: list[float], tol: float) -> list[list[float]]:
    """Group sorted values whose neighbours are within tol. Unlike rounding to a grid, the groups
    do not depend on where the drawing sits on the page."""
    out: list[list[float]] = []
    for v in sorted(values):
        if out and v - out[-1][-1] <= tol:
            out[-1].append(v)
        else:
            out.append([v])
    return out
