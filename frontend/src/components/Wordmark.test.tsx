import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Wordmark } from "./Wordmark";

describe("Wordmark", () => {
  it("renders the drawn mark with an accessible name", () => {
    render(<Wordmark status="watching" flaggedLastMinute={0} />);
    expect(screen.getByRole("img", { name: "Vigil" })).toBeInTheDocument();
  });
});
