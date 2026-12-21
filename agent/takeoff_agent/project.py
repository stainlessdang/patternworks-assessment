"""Turn a measured drawing into the project document the app loads, then run the self-checks."""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import asdict

from shapely.geometry import LineString, Polygon
from shapely.geometry import MultiLineString
from shapely.ops import linemerge, unary_union

from .geom import as_polygons
from .measure import DrawingMeasure, HouseFloor
from .quantities import summary
from .rules import CONDITIONS, DRY_OPEN_PLAN, Rules

SCHEMA = "takeoff-project/1"


def _pts(coords) -> list[list[float]]:
    return [[round(x, 2), round(y, 2)] for x, y in coords]


def _poly_points(p: Polygon) -> list[list[float]]:
    c = list(p.exterior.coords)
    return _pts(c[:-1])


class _Builder:
    def __init__(self):
        self.ms: list[dict] = []
        self.flags: list[dict] = []
        self.counts: dict[tuple, int] = {}

    def add(self, cond, floor, plot, kind, points, *, note="", confidence=0.9, **extra) -> str:
        mid = f"m{len(self.ms) + 1}"
        group = (cond, floor, plot)
        self.counts[group] = self.counts.get(group, 0) + 1
        m = {"id": mid, "conditionId": cond, "floor": floor, "plot": plot, "kind": kind, "points": points,
             "source": "agent", "status": "proposed", "confidence": confidence, "note": note,
             "agentKey": f"{cond}/{floor}/{plot}/{self.counts[group]}"}
        m.update(extra)
        self.ms.append(m)
        return mid

    def flag(self, severity, message, ids=()):
        self.flags.append({"severity": severity, "source": "agent", "message": message, "measurementIds": list(ids)})


# Names of rooms that are normally enclosed by partitions and doors. Two of them in one space
# means the agent missed the door or partition between them (open-plan living/dining/kitchen is
# fine, and cupboard labels such as HWC are not counted).
_ENCLOSED = re.compile(r"\b(BEDROOM\s*\d*|BATHROOM|EN[- ]?SUITE|WC|LANDING|HALL|STUDY|UTILITY|SHOWER ROOM)\b")


def merged_rooms(name: str) -> list[str]:
    found = [m.group(1).strip() for m in _ENCLOSED.finditer(name.upper())]
    return found if len(found) >= 2 else []


def _wet_faces(room_poly: Polygon, hf: HouseFloor, through_doors_gaps: list[LineString]) -> list[LineString]:
    """Partition faces of a wet room: the edges of its outline that are not on the house walls and
    not across an open-plan opening (no wall there). Door openings stay in, as the partition is
    measured through them. Edges are classified whole, so faces run right up to the wall face."""
    half = hf.thickness_pt / 2
    env_ring = hf.envelope.polygon.exterior
    open_gaps = unary_union([o.line.buffer(half + 0.6, cap_style="flat") for o in hf.opens if not o.door]) if any(not o.door for o in hf.opens) else None
    keep: list[LineString] = []
    cs = list(room_poly.exterior.coords)
    for a, b in zip(cs, cs[1:]):
        e = LineString([a, b])
        if e.length < 0.5:
            continue
        mid = e.interpolate(0.5, normalized=True)
        if env_ring.distance(mid) < 1.0 and env_ring.buffer(1.0).contains(e):
            continue  # house wall
        if open_gaps is not None:
            e2 = e.difference(open_gaps)
            if e2.is_empty:
                continue
            keep += [e2] if e2.geom_type == "LineString" else list(e2.geoms)
        else:
            keep.append(e)
    merged = linemerge(MultiLineString(keep)) if keep else None
    lines = [] if merged is None else ([merged] if merged.geom_type == "LineString" else list(merged.geoms))
    return [l for l in lines if l.length > 3]


def _door_gaps_on(line: LineString, hf: HouseFloor, room_poly: Polygon) -> list[list[list[float]]]:
    """Door openings lying along a wet-room face, so the app can measure it either way."""
    half = hf.thickness_pt / 2
    gaps = []
    for r in hf.runs:
        for a, b in r.door_gaps:
            g = LineString([(a, r.pos), (b, r.pos)] if r.orient == "h" else [(r.pos, a), (r.pos, b)])
            band = g.buffer(half + 0.8, cap_style="flat")
            piece = line.intersection(band)
            if not piece.is_empty and piece.length > 0.5 * g.length:
                cs = list(piece.coords) if piece.geom_type == "LineString" else list(piece.geoms[0].coords)
                gaps.append(_pts([cs[0], cs[-1]]))
    for o in hf.opens:
        if o.door:
            band = o.line.buffer(half + 0.8, cap_style="flat")
            piece = line.intersection(band)
            if not piece.is_empty and piece.length > 0.5 * o.line.length:
                cs = list(piece.coords) if piece.geom_type == "LineString" else list(piece.geoms[0].coords)
                gaps.append(_pts([cs[0], cs[-1]]))
    return gaps


def build_project(dm: DrawingMeasure, rules: Rules, name: str, drawing_file: str, with_checks: bool = True) -> dict:
    K = dm.scale.m_per_pt
    b = _Builder()
    floors = [p.floor for p in dm.plans]          # ordered by level (plans.FLOOR_ORDER)
    gf = "GF" if "GF" in floors else (floors[0] if floors else "GF")
    top = floors[-1] if floors else "FF"
    plots = {"left": "1", "right": "2"} if rules.plot_side == "left" else {"right": "1", "left": "2"}
    room_report = []
    room_shapes = []   # every room on both plots, for the drawing's rooms layer
    candidates: list[dict] = []

    for (floor, side), hf in sorted(dm.houses.items(), key=lambda kv: (kv[0][0] != gf, kv[0][1] != rules.plot_side)):
        plot = plots[side]
        env = hf.envelope.polygon
        # ceilings
        if floor == gf:
            ceil = env
            stair_ids = []
            if rules.gf_ceiling_excludes_stair and hf.flights:
                ceil = env.difference(unary_union([f.polygon for f in hf.flights]))
            for p in as_polygons(ceil):
                mid = b.add("gf_ceiling", floor, plot, "polygon", _poly_points(p),
                            holes=[_pts(list(h.coords)[:-1]) for h in p.interiors],
                            note="Whole floor inside the wall faces, through partitions" +
                                 (f"; stair flight left out ({len(hf.flights)} flight)" if hf.flights else ""))
                stair_ids.append(mid)
            if not hf.flights and plot == "1":
                b.flag("warn", f"{floor}: no stair flight found, so the ground floor ceiling includes the stair area", stair_ids)
            # screed
            b.add("gf_screed", floor, plot, "polygon", _poly_points(env), note="Whole floor outline, under partitions (laid before them)")
            b.add("gf_screed_perimeter", floor, plot, "polyline", _poly_points(env), closed=True, note="Edge of the screed area")
        if floor == top:
            b.add("tf_ceiling", floor, plot, "polygon", _poly_points(env), note="Whole floor inside the wall faces, through partitions")

        # walls
        for l in hf.external:
            b.add("external_walls", floor, plot, "polyline", _pts(l.coords), note="Inside face of the external wall")
        for l in hf.party:
            b.add("party_walls", floor, plot, "polyline", _pts(l.coords), note="Face of the party wall on this plot's side")
        bare = []
        for r in hf.runs:
            gaps = [_pts([(a, r.pos), (c, r.pos)] if r.orient == "h" else [(r.pos, a), (r.pos, c)]) for a, c in r.door_gaps]
            mid = b.add("partitions", floor, plot, "polyline", _pts(r.coords()), doorGaps=gaps,
                        note=f"Centreline, {len(gaps)} door opening(s) measured through" if gaps else "Centreline")
            if r.bare_gaps:
                bare.append((mid, r.bare_gaps))
        if bare:
            b.flag("review", f"{floor} plot {plot}: {sum(n for _, n in bare)} door-width opening(s) with no door swing drawn "
                             "were treated as doorways and measured through; check they are openings, not gaps between "
                             "separate partitions", [m for m, _ in bare])

        # wet rooms
        mr_cond = "mr_gf_ceiling" if floor == gf else ("mr_tf_ceiling" if floor == top else None)
        for n_room, room in enumerate(sorted(hf.rooms, key=lambda r: (round(r.polygon.centroid.y), round(r.polygon.centroid.x))), 1):
            rid = f"{floor}-{plot}-R{n_room}"
            wet = rules.is_wet(room.name)
            known = rules.knows(room.name)
            area = room.polygon.area * K * K
            if room.name == "?" and area < 0.3:
                continue  # a sliver between wall lines, not a room
            merged = merged_rooms(room.name)
            room_shapes.append({"id": rid, "floor": floor, "plot": plot, "room": room.name, "areaM2": round(area, 2),
                                "wet": wet, "known": known, "points": _poly_points(room.polygon)})
            if plot == "1":
                lp = room.polygon.representative_point()
                room_report.append({"id": rid, "floor": floor, "room": room.name, "areaM2": round(area, 2), "wet": wet,
                                    "known": known, "merged": merged, "labelAt": [round(lp.x, 1), round(lp.y, 1)]})
                if room.name == "?" and area > 1.0:
                    b.flag("warn", f"{floor}: a {area:.1f} m2 space has no room name; check whether it is a wet room")
                if merged:
                    b.flag("warn", f"{floor}: '{room.name}' looks like {len(merged)} rooms run together "
                                   f"({', '.join(merged)}): a door or partition between them was not found. "
                                   "Partitions and MR quantities on this floor need checking.")
            # MR geometry for the room: built for wet rooms, and as candidates for names the rules don't know
            geo = []
            if mr_cond:
                geo.append((mr_cond, "polygon", _poly_points(room.polygon),
                            {"holes": [_pts(list(h.coords)[:-1]) for h in room.polygon.interiors]}))
            for face in _wet_faces(room.polygon, hf, []):
                geo.append(("partitions_mr", "polyline", _pts(face.coords), {"doorGaps": _door_gaps_on(face, hf, room.polygon)}))
            if not wet:
                if not known and room.name != "?" and area > 1.0:
                    candidates.append({"roomId": rid, "floor": floor, "plot": plot, "room": room.name,
                                       "measurements": [{"conditionId": c, "kind": k, "points": pts, **extra,
                                                         "note": f"Wet room (review): {room.name}"} for c, k, pts, extra in geo]})
                continue
            open_plan = bool(DRY_OPEN_PLAN.search(room.name.upper()))
            conf = 0.6 if open_plan else 0.9
            ids = []
            for c, k, pts, extra in geo:
                note = f"Wet room: {room.name}" if c != "partitions_mr" else f"Wet-room face of partitions: {room.name}"
                ids.append(b.add(c, floor, plot, k, pts, note=note, confidence=conf, roomId=rid, **extra))
            if open_plan and plot == "1":
                b.flag("review", f"{floor}: '{room.name}' is an open-plan kitchen. The rule is MR board on the fitted back "
                                 "wall only; the agent has proposed the whole room. Trim to the fitted area.", ids)

    project = {
        "schema": SCHEMA,
        "name": name,
        "drawing": {"file": drawing_file, "page": dm.page.page_no, "widthPt": dm.page.width, "heightPt": dm.page.height},
        "scale": {"mmPerPt": dm.scale.mm_per_pt, "method": dm.scale.method, "notes": dm.scale.notes,
                  "titleRatio": dm.scale.title_ratio},
        "conditions": [{"id": c, "name": n, "style": s, "unit": u, "color": col, "visible": True}
                       for c, n, s, u, col in CONDITIONS],
        "plots": ["1", "2"],
        "floors": floors,
        "plans": [{"floor": p.floor, "title": p.title, "bbox": [round(v, 2) for v in p.bbox], "axisX": round(p.axis_x, 2),
                   "plotLeft": plots["left"]} for p in dm.plans],
        "settings": {"partitionsThroughDoors": rules.partitions_through_doors},
        "dismissed": [],
        "rules": asdict(rules),
        "measurements": b.ms,
        "agent": {"ranAt": dt.datetime.now().isoformat(timespec="seconds"), "log": dm.log, "rooms": room_report,
                  "roomShapes": room_shapes, "candidates": candidates, "flags": b.flags, "checks": []},
    }
    if with_checks:
        project["agent"]["checks"] = run_checks(project, dm)
    return project


def _gia(dm: DrawingMeasure) -> float | None:
    words = dm.page.words
    for i, w in enumerate(words):
        if w.text.upper() == "GIA":
            for v in words[i + 1:i + 4]:
                m = re.match(r"(\d+(?:\.\d+)?)", v.text)
                if m:
                    return float(m.group(1))
    return None


def run_checks(project: dict, dm: DrawingMeasure) -> list[dict]:
    """Checks an estimator would make by eye. Each compares the takeoff with something it was not
    derived from (printed scale, printed GIA, the other house, the door swings, room labels)."""
    checks = []

    def add(name, status, detail):
        checks.append({"name": name, "status": status, "detail": detail})

    K = dm.scale.m_per_pt
    s1, s2 = summary(project, "1"), summary(project, "2")
    g = lambda s, c: s.get(c, {}).get("total", 0.0)

    sc = dm.scale
    if sc.title_mm_per_pt and sc.samples:
        d = (sc.mm_per_pt / sc.title_mm_per_pt - 1) * 100
        dd = (sc.dims_mm_per_pt / sc.title_mm_per_pt - 1) * 100 if getattr(sc, "dims_mm_per_pt", None) else d
        add("Scale", "pass" if abs(dd) < 0.5 else "fail",
            f"{sc.samples} printed dimensions give {dd:+.2f}% against the title block 1:{sc.title_ratio:g}")
    elif sc.title_mm_per_pt:
        add("Scale", "warn", f"title block 1:{sc.title_ratio:g} only; no printed dimensions to confirm it")
    else:
        add("Scale", "warn" if sc.samples >= 8 else "fail", f"no scale in the title block; {sc.samples} printed dimensions agree")

    floors = project["floors"]
    titles = {p.floor: p.title for p in dm.plans}
    ok = "GF" in floors and len(floors) >= 2
    add("Plans", "pass" if ok else "fail",
        "; ".join(f"{f}: '{t.title()}'" for f, t in titles.items()) + ("" if ok else " (expected a ground floor and an upper floor)"))

    gia = _gia(dm)
    if gia:
        total = g(s1, "gf_screed") + sum(s1.get("tf_ceiling", {}).get(f, 0) for f in floors[1:])
        d = (total / gia - 1) * 100
        add("GIA", "pass" if abs(d) < 4 else ("warn" if abs(d) < 8 else "fail"),
            f"floor areas sum to {total:.1f} m2 against GIA {gia:g} m2 on the sheet ({d:+.1f}%)")

    worst = [f"{c} {g(s1, c):.2f} vs {g(s2, c):.2f}" for c in s1 if g(s1, c) > 0 and abs(g(s2, c) / g(s1, c) - 1) > 0.02]
    bad = [w for w in worst if abs(float(w.split(" vs ")[1]) / float(w.split()[1]) - 1) > 0.05]
    add("Mirror", "pass" if not worst else ("warn" if not bad else "fail"),
        "plot 1 and its mirror image (plot 2) agree within 2% on every condition" if not worst else "plots differ: " + "; ".join(worst))

    # door swings vs openings: each swing inside a house should sit in an opening the agent used
    unmatched = []
    for (floor, side), hf in dm.houses.items():
        env = hf.envelope.polygon.buffer(0.3 / K)
        from shapely.geometry import Point
        swings = [d for d in dm.doors if d.certain and env.contains(Point(d.hinge))]
        used = sum(len(r.door_gaps) for r in hf.runs) + sum(1 for o in hf.opens if o.door)
        if used < len(swings):
            unmatched.append(f"{floor} {side}: {len(swings)} door swings, {used} openings used")
    add("Doors", "pass" if not unmatched else "warn",
        "every door swing sits in a partition opening" if not unmatched else "; ".join(unmatched) +
        " (a door in an external wall, or a partition the agent did not find)")

    rooms = project["agent"]["rooms"]
    merged = [f"{r['floor']} '{r['room']}'" for r in rooms if r.get("merged")]
    unnamed = [r for r in rooms if r["room"] == "?" and r["areaM2"] > 1.0]
    add("Rooms", "fail" if merged else ("warn" if unnamed else "pass"),
        (f"rooms run together: {', '.join(merged)}" if merged else
         f"{len(rooms)} rooms, all named" if not unnamed else f"{len(unnamed)} unnamed space(s) over 1 m2"))

    gf = "GF" if "GF" in floors else floors[0]
    flights = [f for (fl, side), hf in dm.houses.items() if fl == gf and side == ("left" if project["plans"][0]["plotLeft"] == "1" else "right") for f in hf.flights]
    if len(flights) == 1:
        f = flights[0]
        okf = 0.18 <= f.going_m <= 0.32 and 0.7 <= f.width_m <= 1.3
        add("Stair", "pass" if okf else "warn",
            f"one flight on {gf}: {f.treads} treads, going {f.going_m * 1000:.0f} mm, width {f.width_m * 1000:.0f} mm, "
            f"{f.polygon.area * K * K:.2f} m2 left out of the ceiling")
    else:
        add("Stair", "warn", f"{len(flights)} stair flights found on {gf} plot 1 (expected one); check the ground floor ceiling")

    for floor, cond, mr in ((gf, "gf_ceiling", "mr_gf_ceiling"), (floors[-1], "tf_ceiling", "mr_tf_ceiling")):
        share = g(s1, mr) / g(s1, cond) if g(s1, cond) else 0
        add(f"MR share {floor}", "pass" if 0.03 < share < 0.4 else "warn", f"wet rooms are {share:.0%} of the {floor} ceiling")
    wet = [f"{r['floor']} {r['room']}" for r in rooms if r["wet"]]
    unknown = [f"{r['floor']} {r['room']}" for r in rooms if not r.get("known", True) and r["room"] != "?"]
    add("Wet rooms", "pass" if wet and not unknown else "warn",
        "wet rooms: " + (", ".join(wet) or "none") + (f"; names the rules don't know: {', '.join(unknown)}" if unknown else ""))
    return checks
