import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Sparkline } from "./Sparkline";

describe("Sparkline", () => {
  it("draws a dotted baseline when there is no traffic", () => {
    const { container } = render(<Sparkline series={[0, 0, 0]} />);
    const line = container.querySelector("line");
    expect(line).not.toBeNull();
    expect(line?.getAttribute("stroke-dasharray")).toBe("2 3");
    expect(container.querySelector("polyline")).toBeNull();
  });

  it("draws the series when payments are arriving", () => {
    const { container } = render(<Sparkline series={[0, 2, 4]} />);
    expect(container.querySelector("polyline")).not.toBeNull();
    expect(container.querySelector("line")).toBeNull();
    expect(container.querySelector("svg")?.getAttribute("viewBox")).toBe("0 0 280 24");
  });
});
