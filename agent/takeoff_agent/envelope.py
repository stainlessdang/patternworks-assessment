"""The internal envelope of one house on one floor: the area inside the inner face of the
external and party walls, measured through partitions (screed and ceilings are both taken
this way on the reference measure)."""
from __future__ import annotations

from dataclasses import dataclass

from shapely.geometry import LineString, Polygon
from shapely.ops import polygonize, unary_union

from .geom import as_polygons, closing, fill_holes, flatten_excursions
from .pdfvec import Segment
from .plans import Plan, house_box


@dataclass
class Envelope:
    polygon: Polygon           # cleaned outline, PDF points
    raw_faces: list[Polygon]   # every closed face of the wall layer inside this house
    room_face_union: Polygon   # union of the big faces before cleaning
    notes: list[str]


def wall_faces(segs: list[Segment]) -> list[Polygon]:
    lines = [LineString([(s.x0, s.y0), (s.x1, s.y1)]) for s in segs if (s.x0, s.y0) != (s.x1, s.y1)]
    return list(polygonize(unary_union(lines)))


def house_envelope(plan: Plan, side: str, m_per_pt: float, *, reveal_depth_m: float = 0.35,
                   slot_m: float = 0.06) -> Envelope:
    hb = house_box(plan, side)
    faces = [f for f in wall_faces(plan.wall_lines) if hb.contains(f.representative_point())]
    # rooms are big and not thin; wall leaves (e.g. 89 mm party-wall studs) are long but thin
    big = [f for f in faces if f.area * m_per_pt ** 2 > 1.0 and 2 * f.area / f.length * m_per_pt > 0.3]
    notes = []
    if not big:
        raise ValueError(f"{plan.floor} {side}: no closed rooms found")
    u = unary_union(big)
    # fill slots left by partitions that meet the external wall, then holes left by free-standing ones
    c = closing(u, slot_m / m_per_pt)
    polys = as_polygons(c)
    main = max(polys, key=lambda p: p.area)
    if len(polys) > 1:
        rest = sum(p.area for p in polys if p is not main) * m_per_pt ** 2
        notes.append(f"{plan.floor} {side}: {len(polys) - 1} detached area(s) of {rest:.2f} m2 left out of the envelope")
    env = flatten_excursions(fill_holes(main), reveal_depth_m / m_per_pt)
    removed = (fill_holes(main).area - env.area) * m_per_pt ** 2
    notes.append(f"{plan.floor} {side}: reveals and small jogs flattened ({removed:+.2f} m2)")
    return Envelope(env, faces, u, notes)
