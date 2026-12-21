"""Read the vector content of a drawing page: line segments grouped by style, and words.

All coordinates are PDF points in PyMuPDF's page space (origin top-left, y down).
The web app uses the same space, so agent output can be drawn without conversion.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from collections import defaultdict

import pymupdf


@dataclass(frozen=True)
class Style:
    color: tuple[float, ...] | None
    width: float
    kind: str  # "s" stroke, "f" fill, "fs" fill+stroke

    def label(self) -> str:
        c = "none" if self.color is None else ",".join(f"{v:.2f}" for v in self.color)
        return f"{self.kind}:{c}:{self.width:.2f}"


@dataclass
class Segment:
    x0: float
    y0: float
    x1: float
    y1: float
    style: Style


@dataclass
class Word:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2


@dataclass
class PageVectors:
    width: float
    height: float
    segments_by_style: dict[Style, list[Segment]] = field(default_factory=dict)
    curves: list[tuple] = field(default_factory=list)  # bezier items, kept for door arcs
    words: list[Word] = field(default_factory=list)
    filled_rects: list[tuple[Style, pymupdf.Rect]] = field(default_factory=list)
    page_no: int = 0     # which page of the PDF this is (0-based)

    def segments(self, style: Style) -> list[Segment]:
        return self.segments_by_style.get(style, [])


def _round_color(c):
    return None if c is None else tuple(round(float(v), 2) for v in c)


def drawing_page(doc: pymupdf.Document) -> int:
    """The page that holds the plans: the one with the most vector line work. A cover or issue
    sheet, a schedule or an elevations page usually has far less."""
    if len(doc) == 1:
        return 0
    return max(range(len(doc)), key=lambda i: sum(len(d["items"]) for d in doc[i].get_drawings()))


def load_page(path: str, page_no: int | None = None) -> PageVectors:
    doc = pymupdf.open(path)
    if page_no is None:
        page_no = drawing_page(doc)
    page = doc[page_no]
    pv = PageVectors(width=page.rect.width, height=page.rect.height, page_no=page_no)
    by_style: dict[Style, list[Segment]] = defaultdict(list)
    for d in page.get_drawings():
        kind = d.get("type") or "s"
        style = Style(_round_color(d.get("color")), round(float(d.get("width") or 0), 2), kind)
        for it in d["items"]:
            op = it[0]
            if op == "l":
                a, b = it[1], it[2]
                by_style[style].append(Segment(a.x, a.y, b.x, b.y, style))
            elif op == "re":
                r = it[1]
                if kind in ("f", "fs"):
                    pv.filled_rects.append((Style(_round_color(d.get("fill")), 0, kind), r))
                pts = [(r.x0, r.y0), (r.x1, r.y0), (r.x1, r.y1), (r.x0, r.y1)]
                for i in range(4):
                    (ax, ay), (bx, by) = pts[i], pts[(i + 1) % 4]
                    by_style[style].append(Segment(ax, ay, bx, by, style))
            elif op == "qu":
                q = it[1]
                pts = [q.ul, q.ur, q.lr, q.ll]
                for i in range(4):
                    a, b = pts[i], pts[(i + 1) % 4]
                    by_style[style].append(Segment(a.x, a.y, b.x, b.y, style))
            elif op == "c":
                pv.curves.append((style, it[1], it[2], it[3], it[4]))
    pv.segments_by_style = dict(by_style)
    for w in page.get_text("words"):
        pv.words.append(Word(w[4], w[0], w[1], w[2], w[3]))
    doc.close()
    return pv
