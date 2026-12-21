"""Check the docs against the repository. Run from anywhere: python scripts/check_docs.py

Fails (exit 1) when:
- a relative link in a markdown file points at a file or heading that does not exist;
- a path or file name in backticks (`agent/README.md`, `review.py`) does not exist;
- a command-line flag in a code span or block is not one the CLI, a script in scripts/ or a known tool takes;
- an npm script the docs run is missing from web/package.json;
- the conditions table in docs/measuring-rules.md names a different set from rules.CONDITIONS.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {"node_modules", ".git", "pack", "data", "scratch", ".pytest_cache", "test-results", "playwright-report", "dist"}
IGNORED_TOP = {"pack", "data", "scratch"}          # named in docs on purpose, never present in the repository
EXTERNAL_FLAGS = {"--prefix", "--port", "--host", "--strictPort", "--no-browser", "--profile", "--soft", "--prod"}
CODE_DIRS = ["agent/takeoff_agent", "server", "scripts", "tests", "web/src", "web/e2e", "web", "agent", "."]


def md_files() -> list[Path]:
    return sorted(p for p in ROOT.rglob("*.md") if not (set(p.relative_to(ROOT).parts) & SKIP_DIRS))


def slug(heading: str) -> str:
    s = heading.strip().lower()
    s = re.sub(r"[^\w\- ]", "", s)
    return s.replace(" ", "-")


def headings(p: Path) -> set[str]:
    return {slug(m.group(1)) for m in re.finditer(r"^#+\s+(.*)$", p.read_text(encoding="utf-8"), re.M)}


def strip_code_blocks(text: str) -> str:
    return re.sub(r"```.*?```", "", text, flags=re.S)


def check_links(p: Path, text: str, errs: list[str]) -> None:
    for m in re.finditer(r"\[[^\]]*\]\(([^)\s]+)\)", strip_code_blocks(text)):
        target = m.group(1)
        if re.match(r"^[a-z]+:", target) or target.startswith("#") and not target[1:]:
            continue
        path, _, anchor = target.partition("#")
        dest = (p.parent / path).resolve() if path else p
        if path and not dest.exists():
            errs.append(f"{p.relative_to(ROOT)}: link to missing {target}")
        elif anchor and dest.suffix == ".md" and anchor not in headings(dest):
            errs.append(f"{p.relative_to(ROOT)}: link to missing heading {target}")


def exists_somewhere(name: str, p: Path) -> bool:
    candidates = [ROOT / name, p.parent / name] + [ROOT / d / name for d in CODE_DIRS]
    return any(c.exists() for c in candidates)


def check_paths(p: Path, text: str, errs: list[str]) -> None:
    for m in re.finditer(r"`([^`\n]+)`", strip_code_blocks(text)):
        tok = m.group(1).strip()
        if any(ch in tok for ch in "<>*{} =:") or tok.startswith(("-", "http", "$")):
            continue
        is_path = "/" in tok and re.search(r"\.[a-z]{2,4}$|/$", tok)
        is_file = re.fullmatch(r"[\w.-]+\.(py|ts|tsx|md|json|ini|txt|css)", tok)
        if not (is_path or is_file):
            continue
        if tok.split("/")[0] in IGNORED_TOP or tok.startswith(".env"):
            continue
        if not exists_somewhere(tok.rstrip("/"), p):
            errs.append(f"{p.relative_to(ROOT)}: `{tok}` does not exist")


def check_flags(p: Path, text: str, cli: str, errs: list[str]) -> None:
    code = " ".join(re.findall(r"```.*?```", text, flags=re.S) + re.findall(r"`[^`\n]+`", text))
    for flag in set(re.findall(r"(?<![\w-])--[a-zA-Z][\w-]*", code)):
        if flag not in EXTERNAL_FLAGS and f'"{flag}"' not in cli:
            errs.append(f"{p.relative_to(ROOT)}: flag {flag} is not taken by the CLI")


def check_npm(p: Path, text: str, scripts: dict, errs: list[str]) -> None:
    for m in re.finditer(r"npm (?:--prefix web )?run ([\w:-]+)", text):
        if m.group(1) not in scripts:
            errs.append(f"{p.relative_to(ROOT)}: npm script {m.group(1)!r} is missing from web/package.json")
    if re.search(r"npm (--prefix web )?test\b", text) and "test" not in scripts:
        errs.append(f"{p.relative_to(ROOT)}: npm test has no script")


def check_conditions(errs: list[str]) -> None:
    sys.path.insert(0, str(ROOT / "agent"))
    from takeoff_agent.rules import CONDITIONS
    doc = (ROOT / "docs" / "measuring-rules.md").read_text(encoding="utf-8")
    table = set(re.findall(r"^\|[^|]+\|\s*`(\w+)`\s*\|", doc, re.M))
    code = {c[0] for c in CONDITIONS}
    if table != code:
        errs.append(f"docs/measuring-rules.md: conditions table {sorted(table ^ code)} differ from rules.CONDITIONS")


def main() -> int:
    errs: list[str] = []
    # flags the docs may name: the agent CLI's, and the scripts' own
    cli = "\n".join(p.read_text(encoding="utf-8") for p in
                    [ROOT / "agent" / "takeoff_agent" / "__main__.py", *sorted((ROOT / "scripts").glob("*.py"))])
    scripts = json.loads((ROOT / "web" / "package.json").read_text(encoding="utf-8")).get("scripts", {})
    files = md_files()
    for p in files:
        text = p.read_text(encoding="utf-8")
        check_links(p, text, errs)
        check_paths(p, text, errs)
        check_flags(p, text, cli, errs)
        check_npm(p, text, scripts, errs)
    check_conditions(errs)
    for e in errs:
        print(e)
    print(f"check_docs: {len(files)} files, {len(errs)} problem(s)")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
