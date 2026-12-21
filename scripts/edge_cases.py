"""Every drawing used for testing by hand: build them, run the agent on each (model review off),
and report what holds.

    python scripts/edge_cases.py [--out scratch/test-drawings] [--only NAME,NAME]

The set is the two walkthrough houses (Test house 1 - normal, Test house 2 - LOO) plus the edge
cases. All of them, and report.md, go to one folder.

Each case says what should happen: `measure` (every condition within tolerance of the true answer)
or `stop` (the pipeline refuses at a stage, with a reason). Synthetic cases know their exact answer;
cases built from Sample A (only when pack/ is present) use the estimator's reference and the
client's 5%. The PDFs are written under --out, which is git-ignored: Sample A derivatives are client
material and must not leave this machine.

Outcomes: ok · stopped (refused with a reason, as expected) · flagged (wrong numbers, but a check
or flag says so) · silent (wrong numbers, nothing says so: the worst) · crashed (not a clean stop).
"""
from __future__ import annotations

import argparse
import sys
import traceback
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))

import pymupdf  # noqa: E402

from takeoff_agent.compare import read_reference  # noqa: E402
from takeoff_agent.pipeline import StageFailed, run  # noqa: E402
from takeoff_agent.quantities import summary  # noqa: E402
from takeoff_agent.review import ReviewConfig, _admit_candidates  # noqa: E402
from takeoff_agent.synth import PT_MM, THIN, Variant, make_drawing, random_layout  # noqa: E402

SAMPLE_A = ROOT / "pack" / "02 Drawing - Sample A.pdf"
SAMPLE_A_MARKED = ROOT / "pack" / "03 Reference measure - Sample A.pdf"
SAMPLE_A_REF = ROOT / "pack" / "04 Reference quantities - Sample A.xlsx"
SEED = 3
SYNTH_TOL = 0.005
CLIENT_TOL = 0.05


@dataclass
class Case:
    name: str
    what: str
    expect: str                       # measure | stop
    build: Callable[[Path], dict]     # writes the PDF, returns the truth {cond: {"total": q}}
    tol: float = SYNTH_TOL
    confirm_wet: tuple[str, ...] = ()  # room names the rules don't know, confirmed wet as the estimator (or Claude) would
    result: dict = field(default_factory=dict)


# ---------- builders ----------

def synth(variant: Variant | None = None, layout_edit: Callable | None = None, post: Callable | None = None,
          seed: int = SEED):
    def build(path: Path) -> dict:
        L = random_layout(seed)
        if layout_edit:
            layout_edit(L)
        s = make_drawing(str(path), seed, layout=L, variant=variant or Variant())
        if post:
            post(path, s)
        return s.truth
    return build


def rewrite(path: Path, fn: Callable[[pymupdf.Document, pymupdf.Document], None]) -> None:
    """Build a new PDF from the one at `path` through fn(src, dst), and replace it."""
    src = pymupdf.open(path)
    dst = pymupdf.open()
    fn(src, dst)
    tmp = path.with_suffix(".tmp.pdf")
    dst.save(tmp)
    src.close()
    dst.close()
    tmp.replace(path)


def edit_in_place(path: Path, fn: Callable[[pymupdf.Page], None]) -> None:
    doc = pymupdf.open(path)
    fn(doc[0])
    tmp = path.with_suffix(".tmp.pdf")
    doc.save(tmp)
    doc.close()
    tmp.replace(path)


def rotate_page(path, _s=None):
    edit_in_place(path, lambda p: p.set_rotation(90))


def rotate_content(path, _s=None):
    def fn(src, dst):
        r = src[0].rect
        pg = dst.new_page(width=r.height, height=r.width)
        pg.show_pdf_page(pg.rect, src, 0, rotate=90)
    rewrite(path, fn)


def half_size_on_same_sheet(path, _s=None):
    """The whole sheet printed at half size: dimensions still say real millimetres."""
    def fn(src, dst):
        r = src[0].rect
        pg = dst.new_page(width=r.width, height=r.height)
        pg.show_pdf_page(pymupdf.Rect(0, 0, r.width / 2, r.height / 2), src, 0)
    rewrite(path, fn)


def cover_page_first(path, _s=None):
    def fn(src, dst):
        r = src[0].rect
        cover = dst.new_page(width=r.width, height=r.height)
        cover.insert_text((72, 120), "HOUSE TYPE PACK - DRAWING ISSUE SHEET", fontsize=18)
        cover.insert_text((72, 150), "Sheet 2: ground and first floor plans", fontsize=11)
        dst.insert_pdf(src)
    rewrite(path, fn)


def second_sheet_after(path, _s=None):
    def fn(src, dst):
        dst.insert_pdf(src)
        r = src[0].rect
        p2 = dst.new_page(width=r.width, height=r.height)
        p2.insert_text((72, 120), "ELEVATIONS (not to scale)", fontsize=14)
        p2.draw_rect(pymupdf.Rect(100, 200, 700, 600), color=(0, 0, 0), width=0.72)
    rewrite(path, fn)


def rasterise(path, _s=None):
    def fn(src, dst):
        pix = src[0].get_pixmap(dpi=150)
        pg = dst.new_page(width=src[0].rect.width, height=src[0].rect.height)
        pg.insert_image(pg.rect, pixmap=pix)
    rewrite(path, fn)


def strip_text(path, _s=None):
    def fn(page):
        for w in page.get_text("words"):
            page.add_redact_annot(pymupdf.Rect(w[:4]))
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
    edit_in_place(path, fn)


def wrong_title_scale(path, s):
    """Drawn at 1:100, title block says 1:50."""
    def fn(page):
        page.insert_text((page.rect.width - 200, page.rect.height - 106), "SCALE 1:50 @ A3", fontsize=7)
    edit_in_place(path, fn)


def furniture(path, s):
    """Beds, worktops, sanitaryware and a sofa in thin lines, as a real GA plan has."""
    k = 1000 / (100 * PT_MM)

    def fn(page):
        sh = page.new_shape()
        for floor, rooms in s.rooms_pt.items():
            for label, _wet, pts in rooms:
                xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
                w, h = x1 - x0, y1 - y0
                if w < 1.2 * k or h < 1.2 * k:
                    continue
                # a block against the top wall, 0.6 m deep (worktop, wardrobe, bath)
                sh.draw_rect(pymupdf.Rect(x0 + 0.1 * k, y0 + 0.05 * k, x0 + min(w - 0.2 * k, 2.0 * k), y0 + 0.65 * k))
                # a free-standing block in the middle (bed, table, sofa)
                cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
                sh.draw_rect(pymupdf.Rect(cx - 0.45 * k, cy - 0.5 * k, cx + 0.45 * k, cy + 0.5 * k))
                sh.draw_circle((cx, cy + 0.25 * k), 0.18 * k)
        sh.finish(**THIN)
        sh.commit()
    edit_in_place(path, fn)


def blank(path: Path) -> dict:
    d = pymupdf.open()
    d.new_page(width=1191, height=842)
    d.save(path)
    d.close()
    return {}


def not_a_pdf(path: Path) -> dict:
    path.write_text("this is not a PDF\n")
    return {}


def from_sample_a(post: Callable | None = None, source: Path = SAMPLE_A):
    def build(path: Path) -> dict:
        path.write_bytes(source.read_bytes())
        if post:
            post(path)
        return read_reference(str(SAMPLE_A_REF))
    return build


# ---------- the cases ----------

NAMES = {"living": "LOUNGE", "kitchen": "KITCHEN/DINER", "hall": "ENTRANCE HALL", "wc": "CLOAKS",
         "bed1": "MASTER BEDROOM", "bed2": "BEDROOM 2", "bath": "SHOWER ROOM", "landing": "LANDING"}
LOWER = {"living": "Living", "kitchen": "Kitchen", "hall": "Hall", "wc": "Wc", "bed1": "Bedroom 1",
         "bed2": "Bedroom 2", "bath": "Bathroom", "landing": "Landing"}


def cases() -> list[Case]:
    cs = [
        Case("Test house 1 - normal", "The walkthrough house: a plain synthetic pair", "measure", synth(seed=2)),
        Case("Test house 2 - LOO", "The walkthrough house whose WC is named LOO; exact once the LOO is confirmed wet",
             "measure", synth(Variant(wc_name="LOO"), seed=5), confirm_wet=("LOO",)),
        Case("baseline", "A plain synthetic pair, for comparison", "measure", synth()),
        Case("scale-1-200", "Drawn at 1:200", "measure", synth(Variant(scale_ratio=200))),
        Case("walls-filled", "Walls drawn as solid black fills, as many CAD exports do", "measure", synth(Variant(wall_fill=True))),
        Case("thin-wall-lines", "Wall lines as thin as the door lines (0.36 pt)", "measure", synth(Variant(wall_width=0.36))),
        Case("no-door-swings", "Openings drawn with no swing arc or leaf", "measure", synth(Variant(door_swings=False))),
        Case("partitions-100mm", "100 mm partitions instead of 89 mm", "measure", synth(layout_edit=lambda L: setattr(L, "t", 0.1))),
        Case("doors-900", "900 mm doors", "measure", synth(layout_edit=lambda L: setattr(L, "door", 0.9))),
        Case("room-names-variety", "LOUNGE, KITCHEN/DINER, CLOAKS, SHOWER ROOM, MASTER BEDROOM", "measure",
             synth(layout_edit=lambda L: setattr(L, "names", dict(NAMES)))),
        Case("room-names-lowercase", "Room names in mixed case (Kitchen, Wc)", "measure",
             synth(layout_edit=lambda L: setattr(L, "names", dict(LOWER)))),
        Case("messy-drafting", "Duplicate and split strokes, split arcs, page offset, no title scale", "measure",
             synth(Variant(duplicate_strokes=True, split_strokes=True, split_arcs=True, offset=(37.0, 21.0), title_scale=False))),
        Case("wrong-title-scale", "Drawn at 1:100, title block says 1:50", "measure",
             synth(Variant(title_scale=False), post=wrong_title_scale)),
        Case("no-scale-info", "No title scale and no dimensions", "stop", synth(Variant(title_scale=False, dimensions=False))),
        Case("furniture", "Beds, worktops, sanitaryware drawn in the rooms", "measure", synth(post=furniture)),
        Case("page-rotated", "Page rotation set to 90 degrees", "measure", synth(post=rotate_page)),
        Case("content-rotated", "Sheet content turned 90 degrees on a portrait page", "measure", synth(post=rotate_content)),
        Case("half-size-sheet", "Whole sheet printed at half size; dimensions still in real mm", "measure", synth(post=half_size_on_same_sheet)),
        Case("cover-page-first", "An issue sheet before the plans page", "measure", synth(post=cover_page_first)),
        Case("second-sheet", "Plans on page 1, elevations on page 2", "measure", synth(post=second_sheet_after)),
        Case("raster-scan", "The sheet as a 150 dpi image", "stop", synth(post=rasterise)),
        Case("text-removed", "No text at all: no titles, names or dimensions", "stop", synth(post=strip_text)),
        Case("blank-page", "An empty page", "stop", blank),
        Case("not-a-pdf", "A text file named .pdf", "stop", not_a_pdf),
    ]
    if SAMPLE_A.exists() and SAMPLE_A_REF.exists():
        cs += [
            Case("sampleA", "Sample A as issued", "measure", from_sample_a(), CLIENT_TOL),
            Case("sampleA-marked-up", "The estimator's marked-up copy", "measure", from_sample_a(source=SAMPLE_A_MARKED), CLIENT_TOL),
            Case("sampleA-page-rotated", "Sample A, page rotation 90", "measure", from_sample_a(rotate_page), CLIENT_TOL),
            Case("sampleA-content-rotated", "Sample A, content turned 90 degrees", "measure", from_sample_a(rotate_content), CLIENT_TOL),
            Case("sampleA-half-size", "Sample A printed at half size", "measure", from_sample_a(half_size_on_same_sheet), CLIENT_TOL),
            Case("sampleA-cover-page", "Sample A after an issue sheet", "measure", from_sample_a(cover_page_first), CLIENT_TOL),
        ]
    return cs


# ---------- running ----------

def evaluate(c: Case, path: Path) -> dict:
    try:
        truth = c.build(path)
    except Exception as e:  # noqa: BLE001
        return {"outcome": "build-error", "detail": f"{type(e).__name__}: {e}"}
    try:
        res = run(str(path), review=ReviewConfig(mode="off"))
    except StageFailed as e:
        ok = c.expect == "stop"
        return {"outcome": "stopped" if ok else "refused", "detail": f"stopped at {e.stage}: {e.message}"}
    except Exception as e:  # noqa: BLE001
        tb = traceback.extract_tb(e.__traceback__)[-1]
        return {"outcome": "crashed", "detail": f"{type(e).__name__}: {e} ({Path(tb.filename).name}:{tb.lineno})"}
    p = res.project
    for room in [r for r in p["agent"]["rooms"] if r["room"] in c.confirm_wet]:
        _admit_candidates(p, room, "confirmed wet")   # the same step Claude's wet verdict takes
    q = summary(p, "1")
    errs = {k: (q.get(k, {}).get("total", 0.0) / t["total"] - 1) for k, t in truth.items() if t.get("total")}
    worst = max(errs.items(), key=lambda kv: abs(kv[1])) if errs else ("-", 0.0)
    bad_checks = [f"{ch['name']} {ch['status']}" for ch in p["agent"]["checks"] if ch["status"] != "pass"]
    warns = [f["message"] for f in p["agent"]["flags"] if f.get("severity") in ("warn", "fail")]
    within = all(abs(e) <= c.tol for e in errs.values())
    if c.expect == "stop":
        outcome = "flagged" if (bad_checks or warns) else "silent"
        detail = "measured instead of stopping"
    elif within:
        outcome, detail = "ok", ""
    else:
        outcome = "flagged" if (bad_checks or warns) else "silent"
        detail = ""
    out_of_tol = {k: f"{v:+.1%}" for k, v in errs.items() if abs(v) > c.tol}
    return {"outcome": outcome, "detail": detail, "worst": f"{worst[0]} {worst[1]:+.2%}", "outOfTol": out_of_tol,
            "checks": bad_checks, "warns": warns[:3], "scale": (p.get("scale") or {}).get("method")}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=str(ROOT / "scratch" / "test-drawings"))
    ap.add_argument("--only", default="", help="comma-separated case names")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    only = {s for s in a.only.split(",") if s}
    rows = []
    for c in cases():
        if only and c.name not in only:
            continue
        path = out / f"{c.name}.pdf"
        r = evaluate(c, path)
        c.result = r
        rows.append(c)
        print(f"{c.name:26.26} expect {c.expect:7} -> {r['outcome']:8} {r.get('worst', '')} {r.get('detail', '')}")
        for k in ("outOfTol", "checks", "warns"):
            if r.get(k):
                print(f"{'':26}   {k}: {r[k]}")
    good = {"ok", "stopped"}
    lines = ["# Test drawings", "", "Written by `python scripts/edge_cases.py`. Model review off.", "",
             "| Case | Drawing | Expected | Outcome | Worst error | Notes |", "|---|---|---|---|---:|---|"]
    for c in rows:
        r = c.result
        note = r.get("detail") or "; ".join(r.get("checks", []) + r.get("warns", [])[:1])
        if r.get("outOfTol"):
            note = (note + "; " if note else "") + "out of tolerance: " + ", ".join(f"{k} {v}" for k, v in r["outOfTol"].items())
        lines.append(f"| {c.name} | {c.what} | {c.expect} | {r['outcome']} | {r.get('worst', '')} | {note.replace('|', '/')} |")
    (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    holes = [c.name for c in rows if c.result["outcome"] not in good]
    print(f"\n{len(rows) - len(holes)} of {len(rows)} as expected. Report: {out / 'report.md'}")
    return 1 if holes else 0


if __name__ == "__main__":
    sys.exit(main())
