"""Unit tests: quantity maths, geometry helpers, rules, scale reading, titles, doors, contracts."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from shapely.geometry import Polygon, box

from takeoff_agent import contracts
from takeoff_agent.geom import flatten_excursions, merge_intervals
from takeoff_agent.pdfvec import PageVectors, Word, load_page
from takeoff_agent.plans import _floor_code, _plan_titles
from takeoff_agent.partitions import find_doors, swing_arcs
from takeoff_agent.project import merged_rooms
from takeoff_agent.quantities import measurement_quantity, summary
from takeoff_agent.rules import Rules
from takeoff_agent.scale import _title_ratio

CASES = json.loads((Path(__file__).parent / "fixtures" / "quantity_cases.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", CASES["cases"], ids=lambda c: c["name"])
def test_quantity_cases(case):
    q = measurement_quantity(case["m"], CASES["mPerPt"], case["through"])
    assert q == pytest.approx(case["expect"], abs=1e-9)


def test_summary_per_plot_and_floor_skips_rejected():
    p = {"scale": {"mmPerPt": 100.0}, "plots": ["1", "2"], "settings": {"partitionsThroughDoors": True},
         "measurements": [
             {"conditionId": "a", "floor": "GF", "plot": "1", "kind": "polyline", "points": [[0, 0], [10, 0]], "status": "accepted"},
             {"conditionId": "a", "floor": "FF", "plot": "1", "kind": "polyline", "points": [[0, 0], [20, 0]], "status": "proposed"},
             {"conditionId": "a", "floor": "GF", "plot": "1", "kind": "polyline", "points": [[0, 0], [99, 0]], "status": "rejected"},
             {"conditionId": "a", "floor": "GF", "plot": "2", "kind": "polyline", "points": [[0, 0], [5, 0]], "status": "accepted"}]}
    s = summary(p, "1")
    assert s["a"] == {"GF": pytest.approx(1.0), "FF": pytest.approx(2.0), "total": pytest.approx(3.0)}
    assert summary(p, "2")["a"]["total"] == pytest.approx(0.5)


def test_summary_without_scale_is_empty():
    assert summary({"scale": None, "measurements": [{"x": 1}]}, "1") == {}


def test_merge_intervals():
    assert merge_intervals([(0, 1), (1.05, 2), (3, 4)], 0.1) == [(0, 2), (3, 4)]


def test_flatten_excursions_removes_shallow_notch_keeps_big_shape():
    notched = Polygon([(0, 0), (10, 0), (10, 4), (9.8, 4), (9.8, 5), (10, 5), (10, 10), (0, 10)])
    flat = flatten_excursions(notched, 0.5)
    assert flat.area == pytest.approx(100, abs=0.01)
    L = Polygon([(0, 0), (10, 0), (10, 4), (5, 4), (5, 10), (0, 10)])
    assert flatten_excursions(L, 0.5).area == pytest.approx(L.area)


@pytest.mark.parametrize("name,wet,known", [
    ("KITCHEN", True, True), ("W.C.", True, True), ("EN-SUITE", True, True), ("E/S", True, True), ("UTILITY", True, True),
    ("BATHROOM", True, True), ("BEDROOM 2", False, True), ("HALL", False, True), ("LANDING", False, True),
    ("LIVING DINING", False, True), ("LOO", False, False), ("SCULLERY", False, False)])
def test_room_rules(name, wet, known):
    r = Rules()
    assert r.is_wet(name) is wet
    assert r.knows(name) is known


def test_extra_wet_names():
    assert Rules(extra_wet_names=["loo"]).is_wet("LOO")


@pytest.mark.parametrize("name,merged", [("HALL WC", True), ("BEDROOM 3 BEDROOM 2 LANDING", True),
                                          ("ASHP BOXING LIVING DINING", False), ("HWC HALL", False), ("KITCHEN", False)])
def test_merged_room_labels(name, merged):
    assert bool(merged_rooms(name)) is merged


def _page(texts):
    pv = PageVectors(1000, 800)
    x = 10
    for t in texts:
        for i, w in enumerate(t.split()):
            pv.words.append(Word(w, x + i * 40, 100, x + i * 40 + 35, 108))
        x += 300
    return pv


@pytest.mark.parametrize("texts,ratio", [(["SCALE 1:100 @ A3"], 100.0), (["1 : 50"], 50.0), (["Scale 1:100", "1:100"], 100.0),
                                        (["No scale"], None)])
def test_title_ratio(texts, ratio):
    assert _title_ratio(_page(texts)) == ratio


@pytest.mark.parametrize("title,floor", [("GROUND FLOOR PLAN", "GF"), ("First Floor Plan:", "FF"), ("GF LAYOUT", "GF"),
                                        ("PLAN - SECOND FLOOR", "SF"), ("LOWER GROUND FLOOR PLAN", "LG")])
def test_plan_titles_and_floor_codes(title, floor):
    found = _plan_titles(_page([title]))
    assert len(found) == 1
    assert _floor_code(found[0][0]) == floor


def test_long_notes_are_not_titles():
    assert _plan_titles(_page(["ALL FLOOR PLAN DIMENSIONS TO BE CHECKED ON SITE BEFORE WORK"])) == []


def test_split_door_arcs_read_like_single_arcs(make_synth):
    p1, _ = make_synth(2)
    p2, _ = make_synth(2, split_arcs=True)
    K = 25.4 / 72 * 100 / 1000
    d1 = find_doors(load_page(str(p1)), K)
    d2 = find_doors(load_page(str(p2)), K)
    assert len(d1) == len(d2) == 12
    for a, b in zip(sorted(d1, key=lambda d: d.hinge), sorted(d2, key=lambda d: d.hinge)):
        assert a.hinge == pytest.approx(b.hinge, abs=0.05)
        assert a.certain and b.certain


def test_swing_arcs_joins_chains():
    P = lambda x, y: SimpleNamespace(x=x, y=y)
    st = "s"
    curves = [(st, P(10, 0), P(10, 2), P(8.8, 4.2), P(7.07, 7.07)), (st, P(7.07, 7.07), P(5.3, 8.8), P(2, 10), P(0, 10))]
    arcs = list(swing_arcs(curves))
    assert len(arcs) == 1
    start, end, mid = arcs[0]
    assert start == (10, 0) and end == (0, 10) and mid == (7.07, 7.07)


def test_contract_rejects_bad_measurements():
    base = {"schema": "takeoff-project/1", "name": "x", "drawing": {}, "conditions": [{"id": "partitions"}],
            "plots": ["1", "2"], "floors": ["GF"], "scale": {"mmPerPt": 35.0}}
    good = {"id": "m1", "conditionId": "partitions", "kind": "polyline", "points": [[0, 0], [1, 1]], "floor": "GF",
            "plot": "1", "source": "manual", "status": "accepted"}
    contracts.check_project(base | {"measurements": [good]})
    for bad in ({**good, "points": [[0, 0]]}, {**good, "conditionId": "nope"}, {**good, "floor": "XX"},
                {**good, "status": "done"}, {**good, "points": [[0, 0], [1, float("nan")]]}, {k: v for k, v in good.items() if k != "plot"}):
        with pytest.raises(contracts.ContractError):
            contracts.check_project(base | {"measurements": [bad]})
    with pytest.raises(contracts.ContractError):
        contracts.check_project(base | {"measurements": [good, good]})


def test_layout_contract_needs_a_mirrored_pair():
    plan = SimpleNamespace(floor="GF", title="GROUND FLOOR PLAN", axis_score=0.3)
    with pytest.raises(contracts.ContractError, match="mirrored pairs"):
        contracts.check_layout([plan])
    with pytest.raises(contracts.ContractError):
        contracts.check_layout([])
