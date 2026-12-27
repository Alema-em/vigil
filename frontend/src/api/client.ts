import type {
  AlertDetail,
  AlertItem,
  AlertListResponse,
  AlertStatus,
  HealthResponse,
  ResolveStatus,
  StatsResponse,
} from "./types";
import { loadReplayPlayer } from "../demo/replay";

const DEMO = import.meta.env.VITE_DEMO === "1";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  if (!response.ok) {
    throw new Error(`${response.status} ${path}`);
  }
  return (await response.json()) as T;
}

export async function fetchAlerts(params?: {
  limit?: number;
  cursor?: number;
  level?: string;
  status?: AlertStatus;
}): Promise<AlertListResponse> {
  if (DEMO) {
    const replay = await loadReplayPlayer();
    return replay.fetchAlerts(params);
  }
  const query = new URLSearchParams();
  if (params?.limit !== undefined) query.set("limit", String(params.limit));
  if (params?.cursor !== undefined) query.set("cursor", String(params.cursor));
  if (params?.level) query.set("level", params.level);
  if (params?.status) query.set("status", params.status);
  const suffix = query.size > 0 ? `?${query.toString()}` : "";
  return request<AlertListResponse>(`/api/alerts${suffix}`);
}

export async function fetchAlert(id: number): Promise<AlertDetail> {
  if (DEMO) {
    const replay = await loadReplayPlayer();
    return replay.fetchAlert(id);
  }
  return request<AlertDetail>(`/api/alerts/${id}`);
}

export async function resolveAlert(id: number, status: ResolveStatus): Promise<AlertItem> {
  if (DEMO) {
    const replay = await loadReplayPlayer();
    return replay.resolveAlert(id, status);
  }
  return request(`/api/alerts/${id}/resolve`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status }),
  });
}

export async function fetchStats(): Promise<StatsResponse> {
  if (DEMO) {
    const replay = await loadReplayPlayer();
    return replay.fetchStats();
  }
  return request<StatsResponse>("/api/stats");
}

export async function fetchHealth(): Promise<HealthResponse> {
  if (DEMO) {
    const replay = await loadReplayPlayer();
    return replay.fetchHealth();
  }
  return request<HealthResponse>("/api/health");
}

export function alertsSocketUrl(): string {
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${protocol}//${window.location.host}/ws/alerts`;
}
