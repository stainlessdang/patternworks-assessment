"""Compare a project's quantities with an estimator's reference sheet and write a results table."""
from __future__ import annotations

import openpyxl

from .quantities import summary
from .rules import CONDITIONS


def read_reference(xlsx: str) -> dict[str, dict[str, float]]:
    """Reads the reference layout: Condition | Style | Unit | Ground floor | First floor | Total."""
    ws = openpyxl.load_workbook(xlsx, data_only=True).active
    rows = list(ws.iter_rows(values_only=True))
    head = [str(c or "").strip().lower() for c in rows[0]]
    ci = head.index("condition")
    gi = next((i for i, h in enumerate(head) if h.startswith("ground")), None)
    fi = next((i for i, h in enumerate(head) if h.startswith("first")), None)
    ti = next(i for i, h in enumerate(head) if h.startswith("total"))
    by_name = {n.lower(): cid for cid, n, *_ in CONDITIONS}
    out = {}
    for r in rows[1:]:
        if not r[ci]:
            continue
        cid = by_name.get(str(r[ci]).strip().lower())
        if cid:
            out[cid] = {"GF": r[gi] if gi is not None else None, "FF": r[fi] if fi is not None else None, "total": r[ti]}
    return out


def results_table(project: dict, ref: dict | None) -> str:
    s = summary(project, "1")
    through = project.get("settings", {}).get("partitionsThroughDoors", True)
    lines = ["| # | Condition | Unit | Agent GF | Agent FF | Agent total | Reference | Difference |",
             "|---|---|---|---:|---:|---:|---:|---:|"]
    for i, (cid, name, style, unit, _) in enumerate(CONDITIONS, 1):
        q = s.get(cid, {})
        gf, ff, tot = q.get("GF"), q.get("FF"), q.get("total", 0.0)
        r = (ref or {}).get(cid, {}).get("total")
        diff = f"{(tot / r - 1) * 100:+.1f}%" if r else "-"
        f = lambda v: "" if v is None else f"{v:.2f}"
        lines.append(f"| {i} | {name} | {unit.replace('m2', 'm²')} | {f(gf)} | {f(ff)} | {tot:.2f} | {f(r)} | {diff} |")
    lines.append("")
    lines.append(f"Partitions are measured {'through' if through else 'excluding'} door openings.")
    return "\n".join(lines)
