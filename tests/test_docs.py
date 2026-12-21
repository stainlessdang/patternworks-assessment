"""The docs check passes on the repository, and catches each kind of problem it claims to."""
from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_docs", ROOT / "scripts" / "check_docs.py")
cd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cd)


def test_docs_are_congruent():
    assert cd.main() == 0


def test_check_catches_problems(tmp_path):
    doc = ROOT / "docs" / "x.md"
    errs: list[str] = []
    cd.check_links(doc, "[a](missing.md) [b](README.md#no-such-heading) [ok](README.md#the-workflow)", errs)
    cd.check_paths(doc, "`agent/takeoff_agent/llm.py` `gone.py` `review.py` `data/llm-cache/`", errs)
    cd.check_flags(doc, "`python -m takeoff_agent run x --no-llm --review off`", '"--review"', errs)
    cd.check_npm(doc, "npm --prefix web run lint", {"test": ""}, errs)
    text = "\n".join(errs)
    assert "missing.md" in text and "no-such-heading" in text and "the-workflow" not in text
    assert "llm.py" in text and "gone.py" in text and "review.py" not in text and "llm-cache" not in text
    assert "--no-llm" in text and "--review" not in text
    assert "lint" in text
