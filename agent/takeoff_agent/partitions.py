"""Internal partitions: each one is drawn as two parallel wall-face lines one stud-width apart
(89 mm on Sample A). The measured run is the centreline over the length where both faces exist,
which stops at door openings and at the face of the wall it meets."""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from shapely.geometry import LineString, Point, Polygon

from .geom import cluster_1d, merge_intervals
from .pdfvec import Segment


@dataclass
class Run:
    orient: str              # "h" or "v"
    pos: float               # y for h, x for v (centreline), PDF points
    lo: float
    hi: float
    door_gaps: list[tuple[float, float]] = field(default_factory=list)  # openings bridged when measuring through doors
    bare_gaps: int = 0       # how many of door_gaps have no door swing drawn (a door-width gap, bridged on its own)

    @property
    def length(self) -> float:
        return self.hi - self.lo

    def coords(self) -> list[tuple[float, float]]:
        if self.orient == "h":
            return [(self.lo, self.pos), (self.hi, self.pos)]
        return [(self.pos, self.lo), (self.pos, self.hi)]

    def line(self) -> LineString:
        return LineString(self.coords())


def _axis_lines(segs: list[Segment], region: Polygon, tol: float):
    reg = region.buffer(tol)
    hs, vs = [], []
    for s in segs:
        if not reg.intersects(LineString([(s.x0, s.y0), (s.x1, s.y1)])):
            continue
        if abs(s.y0 - s.y1) < 0.05 and abs(s.x0 - s.x1) > 0.3:
            hs.append((s.y0, min(s.x0, s.x1), max(s.x0, s.x1)))
        elif abs(s.x0 - s.x1) < 0.05 and abs(s.y0 - s.y1) > 0.3:
            vs.append((s.x0, min(s.y0, s.y1), max(s.y0, s.y1)))
    return hs, vs


def stud_thickness(segs: list[Segment], region: Polygon, m_per_pt: float) -> tuple[float, list[str]]:
    """Most common spacing (40-150 mm) between overlapping parallel wall lines inside the house."""
    hs, vs = _axis_lines(segs, region, 0.5)
    c: Counter = Counter()
    for lines in (hs, vs):
        for i in range(len(lines)):
            for j in range(i + 1, len(lines)):
                d = abs(lines[i][0] - lines[j][0])
                if 0.04 <= d * m_per_pt <= 0.15:
                    ov = min(lines[i][2], lines[j][2]) - max(lines[i][1], lines[j][1])
                    if ov > 0:
                        c[round(d * m_per_pt * 1000)] += ov
    if not c:
        return 0.089 / m_per_pt, ["no stud pairs found; assuming 89 mm partitions"]
    mm, _ = c.most_common(1)[0]
    return mm / 1000 / m_per_pt, [f"partition thickness {mm} mm (most common parallel-line spacing)"]


def find_runs(segs: list[Segment], envelope: Polygon, m_per_pt: float, thickness_pt: float,
              *, junction_gap_m: float = 0.15) -> list[Run]:
    tol = 0.35
    hs, vs = _axis_lines(segs, envelope, 0.5)
    inner = envelope.buffer(-0.2)
    runs: list[Run] = []
    for orient, lines in (("h", hs), ("v", vs)):
        pairs: list[tuple[float, float, float]] = []
        for i in range(len(lines)):
            for j in range(len(lines)):
                if i == j:
                    continue
                a, b = lines[i], lines[j]
                d = b[0] - a[0]
                if not (thickness_pt - tol <= d <= thickness_pt + tol):
                    continue
                lo, hi = max(a[1], b[1]), min(a[2], b[2])
                if hi - lo <= 0.5:
                    continue
                pairs.append(((a[0] + b[0]) / 2, lo, hi))
        groups: dict[float, list[tuple[float, float]]] = defaultdict(list)
        for c in cluster_1d([p[0] for p in pairs], 0.25):
            key = sum(c) / len(c)
            for pos, lo, hi in pairs:
                if c[0] - 1e-9 <= pos <= c[-1] + 1e-9:
                    groups[key].append((lo, hi))
        for pos, iv in groups.items():
            for lo, hi in merge_intervals(iv, junction_gap_m / m_per_pt):
                r = Run(orient, pos, lo, hi)
                # keep runs whose centreline lies inside the house (drops party-wall leaves, window frames)
                clipped = r.line().intersection(envelope)
                if clipped.is_empty or clipped.length < 0.05 / m_per_pt:
                    continue
                if not inner.intersects(r.line()):
                    continue
                cs = list(clipped.coords) if clipped.geom_type == "LineString" else [c for g in clipped.geoms for c in g.coords]
                if orient == "h":
                    xs = [c[0] for c in cs]
                    r.lo, r.hi = min(xs), max(xs)
                else:
                    ys = [c[1] for c in cs]
                    r.lo, r.hi = min(ys), max(ys)
                # a pair running along the house wall is a lining or boxing, not a partition.
                # Only wall running parallel to the pair counts: a stub butting into the wall at its
                # end touches it too, across its width.
                if _parallel_contact(r, envelope, thickness_pt * 1.3) >= 0.8 * r.length:
                    continue
                runs.append(r)
    return runs


def _parallel_contact(r: Run, envelope: Polygon, reach: float) -> float:
    """Length of house wall lying alongside run r (parallel to it, within reach)."""
    hit = r.line().buffer(reach, cap_style="flat").intersection(envelope.exterior)
    pieces = [hit] if hit.geom_type == "LineString" else list(getattr(hit, "geoms", []))
    total = 0.0
    for g in pieces:
        if g.geom_type != "LineString" or g.length == 0:
            continue
        (x0, y0), (x1, y1) = g.coords[0], g.coords[-1]
        horiz = abs(x1 - x0) >= abs(y1 - y0)
        if horiz == (r.orient == "h"):
            total += g.length
    return total


@dataclass
class Door:
    hinge: tuple[float, float]
    closed: tuple[float, float]   # leaf tip when shut: lies along the wall the door is in
    open: tuple[float, float]     # leaf tip when open (where the leaf is drawn)
    width_pt: float
    certain: bool                 # False if the drawn leaf line was not found

    @property
    def wall_orient(self) -> str:
        return "h" if abs(self.closed[0] - self.hinge[0]) > abs(self.closed[1] - self.hinge[1]) else "v"


def _bez(p1, p2, p3, p4, t):
    u = 1 - t
    return (u ** 3 * p1.x + 3 * u * u * t * p2.x + 3 * u * t * t * p3.x + t ** 3 * p4.x,
            u ** 3 * p1.y + 3 * u * u * t * p2.y + 3 * u * t * t * p3.y + t ** 3 * p4.y)


def swing_arcs(curves, join_tol: float = 0.5):
    """Join bezier pieces that continue one another (same style, end meets start) into arcs, since
    CAD exports often draw a quarter circle as two or more pieces. Yields (start, end, a point on
    the arc near its middle)."""
    items = list(curves)
    used = [False] * len(items)
    for i, (style, p1, p2, p3, p4) in enumerate(items):
        if used[i]:
            continue
        used[i] = True
        chain = [items[i]]
        grew = True
        while grew:  # extend at either end
            grew = False
            for j, it in enumerate(items):
                if used[j] or it[0] != style:
                    continue
                a, b = (it[1].x, it[1].y), (it[4].x, it[4].y)
                head, tail = (chain[0][1].x, chain[0][1].y), (chain[-1][4].x, chain[-1][4].y)
                if math.dist(a, tail) < join_tol:
                    chain.append(it)
                elif math.dist(b, head) < join_tol:
                    chain.insert(0, it)
                else:
                    continue
                used[j] = True
                grew = True
                if len(chain) >= 6:
                    break
        start = (chain[0][1].x, chain[0][1].y)
        end = (chain[-1][4].x, chain[-1][4].y)
        if len(chain) == 1:
            mid = _bez(*chain[0][1:], 0.5)
        elif len(chain) % 2 == 0:
            mid = (chain[len(chain) // 2][1].x, chain[len(chain) // 2][1].y)
        else:
            mid = _bez(*chain[len(chain) // 2][1:], 0.5)
        yield start, end, mid


def find_doors(pv, m_per_pt: float) -> list[Door]:
    """Door swings are quarter circles. The hinge is the corner of the arc's square that lies away
    from the bezier control points; the open leaf is the end with a straight leaf line drawn to it."""
    straight = [s for ss in pv.segments_by_style.values() for s in ss]
    doors = []
    for start, end, on_arc in swing_arcs(pv.curves):
        dx, dy = abs(end[0] - start[0]), abs(end[1] - start[1])
        if not (0.5 <= dx * m_per_pt <= 1.25 and 0.5 <= dy * m_per_pt <= 1.25 and abs(dx - dy) * m_per_pt < 0.1):
            continue
        # the hinge is the corner of the arc's bounding square furthest from the arc itself
        cands = [(start[0], end[1]), (end[0], start[1])]
        hinge = max(cands, key=lambda c: math.dist(c, on_arc))
        ends = [start, end]
        r = (dx + dy) / 2

        def leaf_drawn(e):
            for s in straight:
                a, b = (s.x0, s.y0), (s.x1, s.y1)
                L = math.dist(a, b)
                if L < 0.6 * r:
                    continue
                # a leaf line runs parallel to hinge->e and close to it
                ux, uy = (e[0] - hinge[0]) / r, (e[1] - hinge[1]) / r
                vx, vy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
                if abs(ux * vx + uy * vy) < 0.98:
                    continue
                if LineString([hinge, e]).distance(LineString([a, b])) < 2.0 and \
                        LineString([hinge, e]).buffer(2.5).intersection(LineString([a, b])).length > 0.6 * r:
                    return True
            return False

        drawn = [leaf_drawn(e) for e in ends]
        if drawn[0] != drawn[1]:
            open_end = ends[0] if drawn[0] else ends[1]
            closed_end = ends[1] if drawn[0] else ends[0]
            doors.append(Door(hinge, closed_end, open_end, r, True))
        else:  # unknown: keep both readings
            doors.append(Door(hinge, ends[0], ends[1], r, False))
            doors.append(Door(hinge, ends[1], ends[0], r, False))
    return doors


def is_door(gap: LineString, doors: list[Door], m_per_pt: float, tol_m: float = 0.25) -> bool:
    """A gap in a wall line is a door opening if a door's hinge and shut leaf lie along that line
    and cover most of the gap."""
    (x0, y0), (x1, y1) = gap.coords[0], gap.coords[-1]
    orient = "h" if abs(y1 - y0) < abs(x1 - x0) else "v"
    tol = tol_m / m_per_pt
    L = gap.length
    for d in doors:
        if d.wall_orient != orient:
            continue
        if orient == "h":
            off = max(abs(d.hinge[1] - y0), abs(d.closed[1] - y0))
            a, b = sorted((d.hinge[0], d.closed[0])); g0, g1 = sorted((x0, x1))
        else:
            off = max(abs(d.hinge[0] - x0), abs(d.closed[0] - x0))
            a, b = sorted((d.hinge[1], d.closed[1])); g0, g1 = sorted((y0, y1))
        if off > tol:
            continue
        overlap = min(b, g1) - max(a, g0)
        if overlap >= 0.6 * d.width_pt and L <= d.width_pt + 0.5 / m_per_pt:
            return True
    return False


BARE_OPENING_M = (0.6, 1.0)   # widths of a doorway with no swing drawn: bridged, and flagged for a look


def bridge_doors(runs: list[Run], m_per_pt: float, arcs, max_gap_m: float = 1.1,
                 min_run_m: float = 0.0) -> list[Run]:
    """Join collinear runs separated by a door opening (a gap with a door swing ending at it).
    The bridged gaps are kept on the run so the app can show the length with or without doors."""
    near = 0.3 / m_per_pt
    by_line: dict[tuple[str, float], list[Run]] = defaultdict(list)
    for r in runs:
        by_line[(r.orient, r.pos)].append(r)
    out = []
    for (orient, pos), rs in by_line.items():
        rs.sort(key=lambda r: r.lo)
        cur = Run(orient, pos, rs[0].lo, rs[0].hi)
        for r in rs[1:]:
            gap = r.lo - cur.hi
            if gap <= 0:
                cur.hi = max(cur.hi, r.hi)
                continue
            g = LineString([(cur.hi, pos), (r.lo, pos)] if orient == "h" else [(pos, cur.hi), (pos, r.lo)])
            has_door = gap * m_per_pt <= max_gap_m and is_door(g, arcs, m_per_pt)
            # a door-width gap with no swing drawn (an archway, or a drawing without door symbols)
            bare = not has_door and BARE_OPENING_M[0] <= gap * m_per_pt <= BARE_OPENING_M[1]
            if has_door or bare:
                cur.door_gaps.append((cur.hi, r.lo))
                cur.bare_gaps += bare
                cur.hi = r.hi
            else:
                out.append(cur)
                cur = Run(orient, pos, r.lo, r.hi)
        out.append(cur)
    return [r for r in out if r.length * m_per_pt >= min_run_m]


def drop_stubs(runs: list[Run], m_per_pt: float, min_run_m: float = 0.2) -> list[Run]:
    """After junctions are resolved, drop runs too short to be a partition (door jambs, nibs
    that were not bridged)."""
    return [r for r in runs if r.length * m_per_pt >= min_run_m]


def extend_to_centrelines(runs: list[Run], thickness_pt: float) -> int:
    """Where a run stops at the face of a perpendicular partition (a T or L junction), carry it on
    to that partition's centreline, as an estimator tracing wall to wall does. Returns the number
    of ends extended."""
    half = thickness_pt / 2
    tol = 0.6
    n = 0
    for r in runs:
        for end in ("lo", "hi"):
            v = getattr(r, end)
            for o in runs:
                if o is r or o.orient == r.orient:
                    continue
                # o's centreline position along r's axis, and r's position along o's axis
                if not (o.lo - half - tol <= r.pos <= o.hi + half + tol):
                    continue
                gap = (o.pos - v) if end == "hi" else (v - o.pos)
                if abs(gap - half) <= tol:
                    setattr(r, end, o.pos)
                    n += 1
                    break
    return n
