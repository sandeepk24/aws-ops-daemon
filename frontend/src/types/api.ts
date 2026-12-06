export type LensKey =
  | "bedrock_finops"
  | "agentops"
  | "prompt_analytics"
  | "rag_optimization"
  | "latency_analysis"
  | "storage_optimization";

export type CostBasis =
  | "actual"
  | "estimated"
  | "allocated"
  | "unattributed"
  | "projected"
  | "missing";

export type DataState = "AVAILABLE" | "PARTIAL" | "MISSING" | "ERROR";

export interface ConfigStatusResponse {
  read_only: boolean;
  allow_llm_invocations: boolean;
  enabled_accounts: number;
  default_region: string;
}

export interface LensStatusItem {
  lens: LensKey;
  collector_stub: boolean;
  analytics_stub: boolean;
  recommendation_stub: boolean;
}

export interface StatusResponse {
  lenses: LensStatusItem[];
}

export interface AuthMeResponse {
  username: string;
  role: string;
  auth_enabled: boolean;
  prompt_analytics_allowed: boolean;
  demo_mode_configured: boolean;
}

export interface DataProvenance {
  mode: "live" | "synthetic_demo";
  demo_label: string | null;
  notes: string[];
}

export interface CostAmount {
  amount_usd: number | null;
  basis: CostBasis;
  label: string;
}

export interface MissingDataBanner {
  state: DataState;
  message: string;
}

export interface TrendPoint {
  period: string;
  actual_usd: number | null;
  estimated_usd: number | null;
  invocations: number | null;
}

export interface TableColumn {
  key: string;
  label: string;
  sortable: boolean;
}

export interface PaginatedTable {
  columns: TableColumn[];
  rows: Record<string, unknown>[];
  page: number;
  page_size: number;
  total_rows: number;
  sort_by: string;
  sort_dir: "asc" | "desc";
}

export interface WaterfallSegment {
  name: string;
  start_ms: number;
  duration_ms: number;
  category: string | null;
}

export interface DashboardEnvelope {
  view: string;
  title: string;
  provenance: DataProvenance;
  missing: MissingDataBanner | null;
  filters_applied: Record<string, unknown>;
  kpis: CostAmount[];
  trends: TrendPoint[];
  table: PaginatedTable | null;
  waterfalls: WaterfallSegment[][];
  comparisons: Record<string, unknown>[];
  graph: { nodes?: Record<string, unknown>[]; edges?: Record<string, unknown>[] } | null;
  details: Record<string, unknown>;
  notes: string[];
}

export interface FilterOptionsResponse {
  accounts: string[];
  regions: string[];
  environments: string[];
  applications: string[];
  models: string[];
  user_fingerprints: string[];
  provenance: DataProvenance;
}

export interface GlobalFilterState {
  account_id: string;
  region: string;
  environment: string;
  application: string;
  model: string;
  user_fingerprint: string;
  start_date: string;
  end_date: string;
  demo: boolean;
  page: number;
  page_size: number;
  sort_by: string;
  sort_dir: "asc" | "desc";
}

export type DashboardViewKey =
  | "overview"
  | "models"
  | "applications"
  | "users"
  | "prompts"
  | "agents"
  | "latency"
  | "rag"
  | "storage"
  | "anomalies"
  | "recommendations"
  | "optimization_tracking"
  | "simulator"
  | "graph"
  | "coverage"
  | "drilldown";
