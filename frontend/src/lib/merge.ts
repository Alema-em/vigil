import type { AlertItem } from "../api/types";

export const ALERT_CAP = 500;

export function mergeAlerts(existing: AlertItem[], incoming: AlertItem[]): AlertItem[] {
  const byId = new Map<number, AlertItem>();
  for (const item of existing) {
    byId.set(item.id, item);
  }
  for (const item of incoming) {
    byId.set(item.id, item);
  }
  return [...byId.values()].sort((a, b) => b.id - a.id).slice(0, ALERT_CAP);
}
