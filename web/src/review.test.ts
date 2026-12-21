import { describe, expect, it } from "vitest";
import { buildQueue, markChecked, nextOpen, progress, remove, setStatus } from "./review";
import type { Measurement, Project } from "./types";

const m = (id: string, over: Partial<Measurement> = {}): Measurement => ({
  id, conditionId: "partitions", floor: "GF", plot: "1", kind: "polyline", points: [[0, 0], [10, 0]],
  source: "agent", status: "proposed", agentKey: `k/${id}`, ...over,
});

const project = (): Project => ({
  schema: "takeoff-project/1", name: "t", drawing: { file: "d.pdf", page: 0, widthPt: 100, heightPt: 100 },
  scale: { mmPerPt: 35, method: "dimensions" },
  conditions: [
    { id: "gf_ceiling", name: "Ground floor ceilings", style: "area", unit: "m2", color: "#000", visible: true },
    { id: "partitions", name: "Timber partitions", style: "linear", unit: "m", color: "#000", visible: true },
  ],
  plots: ["1", "2"], floors: ["GF", "FF"], settings: { partitionsThroughDoors: true },
  measurements: [
    m("m1"), m("m2", { floor: "FF" }), m("m3", { conditionId: "gf_ceiling", kind: "polygon" }), m("m4", { plot: "2" }),
    m("m5", { source: "manual", status: "accepted", agentKey: undefined }), m("c1", { source: "claude", conditionId: "gf_ceiling" }),
  ],
  dismissed: [], checkedFlags: [],
  agent: {
    ranAt: "", log: [], rooms: [],
    checks: [{ name: "Stair", status: "fail", detail: "no flight" }, { name: "GIA", status: "pass", detail: "" }],
    flags: [
      { severity: "info", message: "fyi", measurementIds: [] },
      { severity: "review", message: "LOO is wet", measurementIds: ["c1", "gone"], source: "claude", conditionId: "gf_ceiling" },
      { severity: "warn", message: "partition missing", measurementIds: [], source: "claude", conditionId: "partitions" },
    ],
  },
});

describe("review queue", () => {
  it("puts failed checks first, then warnings, then flags to check, then proposals in condition order", () => {
    const q = buildQueue(project(), "1");
    expect(q.map((x) => x.severity)).toEqual(["fail", "warn", "review", "proposal", "proposal", "proposal"]);
    expect(q.filter((x) => x.kind === "item").map((x) => x.ids[0])).toEqual(["m3", "m1", "m2"]);
  });
  it("leaves out info flags, the other plot, hand-drawn items and unknown ids", () => {
    const q = buildQueue(project(), "1");
    const ids = q.flatMap((x) => x.ids);
    expect(ids).not.toContain("m4");
    expect(ids).not.toContain("m5");
    expect(ids).not.toContain("gone");
    expect(q.some((x) => x.detail === "fyi")).toBe(false);
  });
  it("covers every plot asked for, each group in its own plot", () => {
    const q = buildQueue(project(), ["1", "2"]);
    const ids = q.flatMap((x) => x.ids);
    expect(ids).toContain("m4");
    expect(q.find((x) => x.ids.includes("m4"))!.ids).toEqual(["m4"]);
  });
  it("groups proposals by condition and floor", () => {
    const p = project();
    p.measurements.push(m("m6"));
    const q = buildQueue(p, "1");
    expect(q.find((x) => x.ids.includes("m6"))!.ids).toEqual(["m1", "m6"]);
    expect(q.find((x) => x.ids.includes("m6"))!.detail).toContain("2 pieces");
  });
  it("knows which conditions each item is about, for its colours", () => {
    const q = buildQueue(project(), "1");
    expect(q.find((x) => x.detail === "LOO is wet")!.conditionIds).toEqual(["gf_ceiling"]);
    expect(q.find((x) => x.severity === "fail")!.conditionIds).toEqual([]);
    expect(q.find((x) => x.ids.includes("m1"))!.conditionIds).toEqual(["partitions"]);
  });
  it("a flagged proposal appears once, under its flag", () => {
    const q = buildQueue(project(), "1");
    expect(q.filter((x) => x.ids.includes("c1"))).toHaveLength(1);
  });
  it("a flag is done once its proposals are decided or it is marked checked", () => {
    let p = setStatus(project(), ["c1"], "accepted");
    expect(buildQueue(p, "1").find((x) => x.detail === "LOO is wet")!.done).toBe(true);
    const warn = buildQueue(p, "1").find((x) => x.severity === "warn")!;
    p = markChecked(p, warn.key);
    expect(buildQueue(p, "1").find((x) => x.severity === "warn")!.done).toBe(true);
  });
  it("counts progress and finds the next open item, wrapping", () => {
    const p = setStatus(project(), ["m1", "m3"], "accepted");
    const q = buildQueue(p, "1");
    expect(progress(q)).toEqual({ done: 2, total: 6, left: 4 });
    const last = q.length - 1;
    expect(nextOpen(q, last)).toBe(0);
    expect(nextOpen(q, 2)).toBe(5);
    expect(nextOpen(q.map((x) => ({ ...x, done: true })), 0)).toBe(-1);
  });
  it("setStatus only touches proposals unless told otherwise", () => {
    const p = setStatus(project(), ["m5"], "rejected");
    expect(p.measurements.find((x) => x.id === "m5")!.status).toBe("accepted");
    expect(setStatus(project(), ["m5"], "rejected", false).measurements.find((x) => x.id === "m5")!.status).toBe("rejected");
  });
  it("deleting an agent item remembers it so a re-run does not bring it back", () => {
    const p = remove(project(), ["m1", "m5"]);
    expect(p.measurements.map((x) => x.id)).not.toContain("m1");
    expect(p.dismissed).toEqual(["k/m1"]);
  });
});
