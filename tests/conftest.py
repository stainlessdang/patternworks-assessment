"""Shared fixtures. Synthetic drawings are generated per session into a temp folder, so the
tests never need the client's drawings; the Sample A tests skip when pack/ is absent."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))

from takeoff_agent.synth import Variant, make_drawing  # noqa: E402

PACK = ROOT / "pack"
SAMPLE_A = PACK / "02 Drawing - Sample A.pdf"
SAMPLE_A_REF = PACK / "04 Reference quantities - Sample A.xlsx"


@pytest.fixture(scope="session")
def synth_dir(tmp_path_factory) -> Path:
    return tmp_path_factory.mktemp("synth")


@pytest.fixture(scope="session")
def make_synth(synth_dir):
    cache = {}

    def make(seed: int = 0, **variant):
        key = (seed, tuple(sorted(variant.items())))
        if key not in cache:
            name = f"s{seed}-" + "-".join(f"{k}{v}" for k, v in sorted(variant.items())).replace(" ", "").replace("(", "").replace(")", "").replace(",", "_").replace("'", "")
            path = synth_dir / f"{name}.pdf"
            s = make_drawing(str(path), seed, variant=Variant(**variant))
            cache[key] = (path, s)
        return cache[key]
    return make


@pytest.fixture(scope="session")
def synth_run(make_synth):
    """Pipeline result for a synthetic drawing (no model review), cached per session."""
    from takeoff_agent.pipeline import run
    cache = {}

    def get(seed: int = 0, **variant):
        key = (seed, tuple(sorted(variant.items())))
        if key not in cache:
            path, s = make_synth(seed, **variant)
            cache[key] = (run(path, now="2026-01-01T00:00:00"), s)
        return cache[key]
    return get


def rel_errors(project: dict, truth: dict, plot: str = "1") -> dict[str, float]:
    from takeoff_agent.quantities import summary
    q = summary(project, plot)
    return {c: q.get(c, {}).get("total", 0.0) / t["total"] - 1 for c, t in truth.items()}


requires_sample_a = pytest.mark.skipif(not SAMPLE_A.exists(), reason="client pack not present")
