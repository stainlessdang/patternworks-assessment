// What is under the pointer: every shape there, not just the top one, so a click can reach a shape
// buried under a bigger area. Pure functions, unit-tested.
import type { Measurement, Pt } from "./types";

/** Anything clickable on the drawing. `rank` breaks ties between areas of the same size: a
 *  measurement (0) comes before a room outline (1) drawn on the same footprint. */
export type HitShape = Pick<Measurement, "id" | "kind" | "points" | "holes" | "closed"> & { rank?: number };

const segDist = (p: Pt, a: Pt, b: Pt) => {
  const dx = b[0] - a[0], dy = b[1] - a[1];
  const L2 = dx * dx + dy * dy;
  const t = L2 === 0 ? 0 : Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2));
  return Math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy));
};

const ringDist = (p: Pt, ring: Pt[], closed: boolean) => {
  let d = Infinity;
  const n = ring.length;
  for (let i = 0; i < (closed ? n : n - 1); i++) d = Math.min(d, segDist(p, ring[i], ring[(i + 1) % n]));
  return d;
};

const inRing = (p: Pt, ring: Pt[]) => {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i], [xj, yj] = ring[j];
    if ((yi > p[1]) !== (yj > p[1]) && p[0] < ((xj - xi) * (p[1] - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
};

const area = (ring: Pt[]) => {
  let s = 0;
  for (let i = 0; i < ring.length; i++) {
    const [x0, y0] = ring[i], [x1, y1] = ring[(i + 1) % ring.length];
    s += x0 * y1 - x1 * y0;
  }
  return Math.abs(s) / 2;
};

/**
 * Ids of the shapes at `p` (drawing points), in the order a click should offer them: lines and
 * counts near the pointer first, nearest first; then areas the point is inside or on the edge of,
 * smallest first. `tol` is how near counts as on a line, in drawing points.
 */
export function shapesAt(ms: HitShape[], p: Pt, tol: number): string[] {
  const thin: [number, string][] = [];
  const areas: [number, string, number][] = [];
  for (const m of ms) {
    if (m.kind === "point") {
      const d = Math.hypot(m.points[0][0] - p[0], m.points[0][1] - p[1]);
      if (d <= tol * 1.5) thin.push([d, m.id]);
    } else if (m.kind === "polyline") {
      const d = ringDist(p, m.points, !!m.closed);
      if (d <= tol) thin.push([d, m.id]);
    } else {
      const holes = m.holes ?? [];
      const inside = inRing(p, m.points) && !holes.some((h) => inRing(p, h));
      const onEdge = Math.min(ringDist(p, m.points, true), ...holes.map((h) => ringDist(p, h, true))) <= tol;
      if (inside || onEdge) areas.push([area(m.points) - holes.reduce((s, h) => s + area(h), 0), m.id, m.rank ?? 0]);
    }
  }
  thin.sort((a, b) => a[0] - b[0]);
  // smallest first; areas within 1% of each other count as the same size
  areas.sort((a, b) => (Math.abs(a[0] - b[0]) <= 0.01 * Math.max(a[0], b[0]) ? a[2] - b[2] : a[0] - b[0]));
  return [...thin.map(([, id]) => id), ...areas.map(([, id]) => id)];
}

/**
 * Which shape a click picks. Clicking the same spot again, with the same shapes under it, moves on
 * to the next one (or back, with `step` -1); a click anywhere else starts again at the first.
 */
export function cycle(prev: { ids: string[]; at: number } | null, ids: string[], selectedId: string | null, step: 1 | -1 = 1) {
  if (!ids.length) return null;
  const same = prev && prev.ids.length === ids.length && prev.ids.every((id, i) => id === ids[i]);
  if (!same || selectedId === null || !ids.includes(selectedId)) return { ids, at: step === 1 ? 0 : ids.length - 1 };
  return { ids, at: (ids.indexOf(selectedId) + step + ids.length) % ids.length };
}
