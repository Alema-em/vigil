import type {
  AlertDetail,
  AlertItem,
  AlertListResponse,
  AlertStatus,
  HealthResponse,
  ResolveStatus,
  StatsResponse,
} from "../api/types";
import { decodeReplay } from "./decode";
import type { CompactReplayFile, ReplayFile } from "./types";

export const LOOP_PAUSE_MS = 3000;
const SERIES_LEN = 60;

export type AlertListener = (item: AlertItem) => void;
export type ResetListener = () => void;

function cloneDetail(detail: AlertDetail, status: AlertStatus, createdAt: string): AlertDetail {
  return {
    ...detail,
    alert: { ...detail.alert, status, created_at: createdAt },
    transaction: { ...detail.transaction },
    rule_results: detail.rule_results.map((row) => ({ ...row })),
    account_history: detail.account_history.map((row) => ({ ...row })),
    linked_accounts: detail.linked_accounts
      ? {
          accounts: detail.linked_accounts.accounts.map((row) => ({ ...row })),
          shared_device_ids: [...detail.linked_accounts.shared_device_ids],
          open_alert_count: detail.linked_accounts.open_alert_count,
        }
      : null,
  };
}

export class ReplayPlayer {
  private readonly file: ReplayFile;
  private readonly now: () => number;
  private readonly schedule: (fn: () => void, ms: number) => number;
  private readonly cancel: (id: number) => void;
  private startedAt: number | null = null;
  private playedMs = 0;
  private timer: number | null = null;
  private loopIndex = 0;
  private nextIndex = 0;
  private emitted: AlertItem[] = [];
  private details = new Map<number, AlertDetail>();
  private emittedAt = new Map<number, number>();
  private alertListeners = new Set<AlertListener>();
  private resetListeners = new Set<ResetListener>();

  constructor(
    file: ReplayFile,
    options?: {
      now?: () => number;
      schedule?: (fn: () => void, ms: number) => number;
      cancel?: (id: number) => void;
    },
  ) {
    this.file = {
      ...file,
      alerts: [...file.alerts].sort((left, right) => {
        if (left.offset_ms !== right.offset_ms) {
          return left.offset_ms - right.offset_ms;
        }
        return left.detail.alert.id - right.detail.alert.id;
      }),
    };
    this.now = options?.now ?? (() => Date.now());
    this.schedule = options?.schedule ?? ((fn, ms) => window.setTimeout(fn, ms));
    this.cancel = options?.cancel ?? ((id) => window.clearTimeout(id));
  }

  get alertCount(): number {
    return this.file.alerts.length;
  }

  durationMs(): number {
    const last = this.file.alerts[this.file.alerts.length - 1];
    const lastOffset = last ? last.offset_ms : 0;
    const seriesMs = Math.max(0, this.file.throughput.length - 1) * 1000;
    return Math.max(lastOffset, seriesMs) + LOOP_PAUSE_MS;
  }

  start(): void {
    if (this.startedAt !== null) {
      return;
    }
    this.startedAt = this.now();
    this.tick();
  }

  stop(): void {
    if (this.timer !== null) {
      this.cancel(this.timer);
      this.timer = null;
    }
    this.startedAt = null;
  }

  subscribe(listener: AlertListener): () => void {
    this.alertListeners.add(listener);
    return () => {
      this.alertListeners.delete(listener);
    };
  }

  onReset(listener: ResetListener): () => void {
    this.resetListeners.add(listener);
    return () => {
      this.resetListeners.delete(listener);
    };
  }

  advanceTo(elapsedMs: number): void {
    const duration = this.durationMs();
    const safeElapsed = Math.max(0, elapsedMs);
    this.playedMs = safeElapsed;
    const loopIndex = duration === 0 ? 0 : Math.floor(safeElapsed / duration);
    const within = duration === 0 ? 0 : safeElapsed % duration;
    if (loopIndex !== this.loopIndex) {
      this.resetLoop();
      this.loopIndex = loopIndex;
    }
    while (this.nextIndex < this.file.alerts.length) {
      const row = this.file.alerts[this.nextIndex];
      if (!row || row.offset_ms > within) {
        break;
      }
      this.emit(row.detail, row.offset_ms, within);
      this.nextIndex += 1;
    }
  }

  fetchAlerts(params?: {
    limit?: number;
    cursor?: number;
    level?: string;
    status?: AlertStatus;
  }): AlertListResponse {
    const limit = params?.limit ?? 50;
    let items = [...this.emitted].sort((left, right) => right.id - left.id);
    const cursor = params?.cursor;
    if (cursor !== undefined) {
      items = items.filter((item) => item.id < cursor);
    }
    if (params?.level) {
      items = items.filter((item) => item.level === params.level);
    }
    if (params?.status) {
      items = items.filter((item) => item.status === params.status);
    }
    const page = items.slice(0, limit);
    const last = page[page.length - 1];
    const next_cursor = items.length > limit && last ? last.id : null;
    return { items: page, next_cursor };
  }

  fetchAlert(id: number): AlertDetail {
    const detail = this.details.get(id);
    if (!detail) {
      throw new Error(`404 /alerts/${id}`);
    }
    return cloneDetail(detail, detail.alert.status, detail.alert.created_at);
  }

  resolveAlert(id: number, status: ResolveStatus): AlertItem {
    const detail = this.details.get(id);
    if (!detail) {
      throw new Error(`404 /alerts/${id}`);
    }
    const updated = { ...detail.alert, status };
    this.details.set(id, { ...detail, alert: updated });
    this.emitted = this.emitted.map((item) => (item.id === id ? updated : item));
    return { ...updated };
  }

  fetchStats(): StatsResponse {
    const elapsed = this.elapsedMs();
    const duration = this.durationMs();
    const within = duration === 0 ? 0 : elapsed % duration;
    const second = Math.floor(within / 1000);
    const series = this.seriesAt(second);
    const lastTen = series.slice(-10);
    const txLastTen = lastTen.reduce((sum, value) => sum + value, 0);
    const windowStart = within - 60_000;
    let alertsLastMinute = 0;
    for (const stamp of this.emittedAt.values()) {
      if (stamp >= windowStart && stamp <= within) {
        alertsLastMinute += 1;
      }
    }
    let high = 0;
    let medium = 0;
    let truePositive = 0;
    let falsePositive = 0;
    for (const item of this.emitted) {
      if (item.status === "open" && item.level === "high") high += 1;
      if (item.status === "open" && item.level === "medium") medium += 1;
      if (item.status === "true_positive") truePositive += 1;
      if (item.status === "false_positive") falsePositive += 1;
    }
    const reviewed = truePositive + falsePositive;
    const playedSeconds = Math.min(second + 1, this.file.throughput.length);
    let total = 0;
    for (let i = 0; i < playedSeconds; i += 1) {
      total += this.file.throughput[i] ?? 0;
    }
    return {
      transactions_per_second: txLastTen / 10,
      series,
      alerts_last_minute: alertsLastMinute,
      open_alerts: { high, medium },
      resolved: { true_positive: truePositive, false_positive: falsePositive },
      precision: reviewed === 0 ? null : truePositive / reviewed,
      model_ready: true,
      total_transactions: total,
    };
  }

  fetchHealth(): HealthResponse {
    return { status: "ok", model_ready: true };
  }

  snapshot(): AlertItem[] {
    return [...this.emitted].sort((left, right) => right.id - left.id);
  }

  private elapsedMs(): number {
    if (this.startedAt === null) {
      return this.playedMs;
    }
    return Math.max(this.playedMs, this.now() - this.startedAt);
  }

  private tick = (): void => {
    this.advanceTo(this.elapsedMs());
    this.timer = this.schedule(this.tick, 50);
  };

  private emit(detail: AlertDetail, offsetMs: number, withinMs: number): void {
    const age = Math.max(0, withinMs - offsetMs);
    const createdAt = new Date(this.now() - age).toISOString();
    const stored = cloneDetail(detail, "open", createdAt);
    this.details.set(stored.alert.id, stored);
    this.emittedAt.set(stored.alert.id, offsetMs);
    this.emitted = [stored.alert, ...this.emitted.filter((item) => item.id !== stored.alert.id)];
    for (const listener of this.alertListeners) {
      listener({ ...stored.alert });
    }
  }

  private resetLoop(): void {
    this.nextIndex = 0;
    this.emitted = [];
    this.details.clear();
    this.emittedAt.clear();
    for (const listener of this.resetListeners) {
      listener();
    }
  }

  private seriesAt(second: number): number[] {
    const series = Array.from({ length: SERIES_LEN }, () => 0);
    for (let i = 0; i < SERIES_LEN; i += 1) {
      const source = second - (SERIES_LEN - 1 - i);
      if (source >= 0) {
        series[i] = this.file.throughput[source] ?? 0;
      }
    }
    return series;
  }
}

let player: ReplayPlayer | null = null;
let loading: Promise<ReplayPlayer> | null = null;

export function setReplayPlayerForTests(next: ReplayPlayer | null): void {
  player = next;
  loading = next ? Promise.resolve(next) : null;
}

export async function loadReplayPlayer(): Promise<ReplayPlayer> {
  if (player) {
    return player;
  }
  if (!loading) {
    loading = fetch(`${import.meta.env.BASE_URL}demo/replay.json`).then(async (response) => {
      if (!response.ok) {
        throw new Error("replay file missing");
      }
      const file = decodeReplay((await response.json()) as CompactReplayFile);
      const next = new ReplayPlayer(file);
      next.start();
      player = next;
      return next;
    });
  }
  return loading;
}
