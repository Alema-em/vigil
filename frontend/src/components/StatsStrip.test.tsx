import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { StatsResponse } from "../api/types";
import { StatsStrip } from "./StatsStrip";

function stats(partial: Partial<StatsResponse> = {}): StatsResponse {
  return {
    transactions_per_second: 0,
    series: [0, 0, 0],
    alerts_last_minute: 0,
    open_alerts: { high: 0, medium: 0 },
    resolved: { true_positive: 0, false_positive: 0 },
    precision: null,
    model_ready: true,
    total_transactions: 0,
    ...partial,
  };
}

describe("StatsStrip", () => {
  it("hides precision until five alerts are reviewed", () => {
    render(
      <StatsStrip
        stats={stats({
          resolved: { true_positive: 4, false_positive: 0 },
          precision: 1,
        })}
      />,
    );
    expect(screen.getByText("—")).toBeInTheDocument();
    expect(screen.getByText("fewer than 5 alerts reviewed")).toBeInTheDocument();
  });

  it("shows the reviewed sample size next to precision", () => {
    render(
      <StatsStrip
        stats={stats({
          resolved: { true_positive: 5, false_positive: 0 },
          precision: 1,
        })}
      />,
    );
    expect(screen.getByText("1.00")).toBeInTheDocument();
    expect(screen.getByText("5 reviewed, all confirmed fraud")).toBeInTheDocument();
  });
});
