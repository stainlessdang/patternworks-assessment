"""Command line.

    python -m takeoff_agent run DRAWING.pdf [--name NAME] [--projects DIR] [--reference REF.xlsx]
                                            [--review off|replay|live|record] [--exclude-doors]
    python -m takeoff_agent compare PROJECT.json REFERENCE.xlsx
    python -m takeoff_agent eval [--suite synth,variants,sample-a,review] [--review replay|live|record] [--k 1]
                                 [--update-baseline]
    python -m takeoff_agent synth OUT.pdf [--seed N]
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import time
from pathlib import Path

from .compare import read_reference, results_table
from .rules import Rules


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "drawing"


def default_review_mode() -> str:
    from .review import has_credentials
    return "live" if has_credentials() else "off"


def cmd_run(a) -> int:
    from .pipeline import StageFailed, run
    from .review import ReviewConfig
    t0 = time.time()
    rules = Rules(partitions_through_doors=not a.exclude_doors)
    src = Path(a.drawing)
    name = a.name or src.stem
    out_dir = Path(a.projects) / slug(name)
    out_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, out_dir / "drawing.pdf")
    mode = a.review or default_review_mode()
    print(f"Measuring {src.name} (model review: {mode}) ...", flush=True)
    try:
        res = run(out_dir / "drawing.pdf", rules, name=name, review=ReviewConfig(mode=mode),
                  on_stage=lambda s: print(f"  - {s}", flush=True))
    except StageFailed as e:
        print(f"\nThe agent stopped at the '{e.stage}' stage: {e.message}", file=sys.stderr)
        return 2
    project = res.project
    (out_dir / "project.json").write_text(json.dumps(project, indent=1), encoding="utf-8")
    print("\nStages:")
    for t in res.trace:
        print(f"  {t.stage:<9} {t.status:<7} {t.ms:>8.0f} ms  {json.dumps(t.summary)[:110]}")
    print("\nSelf-checks:")
    for c in project["agent"]["checks"]:
        print(f"  [{c['status'].upper():4}] {c['name']}: {c['detail']}")
    if project["agent"]["flags"]:
        print("\nFor the estimator to check:")
        for f in project["agent"]["flags"]:
            print(f"  [{f['severity']}] ({f.get('source', 'agent')}) {f['message']}")
    ref = read_reference(a.reference) if a.reference else None
    print("\n" + results_table(project, ref))
    print(f"\nFingerprint {res.fingerprint}. Wrote {out_dir / 'project.json'} in {time.time() - t0:.1f}s")
    return 0


def cmd_compare(a) -> int:
    project = json.loads(Path(a.project).read_text(encoding="utf-8"))
    print(results_table(project, read_reference(a.reference)))
    return 0


def cmd_eval(a) -> int:
    from .evaluate import main as eval_main
    return eval_main(a)


def cmd_synth(a) -> int:
    from .synth import describe, make_drawing
    s = make_drawing(a.out, a.seed)
    print(json.dumps(describe(s)["truth"], indent=1))
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="takeoff_agent")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="measure a drawing and write a project for the app")
    r.add_argument("drawing")
    r.add_argument("--name")
    r.add_argument("--projects", default="../data/projects")
    r.add_argument("--reference", help="estimator's reference quantities (.xlsx) to compare against")
    r.add_argument("--exclude-doors", action="store_true", help="report partitions without door openings")
    r.add_argument("--review", choices=["off", "replay", "live", "record"],
                   help="Claude review: default live when credentials exist, else off")
    r.set_defaults(fn=cmd_run)
    c = sub.add_parser("compare", help="results table for a project against a reference sheet")
    c.add_argument("project")
    c.add_argument("reference")
    c.set_defaults(fn=cmd_compare)
    e = sub.add_parser("eval", help="accuracy, robustness, determinism and review evaluation")
    e.add_argument("--suite", default="synth,variants,sample-a,review", help="comma list of: synth, variants, sample-a, review")
    e.add_argument("--seeds", type=int, default=20, help="synthetic layouts to generate")
    e.add_argument("--review", choices=["replay", "live", "record"], default="replay",
                   help="review suite: replay recorded answers (default), live (record what is missing) or record (re-ask)")
    e.add_argument("--k", type=int, default=3, help="review suite: trials per case, for pass^k")
    e.add_argument("--out", default="../results/eval")
    e.add_argument("--update-baseline", action="store_true")
    e.set_defaults(fn=cmd_eval)
    s = sub.add_parser("synth", help="write a synthetic drawing and print its true quantities")
    s.add_argument("out")
    s.add_argument("--seed", type=int, default=0)
    s.set_defaults(fn=cmd_synth)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
