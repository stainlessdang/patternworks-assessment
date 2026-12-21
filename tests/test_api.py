"""The server end to end: upload, run the agent, review, save, re-run, with a temp data folder
and the model review off."""
from __future__ import annotations

import importlib
import json

import pytest
from fastapi.testclient import TestClient

from conftest import rel_errors

pytestmark = pytest.mark.slow


@pytest.fixture()
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("TAKEOFF_DATA", str(tmp_path / "projects"))
    monkeypatch.setenv("TAKEOFF_REVIEW", "off")
    for k in ("VERCEL", "TAKEOFF_STORE", "TAKEOFF_INLINE_AGENT", "TAKEOFF_MAX_UPLOAD_MB"):
        monkeypatch.delenv(k, raising=False)
    import server.app as appmod
    appmod = importlib.reload(appmod)
    return TestClient(appmod.app), appmod


def upload(client, path, name="House A"):
    with open(path, "rb") as f:
        r = client.post("/api/projects", data={"name": name}, files={"drawing": ("d.pdf", f, "application/pdf")})
    assert r.status_code == 200, r.text
    return r.json()["slug"]


def test_upload_run_review_save_rerun(api, make_synth):
    client, _ = api
    path, s = make_synth(9)
    slug = upload(client, path)
    assert client.get("/api/projects").json()[0]["slug"] == slug
    st = client.post(f"/api/projects/{slug}/agent", params={"wait": True}).json()
    assert st["stage"] == "done", st
    p = client.get(f"/api/projects/{slug}").json()
    assert max(abs(e) for e in rel_errors(p, s.truth).values()) < 0.005
    assert [t["stage"] for t in p["agent"]["trace"]][-1] == "finalize"

    # the estimator accepts one item, edits another, deletes a third and draws their own
    ms = p["measurements"]
    ms[0]["status"] = "accepted"
    ms[1]["status"] = "edited"
    ms[1]["points"] = [[x + 30, y] for x, y in ms[1]["points"]]
    gone = ms.pop(2)
    p["dismissed"].append(gone["agentKey"])
    ms.append({"id": "u1", "conditionId": "partitions", "floor": "GF", "plot": "1", "kind": "polyline",
               "points": [[10, 10], [60, 10]], "source": "manual", "status": "accepted"})
    assert client.put(f"/api/projects/{slug}", json=p).status_code == 200

    client.post(f"/api/projects/{slug}/agent", params={"wait": True})
    q = client.get(f"/api/projects/{slug}").json()
    by_key = {m.get("agentKey"): m for m in q["measurements"]}
    assert by_key[ms[0]["agentKey"]]["status"] == "accepted"
    assert by_key[ms[1]["agentKey"]]["points"] == ms[1]["points"]
    assert gone["agentKey"] not in by_key
    assert any(m["id"] == "u1" for m in q["measurements"])
    assert len(q["measurements"]) == len(ms)


def test_save_is_validated(api, make_synth):
    client, _ = api
    slug = upload(client, make_synth(9)[0])
    p = client.get(f"/api/projects/{slug}").json()
    assert client.put(f"/api/projects/{slug}", json={**p, "schema": "x"}).status_code == 422
    bad = {**p, "measurements": [{"id": "x", "conditionId": "nope", "kind": "polyline", "points": [[0, 0], [1, 1]],
                                  "floor": "GF", "plot": "1", "source": "manual", "status": "accepted"}]}
    assert client.put(f"/api/projects/{slug}", json=bad).status_code == 422


def test_bad_uploads_and_paths(api, tmp_path):
    client, appmod = api
    junk = tmp_path / "junk.pdf"
    junk.write_bytes(b"not a pdf")
    with open(junk, "rb") as f:
        assert client.post("/api/projects", data={"name": "x"}, files={"drawing": ("x.pdf", f)}).status_code == 400
    assert client.get("/api/projects/..%2Fetc").status_code == 404
    assert client.get("/api/projects/nope").status_code == 404


def test_damaged_project_does_not_break_the_list(api, make_synth):
    client, appmod = api
    slug = upload(client, make_synth(9)[0])
    (appmod.STORE.root / slug / "project.json").write_text("{oops", encoding="utf-8")
    lst = client.get("/api/projects").json()
    assert lst[0]["damaged"] is True


def test_agent_failure_is_reported(api, tmp_path):
    import pymupdf
    client, _ = api
    doc = pymupdf.open()
    doc.new_page().insert_text((50, 50), "blank")
    doc.save(tmp_path / "blank.pdf")
    slug = upload(client, tmp_path / "blank.pdf")
    st = client.post(f"/api/projects/{slug}/agent", params={"wait": True}).json()
    assert st["stage"] == "failed" and "reading the drawing" in st["error"]
    assert client.get(f"/api/projects/{slug}").json()["agent"] is None


def test_export_reads_back_as_a_reference_sheet(api, make_synth, tmp_path):
    from takeoff_agent.compare import read_reference
    client, _ = api
    path, s = make_synth(9)
    slug = upload(client, path)
    client.post(f"/api/projects/{slug}/agent", params={"wait": True})
    r = client.get(f"/api/projects/{slug}/export.xlsx", params={"plot": "1"})
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    (tmp_path / "x.xlsx").write_bytes(r.content)
    back = read_reference(str(tmp_path / "x.xlsx"))
    assert set(back) == set(s.truth)
    for c, t in s.truth.items():
        assert back[c]["total"] == pytest.approx(t["total"], rel=0.005, abs=0.01)


def test_app_page_is_not_cached(api):
    client, appmod = api
    if not appmod.WEB.exists():
        pytest.skip("web app not built")
    assert client.get("/").headers.get("cache-control") == "no-cache"


def test_xlsx_export_can_total_both_plots(api, make_synth):
    client, _ = api
    from takeoff_agent.compare import read_reference
    import io, tempfile, os
    path, _s = make_synth(2)
    with open(path, "rb") as f:
        slug = client.post("/api/projects", data={"name": "Pair"}, files={"drawing": ("d.pdf", f, "application/pdf")}).json()["slug"]
    client.post(f"/api/projects/{slug}/agent", params={"wait": True, "review": False})
    one, both = client.get(f"/api/projects/{slug}/export.xlsx", params={"plot": "1"}), client.get(f"/api/projects/{slug}/export.xlsx", params={"plot": "1,2"})
    assert "plots 1+2" in both.headers["content-disposition"]
    def totals(resp):
        fd, tmp = tempfile.mkstemp(suffix=".xlsx"); os.close(fd)
        open(tmp, "wb").write(resp.content)
        return {k: v["total"] for k, v in read_reference(tmp).items()}
    t1, t2 = totals(one), totals(both)
    assert all(abs(t2[k] - 2 * t1[k]) < 0.05 for k in t1)   # a mirrored pair is twice one plot
