import type {
  AnalyticsSummaryOut,
  AnomalyEventOut,
  DeviceSummaryOut,
  HealthOut,
  InferenceSummaryOut,
  LatestReadingOut,
  MLPredictOut,
  MLStatusOut,
  ReadingOut,
} from "../types/api";

const STORAGE_BASE_URL = "gridguard_api_base_url";
const STORAGE_API_KEY = "gridguard_api_key";

export function getApiBaseUrl(): string {
  const saved = localStorage.getItem(STORAGE_BASE_URL);
  if (saved && saved.trim()) {
    return saved.trim().replace(/\/+$/, "");
  }
  const envUrl = import.meta.env.VITE_API_BASE_URL as string | undefined;
  return (envUrl && envUrl.trim()) || "/api/v1";
}

export function setApiConfig(baseUrl: string, apiKey: string): void {
  const trimmedUrl = baseUrl.trim().replace(/\/+$/, "");
  if (trimmedUrl) {
    localStorage.setItem(STORAGE_BASE_URL, trimmedUrl);
  } else {
    localStorage.removeItem(STORAGE_BASE_URL);
  }
  if (apiKey.trim()) {
    localStorage.setItem(STORAGE_API_KEY, apiKey.trim());
  } else {
    localStorage.removeItem(STORAGE_API_KEY);
  }
}

export function getStoredApiKey(): string {
  return localStorage.getItem(STORAGE_API_KEY) || "";
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${getApiBaseUrl()}${path}`;
  const headers = new Headers(init?.headers);
  if (!headers.has("Content-Type") && init?.body) {
    headers.set("Content-Type", "application/json");
  }
  const apiKey = getStoredApiKey();
  if (apiKey) {
    headers.set("X-API-Key", apiKey);
  }

  const res = await fetch(url, { ...init, headers });
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(`HTTP ${res.status}: ${text || res.statusText}`);
  }
  return (await res.json()) as T;
}

export const apiClient = {
  getHealth: () => requestJson<HealthOut>("/health"),
  getLatestReading: (deviceId?: string) =>
    requestJson<LatestReadingOut>(
      `/readings/latest${deviceId ? `?device_id=${encodeURIComponent(deviceId)}` : ""}`
    ),
  getReadingsHistory: (params: {
    device_id?: string;
    start_time?: string;
    end_time?: string;
    limit?: number;
  }) => {
    const qs = new URLSearchParams();
    if (params.device_id) qs.set("device_id", params.device_id);
    if (params.start_time) qs.set("start_time", params.start_time);
    if (params.end_time) qs.set("end_time", params.end_time);
    if (params.limit) qs.set("limit", String(params.limit));
    const query = qs.toString();
    return requestJson<ReadingOut[]>(`/readings/history${query ? `?${query}` : ""}`);
  },
  getAnalyticsSummary: (deviceId?: string) =>
    requestJson<AnalyticsSummaryOut>(
      `/analytics/summary${deviceId ? `?device_id=${encodeURIComponent(deviceId)}` : ""}`
    ),
  getAnomalies: (deviceId?: string, limit = 100) => {
    const qs = new URLSearchParams({ limit: String(limit) });
    if (deviceId) qs.set("device_id", deviceId);
    return requestJson<AnomalyEventOut[]>(`/anomalies?${qs.toString()}`);
  },
  confirmAnomalyLabel: (eventId: number, confirmedLabel: string) =>
    requestJson<AnomalyEventOut>(`/anomalies/${eventId}/label`, {
      method: "POST",
      body: JSON.stringify({ confirmed_label: confirmedLabel }),
    }),
  getDevices: () => requestJson<DeviceSummaryOut[]>("/devices"),
  getMLStatus: () => requestJson<MLStatusOut>("/ml/status"),
  getRecentPredictions: (limit = 25) =>
    requestJson<InferenceSummaryOut[]>(`/ml/predictions/recent?limit=${limit}`),
  predictProbe: (payload: {
    voltage: number | null;
    current: number | null;
    power: number | null;
    frequency: number | null;
    power_factor: number | null;
  }) =>
    requestJson<MLPredictOut>("/ml/predict", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};
