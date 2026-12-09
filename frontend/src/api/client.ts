import type {
  AuthMeResponse,
  ConfigStatusResponse,
  DashboardEnvelope,
  DashboardViewKey,
  FilterOptionsResponse,
  GlobalFilterState,
  StatusResponse,
} from "../types/api";

const TOKEN_KEY = "aws_ops_daemon_api_token";

export function getStoredToken(): string {
  return localStorage.getItem(TOKEN_KEY) ?? "";
}

export function setStoredToken(token: string): void {
  if (token) {
    localStorage.setItem(TOKEN_KEY, token);
  } else {
    localStorage.removeItem(TOKEN_KEY);
  }
}

function authHeaders(): HeadersInit {
  const token = getStoredToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function apiGet<T>(path: string): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, { headers: { Accept: "application/json", ...authHeaders() } });
  } catch {
    throw new Error(
      `Network error calling ${path}. Is the API running on http://127.0.0.1:8080 with Vite proxy?`,
    );
  }
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(`${response.status}: ${detail || response.statusText}`);
  }
  return (await response.json()) as T;
}

export function filtersToQuery(filters: GlobalFilterState): string {
  const params = new URLSearchParams();
  const entries: Array<[string, string | number | boolean]> = [
    ["account_id", filters.account_id],
    ["region", filters.region],
    ["environment", filters.environment],
    ["application", filters.application],
    ["model", filters.model],
    ["user_fingerprint", filters.user_fingerprint],
    ["start_date", filters.start_date],
    ["end_date", filters.end_date],
    ["demo", filters.demo],
    ["page", filters.page],
    ["page_size", filters.page_size],
    ["sort_by", filters.sort_by],
    ["sort_dir", filters.sort_dir],
  ];
  for (const [key, value] of entries) {
    if (value === "" || value === null || value === undefined) continue;
    params.set(key, String(value));
  }
  return params.toString();
}

const VIEW_PATHS: Record<DashboardViewKey, string> = {
  overview: "/api/v1/dashboard/overview",
  models: "/api/v1/dashboard/costs/models",
  applications: "/api/v1/dashboard/applications",
  users: "/api/v1/dashboard/users",
  prompts: "/api/v1/dashboard/prompts",
  agents: "/api/v1/dashboard/agents",
  latency: "/api/v1/dashboard/latency",
  rag: "/api/v1/dashboard/rag",
  storage: "/api/v1/dashboard/storage",
  anomalies: "/api/v1/dashboard/anomalies",
  recommendations: "/api/v1/dashboard/recommendations",
  optimization_tracking: "/api/v1/dashboard/optimization-tracking",
  simulator: "/api/v1/dashboard/simulator",
  graph: "/api/v1/dashboard/graph",
  coverage: "/api/v1/dashboard/coverage",
  drilldown: "/api/v1/dashboard/costs/drilldown",
};

export async function fetchConfigStatus(): Promise<ConfigStatusResponse> {
  return apiGet<ConfigStatusResponse>("/config/status");
}

export async function fetchStatus(): Promise<StatusResponse> {
  return apiGet<StatusResponse>("/status");
}

export async function fetchAuthMe(): Promise<AuthMeResponse> {
  return apiGet<AuthMeResponse>("/api/v1/auth/me");
}

export async function fetchFilterOptions(filters: GlobalFilterState): Promise<FilterOptionsResponse> {
  return apiGet<FilterOptionsResponse>(`/api/v1/filters/options?${filtersToQuery(filters)}`);
}

export async function fetchDashboardView(
  view: DashboardViewKey,
  filters: GlobalFilterState,
  extra: Record<string, string> = {},
): Promise<DashboardEnvelope> {
  const params = new URLSearchParams(filtersToQuery(filters));
  for (const [key, value] of Object.entries(extra)) {
    if (value) params.set(key, value);
  }
  return apiGet<DashboardEnvelope>(`${VIEW_PATHS[view]}?${params.toString()}`);
}

export async function exportDashboardView(
  view: string,
  filters: GlobalFilterState,
  format: "csv" | "json" | "markdown",
): Promise<{ filename: string; body: string; contentType: string }> {
  const params = new URLSearchParams(filtersToQuery(filters));
  params.set("format", format);
  params.set("as_attachment", "false");
  const payload = await apiGet<{
    filename: string;
    body: string;
    content_type: string;
  }>(`/api/v1/dashboard/export/${view}?${params.toString()}`);
  return {
    filename: payload.filename,
    body: payload.body,
    contentType: payload.content_type,
  };
}
