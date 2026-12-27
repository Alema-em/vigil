import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Wordmark } from "./Wordmark";

describe("Wordmark", () => {
  it("renders the drawn mark with an accessible name", () => {
    render(<Wordmark status="watching" flaggedLastMinute={0} />);
    expect(screen.getByRole("img", { name: "Vigil" })).toBeInTheDocument();
  });

  it("centers the watch ring on the first i stem", () => {
    const { container } = render(<Wordmark status="watching" flaggedLastMinute={0} height={22} />);
    const mark = screen.getByRole("img", { name: "Vigil" });
    const eye = mark.querySelector("span");
    expect(eye).not.toBeNull();
    const left = Number.parseFloat(eye?.style.left ?? "");
    const width = Number.parseFloat(eye?.style.width ?? "");
    const scale = 22 / 113;
    const stemCenter = 101.55 * scale;
    expect(left + width / 2).toBeCloseTo(stemCenter, 1);
    expect(container.querySelector("svg")).not.toBeNull();
  });
});
