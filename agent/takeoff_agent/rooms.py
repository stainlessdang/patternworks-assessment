"""Rooms: the house envelope split by partitions and by the openings in them (doors and
open-plan gaps), each piece named from the room labels printed on the plan."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

from .geom import as_polygons
from .partitions import Run, is_door
from .pdfvec import Word

NOT_ROOM = re.compile(r"^(?:[A-Z]{1,3}\d{1,3}|\d+(?:\.\d+)?M.*|\d{3,}|[A-Z]{2,4}-\d|RWP|SVP.*|SS-\d|SFG-\d|S\d|E|A|B|\(.*|.*\)|-|=|U/S|STEEL|SSL)$")


@dataclass
class Room:
    name: str
    polygon: Polygon
    labels: list[str] = field(default_factory=list)


@dataclass
class Opening:
    line: LineString
    door: bool   # True if a door swing ends at it


def openings(runs: list[Run], envelope: Polygon, arcs, m_per_pt: float, thickness_pt: float,
             max_open_m: float = 1.6) -> list[Opening]:
    """From each free run end, look straight ahead for the next wall within max_open_m.
    The stretch in between is an opening: a door if a door swing ends near it."""
    half = thickness_pt / 2
    bodies = [(r, r.line().buffer(half, cap_style="flat")) for r in runs]
    out: list[Opening] = []
    near = 0.3 / m_per_pt
    reach = max_open_m / m_per_pt
    for r in runs:
        for sign, v in ((-1, r.lo), (1, r.hi)):
            if r.orient == "h":
                start = (v, r.pos); far = (v + sign * reach, r.pos)
            else:
                start = (r.pos, v); far = (r.pos, v + sign * reach)
            ray = LineString([start, far])
            best = None
            collinear = False
            for o, body in bodies:
                if o is r:
                    continue
                hit = ray.intersection(body)
                if not hit.is_empty:
                    d = Point(start).distance(hit)
                    if d > 0.5 and (best is None or d < best):
                        best = d
                        collinear = o.orient == r.orient and abs(o.pos - r.pos) < 0.6
            hit = ray.intersection(envelope.exterior)
            if not hit.is_empty:
                d = Point(start).distance(hit)
                if d > 0.5 and (best is None or d < best):
                    best = d
                    collinear = False
            if best is None:
                continue
            end = (start[0] + sign * best, start[1]) if r.orient == "h" else (start[0], start[1] + sign * best)
            line = LineString([start, end])
            door = is_door(line, arcs, m_per_pt)
            # only a door, or a gap in a straight wall line (open-plan opening), divides two rooms
            if not door and not collinear:
                continue
            if not any(o.line.buffer(1).contains(line) for o in out):
                out.append(Opening(line, door))
    return out


def split_rooms(envelope: Polygon, runs: list[Run], opens: list[Opening], words: list[Word],
                thickness_pt: float) -> list[Room]:
    half = thickness_pt / 2
    walls = unary_union([r.line().buffer(half, cap_style="flat", join_style="mitre") for r in runs] +
                        [o.line.buffer(half, cap_style="flat") for o in opens])
    pieces = as_polygons(envelope.difference(walls))
    rooms = []
    for p in pieces:
        if p.area < 4:  # under ~0.005 m2: slivers
            continue
        inside = [w for w in words if p.contains(Point(w.cx, w.cy))]
        labels = []
        for w in inside:
            t = w.text.upper()
            if t.isdigit() and len(t) <= 2:
                # keep a room number only when it follows a name on the same line ("BEDROOM 1")
                if not any(v.text.isalpha() and abs(v.y0 - w.y0) < 1.5 and 0 < w.x0 - v.x1 < 8 for v in inside):
                    continue
            elif NOT_ROOM.match(t) or t.isdigit():
                continue
            labels.append(w)
        labels.sort(key=lambda w: (round(w.y0), w.x0))
        name = " ".join(w.text for w in labels).strip()
        rooms.append(Room(name or "?", p, [w.text for w in labels]))
    return rooms
