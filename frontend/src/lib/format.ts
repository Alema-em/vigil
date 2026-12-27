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

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function formatAxisTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return "—";
  }
  const day = date.getUTCDate();
  const month = MONTHS[date.getUTCMonth()] ?? "Jan";
  const hours = String(date.getUTCHours()).padStart(2, "0");
  const minutes = String(date.getUTCMinutes()).padStart(2, "0");
  return `${day} ${month} ${hours}:${minutes}`;
}

export function formatArrival(iso: string, nowMs: number = Date.now()): string {
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) {
    return "—";
  }
  const delta = Math.max(0, Math.round((nowMs - then) / 1000));
  if (delta < 60) {
    return "just now";
  }
  if (delta < 3600) {
    return `${Math.floor(delta / 60)} min ago`;
  }
  return formatClock(iso);
}

function utcDay(date: Date): string {
  const year = date.getUTCFullYear();
  const month = String(date.getUTCMonth() + 1).padStart(2, "0");
  const day = String(date.getUTCDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

export function formatPaymentTime(iso: string, now: Date = new Date()): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return "—";
  }
  const clock = formatClock(iso);
  if (utcDay(date) === utcDay(now)) {
    return clock;
  }
  return `${utcDay(date)} ${clock}`;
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

export function reviewedCount(truePositives: number, falsePositives: number): number {
  return truePositives + falsePositives;
}

export function formatPrecisionNote(truePositives: number, falsePositives: number): string {
  const reviewed = reviewedCount(truePositives, falsePositives);
  if (reviewed < 5) {
    return "fewer than 5 alerts reviewed";
  }
  if (falsePositives === 0) {
    return `${reviewed} reviewed, all confirmed fraud`;
  }
  if (truePositives === 0) {
    return `${reviewed} reviewed, none confirmed fraud`;
  }
  return `${reviewed} reviewed, ${truePositives} confirmed fraud`;
}
