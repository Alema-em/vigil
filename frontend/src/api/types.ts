export type AlertLevel = "medium" | "high";
export type AlertStatus = "open" | "true_positive" | "false_positive";
export type ResolveStatus = "true_positive" | "false_positive";
export type StreamStatus = "watching" | "reconnecting" | "offline";

export interface AlertItem {
  id: number;
  level: AlertLevel;
  risk: number;
  reasons: string[];
  status: AlertStatus;
  created_at: string;
  amount: string;
  currency: string;
  merchant_id: string;
  merchant_category: string;
  account_id: string;
  card_id: string;
  timestamp: string;
}

export interface AlertListResponse {
  items: AlertItem[];
  next_cursor: number | null;
}

export interface RuleResultOut {
  name: string;
  triggered: boolean;
  score: number;
  reason: string;
}

export interface HistoryItem {
  id: string;
  amount: string;
  timestamp: string;
  risk_score: number | null;
  risk_level: string | null;
  merchant_id: string;
}

export interface Transaction {
  id: string;
  card_id: string;
  account_id: string;
  merchant_id: string;
  merchant_category: string;
  amount: string;
  currency: string;
  lat: number;
  lon: number;
  device_id: string;
  timestamp: string;
}

export interface LinkedAccount {
  account_id: string;
  latest_alert_id: number | null;
}

export interface LinkedAccounts {
  accounts: LinkedAccount[];
  shared_device_ids: string[];
  open_alert_count: number;
}

export interface AlertDetail {
  alert: AlertItem;
  transaction: Transaction;
  rule_results: RuleResultOut[];
  anomaly_score: number | null;
  account_history: HistoryItem[];
  linked_accounts: LinkedAccounts | null;
}

export interface StatsResponse {
  transactions_per_second: number;
  series: number[];
  alerts_last_minute: number;
  open_alerts: { high: number; medium: number };
  resolved: { true_positive: number; false_positive: number };
  precision: number | null;
  model_ready: boolean;
  total_transactions: number;
}

export interface HealthResponse {
  status: "ok";
  model_ready: boolean;
}

export interface AlertEnvelope {
  type: "alert";
  v: 1;
  data: AlertItem;
}

export interface PingEnvelope {
  type: "ping";
}

export interface LaggedEnvelope {
  type: "lagged";
}

export type SocketMessage = AlertEnvelope | PingEnvelope | LaggedEnvelope;
