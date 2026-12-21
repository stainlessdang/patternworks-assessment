"""The Blob store against an in-memory stand-in for Vercel Blob, and the server run the way it runs on
Vercel: Blob storage, the agent inside the request, a run cut off by the host."""
from __future__ import annotations

import importlib
import json
import time
from dataclasses import dataclass
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from server.store import BlobStore, StoreNotSetUp


class BlobError(Exception):
    pass


class BlobNotFoundError(BlobError):
    pass


class BlobCredentialsError(BlobError):
    pass


class BlobStoreNotFoundError(BlobError):
    pass


class BlobAccessError(BlobError):
    pass


@dataclass
class Item:
    pathname: str
    url: str
    size: int


class FakeBlob:
    """The parts of vercel.blob.sync the store uses, with its rules: no overwrite unless asked,
    private access only, missing blobs raise."""
    BlobError, BlobNotFoundError, BlobCredentialsError = BlobError, BlobNotFoundError, BlobCredentialsError
    BlobStoreNotFoundError, BlobAccessError = BlobStoreNotFoundError, BlobAccessError

    def __init__(self):
        self.data: dict[str, bytes] = {}
        self.puts = 0

    def put_blob(self, pathname, body, *, access, content_type=None, allow_overwrite=False, **_):
        assert access == "private"
        if pathname in self.data and not allow_overwrite:
            raise BlobError(f"{pathname} exists")
        self.data[pathname] = bytes(body)
        self.puts += 1

    def get_blob(self, pathname, *, access):
        assert access == "private"
        if pathname not in self.data:
            raise BlobNotFoundError(pathname)
        return SimpleNamespace(body=self.data[pathname])

    def query_blobs(self, *, prefix=None, page_size=None, cursor=None):
        for k in sorted(self.data):
            if k.startswith(prefix or ""):
                yield Item(k, "https://blob.example/" + k, len(self.data[k]))

    def delete_blob(self, target):
        for t in [target] if isinstance(target, str) else target:
            self.data.pop(t, None)

    def stream_blob(self, pathname, *, access):
        body = self.get_blob(pathname, access=access).body
        import contextlib

        @contextlib.contextmanager
        def cm():
            yield iter([body[i:i + 4] for i in range(0, len(body), 4)])
        return cm()


@pytest.fixture()
def fake():
    return FakeBlob()


def test_blob_store_round_trip(fake):
    st = BlobStore(blob=fake)
    st.create("house-a", b"%PDF-1", json.dumps({"name": "House A", "n": 0}))
    assert st.exists("house-a") and not st.exists("house")
    with pytest.raises(FileExistsError):
        st.create("house-a", b"%PDF-2", "{}")
    for n in range(1, 6):
        st.write("house-a", json.dumps({"name": "House A", "n": n}))
        time.sleep(0.002)
    assert json.loads(st.read("house-a"))["n"] == 5
    versions = [k for k in fake.data if k.startswith("projects/house-a/project/")]
    assert len(versions) == BlobStore.KEEP, "old versions are pruned"
    assert b"".join(st.drawing_chunks("house-a")) == b"%PDF-1"
    with st.drawing_path("house-a") as p:
        assert p.read_bytes() == b"%PDF-1"
    [(slug, text, updated)] = st.listing()
    assert slug == "house-a" and json.loads(text)["n"] == 5 and abs(updated - time.time()) < 60
    st.delete("house-a")
    assert not fake.data and not st.exists("house-a")


def test_blob_store_reads_the_next_newest_when_the_newest_vanished(fake):
    st = BlobStore(blob=fake)
    st.create("h", b"%PDF", json.dumps({"n": 0}))
    time.sleep(0.002)
    st.write("h", json.dumps({"n": 1}))
    newest = max(k for k in fake.data if "/project/" in k)
    versions = st._versions("h", "project")
    fake.data.pop(newest)  # deleted between the listing and the read
    assert json.loads(st._newest(versions))["n"] == 0


def test_blob_store_jobs(fake):
    st = BlobStore(blob=fake)
    assert st.job_get("h") is None
    st.job_put("h", {"running": True, "stage": "queued"})
    time.sleep(0.002)
    st.job_put("h", {"running": False, "stage": "done"})
    assert st.job_get("h")["stage"] == "done"


def test_missing_blob_credentials_say_what_to_do(fake):
    def no_creds(**_):
        raise BlobCredentialsError("no token")
        yield
    fake.query_blobs = no_creds
    with pytest.raises(StoreNotSetUp, match="connect a private Vercel Blob store"):
        BlobStore(blob=fake).exists("h")


@pytest.fixture()
def vercel_api(tmp_path, monkeypatch, fake):
    """The server as configured on Vercel, with the fake Blob store in place of the real one."""
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("TAKEOFF_REVIEW", "off")
    for k in ("TAKEOFF_STORE", "TAKEOFF_INLINE_AGENT", "TAKEOFF_MAX_UPLOAD_MB", "TAKEOFF_LLM_CACHE"):
        monkeypatch.delenv(k, raising=False)
    import server.app as appmod
    appmod = importlib.reload(appmod)
    assert appmod.STORE.kind == "blob" and appmod.INLINE and appmod.MAX_UPLOAD_MB == 4.5
    appmod.STORE = BlobStore(blob=fake)
    yield TestClient(appmod.app), appmod
    monkeypatch.delenv("VERCEL")
    importlib.reload(appmod)


@pytest.mark.slow
def test_vercel_flow_runs_the_agent_inside_the_request(vercel_api, make_synth):
    client, appmod = vercel_api
    path, _ = make_synth(9)
    with open(path, "rb") as f:
        slug = client.post("/api/projects", data={"name": "House A"},
                           files={"drawing": ("d.pdf", f, "application/pdf")}).json()["slug"]
    job = client.post(f"/api/projects/{slug}/agent").json()  # no wait=true: it is inline
    assert job["stage"] == "done", job
    assert client.get(f"/api/projects/{slug}/agent").json()["stage"] == "done"
    p = client.get(f"/api/projects/{slug}").json()
    assert p["measurements"] and p["agent"]
    p["measurements"][0]["status"] = "accepted"
    assert client.put(f"/api/projects/{slug}", json=p).status_code == 200
    assert client.get(f"/api/projects/{slug}").json()["measurements"][0]["status"] == "accepted"
    r = client.get(f"/api/projects/{slug}/drawing.pdf")
    assert r.content == path.read_bytes() and "no-store" in r.headers["cache-control"]
    assert client.get("/api/projects").json()[0]["slug"] == slug
    assert client.get("/api/health").json()["store"] == "blob"
    assert client.delete(f"/api/projects/{slug}").status_code == 200
    assert client.get(f"/api/projects/{slug}").status_code == 404


def test_a_run_the_host_cut_off_is_reported_and_does_not_lock_the_project(vercel_api, fake):
    client, appmod = vercel_api
    appmod.STORE.create("h", b"%PDF", json.dumps({"name": "h"}))
    appmod.STORE.job_put("h", {"running": True, "stage": "measure", "started": time.time() - 3600})
    job = client.get("/api/projects/h/agent").json()
    assert job["running"] is False and "cut off" in job["error"]


def test_upload_limit_follows_the_host(vercel_api, tmp_path):
    client, _ = vercel_api
    assert client.get("/api/health").json()["maxUploadMb"] == 4.5
    big = tmp_path / "big.pdf"
    big.write_bytes(b"%PDF-1.4\n" + b"0" * (5 * 1024 * 1024))
    with open(big, "rb") as f:
        r = client.post("/api/projects", data={"name": "big"}, files={"drawing": ("big.pdf", f)})
    assert r.status_code == 413 and "4.5 MB" in r.json()["detail"]


def test_storage_not_set_up_is_a_clear_503(vercel_api, fake):
    client, appmod = vercel_api

    def no_creds(**_):
        raise BlobCredentialsError("no token")
        yield
    fake.query_blobs = no_creds
    r = client.get("/api/projects")
    assert r.status_code == 503 and "Vercel Blob" in r.json()["detail"]
