import { describe, expect, it } from "vitest";
import {
  formatArrival,
  formatAxisTime,
  formatCurrency,
  formatPaymentTime,
  formatPrecisionNote,
  formatRelative,
  riskLabel,
} from "./format";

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

  it("formats arrival time for the first hour and after", () => {
    const now = Date.parse("2026-01-01T14:10:00Z");
    expect(formatArrival("2026-01-01T14:09:40Z", now)).toBe("just now");
    expect(formatArrival("2026-01-01T14:07:00Z", now)).toBe("3 min ago");
    expect(formatArrival("2026-01-01T12:02:11Z", now)).toBe("12:02:11");
  });

  it("formats history axis labels with day, month and time", () => {
    expect(formatAxisTime("2026-12-22T17:38:24Z")).toBe("22 Dec 17:38");
    expect(formatAxisTime("not-a-date")).toBe("—");
  });

  it("adds the date to a simulated payment time from another day", () => {
    const now = new Date("2026-12-25T12:00:00Z");
    expect(formatPaymentTime("2026-12-25T13:43:01Z", now)).toBe("13:43:01");
    expect(formatPaymentTime("2026-01-15T13:43:01Z", now)).toBe("2026-01-15 13:43:01");
  });

  it("annotates reviewed precision with the sample size", () => {
    expect(formatPrecisionNote(4, 0)).toBe("fewer than 5 alerts reviewed");
    expect(formatPrecisionNote(5, 0)).toBe("5 reviewed, all confirmed fraud");
    expect(formatPrecisionNote(3, 3)).toBe("6 reviewed, 3 confirmed fraud");
    expect(formatPrecisionNote(0, 5)).toBe("5 reviewed, none confirmed fraud");
  });
});
