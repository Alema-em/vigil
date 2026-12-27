import { describe, expect, it } from "vitest";
import { sparklinePoints } from "./sparkline";

describe("sparklinePoints", () => {
  it("centers a flat non-zero series", () => {
    const points = sparklinePoints([15, 15, 15, 15], 280, 24);
    expect(points).toHaveLength(4);
    expect(points.every((point) => point.y === 12)).toBe(true);
    expect(points[0]?.x).toBe(0);
    expect(points[3]?.x).toBe(280);
  });

  it("places a single value on the left and centers it when flat", () => {
    expect(sparklinePoints([4], 280, 24)).toEqual([{ x: 0, y: 12 }]);
  });

  it("centers an all-zero series", () => {
    const points = sparklinePoints([0, 0, 0], 280, 24);
    expect(points.every((point) => point.y === 12)).toBe(true);
  });

  it("scales a normal series from the baseline toward the top", () => {
    const points = sparklinePoints([0, 5, 10], 100, 24);
    expect(points[0]?.y).toBe(23);
    expect(points[2]?.y).toBe(1);
    expect(points[1]?.y).toBeGreaterThan(points[2]?.y ?? 0);
    expect(points[1]?.y).toBeLessThan(points[0]?.y ?? 0);
  });
});
