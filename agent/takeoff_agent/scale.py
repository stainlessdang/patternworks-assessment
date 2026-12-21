"""Find the drawing scale from its own dimensions, then check it against the title block.

Each dimension figure (e.g. "2710") sits just beside a dimension line of that length on paper.
Pairing the two gives millimetres-on-site per PDF point. Many pairs agree on Sample A; the
median of the agreeing cluster is the scale, and the spread is reported as a check.
"""
from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field

from .pdfvec import PageVectors

PT_MM = 25.4 / 72  # paper millimetres per PDF point


@dataclass
class ScaleResult:
    mm_per_pt: float
    method: str
    samples: int
    spread_pct: float
    title_ratio: float | None
    title_mm_per_pt: float | None
    notes: list[str] = field(default_factory=list)
    dims_mm_per_pt: float | None = None

    @property
    def m_per_pt(self) -> float:
        return self.mm_per_pt / 1000


STANDARD = (1, 2, 5, 10, 20, 25, 50, 75, 100, 125, 200, 250, 500, 1000, 1250, 2500)


def _title_ratio(pv: PageVectors) -> float | None:
    """'1:100', '1 : 100', 'Scale 1:100 @ A3'. Takes the most common ratio printed on the sheet."""
    from collections import Counter
    from .plans import text_lines
    found: Counter = Counter()
    for txt, _ in text_lines(pv):
        for m in re.finditer(r"(?<![\d.])1\s*:\s*(\d{1,4})(?![\d.])", txt):
            found[float(m.group(1))] += 1
    return found.most_common(1)[0][0] if found else None


def detect_scale(pv: PageVectors) -> ScaleResult:
    segs = [s for ss in pv.segments_by_style.values() for s in ss]
    horiz = [s for s in segs if abs(s.y0 - s.y1) < 0.01 and abs(s.x0 - s.x1) > 5]
    vert = [s for s in segs if abs(s.x0 - s.x1) < 0.01 and abs(s.y0 - s.y1) > 5]
    ratios: list[float] = []
    for w in pv.words:
        if not re.fullmatch(r"\d{3,5}", w.text):
            continue
        value = float(w.text)
        tall = (w.y1 - w.y0) > (w.x1 - w.x0)  # rotated text labels a vertical dimension
        best = None
        if not tall:
            for s in horiz:
                lo, hi = sorted((s.x0, s.x1))
                gap = s.y0 - w.y1
                if lo - 1 <= w.cx <= hi + 1 and -1.0 <= gap <= 4.0:
                    if best is None or abs(gap) < best[0]:
                        best = (abs(gap), hi - lo)
        else:
            for s in vert:
                lo, hi = sorted((s.y0, s.y1))
                gap = min(abs(s.x0 - w.x1), abs(s.x0 - w.x0))
                if lo - 1 <= w.cy <= hi + 1 and gap <= 4.0:
                    if best is None or gap < best[0]:
                        best = (gap, hi - lo)
        if best and best[1] > 3:
            r = value / best[1]
            if 5 <= r <= 500:
                ratios.append(r)
    title = _title_ratio(pv)
    title_mm = title * PT_MM if title else None
    notes: list[str] = []
    if len(ratios) >= 5:
        med = statistics.median(ratios)
        agree = [r for r in ratios if abs(r / med - 1) < 0.01]
        mm = statistics.median(agree)
        spread = (max(agree) - min(agree)) / mm * 100 if len(agree) > 1 else 0.0
        notes.append(f"{len(agree)} of {len(ratios)} dimension/line pairs agree within 1%")
        if title_mm:
            diff = (mm / title_mm - 1) * 100
            notes.append(f"title block says 1:{title:g} ({title_mm:.3f} mm/pt); dimensions give {mm:.3f} ({diff:+.2f}%)")
            if abs(diff) < 0.5:
                dims = mm
                mm = title_mm  # dimensions confirm the stated scale; use the exact figure
                return ScaleResult(mm, "dimensions", len(agree), spread, title, title_mm, notes, dims)
            notes.append("dimensions disagree with the title block; using the dimensions (sheet may be printed to a different size)")
        else:
            # snap to a standard scale when within 1.5% (dimensions rounded to the mm)
            std = min(STANDARD, key=lambda r: abs(mm / (r * PT_MM) - 1))
            if abs(mm / (std * PT_MM) - 1) < 0.015:
                notes.append(f"no scale in the title block; dimensions give 1:{mm / PT_MM:.1f}, taken as 1:{std}")
                return ScaleResult(std * PT_MM, "dimensions", len(agree), spread, None, None, notes, mm)
        return ScaleResult(mm, "dimensions", len(agree), spread, title, title_mm, notes, mm)
    if title_mm:
        notes.append("too few dimension pairs; using the title block scale")
        return ScaleResult(title_mm, "title block", 0, 0.0, title, title_mm, notes)
    raise ValueError("Could not determine scale: no dimension pairs and no 1:N in the title block")
