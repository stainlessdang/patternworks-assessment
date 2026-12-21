// Parity with agent/takeoff_agent/quantities.py: both run the cases in tests/fixtures/quantity_cases.json.
import { describe, expect, it } from "vitest";
import cases from "../../tests/fixtures/quantity_cases.json";
import { quantity, summary } from "./quantities";
import type { Measurement, Project } from "./types";

describe("quantity matches the Python twin", () => {
  for (const c of cases.cases) {
    it(c.name, () => {
      expect(quantity(c.m as unknown as Measurement, cases.mPerPt, c.through)).toBeCloseTo(c.expect, 9);
    });
  }
});

describe("summary", () => {
  const m = (over: Partial<Measurement>): Measurement => ({
    id: "x", conditionId: "a", floor: "GF", plot: "1", kind: "polyline", points: [[0, 0], [10, 0]], source: "agent", status: "accepted", ...over,
  });
  const p = {
    scale: { mmPerPt: 100, method: "manual" }, settings: { partitionsThroughDoors: true }, plots: ["1", "2"], floors: ["GF", "FF"],
    measurements: [m({}), m({ id: "y", floor: "FF", status: "proposed" }), m({ id: "z", status: "rejected" }), m({ id: "w", plot: "2" })],
  } as unknown as Project;
  it("adds per floor and plot, leaving out rejected items", () => {
    expect(summary(p, "1").a).toEqual({ GF: 1, FF: 1, total: 2 });
    expect(summary(p, "2").a.total).toBe(1);
  });
  it("is empty without a scale", () => {
    expect(summary({ ...p, scale: null }, "1")).toEqual({});
  });
});
