import { describe, expect, it } from "vitest";
import type { HistoryItem } from "../api/types";
import { buildHistoryAxis } from "./history";

function item(id: string, timestamp: string, amount = "10.00"): HistoryItem {
  return {
    id,
    amount,
    timestamp,
    risk_score: null,
    risk_level: null,
    merchant_id: "shop",
  };
}

describe("buildHistoryAxis", () => {
  it("orders payments oldest to newest and puts the current payment last", () => {
    const points = buildHistoryAxis(
      [
        item("c", "2026-12-22T19:36:46Z"),
        item("a", "2026-12-21T12:01:03Z"),
        item("b", "2026-12-22T17:38:24Z"),
      ],
      { id: "now", amount: "40.00", timestamp: "2026-12-22T20:05:11Z" },
    );
    expect(points.map((point) => point.id)).toEqual(["a", "b", "c", "now"]);
    expect(points.map((point) => point.timestamp)).toEqual([
      "2026-12-21T12:01:03Z",
      "2026-12-22T17:38:24Z",
      "2026-12-22T19:36:46Z",
      "2026-12-22T20:05:11Z",
    ]);
  });

  it("keeps the current payment rightmost when history is empty", () => {
    const points = buildHistoryAxis([], {
      id: "now",
      amount: "12.00",
      timestamp: "2026-12-22T17:38:24Z",
    });
    expect(points).toHaveLength(1);
    expect(points[0]?.id).toBe("now");
  });
});
