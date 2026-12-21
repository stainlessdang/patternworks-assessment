"""Synthetic house-type drawings with known answers.

Draws a vector PDF of a mirrored pair (ground + first floor) in the same drafting conventions as
the client's drawings, from a seeded random layout, and returns the exact quantities for all ten
conditions computed from the layout itself (not from the agent). Used by the tests and the eval,
so neither needs the client's drawings, and so the agent can be tried on many layouts.

Conventions the ground truth follows (the estimator's, as recovered from the Sample A reference):
- ceilings and screed: whole floor inside the wall faces, through partitions; the ground floor
  ceiling leaves out the stair flight (first to last tread, along the stringers);
- partitions: centreline, wall face to wall face, carried to the centreline at T and L junctions,
  through door openings;
- MR ceilings: wet rooms; MR partitions: the wet-room faces of partitions, through doors;
- external walls: inside face less the party edge; party wall: inside face along the party wall.
"""
from __future__ import annotations

import math
import random
from dataclasses import asdict, dataclass, field

import pymupdf
from shapely.geometry import Polygon, box
from shapely.ops import unary_union

PT_MM = 25.4 / 72
K_BEZ = 0.5523  # quarter-circle bezier control distance

WALL = dict(color=(0, 0, 0), width=0.72)
THIN = dict(color=(0, 0, 0), width=0.36)
GREY = dict(color=(0.5, 0.5, 0.5), width=0.25)


@dataclass
class Layout:
    """One house, in metres, origin at the inside face of the back and outer external walls
    (x towards the party wall, y towards the front)."""
    W: float
    D: float
    t: float = 0.089
    t_ext: float = 0.30
    t_party: float = 0.25
    door: float = 0.80
    # ground floor
    a: float = 0.0     # living / front partition (h)
    b: float = 0.0     # kitchen / hall partition (v)
    c: float = 0.0     # WC top partition (h)
    e: float = 0.0     # WC side partition (v)
    d1: float = 0.0    # door positions (start of opening along the partition)
    d2: float = 0.0
    d4: float = 0.0
    stair_w: float = 0.9
    stair_n: int = 9   # tread lines
    stair_going: float = 0.25
    stair_y: float = 0.0
    # first floor
    a2: float = 0.0
    b2: float = 0.0
    c2: float = 0.0
    f1: float = 0.0
    f2: float = 0.0
    f3: float = 0.0
    names: dict = field(default_factory=lambda: {"living": "LIVING", "kitchen": "KITCHEN", "hall": "HALL", "wc": "WC",
                                                  "bed1": "BEDROOM 1", "bed2": "BEDROOM 2", "bath": "BATHROOM",
                                                  "landing": "LANDING"})


@dataclass
class Variant:
    scale_ratio: int = 100
    offset: tuple[float, float] = (0.0, 0.0)  # page offset of the whole sheet, points
    title_scale: bool = True                  # print "1:100" in the title block
    dimensions: bool = True                   # draw dimension strings
    duplicate_strokes: bool = False           # every wall line drawn twice
    split_strokes: bool = False               # every wall line drawn as two collinear pieces
    wc_name: str = "WC"                       # e.g. "LOO", a wet room the rules don't know
    split_arcs: bool = False                  # door swings drawn as two 45-degree beziers
    floor_order: tuple[str, str] = ("GF", "FF")  # left to right (or top to bottom) on the sheet
    wall_fill: bool = False                   # walls drawn as solid filled shapes, not outlines
    door_swings: bool = True                  # False: openings drawn with no swing arc or leaf
    wall_width: float = 0.72                  # stroke width of wall lines, points


def random_layout(seed: int) -> Layout:
    r = random.Random(seed)
    u = lambda lo, hi: round(r.uniform(lo, hi), 3)
    W = u(4.8, 6.2)
    D = u(7.4, 9.4)
    L = Layout(W=W, D=D)
    h = L.t / 2
    L.a = u(0.42 * D, 0.52 * D)
    L.b = u(W - 2.8, W - 2.3)
    L.e = u(W - 1.35, W - 1.05)
    L.stair_n = r.randint(8, 10)
    L.stair_going = u(0.22, 0.26)
    run = (L.stair_n - 1) * L.stair_going
    wc_depth = u(1.4, 1.8)
    L.c = round(D - wc_depth, 3)
    if L.c - L.a < run + 0.7:      # keep the stair in the hall
        L.c = round(min(D - 1.3, L.a + run + 0.7), 3)
    L.stair_y = round(L.a + h + 0.2, 3)
    L.d1 = u(L.b + 0.2, W - L.stair_w - L.door - 0.15)
    L.d2 = u(L.a + 0.3, D - L.door - 0.3)
    L.d4 = u(L.c + 0.15, D - L.door - 0.15)
    L.a2 = u(0.40 * D, 0.48 * D)
    L.b2 = u(0.45 * W, 0.58 * W)
    L.c2 = u(D - 2.4, D - 1.9)
    L.f1 = u(L.b2 + 0.2, W - L.door - 0.2)
    L.f2 = u(L.a2 + 0.2, L.c2 - L.door - 0.2)
    L.f3 = u(L.c2 + 0.15, D - L.door - 0.15)
    return L


# --- geometry of one house (left of the pair), metres -------------------------------------------

def _partitions(L: Layout, floor: str) -> tuple[list[Polygon], list[Polygon], list[tuple]]:
    """(partition bodies, door openings, doors as (hinge, closed, open))."""
    h, e_, W, D = L.t / 2, 0.002, L.W, L.D
    if floor == "GF":
        bodies = [box(-e_, L.a - h, W + e_, L.a + h),            # P1 living | front
                  box(L.b - h, L.a - h, L.b + h, D + e_),        # P2 kitchen | hall
                  box(L.e - h, L.c - h, L.e + h, D + e_),        # P4 hall | WC
                  box(L.e - h, L.c - h, W + e_, L.c + h)]        # P3 hall | WC top
        holes = [box(L.d1, L.a - h - e_, L.d1 + L.door, L.a + h + e_),
                 box(L.b - h - e_, L.d2, L.b + h + e_, L.d2 + L.door),
                 box(L.e - h - e_, L.d4, L.e + h + e_, L.d4 + L.door)]
        doors = [((L.d1, L.a), (L.d1 + L.door, L.a), (L.d1, L.a - L.door)),         # swings into living
                 ((L.b, L.d2), (L.b, L.d2 + L.door), (L.b - L.door, L.d2)),         # into kitchen
                 ((L.e, L.d4 + L.door), (L.e, L.d4), (L.e + L.door, L.d4 + L.door))]  # into WC
    else:
        bodies = [box(-e_, L.a2 - h, W + e_, L.a2 + h),          # bedroom 1 | front
                  box(L.b2 - h, L.a2 - h, L.b2 + h, D + e_),     # bedrooms | landing
                  box(-e_, L.c2 - h, L.b2 - h + e_, L.c2 + h)]   # bedroom 2 | bathroom (T into P2')
        holes = [box(L.f1, L.a2 - h - e_, L.f1 + L.door, L.a2 + h + e_),
                 box(L.b2 - h - e_, L.f2, L.b2 + h + e_, L.f2 + L.door),
                 box(L.b2 - h - e_, L.f3, L.b2 + h + e_, L.f3 + L.door)]
        doors = [((L.f1, L.a2), (L.f1 + L.door, L.a2), (L.f1, L.a2 - L.door)),
                 ((L.b2, L.f2), (L.b2, L.f2 + L.door), (L.b2 - L.door, L.f2)),
                 ((L.b2, L.f3 + L.door), (L.b2, L.f3), (L.b2 - L.door, L.f3 + L.door))]
    return bodies, holes, doors


def _rooms(L: Layout, floor: str) -> list[tuple[str, str, Polygon]]:
    """(key, label, interior polygon) for each room of the left house."""
    h, W, D, n = L.t / 2, L.W, L.D, L.names
    if floor == "GF":
        hall = unary_union([box(L.b + h, L.a + h, W, L.c - h), box(L.b + h, L.c - h, L.e - h, D)])
        return [("living", n["living"], box(0, 0, W, L.a - h)),
                ("kitchen", n["kitchen"], box(0, L.a + h, L.b - h, D)),
                ("hall", n["hall"], hall),
                ("wc", n["wc"], box(L.e + h, L.c + h, W, D))]
    return [("bed1", n["bed1"], box(0, 0, W, L.a2 - h)),
            ("bed2", n["bed2"], box(0, L.a2 + h, L.b2 - h, L.c2 - h)),
            ("bath", n["bath"], box(0, L.c2 + h, L.b2 - h, D)),
            ("landing", n["landing"], box(L.b2 + h, L.a2 + h, W, D))]


WET_KEYS = {"kitchen", "wc", "bath"}


def truth(L: Layout) -> dict[str, dict[str, float]]:
    """Exact quantities for one plot: {condition: {"GF"/"FF": q, "total": q}}."""
    h, W, D = L.t / 2, L.W, L.D
    stair = L.stair_w * (L.stair_n - 1) * L.stair_going
    q = {
        "gf_ceiling": {"GF": W * D - stair},
        "tf_ceiling": {"FF": W * D},
        "mr_gf_ceiling": {"GF": (L.b - h) * (D - L.a - h) + (W - L.e - h) * (D - L.c - h)},
        "mr_tf_ceiling": {"FF": (L.b2 - h) * (D - L.c2 - h)},
        "gf_screed": {"GF": W * D},
        "gf_screed_perimeter": {"GF": 2 * (W + D)},
        "partitions": {"GF": W + (D - L.a) + (W - L.e) + (D - L.c), "FF": W + (D - L.a2) + L.b2},
        "partitions_mr": {"GF": (L.b - h) + (D - L.a - h) + (W - L.e - h) + (D - L.c - h),
                          "FF": (L.b2 - h) + (D - L.c2 - h)},
        "external_walls": {"GF": 2 * W + D, "FF": 2 * W + D},
        "party_walls": {"GF": D, "FF": D},
    }
    for v in q.values():
        v["total"] = sum(x for k, x in v.items())
    return q


# --- drawing --------------------------------------------------------------------------------------

@dataclass
class Synth:
    layout: Layout
    variant: Variant
    truth: dict
    rooms_pt: dict            # floor -> [(label, wet, [[x, y], ...])] for plot 1, PDF points
    page_size: tuple[float, float]


def _segments_of(geom) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    out = []
    polys = [geom] if geom.geom_type == "Polygon" else list(geom.geoms)
    for p in polys:
        for ring in [p.exterior, *p.interiors]:
            cs = list(ring.coords)
            out += [(cs[i], cs[i + 1]) for i in range(len(cs) - 1)]
    return out


def make_drawing(path: str, seed: int = 0, layout: Layout | None = None, variant: Variant | None = None) -> Synth:
    L = layout or random_layout(seed)
    V = variant or Variant()
    if V.wc_name != "WC":
        L.names = dict(L.names, wc=V.wc_name)
    k = 1000 / (V.scale_ratio * PT_MM)       # points per metre
    pair_w = 2 * L.W + L.t_party + 2 * L.t_ext
    pair_d = L.D + 2 * L.t_ext
    margin = 60.0
    plan_gap = 3.0 * k
    side_by_side = True
    pw = margin * 2 + (2 * pair_w + 3.0) * k + 220
    ph = margin * 2 + (pair_d + 3.0) * k
    if pw > 1191 or ph > 842:
        side_by_side = False
        pw = max(1191.0, margin * 2 + pair_w * k + 220)
        ph = max(842.0, margin * 2 + (2 * pair_d + 8.0) * k)
    pw, ph = max(pw, 1191.0), max(ph, 842.0)
    doc = pymupdf.open()
    page = doc.new_page(width=pw + V.offset[0], height=ph + V.offset[1])
    ox0, oy0 = margin + V.offset[0], margin + V.offset[1]
    axis_local = L.t_ext + L.W + L.t_party / 2
    rooms_pt: dict[str, list] = {}

    def draw_lines(segs, style):
        sh = page.new_shape()
        for a, b in segs:
            sh.draw_line(a, b)
        sh.finish(closePath=False, **style)
        sh.commit()

    for i, floor in enumerate(V.floor_order):
        if side_by_side:
            px, py = ox0 + i * (pair_w * k + plan_gap), oy0
        else:
            px, py = ox0, oy0 + i * (pair_d * k + 6.0 * k)

        def P(x, y, mirror=False):
            """house-interior metres -> page points (left house; mirror=True for the right house)."""
            X = L.t_ext + x
            if mirror:
                X = 2 * axis_local - X
            return (px + X * k, py + (L.t_ext + y) * k)

        bodies, holes, doors = _partitions(L, floor)
        outer = box(0, 0, pair_w, pair_d)
        inner_l = box(L.t_ext, L.t_ext, L.t_ext + L.W, L.t_ext + L.D)
        inner_r = box(pair_w - L.t_ext - L.W, L.t_ext, pair_w - L.t_ext, L.t_ext + L.D)
        walls = outer.difference(inner_l).difference(inner_r)
        parts = []
        for m in (False, True):
            for bd in bodies:
                g = bd
                for hl in holes:
                    g = g.difference(hl)
                xs = [P(x, y, m) for x, y in g.exterior.coords] if g.geom_type == "Polygon" else None
                for piece in ([g] if g.geom_type == "Polygon" else list(g.geoms)):
                    cs = [P(x, y, m) for x, y in piece.exterior.coords]
                    parts.append(Polygon([((cx - px) / k, (cy - py) / k) for cx, cy in cs]))
        body = unary_union([walls] + parts)
        segs = [((px + a[0] * k, py + a[1] * k), (px + b[0] * k, py + b[1] * k)) for a, b in _segments_of(body)]
        if V.split_strokes:
            segs = [s for a, b in segs for s in (((a), ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)), (((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), b))]
        if V.wall_fill:
            sh = page.new_shape()
            for poly in (body.geoms if body.geom_type == "MultiPolygon" else [body]):
                for ring in [poly.exterior, *poly.interiors]:
                    sh.draw_polyline([(px + x * k, py + y * k) for x, y in ring.coords])
            sh.finish(color=None, fill=(0, 0, 0), even_odd=True, closePath=True)
            sh.commit()
        else:
            style = dict(WALL, width=V.wall_width)
            draw_lines(segs, style)
            if V.duplicate_strokes:
                draw_lines(segs, style)

        # doors: quarter-circle swing plus the open leaf
        for m in ((False, True) if V.door_swings else ()):
            for hinge, closed, opened in doors:
                hx, hy = hinge
                r = L.door
                ux, uy = (closed[0] - hx) / r, (closed[1] - hy) / r
                vx, vy = (opened[0] - hx) / r, (opened[1] - hy) / r
                sh = page.new_shape()
                if V.split_arcs:
                    kk = 4 / 3 * math.tan(math.pi / 16)  # control distance for a 45-degree arc
                    pt = lambda ang: (hx + r * (ux * math.cos(ang) + vx * math.sin(ang)), hy + r * (uy * math.cos(ang) + vy * math.sin(ang)))
                    tg = lambda ang: (-ux * math.sin(ang) + vx * math.cos(ang), -uy * math.sin(ang) + vy * math.cos(ang))
                    for a0, a1 in ((0, math.pi / 4), (math.pi / 4, math.pi / 2)):
                        q0, q3 = pt(a0), pt(a1)
                        t0, t1 = tg(a0), tg(a1)
                        q1 = (q0[0] + kk * r * t0[0], q0[1] + kk * r * t0[1])
                        q2 = (q3[0] - kk * r * t1[0], q3[1] - kk * r * t1[1])
                        sh.draw_bezier(P(*q0, m), P(*q1, m), P(*q2, m), P(*q3, m))
                else:
                    c1 = (hx + ux * r + vx * r * K_BEZ, hy + uy * r + vy * r * K_BEZ)
                    c2 = (hx + vx * r + ux * r * K_BEZ, hy + vy * r + uy * r * K_BEZ)
                    sh.draw_bezier(P(*closed, m), P(*c1, m), P(*c2, m), P(*opened, m))
                sh.finish(closePath=False, **THIN)
                sh.draw_line(P(*hinge, m), P(*opened, m))
                sh.finish(closePath=False, **THIN)
                sh.commit()

        # stair (ground floor), hard against the party wall, in the hall
        if floor == "GF":
            for m in (False, True):
                x0, x1 = L.W - L.stair_w, L.W
                ys = [L.stair_y + j * L.stair_going for j in range(L.stair_n)]
                treads = [(P(x0, y, m), P(x1, y, m)) for y in ys]
                stringers = [(P(x0, ys[0], m), P(x0, ys[-1], m)), (P(x1, ys[0], m), P(x1, ys[-1], m))]
                draw_lines(treads + stringers, GREY)

        # room labels
        for m in (False, True):
            for key, label, poly in _rooms(L, floor):
                c = poly.representative_point() if key == "hall" else poly.centroid
                if key == "hall":   # keep the label clear of the stair
                    c = type(c)(L.b + L.t / 2 + 0.45, L.c - 0.4)
                x, y = P(c.x, c.y, m)
                w = pymupdf.get_text_length(label, fontsize=6)
                page.insert_text((x - w / 2, y + 2), label, fontsize=6)
        rooms_pt[floor] = [(label, key in WET_KEYS,
                            [list(P(x, y)) for x, y in list(poly.exterior.coords)[:-1]])
                           for key, label, poly in _rooms(L, floor)]

        # dimension strings below the plan (both houses)
        if V.dimensions:
            yd = py + (pair_d + 0.6) * k
            for m in (False, True):
                if floor == "GF":
                    stops = [0, L.b - L.t / 2, L.b + L.t / 2, L.e - L.t / 2, L.e + L.t / 2, L.W]
                else:
                    stops = [0, L.b2 - L.t / 2, L.b2 + L.t / 2, L.W]
                for s0, s1 in zip(stops, stops[1:]):
                    mm = round((s1 - s0) * 1000)
                    if mm < 100:
                        continue
                    a, b = P(s0, 0, m)[0], P(s1, 0, m)[0]
                    a, b = min(a, b), max(a, b)
                    draw_lines([((a, yd), (b, yd)), ((a, yd - 2), (a, yd + 2)), ((b, yd - 2), (b, yd + 2))], GREY)
                    txt = str(mm)
                    w = pymupdf.get_text_length(txt, fontsize=5)
                    page.insert_text(((a + b) / 2 - w / 2, yd - 1.6), txt, fontsize=5)
        title = "GROUND FLOOR PLAN" if floor == "GF" else "FIRST FLOOR PLAN"
        page.insert_text((px + pair_w * k / 2 - 40, py + (pair_d + 1.5) * k), title, fontsize=8)

    # title block
    tx = page.rect.width - 200
    ty = page.rect.height - 120
    page.insert_text((tx, ty), "SYNTHETIC HOUSE TYPE", fontsize=8)
    if V.title_scale:
        page.insert_text((tx, ty + 14), f"SCALE 1:{V.scale_ratio} @ A3", fontsize=7)
    gia = round(2 * L.W * L.D * 1.01, 1)
    page.insert_text((tx, ty + 28), f"GIA {gia} m2", fontsize=7)
    size = (page.rect.width, page.rect.height)
    doc.save(path)
    doc.close()
    return Synth(L, V, truth(L), rooms_pt, size)


def describe(s: Synth) -> dict:
    return {"layout": asdict(s.layout), "variant": asdict(s.variant), "truth": s.truth}
