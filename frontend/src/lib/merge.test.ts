import { describe, expect, it } from "vitest";
import type { AlertItem } from "../api/types";
import { mergeAlerts } from "./merge";

function item(id: number, risk = 50): AlertItem {
  return {
    id,
    level: "medium",
    risk,
    reasons: ["x"],
    status: "open",
    created_at: "2026-01-01T00:00:00Z",
    amount: "10.00",
    currency: "USD",
    merchant_id: "m",
    merchant_category: "grocery",
    account_id: "a",
    card_id: "c",
    timestamp: "2026-01-01T00:00:00Z",
  };
}

describe("mergeAlerts", () => {
  it("merges by id and keeps newest first", () => {
    const merged = mergeAlerts([item(1), item(2)], [item(2, 80), item(3)]);
    expect(merged.map((row) => row.id)).toEqual([3, 2, 1]);
    expect(merged[1].risk).toBe(80);
  });

  it("caps the list at 500", () => {
    const existing = Array.from({ length: 500 }, (_, i) => item(i + 1));
    const merged = mergeAlerts(existing, [item(501)]);
    expect(merged).toHaveLength(500);
    expect(merged[0].id).toBe(501);
    expect(merged.some((row) => row.id === 1)).toBe(false);
  });
});
