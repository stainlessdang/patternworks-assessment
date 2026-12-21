// TypeScript twin of agent/takeoff_agent/quantities.py: keep the two in step.
import type { Measurement, Project, Pt } from "./types";

const shoelace = (p: Pt[]) => {
  let s = 0;
  for (let i = 0; i < p.length; i++) {
    const [x0, y0] = p[i];
    const [x1, y1] = p[(i + 1) % p.length];
    s += x0 * y1 - x1 * y0;
  }
  return Math.abs(s) / 2;
};

export const polyLength = (p: Pt[], closed = false) => {
  let L = 0;
  for (let i = 0; i < p.length - 1; i++) L += Math.hypot(p[i + 1][0] - p[i][0], p[i + 1][1] - p[i][1]);
  if (closed && p.length > 2) L += Math.hypot(p[0][0] - p[p.length - 1][0], p[0][1] - p[p.length - 1][1]);
  return L;
};

const GAP_TOL_PT = 1.5;

const segDist = (p: Pt, a: Pt, b: Pt) => {
  const dx = b[0] - a[0], dy = b[1] - a[1];
  const L2 = dx * dx + dy * dy;
  const t = L2 === 0 ? 0 : Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2));
  return Math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy));
};

const onLine = (p: Pt, pts: Pt[]) => pts.some((_, i) => i < pts.length - 1 && segDist(p, pts[i], pts[i + 1]) <= GAP_TOL_PT);

export function quantity(m: Measurement, mPerPt: number, throughDoors: boolean): number {
  if (m.kind === "polygon") {
    const a = shoelace(m.points) - (m.holes ?? []).reduce((s, h) => s + shoelace(h), 0);
    return a * mPerPt * mPerPt;
  }
  if (m.kind === "polyline") {
    let L = polyLength(m.points, m.closed);
    // a gap counts only while it still lies on the line (an edited line may have moved off it)
    if (!throughDoors)
      L -= (m.doorGaps ?? []).filter((g) => g.every((p) => onLine(p, m.points))).reduce((s, g) => s + polyLength(g), 0);
    return L * mPerPt;
  }
  return 1;
}

export type Summary = Record<string, Record<string, number>>;

/** Quantities per condition and floor, for one plot or the sum of several. */
export function summary(p: Project, plot: string | string[]): Summary {
  const out: Summary = {};
  if (!p.scale) return out;
  const k = p.scale.mmPerPt / 1000;
  const plots = new Set(typeof plot === "string" ? [plot] : plot);
  for (const m of p.measurements) {
    if (!plots.has(m.plot) || m.status === "rejected") continue;
    const q = quantity(m, k, p.settings.partitionsThroughDoors);
    const row = (out[m.conditionId] ??= {});
    const floor = m.floor || "-";
    row[floor] = (row[floor] ?? 0) + q;
    row.total = (row.total ?? 0) + q;
  }
  return out;
}

/** How a set of plots reads in text: "plot 1", "plots 1 and 2", "all plots". */
export function plotsLabel(shown: string[], all: string[]): string {
  if (shown.length === 1) return `plot ${shown[0]}`;
  if (all.length > 1 && all.every((p) => shown.includes(p))) return "all plots";
  return `plots ${shown.slice(0, -1).join(", ")} and ${shown.at(-1)}`;
}

export const fmt = (v: number | undefined, unit: string) =>
  v === undefined ? "" : unit === "EA" ? v.toFixed(0) : v.toFixed(2);
