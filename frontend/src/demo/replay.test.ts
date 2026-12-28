import { describe, expect, it } from "vitest";
import type { AlertDetail } from "../api/types";
import { decodeReplay } from "./decode";
import { LOOP_PAUSE_MS, ReplayPlayer } from "./replay";
import type { CompactReplayFile, ReplayFile } from "./types";

function detail(id: number, level: "medium" | "high", timestamp: string): AlertDetail {
  return {
    alert: {
      id,
      level,
      risk: level === "high" ? 80 : 50,
      reasons: ["amount is unusually high for this account"],
      status: "open",
      created_at: timestamp,
      amount: "40.00",
      currency: "USD",
      merchant_id: "shop",
      merchant_category: "grocery",
      account_id: "acc_1",
      card_id: "card_1",
      timestamp,
    },
    transaction: {
      id: `tx-${id}`,
      card_id: "card_1",
      account_id: "acc_1",
      merchant_id: "shop",
      merchant_category: "grocery",
      amount: "40.00",
      currency: "USD",
      lat: 40.7,
      lon: -74.0,
      device_id: "dev_1",
      timestamp,
    },
    rule_results: [],
    anomaly_score: 0.7,
    account_history: [],
    linked_accounts: null,
  };
}

function fixture(): ReplayFile {
  return {
    seed: 42,
    rate: 20,
    throughput: [10, 12, 8, 20, 4],
    alerts: [
      { offset_ms: 400, detail: detail(2, "high", "2026-01-01T00:00:02Z") },
      { offset_ms: 100, detail: detail(1, "medium", "2026-01-01T00:00:01Z") },
      { offset_ms: 1200, detail: detail(3, "high", "2026-01-01T00:00:04Z") },
    ],
  };
}

describe("ReplayPlayer", () => {
  it("emits alerts in event-time order", () => {
    const player = new ReplayPlayer(fixture());
    const seen: number[] = [];
    player.subscribe((item) => seen.push(item.id));
    player.advanceTo(100);
    player.advanceTo(400);
    player.advanceTo(1200);
    expect(seen).toEqual([1, 2, 3]);
    expect(player.fetchAlerts({ limit: 10 }).items.map((item) => item.id)).toEqual([3, 2, 1]);
  });

  it("loops after a short pause and clears review state", () => {
    const player = new ReplayPlayer(fixture());
    const seen: number[] = [];
    let resets = 0;
    player.subscribe((item) => seen.push(item.id));
    player.onReset(() => {
      resets += 1;
    });
    player.advanceTo(1200);
    player.resolveAlert(1, "true_positive");
    expect(player.fetchAlert(1).alert.status).toBe("true_positive");
    const duration = player.durationMs();
    expect(duration).toBe(4000 + LOOP_PAUSE_MS);
    player.advanceTo(duration + 100);
    expect(resets).toBe(1);
    expect(seen).toEqual([1, 2, 3, 1]);
    expect(player.fetchAlert(1).alert.status).toBe("open");
    expect(player.fetchStats().resolved.true_positive).toBe(0);
  });

  it("updates in-memory review state and precision", () => {
    const player = new ReplayPlayer(fixture());
    player.advanceTo(1200);
    player.resolveAlert(1, "true_positive");
    player.resolveAlert(2, "false_positive");
    player.resolveAlert(3, "true_positive");
    const stats = player.fetchStats();
    expect(stats.resolved).toEqual({ true_positive: 2, false_positive: 1 });
    expect(stats.precision).toBeCloseTo(2 / 3);
    expect(stats.open_alerts).toEqual({ high: 0, medium: 0 });
    expect(player.fetchAlerts({ status: "true_positive", limit: 10 }).items).toHaveLength(2);
  });

  it("counts only alerts from the last playback minute", () => {
    const player = new ReplayPlayer({
      seed: 42,
      rate: 20,
      throughput: Array.from({ length: 90 }, () => 10),
      alerts: [
        { offset_ms: 0, detail: detail(1, "medium", "2026-01-01T00:00:01Z") },
        { offset_ms: 70_000, detail: detail(2, "high", "2026-01-01T00:01:10Z") },
      ],
    });
    player.advanceTo(70_000);
    expect(player.fetchStats().alerts_last_minute).toBe(1);
  });

  it("serves stats from the recorded throughput series", () => {
    const player = new ReplayPlayer(fixture());
    player.advanceTo(0);
    const start = player.fetchStats();
    expect(start.series).toHaveLength(60);
    expect(start.series[59]).toBe(10);
    expect(start.model_ready).toBe(true);
    player.advanceTo(2000);
    const later = player.fetchStats();
    expect(later.series[59]).toBe(8);
    expect(later.transactions_per_second).toBeGreaterThan(0);
    expect(later.total_transactions).toBe(30);
  });

  it("rejects detail for alerts that have not been emitted", () => {
    const player = new ReplayPlayer(fixture());
    player.advanceTo(100);
    expect(() => player.fetchAlert(3)).toThrow(/404/);
  });
});

describe("decodeReplay", () => {
  it("rebuilds account history from the shared ledger", () => {
    const compact: CompactReplayFile = {
      seed: 42,
      rate: 20,
      throughput: [2],
      ledger: [
        ["tx-1", "acc_1", "10.00", "2026-01-01T00:00:00Z", "low", "cafe"],
        ["tx-2", "acc_1", "40.00", "2026-01-01T00:00:02Z", "high", "shop"],
        ["tx-3", "acc_2", "12.00", "2026-01-01T00:00:01Z", null, "mart"],
      ],
      alerts: [
        {
          offset_ms: 50,
          id: 9,
          level: "high",
          risk: 81,
          reasons: ["amount is unusually high for this account"],
          amount: "40.00",
          currency: "USD",
          merchant_id: "shop",
          merchant_category: "grocery",
          account_id: "acc_1",
          card_id: "card_1",
          timestamp: "2026-01-01T00:00:02Z",
          transaction_id: "tx-2",
          device_id: "dev_1",
          lat: 40.7,
          lon: -74,
        },
      ],
    };
    const decoded = decodeReplay(compact);
    expect(decoded.alerts).toHaveLength(1);
    expect(decoded.alerts[0]?.detail.account_history.map((item) => item.id)).toEqual(["tx-1"]);
    expect(decoded.alerts[0]?.detail.transaction.device_id).toBe("dev_1");
    expect(decoded.alerts[0]?.detail.alert.reasons[0]).toContain("unusually high");
  });
});
