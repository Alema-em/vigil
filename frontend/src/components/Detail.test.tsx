import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { AlertDetail } from "../api/types";
import { Detail } from "./Detail";

const detail: AlertDetail = {
  alert: {
    id: 12,
    level: "high",
    risk: 81,
    reasons: ["6 payments on this card in 120s, 1 over the limit of 5", "amount is unusually high for this account"],
    status: "open",
    created_at: "2026-12-25T08:00:00Z",
    amount: "40.00",
    currency: "USD",
    merchant_id: "harbor_grocery",
    merchant_category: "grocery",
    account_id: "acc_2",
    card_id: "card_2",
    timestamp: "2026-12-22T20:05:11Z",
  },
  transaction: {
    id: "tx-now",
    card_id: "card_2",
    account_id: "acc_2",
    merchant_id: "harbor_grocery",
    merchant_category: "grocery",
    amount: "40.00",
    currency: "USD",
    lat: 1,
    lon: 2,
    device_id: "dev_2",
    timestamp: "2026-12-22T20:05:11Z",
  },
  rule_results: [],
  anomaly_score: 0.7,
  linked_accounts: null,
  account_history: [
    {
      id: "tx-late",
      amount: "18.00",
      timestamp: "2026-12-22T19:36:46Z",
      risk_score: 70,
      risk_level: "high",
      merchant_id: "shop",
    },
    {
      id: "tx-early",
      amount: "12.00",
      timestamp: "2026-12-21T12:01:03Z",
      risk_score: null,
      risk_level: null,
      merchant_id: "shop",
    },
    {
      id: "tx-mid",
      amount: "15.00",
      timestamp: "2026-12-22T17:38:24Z",
      risk_score: 50,
      risk_level: "medium",
      merchant_id: "shop",
    },
  ],
};

describe("Detail", () => {
  it("draws account history oldest to newest with dated end labels", () => {
    const { container } = render(
      <Detail
        detail={detail}
        loading={false}
        emptyFeed={false}
        onConfirm={() => undefined}
        onLegitimate={() => undefined}
      />,
    );
    expect(screen.getByText("21 Dec 12:01")).toBeInTheDocument();
    expect(screen.getByText("22 Dec 20:05")).toBeInTheDocument();
    const circles = [...container.querySelectorAll("circle")];
    const xs = circles.map((circle) => Number(circle.getAttribute("cx")));
    expect(xs).toEqual([...xs].sort((left, right) => left - right));
    expect(circles).toHaveLength(4);
    expect(circles[circles.length - 1]?.getAttribute("stroke")).toBe("var(--ink)");
  });

  it("hides linked accounts when the alert has no component", () => {
    render(
      <Detail
        detail={detail}
        loading={false}
        emptyFeed={false}
        onConfirm={() => undefined}
        onLegitimate={() => undefined}
      />,
    );
    expect(screen.queryByText("04 Linked accounts")).not.toBeInTheDocument();
  });

  it("shows linked accounts, shared devices and open-alert count", async () => {
    const user = (await import("@testing-library/user-event")).default;
    const selected: number[] = [];
    render(
      <Detail
        detail={{
          ...detail,
          linked_accounts: {
            accounts: [
              { account_id: "acc_2", latest_alert_id: 12 },
              { account_id: "acc_9", latest_alert_id: 44 },
            ],
            shared_device_ids: ["dev_ring"],
            open_alert_count: 3,
          },
        }}
        loading={false}
        emptyFeed={false}
        onConfirm={() => undefined}
        onLegitimate={() => undefined}
        onSelectAlert={(id) => selected.push(id)}
      />,
    );
    expect(screen.getByText("04 Linked accounts")).toBeInTheDocument();
    expect(screen.getByText("3 open alerts on these accounts.")).toBeInTheDocument();
    await user.setup().click(screen.getByRole("button", { name: "acc_9" }));
    expect(selected).toEqual([44]);
  });
});
