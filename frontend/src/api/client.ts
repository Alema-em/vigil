import type {
  AlertDetail,
  AlertItem,
  AlertListResponse,
  AlertStatus,
  HealthResponse,
  ResolveStatus,
  StatsResponse,
} from "./types";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  if (!response.ok) {
    throw new Error(`${response.status} ${path}`);
  }
  return (await response.json()) as T;
}

export function fetchAlerts(params?: {
  limit?: number;
  cursor?: number;
  level?: string;
  status?: AlertStatus;
}): Promise<AlertListResponse> {
  const query = new URLSearchParams();
  if (params?.limit !== undefined) query.set("limit", String(params.limit));
  if (params?.cursor !== undefined) query.set("cursor", String(params.cursor));
  if (params?.level) query.set("level", params.level);
  if (params?.status) query.set("status", params.status);
  const suffix = query.size > 0 ? `?${query.toString()}` : "";
  return request<AlertListResponse>(`/api/alerts${suffix}`);
}

export function fetchAlert(id: number): Promise<AlertDetail> {
  return request<AlertDetail>(`/api/alerts/${id}`);
}

export function resolveAlert(id: number, status: ResolveStatus): Promise<AlertItem> {
  return request(`/api/alerts/${id}/resolve`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status }),
  });
}

export function fetchStats(): Promise<StatsResponse> {
  return request<StatsResponse>("/api/stats");
}

export function fetchHealth(): Promise<HealthResponse> {
  return request<HealthResponse>("/api/health");
}

export function alertsSocketUrl(): string {
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${protocol}//${window.location.host}/ws/alerts`;
}
