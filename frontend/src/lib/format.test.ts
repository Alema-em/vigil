import { describe, expect, it } from "vitest";
import { formatCurrency, formatRelative, riskLabel } from "./format";

describe("formatters", () => {
  it("formats currency with two decimals", () => {
    expect(formatCurrency("19.9", "USD")).toBe("19.90 USD");
  });

  it("formats relative time", () => {
    const now = Date.parse("2026-01-01T00:01:00Z");
    expect(formatRelative("2026-01-01T00:00:50Z", now)).toBe("10s ago");
    expect(formatRelative("2026-01-01T00:00:00Z", now)).toBe("1m ago");
  });

  it("labels risk without relying on color", () => {
    expect(riskLabel("high")).toBe("HIGH");
    expect(riskLabel("medium")).toBe("MED");
  });
});
