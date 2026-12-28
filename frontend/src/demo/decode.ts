import type { AlertDetail, HistoryItem } from "../api/types";
import type { CompactReplayFile, LedgerRow, ReplayFile } from "./types";

const HISTORY_LIMIT = 20;

function historyFor(ledger: LedgerRow[], accountId: string, timestamp: string, currentId: string): HistoryItem[] {
  const prior = ledger.filter(
    (row) => row[1] === accountId && row[0] !== currentId && row[3] < timestamp,
  );
  return prior.slice(-HISTORY_LIMIT).map((row) => ({
    id: row[0],
    amount: row[2],
    timestamp: row[3],
    risk_score: null,
    risk_level: row[4],
    merchant_id: row[5],
  }));
}

export function decodeReplay(file: CompactReplayFile): ReplayFile {
  const ledger = [...file.ledger].sort((left, right) => {
    if (left[1] !== right[1]) {
      return left[1].localeCompare(right[1]);
    }
    if (left[3] !== right[3]) {
      return left[3] < right[3] ? -1 : 1;
    }
    return left[0].localeCompare(right[0]);
  });

  return {
    seed: file.seed,
    rate: file.rate,
    throughput: file.throughput,
    alerts: file.alerts.map((row) => {
      const detail: AlertDetail = {
        alert: {
          id: row.id,
          level: row.level,
          risk: row.risk,
          reasons: row.reasons,
          status: "open",
          created_at: row.timestamp,
          amount: row.amount,
          currency: row.currency,
          merchant_id: row.merchant_id,
          merchant_category: row.merchant_category,
          account_id: row.account_id,
          card_id: row.card_id,
          timestamp: row.timestamp,
        },
        transaction: {
          id: row.transaction_id,
          card_id: row.card_id,
          account_id: row.account_id,
          merchant_id: row.merchant_id,
          merchant_category: row.merchant_category,
          amount: row.amount,
          currency: row.currency,
          lat: row.lat,
          lon: row.lon,
          device_id: row.device_id,
          timestamp: row.timestamp,
        },
        rule_results: [],
        anomaly_score: null,
        account_history: historyFor(ledger, row.account_id, row.timestamp, row.transaction_id),
        linked_accounts: row.linked_accounts ?? null,
      };
      return { offset_ms: row.offset_ms, detail };
    }),
  };
}
