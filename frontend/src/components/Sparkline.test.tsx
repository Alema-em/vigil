import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Sparkline } from "./Sparkline";

describe("Sparkline", () => {
  it("draws a centered line when the series is flat", () => {
    const { container } = render(<Sparkline series={[15, 15, 15]} />);
    const polyline = container.querySelector("polyline");
    expect(polyline).not.toBeNull();
    expect(polyline?.getAttribute("points")).toBe("0,12 140,12 280,12");
  });

  it("draws the series when payments are arriving", () => {
    const { container } = render(<Sparkline series={[0, 2, 4]} />);
    expect(container.querySelector("polyline")).not.toBeNull();
    expect(container.querySelector("svg")?.getAttribute("viewBox")).toBe("0 0 280 24");
  });
});
