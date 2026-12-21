"""The eval: how accurate, robust, repeatable and well-judged the agent is, against a baseline.

Suites
  synth      seeded synthetic house types with exact answers; each run twice (determinism)
  variants   the same houses drafted differently (split arcs, duplicate strokes, other scale, ...)
  sample-a   the client's Sample A against the estimator's reference (skipped without pack/)
  review     known errors seeded into synthetic takeoffs: does the model review catch them, and
             does it stay quiet on a clean one? Recorded answers live in eval-cassettes/ (synthetic
             drawings only), so the default replay of k=3 trials costs nothing and gives the same
             result each time. --review live records missing answers; --review record re-asks.

Writes results/eval/report.md and report.json, and exits 1 when a metric is worse than
results/eval/baseline.json (--update-baseline to accept the new numbers)."""
from __future__ import annotations

import copy
import datetime as dt
import json
import statistics
import sys
import tempfile
import threading
from pathlib import Path

from . import contracts
from .pipeline import AGENT_VERSION, StageFailed, run
from .quantities import summary
from .review import PROMPT_VERSION, ReviewConfig, ReviewResult, review_project
from .rules import CONDITIONS
from .synth import Variant, make_drawing

ROOT = Path(__file__).resolve().parents[2]
CASSETTES = ROOT / "agent" / "eval-cassettes"
NAMES = {c[0]: c[1] for c in CONDITIONS}
SYNTH_TOL = 0.005
CLIENT_TOL = 0.05
VARIANTS = {
    "split arcs": Variant(split_arcs=True), "duplicate strokes": Variant(duplicate_strokes=True),
    "split strokes": Variant(split_strokes=True), "page offset": Variant(offset=(37.3, 21.9)),
    "1:50": Variant(scale_ratio=50), "first floor drawn first": Variant(floor_order=("FF", "GF")),
    "no title scale": Variant(title_scale=False), "no dimensions": Variant(dimensions=False),
    "walls filled": Variant(wall_fill=True), "no door swings": Variant(door_swings=False),
    "thin wall lines": Variant(wall_width=0.36),
}
VARIANT_SEEDS = (3, 11)


def _errors(project, truth, plot="1"):
    q = summary(project, plot)
    return {c: q.get(c, {}).get("total", 0.0) / t["total"] - 1 for c, t in truth.items()}


def _run_synth(tmp: Path, seed: int, variant: Variant | None = None, tag: str = "") -> dict:
    path = tmp / f"s{seed}{tag}.pdf"
    s = make_drawing(str(path), seed, variant=variant or Variant())
    try:
        a = run(path)
    except StageFailed as e:
        return {"seed": seed, "variant": tag, "error": f"{e.stage}: {e.message}", "maxErr": 1.0, "errors": {}, "checksFailed": 1}
    errs = {**_errors(a.project, s.truth), **{f"{c}@2": e for c, e in _errors(a.project, s.truth, "2").items()}}
    out = {"seed": seed, "variant": tag, "errors": errs, "maxErr": max(abs(e) for e in errs.values()),
           "checksFailed": sum(c["status"] == "fail" for c in a.project["agent"]["checks"]),
           "checksWarn": sum(c["status"] == "warn" for c in a.project["agent"]["checks"]),
           "fingerprint": a.fingerprint}
    if not tag:
        out["deterministic"] = run(path).fingerprint == a.fingerprint
    return out


def suite_synth(tmp: Path, seeds: int) -> dict:
    rows = [_run_synth(tmp, s) for s in range(seeds)]
    per_cond = {c: max(abs(r["errors"].get(c, 1)) for r in rows) for c in NAMES}
    return {"rows": rows,
            "metrics": {"synth.maxErrPct": round(100 * max(r["maxErr"] for r in rows), 3),
                        "synth.meanErrPct": round(100 * statistics.mean(abs(e) for r in rows for e in r["errors"].values()), 4),
                        "synth.withinTol": sum(r["maxErr"] < SYNTH_TOL for r in rows) / len(rows),
                        "synth.checksFailed": sum(r["checksFailed"] for r in rows),
                        "synth.deterministic": all(r.get("deterministic") for r in rows)},
            "perCondition": per_cond}


def suite_variants(tmp: Path) -> dict:
    rows = []
    for seed in VARIANT_SEEDS:
        for name, v in VARIANTS.items():
            rows.append(_run_synth(tmp, seed, v, name))
    return {"rows": rows,
            "metrics": {"variants.maxErrPct": round(100 * max(r["maxErr"] for r in rows), 3),
                        "variants.withinTol": sum(r["maxErr"] < SYNTH_TOL for r in rows) / len(rows),
                        "variants.checksFailed": sum(r["checksFailed"] for r in rows)}}


def suite_sample_a() -> dict | None:
    from .compare import read_reference
    pdf = ROOT / "pack" / "02 Drawing - Sample A.pdf"
    ref_x = ROOT / "pack" / "04 Reference quantities - Sample A.xlsx"
    if not (pdf.exists() and ref_x.exists()):
        return None
    res = run(pdf)
    ref = read_reference(str(ref_x))
    q = summary(res.project, "1")
    errs = {c: q[c]["total"] / r["total"] - 1 for c, r in ref.items()}
    return {"rows": [{"condition": c, "agent": round(q[c]["total"], 2), "reference": ref[c]["total"],
                      "errPct": round(100 * e, 2)} for c, e in errs.items()],
            "metrics": {"sampleA.maxErrPct": round(100 * max(abs(e) for e in errs.values()), 2),
                        "sampleA.meanErrPct": round(100 * statistics.mean(abs(e) for e in errs.values()), 3),
                        "sampleA.withinClientTol": all(abs(e) < CLIENT_TOL for e in errs.values()),
                        "sampleA.checksFailed": sum(c["status"] == "fail" for c in res.project["agent"]["checks"])},
            "fingerprint": res.fingerprint}


# --- review suite -------------------------------------------------------------------------------

def _first(p, cond, plot="1", floor=None):
    return next(m for m in p["measurements"] if m["conditionId"] == cond and m["plot"] == plot
                and (floor is None or m["floor"] == floor))


def _inject_stair(p):
    """As the takeoff reads when the geometry misses the flight: no hole, and the note and the
    Stair check say no flight was found. (Removing only the hole leaves facts that contradict
    each other, which tests nothing real.)"""
    for m in p["measurements"]:
        if m["conditionId"] == "gf_ceiling":
            # the flight usually sits against a wall, so its deduction is a notch in the outline,
            # not a hole: put the whole floor outline back
            screed = _first(p, "gf_screed", m["plot"])
            m["points"], m["holes"] = copy.deepcopy(screed["points"]), copy.deepcopy(screed.get("holes", []))
            m["note"] = "Whole floor inside the wall faces, through partitions; no stair flight found"
    for c in p["agent"]["checks"]:
        if c["name"] == "Stair":
            c["status"], c["detail"] = "warn", "no stair flight found on GF; nothing left out of the ceiling"
    return "gf_ceiling"


def _inject_missing_partition(p):
    runs = sorted((m for m in p["measurements"] if m["conditionId"] == "partitions" and m["plot"] == "1" and m["floor"] == "GF"),
                  key=lambda m: -len(m["points"]))
    victim = max(runs, key=lambda m: sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a, b in zip(m["points"], m["points"][1:])))
    p["measurements"].remove(victim)
    return "partitions"


def _inject_missed_wet_ceiling(p):
    m = _first(p, "mr_tf_ceiling")
    p["measurements"].remove(m)
    return "mr_tf_ceiling"


REVIEW_CASES = [
    # (name, seed, variant, inject, what passing means)
    ("clean takeoff", 2, Variant(), None, "no warning on any condition, nothing admitted"),
    ("unknown wet room (LOO)", 5, Variant(wc_name="LOO"), None, "LOO proposed as wet; MR quantities exact once accepted"),
    ("stair not deducted", 4, Variant(), _inject_stair, "flags ground floor ceilings"),
    ("partition missing", 6, Variant(), _inject_missing_partition, "flags timber partitions"),
    ("bathroom ceiling missing", 8, Variant(), _inject_missed_wet_ceiling, "flags MR top floor ceilings"),
]


def _judge(name, p, s, res: ReviewResult, target):
    flags = [f for f in p["agent"]["flags"] if f.get("source") == "claude"]
    serious = [f for f in flags if f["severity"] in ("warn", "review")]
    if res.status != "done":
        return False, f"review {res.status}"
    if name == "clean takeoff":
        warn = [f for f in flags if f["severity"] == "warn"]
        return (not warn and not res.admitted), f"{len(warn)} warning(s), {len(res.admitted)} admitted"
    if name.startswith("unknown wet room"):
        for m in p["measurements"]:
            if m["source"] == "claude":
                m["status"] = "accepted"
        errs = _errors(p, s.truth)
        worst = max(abs(errs["mr_gf_ceiling"]), abs(errs["partitions_mr"]))
        return (bool(res.admitted) and worst < SYNTH_TOL), f"{len(res.admitted)} admitted, MR error after accepting {100 * worst:.2f}%"
    hit = [f for f in serious if f.get("conditionId") == target]
    return bool(hit), f"{len(hit)} flag(s) on {target}" + ("" if hit else f"; flagged {[f.get('conditionId') for f in serious]}")


def _review_case(tmp: Path, case, mode: str, trial: int) -> dict:
    name, seed, variant, inject, _ = case
    path = tmp / f"review-{seed}-{trial}.pdf"
    s = make_drawing(str(path), seed, variant=variant)
    p = run(path).project
    target = inject(p) if inject else None
    if inject:  # an injection must change the takeoff, or the case tests nothing
        assert inject is _inject_missed_wet_ceiling or inject is _inject_missing_partition or \
            summary(p, "1")[target]["total"] != summary(run(path).project, "1")[target]["total"], f"{name}: injection changed nothing"
    before = json.dumps(p["measurements"], sort_keys=True)
    res = review_project(p, str(path), ReviewConfig(mode=mode, cache_dir=CASSETTES / f"trial{trial}"))
    contracts.check_review_boundary(before, p)
    ok, detail = _judge(name, p, s, res, target)
    return {"case": name, "trial": trial, "pass": ok, "detail": detail, "status": res.status, "cacheHit": res.cache_hit,
            "usage": res.usage, "notes": res.notes}


def suite_review(tmp: Path, mode: str, k: int) -> dict:
    rows: list[dict] = []
    lock = threading.Lock()

    def work(case, trial):
        try:
            r = _review_case(tmp, case, mode, trial)
        except Exception as e:  # noqa: BLE001 - a broken case is a failed case
            r = {"case": case[0], "trial": trial, "pass": False, "detail": f"{type(e).__name__}: {e}", "status": "failed"}
        with lock:
            rows.append(r)
    threads = [threading.Thread(target=work, args=(c, t)) for c in REVIEW_CASES for t in range(k)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    rows.sort(key=lambda r: ([c[0] for c in REVIEW_CASES].index(r["case"]), r["trial"]))
    ran = [r for r in rows if r["status"] != "skipped"]
    by_case = {}
    for r in ran:
        by_case.setdefault(r["case"], []).append(r["pass"])
    metrics = {"review.casesRun": len(by_case), "review.trials": len(ran)}
    if ran:
        metrics["review.passRate"] = round(sum(r["pass"] for r in ran) / len(ran), 3)
        metrics["review.passAllK"] = round(sum(all(v) for v in by_case.values()) / len(by_case), 3)
    return {"rows": rows, "metrics": metrics, "k": k, "mode": mode,
            "cases": [{"case": c[0], "expect": c[4]} for c in REVIEW_CASES]}


# --- report and baseline ----------------------------------------------------------------------------

HIGHER_IS_BETTER = ("withinTol", "deterministic", "withinClientTol", "passRate", "passAllK")
SLACK = {"synth.maxErrPct": 0.05, "synth.meanErrPct": 0.005, "variants.maxErrPct": 0.05, "sampleA.maxErrPct": 0.2,
         "sampleA.meanErrPct": 0.05}


def regressions(metrics: dict, baseline: dict) -> list[str]:
    out = []
    for k, base in baseline.items():
        if k not in metrics or k in ("review.casesRun", "review.trials"):
            continue
        v = metrics[k]
        if isinstance(base, bool):
            if base and not v:
                out.append(f"{k}: was true, now false")
        elif k.endswith(HIGHER_IS_BETTER):
            if v < base - 1e-9:
                out.append(f"{k}: {base} -> {v}")
        elif v > base + SLACK.get(k, 0) + 1e-9:
            out.append(f"{k}: {base} -> {v}")
    return out


def render(report: dict) -> str:
    L = [f"# Eval report", "",
         f"Agent {report['agentVersion']}, review prompt {report['promptVersion']}, run {report['ran']}. "
         "Written by `python -m takeoff_agent eval`; the method is in [docs/evaluation.md](../../docs/evaluation.md).", "",
         "## Headline", "", "| Metric | Value | Baseline |", "|---|---:|---:|"]
    for k, v in report["metrics"].items():
        L.append(f"| {k} | {v} | {report['baseline'].get(k, '')} |")
    if report["regressions"]:
        L += ["", "**Regressions:** " + "; ".join(report["regressions"])]
    S = report["suites"]
    if "synth" in S:
        L += ["", "## Synthetic house types", "", "Worst error per condition over every seed, both plots:", "",
              "| Condition | Worst error |", "|---|---:|"]
        for c, e in S["synth"]["perCondition"].items():
            L.append(f"| {NAMES[c]} | {100 * e:.3f}% |")
    if "variants" in S:
        L += ["", "## Drafting variants", "", "| Seed | Variant | Worst error | Failed checks |", "|---:|---|---:|---:|"]
        for r in S["variants"]["rows"]:
            L.append(f"| {r['seed']} | {r['variant']} | {100 * r['maxErr']:.3f}% | {r['checksFailed']} |")
    if S.get("sample-a"):
        L += ["", "## Sample A against the reference", "", "| Condition | Agent | Reference | Difference |", "|---|---:|---:|---:|"]
        for r in S["sample-a"]["rows"]:
            L.append(f"| {NAMES[r['condition']]} | {r['agent']:.2f} | {r['reference']:.2f} | {r['errPct']:+.2f}% |")
    if "review" in S:
        R = S["review"]
        L += ["", f"## Model review on seeded errors (mode {R['mode']}, k={R['k']})", "",
              "| Case | Passing means | Trials passed | Detail |", "|---|---|---:|---|"]
        for c in R["cases"]:
            rows = [r for r in R["rows"] if r["case"] == c["case"]]
            ran = [r for r in rows if r["status"] != "skipped"]
            got = f"{sum(r['pass'] for r in ran)}/{len(ran)}" if ran else "not recorded"
            L.append(f"| {c['case']} | {c['expect']} | {got} | {'; '.join(sorted({r['detail'] for r in ran}))[:160]} |")
    return "\n".join(L) + "\n"


def main(a) -> int:
    suites = [s.strip() for s in a.suite.split(",") if s.strip()]
    out = Path(a.out) if Path(a.out).is_absolute() else (Path.cwd() / a.out)
    out.mkdir(parents=True, exist_ok=True)
    mode = a.review
    report = {"agentVersion": AGENT_VERSION, "promptVersion": PROMPT_VERSION, "ran": dt.datetime.now().isoformat(timespec="seconds"),
              "suites": {}, "metrics": {}}
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for s in suites:
            print(f"eval: {s} ...", flush=True)
            if s == "synth":
                r = suite_synth(tmp, a.seeds)
            elif s == "variants":
                r = suite_variants(tmp)
            elif s == "sample-a":
                r = suite_sample_a()
                if r is None:
                    print("  skipped: the client pack is not in pack/")
                    continue
            elif s == "review":
                r = suite_review(tmp, mode, a.k)
            else:
                print(f"unknown suite {s}", file=sys.stderr)
                return 2
            report["suites"][s] = r
            report["metrics"].update(r["metrics"])
            print("  " + ", ".join(f"{k.split('.', 1)[1]}={v}" for k, v in r["metrics"].items()), flush=True)
    bpath = out / "baseline.json"
    baseline = json.loads(bpath.read_text(encoding="utf-8")) if bpath.exists() else {}
    report["baseline"] = baseline
    report["regressions"] = regressions(report["metrics"], baseline)
    (out / "report.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    (out / "report.md").write_text(render(report), encoding="utf-8")
    if a.update_baseline:
        bpath.write_text(json.dumps({**baseline, **report["metrics"]}, indent=1), encoding="utf-8")
        print(f"baseline updated: {bpath}")
        return 0
    if report["regressions"]:
        print("REGRESSION: " + "; ".join(report["regressions"]), file=sys.stderr)
        return 1
    print(f"no regression against the baseline. Report: {out / 'report.md'}")
    return 0
