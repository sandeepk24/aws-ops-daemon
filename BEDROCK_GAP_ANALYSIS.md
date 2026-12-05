# Bedrock Gap Analysis — AWS AI Lens (`aws-ops-daemon`)

**Assessment date:** 2026-12-05  
**Scope:** Existing repository only — Bedrock cost, latency, prompt, and model optimization readiness.  
**Constraints honored:** enhance-in-place; retain SQLite; no DuckDB; no new application/agent; no Bedrock model invocations; reuse IAM + `config.yaml`.  
**Method:** Code-verified audit of collectors, schemas, APIs, frontend, rulesets, and tests. No application code was modified for this assessment.

Companion plan: [`BEDROCK_ENHANCEMENT_PLAN.md`](./BEDROCK_ENHANCEMENT_PLAN.md).

---

## 1. Executive summary

The platform already has strong architectural guardrails for a Bedrock optimization lens: read-only defaults, catalogued AWS APIs, CUR/CE collection with double-counting prevention, Pricing API `MISSING` discipline, HMAC principal attribution, ExtendedStatistics percentiles (refusing averaged globals), YAML deterministic recommendations with exclusivity groups, and a 14-page React dashboard.

The **strategic gap is not missing collectors** — it is **metric derivation and surfacing**. Several YAML recommendation rules and dashboard views are dormant or aggregate-only because snapshot `metrics` omit the fields the rules require, and dashboard adapters often return a single synthetic “aggregate” row instead of the rich findings already stored in snapshot payloads.

---

## 2. Module inventory (Bedrock-relevant)

| Module | Primary paths | Role |
|--------|---------------|------|
| Inventory | `src/aws_ops_daemon/inventory/` | Discover models, profiles, PT, agents, KBs, logging; graph edges |
| FinOps | `src/aws_ops_daemon/finops/` | CUR/CE/Pricing, attribution, anomalies, estimates, SQLite snapshots |
| Prompts | `src/aws_ops_daemon/prompts/` | Invocation-log parse, HMAC fingerprints, expensive/duplicate/bloat analytics |
| Latency | `src/aws_ops_daemon/latency/` | CW metric discovery, ExtendedStatistics, rates, bottlenecks |
| RAG | `src/aws_ops_daemon/rag/` | KB chunking/ingestion analytics, optional Retrieve (gated) |
| AgentOps | `src/aws_ops_daemon/agentops/` | AgentCore/X-Ray/OTel graphs, loops, estimated costs |
| Storage opt | `src/aws_ops_daemon/storage_opt/` | S3 Inventory/Lens, vector store association |
| Recommendations | `src/aws_ops_daemon/recommendations/` | YAML engine + legacy per-lens stubs |
| Dashboard API | `src/aws_ops_daemon/api/dashboard/` | Authenticated views, pagination, demo mode |
| Frontend | `frontend/src/` | 14 nav pages via shared `DashboardView` |
| Telemetry SDK | `packages/bedrock_telemetry/` | Fail-open usage/span helpers (no collector duplication) |
| Ops/deploy | `src/aws_ops_daemon/ops/`, `deploy/` | Locked collect, budgets, reports, Compose |

---

## 3. Feature classification

Status legend: **fully_implemented** · **partially_implemented** · **missing** · **incorrect** · **redundant**

| Capability | Status | Evidence / gap |
|------------|--------|----------------|
| Bedrock inventory (models, profiles, PT, agents, KBs, logging) | **fully_implemented** | `inventory/discoverers/*`, `ResourceKind`, graph builders |
| Guardrails inventory | **missing** | No `ResourceKind.GUARDRAIL`; FinOps only categorizes spend via usage hints |
| CUR / CE Bedrock cost collection | **fully_implemented** | `finops/sources/cur_athena.py`, `cost_explorer.py`, service filters |
| Pricing API + freshness + MISSING | **fully_implemented** | `finops/pricing/catalog.py` `mark_stale_rates_missing`; never invent rates |
| Cost attribution (account/region/model/app/tags) | **partially_implemented** | Line items carry dimensions; CE tag allocation present; model often null from CE USAGE_TYPE parsing gaps |
| Double-counting CUR vs CE vs estimates | **fully_implemented** | `finops/attribution.prevent_double_counting`; estimates excluded from actuals |
| Invocation cost estimation from logs | **partially_implemented** | `estimate_invocation_cost` + prompt `estimated_usd`; coverage of unattributed rows tracked; not all adapters map every usage field |
| Prompt expensive / duplicate / bloat analytics | **fully_implemented** (engine) / **partially_implemented** (API) | `prompts/analytics.py` builds findings; dashboard `prompts()` returns 1 aggregate row |
| Prompt caching utilization metrics | **partially_implemented** | Tokens parsed (`cache_read_tokens`/`cache_write_tokens`) and stored; **`cache_hit_rate` / `cache_eligible_input_tokens` never written to snapshot metrics** → YAML `low_cache_utilization` dormant |
| User/principal attribution (HMAC, shared roles) | **fully_implemented** | `prompts/fingerprint.py`, `classify_principal`; raw ARNs stripped on persist |
| Latency percentiles (CW ExtendedStatistics) | **fully_implemented** (engine) / **partially_implemented** (API) | `latency/percentiles.py` refuses averaging; dashboard `latency()` returns aggregate only |
| Model performance comparison / right-sizing | **partially_implemented** | `latency/rates.py` builds per-grain `PerformanceRates`; not surfaced in dashboard rows; no cross-join to FinOps spend |
| Premium model spend share | **missing** (metric) | Anomalies use share threshold in `finops/anomalies.py`; YAML needs `premium_model_spend_share` + `estimated_model_spend_usd` which FinOps metrics omit |
| Knowledge Base / RAG analytics | **partially_implemented** | Chunking/ingestion/passive metrics exist; retrieve cost & quality gated; dashboard rows thin vs snapshot richness |
| AgentCore cost & loop detection | **fully_implemented** (engine) / **partially_implemented** (rates) | Graphs + findings; operator rates marked PARTIAL / not Pricing API |
| S3/vector storage tied to Bedrock | **partially_implemented** | Association via inventory/KB; Storage Lens preferred; no normalized join to FinOps KB spend |
| Deterministic recommendations + evidence | **fully_implemented** (engine) / **partially_implemented** (wiring) | YAML + evidence gates; many rules never fire because metrics bridge incomplete; Latency metrics not merged into dashboard recommend context |
| What-if / simulator | **fully_implemented** | `recommendations/engine/simulator.py`; dashboard simulator view |
| Dashboard model cost explorer | **fully_implemented** | Aggregates FinOps line items by `model` |
| Dashboard prompt / latency detail tables | **incorrect** (relative to available data) | Collapse rich snapshot findings into one “aggregate” row |
| Legacy per-lens `RecommendationRule` stubs | **redundant** (overlap) | `recommendations/bedrock_finops.py` etc. coexist with YAML engine; thinner evidence model |
| SQLite retention | **fully_implemented** | WAL + busy_timeout; no DuckDB |
| Schema migrations | **missing** | `CREATE TABLE IF NOT EXISTS` only — no versioned migrations for additive columns/tables |
| Normalized FinOps cost rows table | **missing** | All `CostLineItem`s only in `finops_snapshots.payload_json` |
| Bedrock Invoke / Converse in default mode | **fully_implemented** (blocked) | Feature flags + IAM Deny; do not change |

---

## 4. Critical dormant recommendation metrics

Rules in `recommendations/rulesets/v1/default.yaml` depend on metrics that collectors **do not currently emit** into snapshot `metrics` (or that the dashboard recommend bridge never loads):

| Metric | Required by rule | Where it should be produced | Current state |
|--------|------------------|-----------------------------|---------------|
| `cache_hit_rate` | `low_cache_utilization` | `prompts/service.py` from record token fields | **Not computed** |
| `cache_eligible_input_tokens` | `low_cache_utilization` | `prompts/service.py` / `prompts/analytics.py` | **Not computed** |
| `cache_read_tokens` / `cache_write_tokens` (totals) | evidence | Sum from records into metrics | Stored per-row only |
| `avg_input_tokens`, `p95_input_tokens` | `excessive_prompt_tokens` | From `distributions` or records | Distributions built but **not flattened into metrics** |
| `estimated_input_token_spend_usd` / `estimated_output_token_spend_usd` | several prompt rules | Prompt analytics + pricing estimates | **Not in metrics dict** |
| `premium_model_spend_share` | `expensive_model_selection` | `finops/service.py` from line items | Anomaly path exists; **metric not published** |
| `estimated_model_spend_usd` | `expensive_model_selection` | FinOps actual/estimated by model | **Not published as that key** |
| Agent/RAG metrics similarly | agent/RAG rules | respective `*/service.py` | Partially present; verify per-rule when enhancing |

Dashboard `recommendations()` (`api/dashboard/service.py`) merges metrics from FinOps, Prompts, AgentOps, RAG, Storage — **not Latency** — so latency-based rules cannot fire from the UI path even if latency metrics exist.

---

## 5. SQLite schema review

### 5.1 Tables (created in repository `initialize()`, no migration runner)

| Repository file | Tables | Indexes |
|-----------------|--------|---------|
| `db/repository.py` | `lens_snapshots` | — |
| `inventory/repository.py` | `inventory_snapshots`, `inventory_resources`, `inventory_edges`, `inventory_target_results` | kind, edge confidence |
| `finops/repository.py` | `finops_snapshots` | `created_at` |
| `prompts/repository.py` | `prompt_snapshots`, `prompt_invocation_records`, `prompt_watermarks` | template/prefix/principal fingerprints |
| `latency/repository.py` | `latency_snapshots`, `latency_watermarks` | `created_at` |
| `rag/repository.py` | `rag_snapshots`, `rag_watermarks` | `created_at` |
| `agentops/repository.py` | `agentops_snapshots`, `agentops_watermarks` | `created_at` |
| `storage_opt/repository.py` | `storage_opt_snapshots`, `storage_opt_watermarks` | `created_at` |

### 5.2 Schema gaps for Bedrock optimization

1. **No normalized `finops_cost_rows`** — cannot SQL-aggregate by model/application without loading full JSON payloads.
2. **Latency / RAG / AgentOps / Storage** — findings and rates live only in `payload_json`; no queryable grain tables for dashboard pagination at DB layer.
3. **Prompts** already normalize invocation records (good) but **do not persist finding tables** (`expensive_prompts`, duplicates) as rows — only inside snapshot JSON.
4. **No `schema_migrations` table** — additive enhancements must use careful `CREATE TABLE IF NOT EXISTS` / `ALTER` helpers to stay backward compatible.
5. **Guardrails** — no inventory resource rows to join to FinOps `CostCategory.GUARDRAILS`.

---

## 6. API and frontend coverage

| View | Route | Backend richness | Gap |
|------|-------|------------------|-----|
| Models | `/models` | Aggregates line items by model | Model ID often `unknown`; no latency join |
| Applications | `/applications` | Tag/application attribution | Depends on CE tags / CUR tags |
| Users | `/users` | Prompt spender fingerprints | Needs prompt snapshots |
| Prompts | `/prompts` | Findings exist in snapshot | **1 aggregate row**; findings unused |
| Latency | `/latency` | Rates/bottlenecks in snapshot | **1 aggregate row**; demo KPI historically misused USD for ms |
| RAG | `/rag` | Snapshot metrics/findings | Thin live rows |
| Agents | `/agents` | Costs + waterfalls | Better than prompts; still limited filters |
| Recommendations | `/recommendations` | YAML engine | Metric bridge incomplete |
| Simulator | `/simulator` | What-if | OK |
| Graph | `/graph` | Inventory edges | Cap-truncated, not paginated |
| Coverage | `/coverage` | Cross-lens states | OK |

Frontend (`frontend/src/App.tsx`) already exposes the right nav surface; most pages share `DashboardView` and will improve automatically when API rows improve — **prefer backend row enrichment over new React apps**.

---

## 7. Test coverage gaps (Bedrock optimization)

Present: Stubber/catalog tests, attribution/dedup, percentile refusal, YAML allocator/simulator, prompt secure parsing, dashboard RBAC.

Missing or thin:

- Unit tests that **assert snapshot metrics include** `cache_hit_rate`, `premium_model_spend_share`, token distribution stats.
- Integration test: synthetic prompt + finops metrics → YAML rules **fire** with evidence.
- Dashboard tests that live (non-demo) prompts/latency views return **N finding/rate rows**, not a single aggregate.
- Schema tests for any new normalized tables (backward compatible init).
- Regression: recommendations context includes latency metrics when present.

---

## 8. Incorrect / redundant callouts

| Item | Classification | Notes |
|------|----------------|-------|
| Dashboard prompts/latency aggregate-only | **incorrect** vs available data | Data already collected; adapter incomplete |
| Legacy `Recommendation` stubs vs YAML engine | **redundant** | Keep until YAML covers all stub findings; then deprecate stubs behind one path |
| Demo latency KPI as `CostAmount` USD | **incorrect** labeling risk | Live path fixed to ms-in-details; demo path still uses USD-shaped KPI |
| Invented Bedrock prices | **correctly avoided** | Keep |
| DuckDB | **not present** | Retain SQLite only |

---

## 9. Priority gap rollup

| Priority | Gap |
|----------|-----|
| **P0** | Emit cache hit / eligible token metrics so `low_cache_utilization` can fire |
| **P0** | Emit `premium_model_spend_share` (+ related) so `expensive_model_selection` can fire |
| **P0** | Flatten prompt distribution/spend metrics required by YAML prompt rules |
| **P0** | Surface expensive-prompt / duplicate / bloat findings and latency rate grains in dashboard rows |
| **P1** | Include Latency (and inventory labels) in recommendation metric bridge |
| **P1** | Optional normalized `finops_cost_rows` (+ indexes) without dropping payload snapshots |
| **P1** | Persist prompt findings as queryable rows OR load from `get_snapshot` in dashboard (no new collector) |
| **P2** | Guardrails discovery; model↔latency join view; migration helper; deprecate redundant stub rules |
| **P2** | CI policy-drift / metric-contract tests |

---

## 10. Non-goals (explicit)

- Do not create a separate Bedrock optimization app or agent.
- Do not duplicate collectors, APIs, analytics engines, or replace existing snapshot tables.
- Do not introduce DuckDB or any second OLAP store.
- Do not invoke Bedrock models (`InvokeModel` / `Converse` / `RetrieveAndGenerate`) in default mode.
- Do not auto-apply remediations or claim guaranteed savings.
