export type LensKey =
  | "bedrock_finops"
  | "agentops"
  | "prompt_analytics"
  | "rag_optimization"
  | "latency_analysis"
  | "storage_optimization";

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
