import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, beforeEach } from "vitest";
import { Header } from "../components/Header";
import { useTheme } from "./useTheme";

function Probe() {
  const { theme, toggle } = useTheme();
  return (
    <Header
      status="watching"
      modelReady={true}
      flaggedLastMinute={0}
      theme={theme}
      onToggleTheme={toggle}
    />
  );
}

describe("theme toggle", () => {
  beforeEach(() => {
    localStorage.clear();
    document.documentElement.dataset.theme = "paper";
  });

  it("persists the choice in localStorage", async () => {
    const user = userEvent.setup();
    render(<Probe />);
    await user.click(screen.getByRole("button", { name: "Night" }));
    expect(localStorage.getItem("vigil-theme")).toBe("night");
    expect(document.documentElement.dataset.theme).toBe("night");
  });
});
