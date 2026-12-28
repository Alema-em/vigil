import type { AlertDetail, AlertLevel, LinkedAccounts } from "../api/types";

export interface ReplayAlert {
  offset_ms: number;
  detail: AlertDetail;
}

export interface ReplayFile {
  seed: number;
  rate: number;
  throughput: number[];
  alerts: ReplayAlert[];
}

export type LedgerRow = [
  id: string,
  account_id: string,
  amount: string,
  timestamp: string,
  risk_level: string | null,
  merchant_id: string,
];

export interface CompactAlert {
  offset_ms: number;
  id: number;
  level: AlertLevel;
  risk: number;
  reasons: string[];
  amount: string;
  currency: string;
  merchant_id: string;
  merchant_category: string;
  account_id: string;
  card_id: string;
  timestamp: string;
  transaction_id: string;
  device_id: string;
  lat: number;
  lon: number;
  linked_accounts?: LinkedAccounts | null;
}

export interface CompactReplayFile {
  seed: number;
  rate: number;
  throughput: number[];
  ledger: LedgerRow[];
  alerts: CompactAlert[];
}
