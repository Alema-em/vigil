export function formatCurrency(amount: string, currency: string): string {
  const value = Number(amount);
  if (!Number.isFinite(value)) {
    return `${amount} ${currency}`;
  }
  return `${value.toFixed(2)} ${currency}`;
}

export function formatClock(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return "—";
  }
  const hours = String(date.getUTCHours()).padStart(2, "0");
  const minutes = String(date.getUTCMinutes()).padStart(2, "0");
  const seconds = String(date.getUTCSeconds()).padStart(2, "0");
  return `${hours}:${minutes}:${seconds}`;
}

export function formatRelative(iso: string, nowMs: number = Date.now()): string {
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) {
    return "—";
  }
  const delta = Math.max(0, Math.round((nowMs - then) / 1000));
  if (delta < 60) {
    return `${delta}s ago`;
  }
  if (delta < 3600) {
    return `${Math.floor(delta / 60)}m ago`;
  }
  return `${Math.floor(delta / 3600)}h ago`;
}

export function riskLabel(level: "medium" | "high"): string {
  return level === "high" ? "HIGH" : "MED";
}

export function formatAlertNo(id: number): string {
  return `No. ${String(id).padStart(6, "0")}`;
}

export function formatPrecision(value: number | null): string {
  if (value === null) {
    return "—";
  }
  return value.toFixed(2);
}
