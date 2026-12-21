"""Export a project's quantities as an Excel workbook in the estimator's layout:
Condition | Style | Unit | Ground floor | First floor | ... | Total (one plot, or the plots asked for), the same layout as
the reference sheets, so compare.read_reference reads it back."""
from __future__ import annotations

import io

import openpyxl
from openpyxl.styles import Font, PatternFill

from .quantities import measurement_quantity, plots_of, summary

FLOOR_NAME = {"LG": "Lower ground floor", "GF": "Ground floor", "FF": "First floor", "SF": "Second floor", "TF": "Third floor"}
STYLE = {"area": "Area", "linear": "Linear", "count": "Count"}


def to_xlsx(project: dict, plot: str = "1") -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Quantities"
    floors = project.get("floors", ["GF", "FF"])
    plots = plots_of(project, plot)
    total = "Total (one plot)" if len(plots) == 1 else f"Total (plots {' + '.join(plots)})"
    ws.append(["Condition", "Style", "Unit", *[FLOOR_NAME.get(f, f) for f in floors], total])
    s = summary(project, plot)
    for c in project["conditions"]:
        q = s.get(c["id"], {})
        unit = {"area": "m2", "linear": "m", "count": "EA"}.get(c["style"], c.get("unit", ""))
        ws.append([c["name"], STYLE.get(c["style"], c["style"]), unit,
                   *[round(q.get(f, 0.0), 2) for f in floors], round(q.get("total", 0.0), 2)])
    ws.column_dimensions["A"].width = 32
    for col in "BCDEFGH":
        ws.column_dimensions[col].width = 14
    for cell in ws[1]:
        cell.font = Font(bold=True)

    m_per_pt = project["scale"]["mmPerPt"] / 1000 if project.get("scale") else None
    through = project.get("settings", {}).get("partitionsThroughDoors", True)
    names = {c["id"]: c["name"] for c in project["conditions"]}
    ms = wb.create_sheet("Measurements")
    ms.append(["Id", "Condition", "Floor", "Plot", "Quantity", "Status", "By", "Note"])
    pending = PatternFill("solid", fgColor="FFF4E5")
    for m in project["measurements"]:
        q = round(measurement_quantity(m, m_per_pt, through), 3) if m_per_pt else None
        ms.append([m["id"], names.get(m["conditionId"], m["conditionId"]), m.get("floor"), m.get("plot"), q, m["status"],
                   {"agent": "Agent", "claude": "Claude (proposed)", "manual": "Estimator"}.get(m.get("source"), m.get("source")),
                   m.get("note", "")])
        if m["status"] == "proposed":
            for cell in ms[ms.max_row]:
                cell.fill = pending
    ms.column_dimensions["B"].width = 30
    ms.column_dimensions["H"].width = 60
    for cell in ms[1]:
        cell.font = Font(bold=True)

    notes = wb.create_sheet("Notes")
    proposed = sum(1 for m in project["measurements"] if m["status"] == "proposed" and m.get("plot") in plots)
    rejected = sum(1 for m in project["measurements"] if m["status"] == "rejected" and m.get("plot") in plots)
    sc = project.get("scale") or {}
    for line in [
        f"Project: {project.get('name', '')}",
        f"Quantities for plot {plots[0]} (one house of the pair)." if len(plots) == 1
        else f"Quantities for plots {' + '.join(plots)} together.",
        f"Partitions measured {'through' if through else 'excluding'} door openings.",
        f"Scale: 1:{sc['mmPerPt'] / (25.4 / 72):.1f} ({sc.get('method', '')})" if sc else "Scale: not set",
        f"Not yet reviewed (included in the totals): {proposed}. Rejected (left out): {rejected}.",
        f"Agent {project['agent'].get('version', '')}, fingerprint {project['agent'].get('fingerprint', '')}"
        if project.get("agent") else "The agent has not run on this drawing.",
    ]:
        notes.append([line])
    notes.column_dimensions["A"].width = 90
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
