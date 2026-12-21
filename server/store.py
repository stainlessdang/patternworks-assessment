"""Where the server keeps projects: a folder on disk, or a private Vercel Blob store.

Both stores hold, per project slug, the drawing (written once) and the project JSON (rewritten on
every save), plus the state of the agent's current run. `from_env()` picks one; see
server/README.md for the settings."""
from __future__ import annotations

import contextlib
import functools
import json
import os
import secrets
import shutil
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path


class StoreNotSetUp(RuntimeError):
    """The store cannot be reached with the settings it has; the server answers 503 with this text."""


class Store:
    kind = "?"

    def listing(self) -> list[tuple[str, str | None, float]]:
        """(slug, project JSON or None when unreadable, last saved as epoch seconds) per project."""
        raise NotImplementedError

    def exists(self, slug: str) -> bool:
        raise NotImplementedError

    def create(self, slug: str, pdf: bytes, project: str) -> None:
        """Raise FileExistsError when the slug is taken."""
        raise NotImplementedError

    def read(self, slug: str) -> str:
        raise NotImplementedError

    def write(self, slug: str, project: str) -> None:
        raise NotImplementedError

    def delete(self, slug: str) -> None:
        raise NotImplementedError

    def drawing_chunks(self, slug: str) -> Iterator[bytes]:
        raise NotImplementedError

    def drawing_path(self, slug: str) -> contextlib.AbstractContextManager[Path]:
        """A local path to the drawing, for the agent."""
        raise NotImplementedError

    def job_get(self, slug: str) -> dict | None:
        raise NotImplementedError

    def job_put(self, slug: str, job: dict) -> None:
        raise NotImplementedError


class DiskStore(Store):
    """<root>/<slug>/drawing.pdf and project.json. Agent runs live in this process's memory."""
    kind = "disk"

    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._jobs: dict[str, dict] = {}

    def listing(self):
        out = []
        for d in self.root.iterdir():
            pj = d / "project.json"
            if not pj.exists():
                continue
            try:
                text = pj.read_text(encoding="utf-8")
            except OSError:
                text = None
            out.append((d.name, text, pj.stat().st_mtime))
        return out

    def exists(self, slug):
        return (self.root / slug).is_dir()

    def create(self, slug, pdf, project):
        d = self.root / slug
        d.mkdir(parents=True, exist_ok=False)
        (d / "drawing.pdf").write_bytes(pdf)
        (d / "project.json").write_text(project, encoding="utf-8")

    def read(self, slug):
        return (self.root / slug / "project.json").read_text(encoding="utf-8")

    def write(self, slug, project):
        p = self.root / slug / "project.json"
        tmp = p.with_suffix(".tmp")
        tmp.write_text(project, encoding="utf-8")
        for attempt in range(5):  # Windows refuses to replace a file another request has open
            try:
                tmp.replace(p)
                return
            except PermissionError:
                time.sleep(0.05 * (attempt + 1))
        tmp.replace(p)

    def delete(self, slug):
        shutil.rmtree(self.root / slug)

    def drawing_chunks(self, slug):
        with open(self.root / slug / "drawing.pdf", "rb") as f:
            while chunk := f.read(1 << 16):
                yield chunk

    @contextlib.contextmanager
    def drawing_path(self, slug):
        yield self.root / slug / "drawing.pdf"

    def job_get(self, slug):
        return self._jobs.get(slug)

    def job_put(self, slug, job):
        self._jobs[slug] = job


def _guarded(cls):
    """Turn the Blob SDK's missing-credentials and wrong-store errors into StoreNotSetUp."""
    def wrap(fn):
        @functools.wraps(fn)
        def inner(self, *a, **kw):
            try:
                return fn(self, *a, **kw)
            except (self.b.BlobCredentialsError, self.b.BlobStoreNotFoundError, self.b.BlobAccessError) as e:
                raise StoreNotSetUp(
                    "Project storage is not set up: connect a private Vercel Blob store to this project, "
                    f"then redeploy ({type(e).__name__}: {e})") from e
        return inner
    for name in ("listing", "exists", "create", "read", "write", "delete", "job_get", "job_put"):
        setattr(cls, name, wrap(getattr(cls, name)))
    return cls


@_guarded
class BlobStore(Store):
    """A private Vercel Blob store, for hosts with no lasting disk.

    projects/<slug>/drawing.pdf is written once. The project and the run state are written as new
    versions, projects/<slug>/project/<stamp>.json and .../job/<stamp>.json, and read back as the
    newest: a blob overwritten in place can be served stale for up to a minute, a new one cannot."""
    kind = "blob"
    KEEP = 3  # older versions are deleted; a few stay so a reader that listed one can still fetch it

    def __init__(self, prefix: str = "projects/", blob=None):
        if blob is None:
            from vercel.blob import sync as blob
        self.b = blob
        self.prefix = prefix

    def _p(self, slug: str, rest: str = "") -> str:
        return f"{self.prefix}{slug}/{rest}"

    @staticmethod
    def _stamp() -> str:
        return f"{time.time_ns() // 1_000_000:015d}-{secrets.token_hex(3)}"

    @staticmethod
    def _stamp_time(pathname: str) -> float:
        try:
            return int(pathname.rsplit("/", 1)[-1].split("-", 1)[0]) / 1000
        except ValueError:
            return 0.0

    def _versions(self, slug: str, kind: str) -> list:
        return sorted(self.b.query_blobs(prefix=self._p(slug, f"{kind}/")), key=lambda x: x.pathname)

    def _newest(self, versions: list) -> str | None:
        for v in reversed(versions):
            try:
                return self.b.get_blob(v.pathname, access="private").body.decode("utf-8")
            except self.b.BlobNotFoundError:
                continue  # deleted by a newer write since the listing
        return None

    def _put_version(self, slug: str, kind: str, text: str) -> None:
        self.b.put_blob(self._p(slug, f"{kind}/{self._stamp()}.json"), text.encode("utf-8"),
                        access="private", content_type="application/json")
        old = self._versions(slug, kind)[:-self.KEEP]
        if old:
            self.b.delete_blob([v.pathname for v in old])

    def listing(self):
        newest: dict[str, object] = {}
        for item in self.b.query_blobs(prefix=self.prefix):
            parts = item.pathname[len(self.prefix):].split("/")
            if len(parts) == 3 and parts[1] == "project":
                slug = parts[0]
                if slug not in newest or item.pathname > newest[slug].pathname:
                    newest[slug] = item
        out = []
        for slug, item in newest.items():
            try:
                text = self.b.get_blob(item.pathname, access="private").body.decode("utf-8")
            except self.b.BlobError:
                text = None
            out.append((slug, text, self._stamp_time(item.pathname)))
        return out

    def exists(self, slug):
        return next(iter(self.b.query_blobs(prefix=self._p(slug), page_size=1)), None) is not None

    def create(self, slug, pdf, project):
        if self.exists(slug):
            raise FileExistsError(slug)
        self.b.put_blob(self._p(slug, "drawing.pdf"), pdf, access="private", content_type="application/pdf")
        self._put_version(slug, "project", project)

    def read(self, slug):
        text = self._newest(self._versions(slug, "project"))
        if text is None:
            raise FileNotFoundError(slug)
        return text

    def write(self, slug, project):
        self._put_version(slug, "project", project)

    def delete(self, slug):
        paths = [x.pathname for x in self.b.query_blobs(prefix=self._p(slug))]
        for i in range(0, len(paths), 1000):
            self.b.delete_blob(paths[i:i + 1000])

    def drawing_chunks(self, slug):
        with self.b.stream_blob(self._p(slug, "drawing.pdf"), access="private") as d:
            yield from d

    @contextlib.contextmanager
    def drawing_path(self, slug):
        with tempfile.TemporaryDirectory(prefix="takeoff-") as tmp:
            p = Path(tmp) / "drawing.pdf"
            p.write_bytes(self.b.get_blob(self._p(slug, "drawing.pdf"), access="private").body)
            yield p

    def job_get(self, slug):
        text = self._newest(self._versions(slug, "job"))
        return json.loads(text) if text else None

    def job_put(self, slug, job):
        self._put_version(slug, "job", json.dumps(job))


def on_vercel() -> bool:
    return bool(os.environ.get("VERCEL"))


def from_env(default_root: Path) -> Store:
    """TAKEOFF_STORE=disk|blob; by default blob on Vercel and disk everywhere else."""
    kind = os.environ.get("TAKEOFF_STORE") or ("blob" if on_vercel() else "disk")
    if kind == "blob":
        return BlobStore()
    if kind == "disk":
        return DiskStore(Path(os.environ.get("TAKEOFF_DATA") or default_root))
    raise ValueError(f"TAKEOFF_STORE must be disk or blob, not {kind!r}")
