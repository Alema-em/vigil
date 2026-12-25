import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { AlertItem } from "../api/types";
import { Feed, FeedRow } from "./Feed";

const sample: AlertItem = {
  id: 12,
  level: "high",
  risk: 81,
  reasons: ["amount is unusually high for this account"],
  status: "open",
  created_at: "2026-01-01T00:00:00Z",
  amount: "240.00",
  currency: "USD",
  merchant_id: "mer_9",
  merchant_category: "electronics",
  account_id: "acc_2",
  card_id: "card_2",
  timestamp: "2026-01-01T12:00:00Z",
};

describe("Feed", () => {
  it("renders a row with level word and reason", () => {
    render(
      <FeedRow
        item={sample}
        selected={false}
        fresh={false}
        nowMs={Date.parse("2026-01-01T00:00:20Z")}
        onSelect={() => undefined}
      />,
    );
    expect(screen.getByText("HIGH")).toBeInTheDocument();
    expect(screen.getByText("acc_2")).toBeInTheDocument();
    expect(screen.getByText("just now")).toBeInTheDocument();
    expect(screen.getByText("amount is unusually high for this account")).toBeInTheDocument();
  });

  it("changes filters", async () => {
    const onLevel = vi.fn();
    const user = userEvent.setup();
    render(
      <Feed
        alerts={[sample]}
        pendingCount={0}
        selectedId={null}
        loading={false}
        error={null}
        levelFilter="all"
        statusFilter="all"
        onLevel={onLevel}
        onStatus={() => undefined}
        onSelect={() => undefined}
        onReleasePending={() => undefined}
        onScrollHold={() => undefined}
      />,
    );
    await user.click(screen.getByRole("button", { name: "High" }));
    expect(onLevel).toHaveBeenCalledWith("high");
  });
});
