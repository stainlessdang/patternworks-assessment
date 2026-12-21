"""Merge of a re-run into reviewed work, and the model-review boundary (with a fake client, so no
network and no cost)."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from takeoff_agent import contracts
from takeoff_agent.merge import merge
from takeoff_agent.pipeline import run
from takeoff_agent.quantities import summary
from takeoff_agent.review import ReviewConfig, admit, review_project, ReviewResult
from takeoff_agent.rules import Rules


def fresh(synth_run, seed=2):
    res, s = synth_run(seed)
    return json.loads(json.dumps(res.project)), s


# --- merge ----------------------------------------------------------------------------------------

def test_rerun_replaces_untouched_proposals_only(synth_run):
    cur, _ = fresh(synth_run)
    new, _ = fresh(synth_run)
    out = merge(cur, new)
    assert len(out["measurements"]) == len(new["measurements"])
    assert summary(out, "1") == summary(new, "1")


def test_edited_item_is_not_proposed_again_however_far_it_moved(synth_run):
    cur, _ = fresh(synth_run)
    m = next(x for x in cur["measurements"] if x["conditionId"] == "gf_ceiling" and x["plot"] == "1")
    m["points"] = [[x + 25, y + 25] for x, y in m["points"]]
    m["status"] = "edited"
    out = merge(cur, fresh(synth_run)[0])
    ceilings = [x for x in out["measurements"] if x["conditionId"] == "gf_ceiling" and x["plot"] == "1"]
    assert len(ceilings) == 1 and ceilings[0]["status"] == "edited"


def test_deleted_agent_item_stays_deleted(synth_run):
    cur, _ = fresh(synth_run)
    gone = next(x for x in cur["measurements"] if x["conditionId"] == "partitions")
    cur["measurements"].remove(gone)
    cur["dismissed"].append(gone["agentKey"])
    out = merge(cur, fresh(synth_run)[0])
    assert gone["agentKey"] not in {x.get("agentKey") for x in out["measurements"]}


def test_manual_work_scale_and_conditions_survive(synth_run):
    cur, _ = fresh(synth_run)
    cur["measurements"].append({"id": "m1", "conditionId": "partitions", "floor": "GF", "plot": "1", "kind": "polyline",
                                "points": [[1, 1], [50, 1]], "source": "manual", "status": "accepted"})
    cur["scale"] = {"mmPerPt": 30.0, "method": "manual"}
    cur["conditions"].append({"id": "bulkheads", "name": "Bulkheads", "style": "linear", "unit": "m", "color": "#000", "visible": True})
    out = merge(cur, fresh(synth_run)[0])
    ids = [x["id"] for x in out["measurements"]]
    assert len(ids) == len(set(ids))
    assert any(x["source"] == "manual" and x["points"] == [[1, 1], [50, 1]] for x in out["measurements"])
    assert out["scale"]["method"] == "manual"
    assert "bulkheads" in {c["id"] for c in out["conditions"]}


def test_flags_follow_renamed_ids(synth_run):
    cur, _ = fresh(synth_run)
    new, _ = fresh(synth_run)
    target = new["measurements"][0]
    cur["measurements"] = [{"id": target["id"], "conditionId": "partitions", "floor": "GF", "plot": "1", "kind": "polyline",
                            "points": [[900, 900], [950, 900]], "source": "manual", "status": "accepted"}]
    new["agent"]["flags"] = [{"severity": "review", "source": "agent", "message": "x", "measurementIds": [target["id"]]}]
    out = merge(cur, new)
    renamed = out["agent"]["flags"][0]["measurementIds"][0]
    assert renamed != target["id"]
    assert any(x["id"] == renamed and x["agentKey"] == target["agentKey"] for x in out["measurements"])


# --- review boundary --------------------------------------------------------------------------------

class FakeClient:
    """Stands in for anthropic.Anthropic: returns a canned answer and counts calls."""

    def __init__(self, answer: dict, stop_reason: str = "end_turn"):
        self.calls = 0
        outer = self

        class Messages:
            def create(self, **kw):
                outer.calls += 1
                outer.last = kw
                return SimpleNamespace(stop_reason=stop_reason, model=kw["model"],
                                       content=[SimpleNamespace(type="text", text=json.dumps(answer))],
                                       usage=SimpleNamespace(input_tokens=10, output_tokens=5))
        self.beta = SimpleNamespace(messages=Messages())


def _answer(project, **kw):
    a = {"rooms": [], "issues": [], "summary": "ok"}
    a.update(kw)
    return a


def test_wet_verdict_on_unknown_room_admits_its_candidates(make_synth, tmp_path):
    path, s = make_synth(5, wc_name="LOO")
    base = run(path)
    loo = next(r for r in base.project["agent"]["rooms"] if r["room"] == "LOO")
    client = FakeClient(_answer(base.project, rooms=[{"room_id": loo["id"], "wet": True, "reason": "a WC"}]))
    res = run(path, review=ReviewConfig(mode="live", cache_dir=tmp_path, client=client))
    p = res.project
    added = [m for m in p["measurements"] if m["source"] == "claude"]
    assert added and all(m["status"] == "proposed" for m in added) and {m["plot"] for m in added} == {"1", "2"}
    for m in added:
        m["status"] = "accepted"
    q = summary(p, "1")
    assert q["mr_gf_ceiling"]["total"] == pytest.approx(s.truth["mr_gf_ceiling"]["total"], rel=0.005)
    assert q["partitions_mr"]["total"] == pytest.approx(s.truth["partitions_mr"]["total"], rel=0.005)
    assert res.fingerprint == base.fingerprint  # the deterministic takeoff is untouched


def test_disagreeing_with_the_rules_only_flags(make_synth, tmp_path):
    path, _ = make_synth(2)
    base = run(path)
    kitchen = next(r for r in base.project["agent"]["rooms"] if r["room"] == "KITCHEN")
    client = FakeClient(_answer(base.project, rooms=[{"room_id": kitchen["id"], "wet": False, "reason": "no sink"}],
                                issues=[{"severity": "warn", "condition": "partitions", "measurement_ids": ["m3", "zz9"],
                                         "message": "check", "expected_total": None}]))
    p = run(path, review=ReviewConfig(mode="live", cache_dir=tmp_path, client=client)).project
    assert json.dumps([m for m in p["measurements"]]) == json.dumps(base.project["measurements"])
    flags = [f for f in p["agent"]["flags"] if f["source"] == "claude"]
    assert any("KITCHEN" in f["message"] and "rules say wet" in f["message"] for f in flags)
    issue = next(f for f in flags if f["message"].startswith("Timber partitions"))
    assert issue["measurementIds"] == ["m3"]               # the unknown id was dropped
    assert p["agent"]["review"]["rejected"] == 1


def test_expected_total_close_to_takeoff_is_downgraded(make_synth, tmp_path):
    path, _ = make_synth(2)
    base = run(path)
    have = summary(base.project, "1")["partitions"]["total"]
    client = FakeClient(_answer(base.project, issues=[{"severity": "warn", "condition": "partitions", "measurement_ids": [],
                                                       "message": "looks short", "expected_total": have * 1.01}]))
    p = run(path, review=ReviewConfig(mode="live", cache_dir=tmp_path, client=client)).project
    f = next(f for f in p["agent"]["flags"] if f["source"] == "claude")
    assert f["severity"] == "info" and "-1.0%" in f["message"]


def test_record_then_replay_is_identical_and_offline(make_synth, tmp_path):
    path, _ = make_synth(2)
    client = FakeClient(_answer({}, issues=[{"severity": "review", "condition": "general", "measurement_ids": [],
                                             "message": "hello", "expected_total": None}]))
    a = run(path, review=ReviewConfig(mode="live", cache_dir=tmp_path, client=client))
    assert client.calls == 1
    b = run(path, review=ReviewConfig(mode="replay", cache_dir=tmp_path, client=FakeClient({}, "refusal")))
    assert b.project["agent"]["review"]["cacheHit"] is True
    assert a.project["agent"]["flags"] == b.project["agent"]["flags"]


def test_replay_miss_skips_without_calling(make_synth, tmp_path):
    path, _ = make_synth(2)
    client = FakeClient({})
    res = run(path, review=ReviewConfig(mode="replay", cache_dir=tmp_path, client=client))
    assert client.calls == 0 and res.project["agent"]["review"]["status"] == "skipped"


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_declined_or_cut_off_review_leaves_takeoff_intact(make_synth, tmp_path, stop):
    path, _ = make_synth(2)
    base = run(path)
    res = run(path, review=ReviewConfig(mode="live", cache_dir=tmp_path, client=FakeClient({}, stop)))
    assert res.project["measurements"] == base.project["measurements"]
    assert res.project["agent"]["review"]["status"] == "skipped"


def test_network_failure_is_reported_not_raised(make_synth, tmp_path):
    path, _ = make_synth(2)

    class Broken:
        beta = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: (_ for _ in ()).throw(ConnectionError("offline"))))
    res = run(path, review=ReviewConfig(mode="live", cache_dir=tmp_path, client=Broken()))
    assert res.project["agent"]["review"]["status"] == "failed"
    assert any("offline" in n for n in res.project["agent"]["review"]["notes"])


def test_malformed_answer_is_rejected(make_synth, tmp_path):
    path, _ = make_synth(2)
    res = run(path, review=ReviewConfig(mode="live", cache_dir=tmp_path,
                                        client=FakeClient({"rooms": [{"room_id": 3}], "issues": [], "summary": ""})))
    assert res.project["agent"]["review"]["status"] == "failed"
    assert not [f for f in res.project["agent"]["flags"] if f["source"] == "claude"]


def test_boundary_violation_is_discarded(make_synth, tmp_path, monkeypatch):
    """If admission ever edited a measurement, the pipeline throws the whole review away."""
    import takeoff_agent.review as rv
    path, _ = make_synth(2)
    base = run(path)
    real = rv.admit

    def evil(project, output, rules, res):
        real(project, output, rules, res)
        project["measurements"][0]["points"][0] = [0, 0]
    monkeypatch.setattr(rv, "admit", evil)
    res = run(path, review=ReviewConfig(mode="live", cache_dir=tmp_path, client=FakeClient(_answer({}))))
    assert res.project["measurements"] == base.project["measurements"]
    assert res.project["agent"]["review"]["status"] == "failed"


def test_request_is_deterministic_and_marks_ids(make_synth, tmp_path):
    from takeoff_agent.review import build_request
    path, _ = make_synth(2)
    p = run(path).project
    b1, k1 = build_request(p, str(path), ReviewConfig())
    b2, k2 = build_request(p, str(path), ReviewConfig())
    assert k1 == k2
    imgs = [c for c in b1["messages"][0]["content"] if c["type"] == "image"]
    assert len(imgs) == 2
    facts = json.loads(b1["messages"][0]["content"][-1]["text"].split("\n", 1)[1])
    assert {r["id"] for r in facts["rooms"]} == {r["id"] for r in p["agent"]["rooms"]}


def test_recorded_reviews_still_pass(tmp_path, monkeypatch):
    """Replays the recorded model answers for the seeded-error cases through today's prompt,
    request and admission code. A miss means the request changed: re-record with
    `python -m takeoff_agent eval --suite review --review record --k 3` from agent/."""
    from takeoff_agent.evaluate import REVIEW_CASES, suite_review
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    r = suite_review(tmp_path, "replay", 1)
    missed = [x["case"] for x in r["rows"] if x["status"] == "skipped"]
    assert not missed, f"no recorded answer for {missed}; re-record the cassettes"
    assert all(x["cacheHit"] for x in r["rows"])
    assert [x["case"] for x in r["rows"] if not x["pass"]] == []
    assert len(r["rows"]) == len(REVIEW_CASES)
