"""Measure one drawing: every floor, both houses of the pair, all 10 conditions.

The result is a project document (see project.py) holding geometry in PDF points. Quantities are
always computed from that geometry by one function (quantities.py), so the numbers the agent
reports are the numbers the estimator sees in the app, and an edit in the app changes both."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from shapely.geometry import LineString, MultiLineString, Polygon
from shapely.ops import linemerge, unary_union

from .envelope import Envelope, house_envelope
from .geom import as_polygons
from .partitions import Door, Run, bridge_doors, drop_stubs, extend_to_centrelines, find_doors, find_runs, stud_thickness
from .pdfvec import PageVectors, load_page
from .plans import Plan, choose_wall_style, find_plans
from .rooms import Opening, Room, openings, split_rooms
from .rules import DRY_OPEN_PLAN, Rules
from .scale import ScaleResult, detect_scale
from .stairs import Flight, find_flights


@dataclass
class HouseFloor:
    floor: str
    side: str
    envelope: Envelope
    thickness_pt: float
    runs: list[Run]
    opens: list[Opening]
    rooms: list[Room]
    flights: list[Flight]
    party: list[LineString]
    external: list[LineString]
    notes: list[str] = field(default_factory=list)


@dataclass
class DrawingMeasure:
    path: str
    page: PageVectors
    scale: ScaleResult
    plans: list[Plan]
    doors: list[Door]
    houses: dict[tuple[str, str], HouseFloor]
    log: list[str]


def _split_party(env: Polygon, axis_x: float, m_per_pt: float, max_off_m: float = 0.5):
    """Edges of the envelope running along the mirror axis are party wall; the rest is external."""
    coords = list(env.exterior.coords)
    party, external = [], []
    for a, b in zip(coords, coords[1:]):
        seg = LineString([a, b])
        vertical = abs(a[0] - b[0]) < 0.3
        if vertical and abs((a[0] + b[0]) / 2 - axis_x) * m_per_pt <= max_off_m:
            party.append(seg)
        else:
            external.append(seg)
    return _merge(party), _merge(external)


def _merge(lines: list[LineString]) -> list[LineString]:
    if not lines:
        return []
    m = linemerge(MultiLineString(lines))
    return [m] if isinstance(m, LineString) else list(m.geoms)


def measure_house(pv: PageVectors, plan: Plan, side: str, K: float, doors: list[Door], rules: Rules,
                  wall_style=None) -> HouseFloor:
    env = house_envelope(plan, side, K, reveal_depth_m=rules.reveal_depth_m)
    t, tnotes = stud_thickness(plan.wall_lines, env.polygon, K)
    runs = bridge_doors(find_runs(plan.wall_lines, env.polygon, K, t), K, doors)
    n_ext = extend_to_centrelines(runs, t)
    runs = drop_stubs(runs, K)
    opens = openings(runs, env.polygon, doors, K, t)
    words = [w for w in pv.words if env.polygon.buffer(2).contains(LineString([(w.cx, w.cy), (w.cx + 0.01, w.cy)]))]
    rooms = split_rooms(env.polygon, runs, opens, words, t)
    flights = find_flights(pv, env.polygon, K, wall_style)
    party, external = _split_party(env.polygon, plan.axis_x, K)
    notes = env.notes + tnotes + [f"{plan.floor} {side}: {len(runs)} partition runs, {n_ext} ends carried to junction centrelines, "
                                  f"{sum(len(r.door_gaps) for r in runs)} door openings bridged, {len(rooms)} rooms, {len(flights)} stair flight(s)"]
    return HouseFloor(plan.floor, side, env, t, runs, opens, rooms, flights, party, external, notes)


def measure_drawing(path: str, rules: Rules | None = None) -> DrawingMeasure:
    rules = rules or Rules()
    log: list[str] = []
    pv = load_page(path)
    sc = detect_scale(pv)
    log += [f"scale: {sc.mm_per_pt:.3f} mm per point ({sc.method})"] + sc.notes
    K = sc.m_per_pt
    style, snotes = choose_wall_style(pv, K)
    log.append(f"wall-face layer: {style.label()}")
    plans, pnotes = find_plans(pv, style, K)
    log += pnotes
    doors = find_doors(pv, K)
    log.append(f"{sum(d.certain for d in doors)} door swings read with a drawn leaf, {sum(not d.certain for d in doors) // 2} without")
    houses = {}
    for p in plans:
        for side in ("left", "right"):
            hf = measure_house(pv, p, side, K, doors, rules, style)
            houses[(p.floor, side)] = hf
            log += hf.notes
    return DrawingMeasure(path, pv, sc, plans, doors, houses, log)
