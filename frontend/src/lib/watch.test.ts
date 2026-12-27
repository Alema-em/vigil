import { describe, expect, it, vi } from "vitest";
import {
  createFaviconThrottle,
  faviconSvg,
  lidForStatus,
  pupilRadius,
} from "./watch";

describe("pupilRadius", () => {
  it("is monotonic, bounded, and keeps a minimum while connected", () => {
    expect(pupilRadius(0, true)).toBe(0.6);
    expect(pupilRadius(-4, true)).toBe(0.6);
    const samples = [0, 1, 4, 14, 40, 80, 120, 400].map((flagged) => pupilRadius(flagged, true));
    for (let i = 1; i < samples.length; i += 1) {
      expect(samples[i]).toBeGreaterThanOrEqual(samples[i - 1] ?? 0);
    }
    expect(pupilRadius(120, true)).toBeCloseTo(3.4);
    expect(pupilRadius(400, true)).toBeCloseTo(3.4);
    expect(Math.max(...samples)).toBeLessThanOrEqual(3.4);
  });
});

describe("lidForStatus", () => {
  it("maps connection state to the eyelid", () => {
    expect(lidForStatus("watching")).toBe("open");
    expect(lidForStatus("reconnecting")).toBe("half");
    expect(lidForStatus("offline")).toBe("closed");
  });
});

describe("faviconSvg", () => {
  it("is deterministic for a given state", () => {
    const first = faviconSvg({ pupil: 1.2, lid: "half", ink: "#1b1a17" });
    const second = faviconSvg({ pupil: 1.2, lid: "half", ink: "#1b1a17" });
    expect(first).toBe(second);
    expect(first).toContain('r="1.200"');
    expect(faviconSvg({ pupil: 1.2, lid: "closed", ink: "#1b1a17" })).not.toContain('r="1.200"');
  });
});

describe("createFaviconThrottle", () => {
  it("applies at most once every two seconds", () => {
    vi.useFakeTimers();
    let now = 0;
    const applied: string[] = [];
    const push = createFaviconThrottle((href) => applied.push(href), () => now);
    push("a");
    push("b");
    push("c");
    expect(applied).toEqual(["a"]);
    now = 1999;
    vi.advanceTimersByTime(1999);
    expect(applied).toEqual(["a"]);
    now = 2000;
    vi.advanceTimersByTime(1);
    expect(applied).toEqual(["a", "c"]);
    vi.useRealTimers();
  });
});
