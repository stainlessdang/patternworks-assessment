"""End-to-end agent runs on synthetic drawings with known answers, robustness variants,
determinism, and the stage contracts."""
from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from conftest import ROOT, SAMPLE_A, SAMPLE_A_REF, rel_errors, requires_sample_a
from takeoff_agent.pipeline import STAGES, StageFailed, run

TOL = 0.005         # synthetic drawings are exact: every condition within 0.5%
CLIENT_TOL = 0.05   # the client's tolerance on a real drawing (docs/measuring-rules.md)

pytestmark = pytest.mark.slow


@pytest.mark.parametrize("seed", range(10))
def test_synthetic_layouts_match_truth(synth_run, seed):
    res, s = synth_run(seed)
    errs = rel_errors(res.project, s.truth)
    assert max(abs(e) for e in errs.values()) < TOL, {c: f"{e:+.2%}" for c, e in errs.items()}
    assert all(c["status"] == "pass" for c in res.project["agent"]["checks"]), res.project["agent"]["checks"]
    assert [t.stage for t in res.trace] == list(STAGES)


@pytest.mark.parametrize("variant", [
    {"split_arcs": True}, {"duplicate_strokes": True}, {"split_strokes": True}, {"offset": (37.3, 21.9)},
    {"scale_ratio": 50}, {"floor_order": ("FF", "GF")}, {"title_scale": False}, {"dimensions": False},
    {"wall_fill": True}, {"door_swings": False}, {"wall_width": 0.36}],
    ids=lambda v: ",".join(f"{k}={v}" for k, v in v.items()))
def test_drafting_variants_match_truth(synth_run, variant):
    res, s = synth_run(3, **variant)
    errs = rel_errors(res.project, s.truth)
    assert max(abs(e) for e in errs.values()) < TOL, {c: f"{e:+.2%}" for c, e in errs.items()}
    assert not [c for c in res.project["agent"]["checks"] if c["status"] == "fail"]


def test_openings_without_swings_are_measured_through_and_flagged(synth_run):
    # a door-width gap with no swing drawn is treated as a doorway, so partitions are not short,
    # and the estimator is told which runs it bridged
    res, _ = synth_run(3, door_swings=False)
    flags = [f for f in res.project["agent"]["flags"] if "no door swing" in f["message"]]
    assert flags and all(f["measurementIds"] for f in flags)
    plain, _ = synth_run(3)
    assert not [f for f in plain.project["agent"]["flags"] if "no door swing" in f["message"]]


def test_plans_after_a_cover_page_are_found(make_synth, tmp_path):
    import pymupdf
    path, s = make_synth(3)
    src, dst = pymupdf.open(path), pymupdf.open()
    dst.new_page(width=src[0].rect.width, height=src[0].rect.height).insert_text((72, 100), "ISSUE SHEET", fontsize=18)
    dst.insert_pdf(src)
    out = tmp_path / "with-cover.pdf"
    dst.save(out)
    res = run(out)
    assert res.project["drawing"]["page"] == 1
    errs = rel_errors(res.project, s.truth)
    assert max(abs(e) for e in errs.values()) < TOL


def test_sheet_content_turned_90_degrees_stops_at_layout(make_synth, tmp_path):
    # a known limit: plan titles that run vertically are not read; the agent stops with a reason
    import pymupdf
    path, _ = make_synth(3)
    src, dst = pymupdf.open(path), pymupdf.open()
    r = src[0].rect
    pg = dst.new_page(width=r.height, height=r.width)
    pg.show_pdf_page(pg.rect, src, 0, rotate=90)
    out = tmp_path / "turned.pdf"
    dst.save(out)
    with pytest.raises(StageFailed) as e:
        run(out)
    assert e.value.stage == "layout"


def test_floors_come_from_titles_not_sheet_position(synth_run):
    res, s = synth_run(4, floor_order=("FF", "GF"))
    assert res.project["floors"] == ["GF", "FF"]
    assert rel_errors(res.project, s.truth)["gf_screed"] == pytest.approx(0, abs=TOL)


def test_plot_two_mirrors_plot_one(synth_run):
    res, s = synth_run(6)
    assert max(abs(e) for e in rel_errors(res.project, s.truth, plot="2").values()) < TOL


def test_every_room_has_an_outline_on_both_plots(synth_run):
    # the app's rooms layer draws these, so a room the agent found never looks missing
    res, _ = synth_run(2)
    a = res.project["agent"]
    shapes = {r["id"]: r for r in a["roomShapes"]}
    for r in a["rooms"]:
        assert shapes[r["id"]]["room"] == r["room"] and shapes[r["id"]]["areaM2"] == r["areaM2"]
        assert len(shapes[r["id"]]["points"]) >= 3
    plot2 = sorted((r["floor"], r["room"]) for r in a["roomShapes"] if r["plot"] == "2")
    assert plot2 == sorted((r["floor"], r["room"]) for r in a["rooms"])


def test_unknown_room_name_becomes_a_candidate_not_a_quantity(synth_run):
    res, s = synth_run(5, wc_name="LOO")
    errs = rel_errors(res.project, s.truth)
    assert errs["mr_gf_ceiling"] < -0.05          # the LOO is not in MR without a review
    cands = res.project["agent"]["candidates"]
    assert {c["room"] for c in cands} == {"LOO"} and {c["plot"] for c in cands} == {"1", "2"}
    wet = next(c for c in res.project["agent"]["checks"] if c["name"] == "Wet rooms")
    assert wet["status"] == "warn" and "LOO" in wet["detail"]


def _strip(p):
    p = json.loads(json.dumps(p))
    p["agent"].pop("ranAt", None)
    for t in p["agent"]["trace"]:
        t["ms"] = 0
    return p


def test_same_input_same_output(make_synth):
    path, _ = make_synth(7)
    a, b = run(path), run(path)
    assert a.fingerprint == b.fingerprint
    assert _strip(a.project) == _strip(b.project)


def test_fingerprint_does_not_depend_on_hash_seed(make_synth):
    path, _ = make_synth(8)
    code = ("import sys; sys.path.insert(0, r'%s'); from takeoff_agent.pipeline import run; print(run(r'%s').fingerprint)"
            % (ROOT / "agent", path))
    fps = set()
    for seed in ("1", "12345"):
        env = dict(os.environ, PYTHONHASHSEED=seed)
        fps.add(subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True).stdout.strip())
    assert len(fps) == 1
    assert fps == {run(path).fingerprint}


def test_quantities_do_not_depend_on_page_offset(synth_run):
    from takeoff_agent.quantities import summary
    a, _ = synth_run(3)
    b, _ = synth_run(3, offset=(37.3, 21.9))
    qa, qb = summary(a.project, "1"), summary(b.project, "1")
    for c in qa:
        assert qb[c]["total"] == pytest.approx(qa[c]["total"], rel=1e-3)


def test_raster_page_stops_at_ingest(tmp_path):
    import pymupdf
    doc = pymupdf.open()
    page = doc.new_page(width=1191, height=842)
    page.insert_text((100, 100), "SCANNED DRAWING", fontsize=20)
    doc.save(tmp_path / "scan.pdf")
    with pytest.raises(StageFailed) as e:
        run(tmp_path / "scan.pdf")
    assert e.value.stage == "ingest" and "raster" in e.value.message


def test_untitled_sheet_stops_at_layout(tmp_path, make_synth):
    import pymupdf
    path, _ = make_synth(1)
    doc = pymupdf.open(path)
    page = doc[0]
    for w in page.get_text("words"):
        if w[4].upper() in ("GROUND", "FIRST", "FLOOR", "PLAN"):
            page.add_redact_annot(pymupdf.Rect(w[:4]))
    page.apply_redactions(images=0, graphics=0)
    doc.save(tmp_path / "untitled.pdf")
    with pytest.raises(StageFailed) as e:
        run(tmp_path / "untitled.pdf")
    assert e.value.stage == "layout"


@requires_sample_a
@pytest.mark.sample_a
def test_sample_a_within_tolerance_of_reference():
    from takeoff_agent.compare import read_reference
    from takeoff_agent.quantities import summary
    res = run(SAMPLE_A)
    ref = read_reference(str(SAMPLE_A_REF))
    q = summary(res.project, "1")
    errs = {c: q[c]["total"] / r["total"] - 1 for c, r in ref.items()}
    assert max(abs(e) for e in errs.values()) < CLIENT_TOL, errs
    assert all(c["status"] == "pass" for c in res.project["agent"]["checks"])
