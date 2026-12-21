import { describe, expect, it } from "vitest";
import { cycle, shapesAt } from "./hit";
import type { Measurement, Pt } from "./types";

const m = (id: string, kind: Measurement["kind"], points: Pt[], extra: Partial<Measurement> = {}): Measurement => ({
  id, kind, points, conditionId: "c", floor: "GF", plot: "1", source: "agent", status: "proposed", ...extra,
});

const floor = m("floor", "polygon", [[0, 0], [100, 0], [100, 100], [0, 100]]);
const room = m("room", "polygon", [[0, 0], [40, 0], [40, 40], [0, 40]]);
const wall = m("wall", "polyline", [[40, 0], [40, 100]]);
const withHole = m("holed", "polygon", [[0, 0], [100, 0], [100, 100], [0, 100]], { holes: [[[10, 10], [30, 10], [30, 30], [10, 30]]] });

describe("shapesAt", () => {
  it("finds every area under the point, smallest first", () => {
    expect(shapesAt([floor, room], [20, 20], 2)).toEqual(["room", "floor"]);
  });
  it("puts a line near the pointer before the areas around it", () => {
    expect(shapesAt([floor, room, wall], [41, 20], 2)).toEqual(["wall", "room", "floor"]);
  });
  it("puts a room outline after a measurement of the same footprint, before bigger ones", () => {
    const roomOutline = { id: "room:R1", kind: "polygon" as const, points: room.points, rank: 1 };
    expect(shapesAt([floor, roomOutline, room], [20, 20], 2)).toEqual(["room", "room:R1", "floor"]);
  });
  it("misses a line out of reach and an area the point is outside", () => {
    expect(shapesAt([wall, room], [60, 20], 2)).toEqual([]);
  });
  it("a hole is not inside its area, but its edge is", () => {
    expect(shapesAt([withHole], [20, 20], 2)).toEqual([]);
    expect(shapesAt([withHole], [30, 20], 2)).toEqual(["holed"]);
  });
});

describe("cycle", () => {
  const ids = ["wall", "room", "floor"];
  it("starts at the first shape, then steps through the stack and wraps", () => {
    let c = cycle(null, ids, null)!;
    expect(c.at).toBe(0);
    c = cycle(c, ids, ids[c.at])!;
    expect(c.at).toBe(1);
    c = cycle(c, ids, ids[c.at])!;
    c = cycle(c, ids, ids[c.at])!;
    expect(c.at).toBe(0);
  });
  it("steps back with -1", () => {
    expect(cycle({ ids, at: 0 }, ids, "wall", -1)!.at).toBe(2);
  });
  it("starts again when the shapes under the pointer change, or nothing there is selected", () => {
    expect(cycle({ ids, at: 1 }, ["room", "floor"], "room")!.at).toBe(0);
    expect(cycle({ ids, at: 1 }, ids, "elsewhere")!.at).toBe(0);
    expect(cycle(null, [], null)).toBeNull();
  });
});
