// The review queue: what the estimator has to decide, worst first. Pure functions, unit-tested.
import type { Flag, Measurement, Project, Status } from "./types";

export type Severity = "fail" | "warn" | "review" | "proposal";

export interface QueueItem {
  key: string;
  kind: "flag" | "item";
  severity: Severity;
  title: string;
  detail: string;
  ids: string[];
  /** The conditions this item measures or is about, for its colour swatches. */
  conditionIds: string[];
  source: string;
  done: boolean;
}

export const flagKey = (f: Flag) => `${f.source ?? "agent"}:${f.message.slice(0, 160)}`;

const RANK: Record<Severity, number> = { fail: 0, warn: 1, review: 2, proposal: 3 };

export function buildQueue(p: Project, plot: string | string[]): QueueItem[] {
  const plots = new Set(typeof plot === "string" ? [plot] : plot);
  const byId = new Map(p.measurements.map((m) => [m.id, m]));
  const checked = new Set(p.checkedFlags ?? []);
  const names = new Map(p.conditions.map((c) => [c.id, c.name]));
  const order = new Map(p.conditions.map((c, i) => [c.id, i]));
  const floorOrder = new Map(p.floors.map((f, i) => [f, i]));
  const out: QueueItem[] = [];

  for (const c of p.agent?.checks ?? []) {
    if (c.status === "fail") {
      const key = `check:${c.name}`;
      out.push({ key, kind: "flag", severity: "fail", title: `Check failed: ${c.name}`, detail: c.detail, ids: [], conditionIds: [], source: "agent",
        done: checked.has(key) });
    }
  }
  for (const f of p.agent?.flags ?? []) {
    if (f.severity === "info") continue;
    const ids = f.measurementIds.filter((id) => byId.has(id));
    const key = flagKey(f);
    const open = ids.filter((id) => byId.get(id)!.status === "proposed");
    out.push({
      key, kind: "flag", severity: f.severity, ids, source: f.source ?? "agent",
      conditionIds: [...new Set([...(f.conditionId ? [f.conditionId] : []), ...ids.map((id) => byId.get(id)!.conditionId)])],
      title: f.conditionId ? names.get(f.conditionId) ?? "Flag" : /\b(wet|dry)\b/.test(f.message) ? "Room use" : "General",
      detail: f.message,
      // a flag is done once it is marked checked, or once every proposal it points at is decided
      done: checked.has(key) || (ids.length > 0 && open.length === 0),
    });
  }
  const flagged = new Set(out.flatMap((q) => q.ids));
  const items = p.measurements
    .filter((m) => plots.has(m.plot) && m.source !== "manual" && !flagged.has(m.id) && (m.status === "proposed" || m.agentKey || m.source === "claude"))
    .sort((a, b) => (order.get(a.conditionId) ?? 99) - (order.get(b.conditionId) ?? 99)
      || (floorOrder.get(a.floor) ?? 9) - (floorOrder.get(b.floor) ?? 9) || a.id.localeCompare(b.id, undefined, { numeric: true }));
  // one item per condition and floor: an estimator checks "GF partitions" as one picture
  const groups = new Map<string, Measurement[]>();
  for (const m of items) {
    const k = `${m.conditionId}|${m.floor}|${m.plot}|${m.source === "claude" ? "c" : "a"}`;
    groups.set(k, [...(groups.get(k) ?? []), m]);
  }
  for (const ms of groups.values()) {
    const m = ms[0];
    out.push({
      key: `m:${ms.map((x) => x.id).join(",")}`, kind: "item", severity: "proposal", ids: ms.map((x) => x.id), source: m.source,
      conditionIds: [m.conditionId],
      title: names.get(m.conditionId) ?? m.conditionId,
      detail: `${m.floor} · plot ${m.plot}${ms.length > 1 ? ` · ${ms.length} pieces` : m.note ? ` · ${m.note}` : ""}`,
      done: ms.every((x) => x.status !== "proposed"),
    });
  }
  return out.sort((a, b) => RANK[a.severity] - RANK[b.severity]);
}

export function progress(q: QueueItem[]) {
  const done = q.filter((x) => x.done).length;
  return { done, total: q.length, left: q.length - done };
}

/** Index of the next open item after `from` (wrapping), or -1 when everything is done. */
export function nextOpen(q: QueueItem[], from: number, step: 1 | -1 = 1): number {
  for (let k = 1; k <= q.length; k++) {
    const i = (((from + step * k) % q.length) + q.length) % q.length;
    if (!q[i].done) return i;
  }
  return -1;
}

export function setStatus(p: Project, ids: string[], status: Status, onlyProposed = true): Project {
  const set = new Set(ids);
  return {
    ...p,
    measurements: p.measurements.map((m) => (set.has(m.id) && (!onlyProposed || m.status === "proposed") ? { ...m, status } : m)),
  };
}

export function markChecked(p: Project, key: string): Project {
  const s = new Set(p.checkedFlags ?? []);
  s.add(key);
  return { ...p, checkedFlags: [...s] };
}

/** Delete measurements; agent items are remembered so a re-run does not propose them again. */
export function remove(p: Project, ids: string[]): Project {
  const set = new Set(ids);
  const keys = p.measurements.filter((m) => set.has(m.id) && m.agentKey).map((m) => m.agentKey!);
  return {
    ...p,
    measurements: p.measurements.filter((m) => !set.has(m.id)),
    dismissed: [...new Set([...(p.dismissed ?? []), ...keys])],
  };
}

export function bbox(ms: Measurement[]): [number, number, number, number] | null {
  const pts = ms.flatMap((m) => m.points);
  if (!pts.length) return null;
  const xs = pts.map((q) => q[0]);
  const ys = pts.map((q) => q[1]);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}

export function health(p: Project) {
  const cs = p.agent?.checks ?? [];
  return { fail: cs.filter((c) => c.status === "fail").length, warn: cs.filter((c) => c.status === "warn").length, total: cs.length };
}
