"""Locate the floor plans on the sheet, name each floor, find the wall-face layer and the
mirror axis between the two houses of a pair."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass

from shapely.geometry import LineString, box
from shapely.ops import polygonize, unary_union

from .pdfvec import PageVectors, Segment, Style


@dataclass
class Plan:
    floor: str            # "GF" or "FF"
    title: str
    bbox: tuple[float, float, float, float]
    wall_lines: list[Segment]
    axis_x: float         # mirror axis (vertical) between the two houses
    axis_score: float


def _lines(segs: list[Segment]) -> list[LineString]:
    return [LineString([(s.x0, s.y0), (s.x1, s.y1)]) for s in segs if math.dist((s.x0, s.y0), (s.x1, s.y1)) > 1e-6]


def choose_wall_style(pv: PageVectors, m_per_pt: float) -> tuple[Style, list[str]]:
    """The wall-face layer is the style whose lines close into room-sized faces: stroked outlines,
    or the edges of solid-filled wall shapes, as many CAD exports draw them."""
    notes = []
    best = None
    for style, segs in pv.segments_by_style.items():
        if len(segs) < 40:
            continue
        faces = list(polygonize(unary_union(_lines(segs))))
        big = [f.area * m_per_pt ** 2 for f in faces if f.area * m_per_pt ** 2 > 4.0]
        score = sum(big)
        notes.append(f"style {style.label()}: {len(segs)} lines, {len(big)} faces over 4 m2, {score:.0f} m2")
        if best is None or score > best[0]:
            best = (score, style)
    if best is None or best[0] == 0:
        raise ValueError("No stroke style closes into rooms; cannot find the wall layer")
    return best[1], notes


def _cluster(segs: list[Segment], gap: float) -> list[list[Segment]]:
    boxes = [(min(s.x0, s.x1), min(s.y0, s.y1), max(s.x0, s.x1), max(s.y0, s.y1)) for s in segs]
    parent = list(range(len(segs)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    order = sorted(range(len(segs)), key=lambda i: boxes[i][0])
    for k, i in enumerate(order):
        bi = boxes[i]
        for j in order[k + 1:]:
            bj = boxes[j]
            if bj[0] > bi[2] + gap:
                break
            if bj[1] <= bi[3] + gap and bi[1] <= bj[3] + gap:
                parent[find(i)] = find(j)
    groups: dict[int, list[Segment]] = {}
    for i in range(len(segs)):
        groups.setdefault(find(i), []).append(segs[i])
    return list(groups.values())


def find_axis(segs: list[Segment], bbox) -> tuple[float, float]:
    """Vote for the vertical mirror axis: every pair of vertical wall lines with overlapping
    y-ranges votes for their midpoint, weighted by the overlap. Returns (x, share of vertical
    line length that has a mirror partner about x)."""
    vs = [(s.x0, min(s.y0, s.y1), max(s.y0, s.y1)) for s in segs if abs(s.x0 - s.x1) < 0.05 and abs(s.y0 - s.y1) > 1]
    votes: dict[float, float] = {}
    for i in range(len(vs)):
        xi, a0, a1 = vs[i]
        for j in range(i + 1, len(vs)):
            xj, b0, b1 = vs[j]
            if abs(xi - xj) < 1:
                continue
            ov = min(a1, b1) - max(a0, b0)
            if ov > 0 and abs(a0 - b0) < 0.6 and abs(a1 - b1) < 0.6:
                key = round((xi + xj) / 2 / 0.1) * 0.1
                votes[key] = votes.get(key, 0) + ov
    if not votes:
        return (bbox[0] + bbox[2]) / 2, 0.0
    x = max(votes, key=votes.get)
    total = sum(a1 - a0 for _, a0, a1 in vs)
    return x, min(1.0, 2 * votes[x] / total) if total else 0.0


FLOOR_ORDER = {"LG": -1, "GF": 0, "FF": 1, "SF": 2, "TF": 3}


def find_plans(pv: PageVectors, wall_style: Style, m_per_pt: float) -> tuple[list[Plan], list[str]]:
    """Plans are clusters of wall-layer lines that carry a "... FLOOR PLAN" title. Floors come from
    the titles, never from where the plans sit on the sheet. A cluster that frames other clusters
    (sheet border, title-block box) is not a plan. Each title names one plan only."""
    notes = []
    segs = pv.segments(wall_style)
    # walls up to 0.6 m thick (two faces) must stay in one cluster; plans sit metres apart
    raw = [c for c in _cluster(segs, gap=max(6.0, 0.6 / m_per_pt)) if len(c) > 30]
    boxes = []
    for c in raw:
        x0 = min(min(s.x0, s.x1) for s in c); x1 = max(max(s.x0, s.x1) for s in c)
        y0 = min(min(s.y0, s.y1) for s in c); y1 = max(max(s.y0, s.y1) for s in c)
        if (x1 - x0) * m_per_pt < 4 or (y1 - y0) * m_per_pt < 4:
            continue
        boxes.append(((x0, y0, x1, y1), c))
    def inside(a, b):  # box a inside box b
        return a != b and b[0] <= a[0] and b[1] <= a[1] and a[2] <= b[2] and a[3] <= b[3]
    frames = [bb for bb, _ in boxes if any(inside(o, bb) for o, _ in boxes)]
    for f in frames:
        notes.append(f"ignored a {(f[2] - f[0]) * m_per_pt:.0f} x {(f[3] - f[1]) * m_per_pt:.0f} m frame around other linework (sheet border)")
    boxes = sorted([(bb, c) for bb, c in boxes if bb not in frames], key=lambda t: (t[0][1], t[0][0]))
    titles = _plan_titles(pv)
    # one-to-one: closest title/cluster pairs first
    pairs = sorted(((_title_dist(t[1], bb), ti, ci) for ti, t in enumerate(titles) for ci, (bb, _) in enumerate(boxes)))
    used_t, used_c, title_of = set(), set(), {}
    limit = max(80.0, 3.0 / m_per_pt)
    for d, ti, ci in pairs:
        if d > limit or ti in used_t or ci in used_c:
            continue
        used_t.add(ti); used_c.add(ci); title_of[ci] = titles[ti][0]
    plans: list[Plan] = []
    for ci, ((x0, y0, x1, y1), c) in enumerate(boxes):
        w_m, h_m = (x1 - x0) * m_per_pt, (y1 - y0) * m_per_pt
        title = title_of.get(ci, "?")
        if title == "?":
            notes.append(f"ignored a {w_m:.1f} x {h_m:.1f} m group of lines with no plan title (key, section or title block)")
            continue
        floor = _floor_code(title)
        # every wall-layer line inside the plan, including partitions that float free of the outline
        within = [s for s in segs if x0 - 1 <= min(s.x0, s.x1) and max(s.x0, s.x1) <= x1 + 1
                  and y0 - 1 <= min(s.y0, s.y1) and max(s.y0, s.y1) <= y1 + 1]
        axis, score = find_axis(within, (x0, y0, x1, y1))
        notes.append(f"plan '{title}' -> {floor}, bbox {w_m:.1f} x {h_m:.1f} m, mirror axis x={axis:.2f} (match {score:.0%})")
        plans.append(Plan(floor, title, (x0, y0, x1, y1), within, axis, score))
    unknown = [p for p in plans if p.floor == "?"]
    for p in unknown:
        notes.append(f"plan title '{p.title}' names no floor this agent knows; left out")
    plans = [p for p in plans if p.floor != "?"]
    floors = [p.floor for p in plans]
    for f in set(floors):
        if floors.count(f) > 1:
            notes.append(f"more than one plan titled as {f}; only the first is measured")
    seen: set[str] = set()
    out = []
    for p in sorted(plans, key=lambda p: FLOOR_ORDER.get(p.floor, 9)):
        if p.floor not in seen:
            out.append(p)
            seen.add(p.floor)
    return out, notes


def _title_dist(tb, bbox) -> float:
    tx0, ty0, tx1, ty1 = tb
    dx = max(bbox[0] - tx1, tx0 - bbox[2], 0)
    dy = max(bbox[1] - ty1, ty0 - bbox[3], 0)
    return math.hypot(dx, dy)


_FLOOR_WORD = re.compile(r"\b(LOWER GROUND|GROUND|FIRST|SECOND|THIRD|BASEMENT)\b")
_FLOOR_ABBR = re.compile(r"\b(GF|FF|SF|LGF)\b")
_PLAN_WORD = re.compile(r"\b(PLAN|LAYOUT|FLOOR)\b")


def text_lines(pv: PageVectors, max_gap: float = 8.0) -> list[tuple[str, tuple[float, float, float, float]]]:
    """Words joined into lines of text: same baseline, small horizontal gaps."""
    words = sorted(pv.words, key=lambda w: (round(w.y1), w.x0))
    lines: list[list] = []
    for w in words:
        for ln in lines:
            last = ln[-1]
            if abs(last.y1 - w.y1) < 1.0 and 0 <= w.x0 - last.x1 <= max_gap:
                ln.append(w)
                break
        else:
            lines.append([w])
    out = []
    for ln in lines:
        txt = " ".join(v.text for v in ln)
        out.append((txt, (min(v.x0 for v in ln), min(v.y0 for v in ln), max(v.x1 for v in ln), max(v.y1 for v in ln))))
    return out


def _plan_titles(pv: PageVectors) -> list[tuple[str, tuple[float, float, float, float]]]:
    """Lines like "GROUND FLOOR PLAN", "First Floor Plan:", "GF LAYOUT", "PLAN - SECOND FLOOR"."""
    out = []
    for txt, bb in text_lines(pv):
        t = re.sub(r"[^A-Z ]", " ", txt.upper())
        t = re.sub(r"\s+", " ", t).strip()
        if len(t.split()) > 6:
            continue  # a note, not a title
        if (_FLOOR_WORD.search(t) and _PLAN_WORD.search(t)) or (_FLOOR_ABBR.search(t) and re.search(r"\b(PLAN|LAYOUT)\b", t)):
            out.append((t, bb))
    return out


def _nearest_title(titles, bbox) -> str:
    best = None
    for txt, (tx0, ty0, tx1, ty1) in titles:
        dx = max(bbox[0] - tx1, tx0 - bbox[2], 0)
        dy = max(bbox[1] - ty1, ty0 - bbox[3], 0)
        d = math.hypot(dx, dy)
        if best is None or d < best[0]:
            best = (d, txt)
    return best[1] if best and best[0] < 80 else "?"


def _floor_code(title: str) -> str:
    t = title.upper()
    abbr = _FLOOR_ABBR.search(t)
    if abbr and not _FLOOR_WORD.search(t):
        return {"GF": "GF", "FF": "FF", "SF": "SF", "LGF": "LG"}[abbr.group(1)]
    if "LOWER GROUND" in t or "BASEMENT" in t:
        return "LG"
    if "GROUND" in t:
        return "GF"
    if "FIRST" in t:
        return "FF"
    if "SECOND" in t:
        return "SF"
    if "THIRD" in t:
        return "TF"
    return "?"


def house_box(plan: Plan, side: str) -> box:
    x0, y0, x1, y1 = plan.bbox
    pad = 10
    if side == "left":
        return box(x0 - pad, y0 - pad, plan.axis_x, y1 + pad)
    return box(plan.axis_x, y0 - pad, x1 + pad, y1 + pad)
