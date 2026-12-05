# Bedrock Enhancement Plan — AWS AI Lens (`aws-ops-daemon`)

**Assessment date:** 2026-12-05  
**Basis:** [`BEDROCK_GAP_ANALYSIS.md`](./BEDROCK_GAP_ANALYSIS.md)  
**Mode:** Design-only. No application code changes in this document’s delivery commit set beyond these plans (docs-only).  
**Constraints:** Enhance existing app; reuse SQLite/IAM/`config.yaml`; no DuckDB; no Bedrock invokes; no duplicated collectors/APIs/engines/tables; retain backward compatibility.

---

## 1. North-star outcomes

1. **Every YAML Bedrock/prompt/model rule can fire** from real snapshot metrics with measurable evidence.
2. **Dashboard prompt, latency, model, and recommendation views** show grain-level rows (templates, models, rate grains), not single aggregates.
3. **Cost and latency can be compared by model** without a second database or app.
4. **Schema evolves additively** under SQLite with `CREATE IF NOT EXISTS` / careful alters — existing snapshots remain readable.

---

## 2. Workstreams and atomic delivery units

Recommended Conventional Commit sequence when implementation starts (docs already landed separately):

| Commit theme | Scope |
|--------------|-------|
| `fix(prompts): emit cache and token distribution metrics` | Metric derivation only |
| `fix(finops): publish premium_model_spend_share metrics` | Metric derivation only |
| `fix(api): surface prompt findings and latency rate grains` | Dashboard adapters |
| `fix(recommendations): bridge latency metrics into evaluate context` | Wiring |
| `feat(db): add optional normalized finops_cost_rows` | Additive schema |
| `test(...): metric contracts and dashboard grain rows` | Tests |
| `docs(...): update readiness notes` | Docs |

Do **not** mix metric math, schema, and UI in one commit.

---

## 3. P0 — Metric derivation (unlock recommendations)

### 3.1 Prompt cache + distribution metrics

**Files / functions**

- `src/aws_ops_daemon/prompts/analytics.py` — add helpers, e.g. `compute_cache_metrics(records) -> dict[str, float]`
- `src/aws_ops_daemon/prompts/service.py` — merge into `metrics = { ... }` (~lines 175–188)
- Optionally reuse totals already on `NormalizedInvocationRecord.cache_read_tokens` / `cache_write_tokens`

**Calculations (explicit)**

```
cache_read = sum(r.cache_read_tokens or 0)
cache_write = sum(r.cache_write_tokens or 0)
input_tokens = sum(r.input_tokens or 0)
cache_hit_rate = cache_read / max(cache_read + max(input_tokens - cache_read, 0), 1)
  # document formula in metric notes; alternative: cache_read / (cache_read + cache_write)
cache_eligible_input_tokens = count or sum of input_tokens for records with
  (cache_write_tokens or 0) > 0 OR (cache_read_tokens or 0) > 0 OR large static prefix signals
```

Also flatten from `distributions` / records:

- `avg_input_tokens`, `p95_input_tokens`, `avg_output_tokens`
- `estimated_input_token_spend_usd`, `estimated_output_token_spend_usd` (sum of record `estimated_usd` split if available; else MISSING — do not invent prices)
- `repeated_prefix_share`, `top_prompt_template` label metrics for ruleset `resource_metric_label`

**DB changes:** none required (metrics_json already exists).

**Acceptance**

- Synthetic records with cache tokens → snapshot metrics contain `cache_hit_rate` and `cache_eligible_input_tokens`.
- YAML rule `low_cache_utilization` fires in unit test with evidence keys populated.
- No Bedrock API invoke.

### 3.2 FinOps premium model share metrics

**Files / functions**

- New small helper (preferred): `src/aws_ops_daemon/finops/model_tiers.py`
  - `classify_model_tier(model_id: str | None) -> Literal["premium","standard","unknown"]`
  - Config-driven allow/deny lists under `FinOpsSettings` (extend `config/models.py` + `config.example.yaml`) — **no hardcoded invented prices**
- `src/aws_ops_daemon/finops/service.py` — after `deduped` line items, publish:
  - `premium_model_spend_share`
  - `estimated_model_spend_usd` (or `actual_model_spend_usd` + estimated counterpart; ruleset currently names `estimated_model_spend_usd` — either update metrics to match or adjust YAML in same logical change with evidence)
  - `model_invocation_count`
  - `top_model_id` label for `resource_metric_label`

Reuse existing anomaly logic in `finops/anomalies.py::_expensive_model_anomalies` for consistency (share threshold already in settings).

**DB changes:** none required for P0.

**Acceptance**

- Stubbed CE/CUR line items with premium vs standard models → metrics include share ∈ [0,1].
- Rule `expensive_model_selection` fires with `observed_evidence` containing share and spend.
- Rates remain Pricing-API-backed or MISSING; tier classification must not invent USD rates.

### 3.3 AgentOps / RAG metric key audit (P0.5)

**Files:** `agentops/service.py`, `rag/service.py`, `recommendations/rulesets/v1/default.yaml`

- Diff each rule’s `when_all.metric` / `evidence_metrics` against emitted `snapshot.metrics`.
- Emit missing keys or disable rules with config notes — **never leave silent dormant rules**.

---

## 4. P0 — Dashboard grain surfacing (no new pages)

### 4.1 Prompts view

**File / function:** `api/dashboard/service.py::DashboardService.prompts`

**Change:** Load `PromptAnalyticsRepository.get_snapshot(snapshot_id)` (same pattern as `agents()`), then build rows from:

- `snapshot.expensive_prompts`
- `snapshot.duplicates`
- `snapshot.context_bloat` (optional second table or typed `row_kind`)

Keep aggregate KPI from metrics; paginate via existing `_paginate`.

**Frontend:** no new page — `DashboardView` already renders `table.rows`.

**Acceptance:** Live non-demo `/api/v1/dashboard/prompts` returns `total_rows > 1` when snapshot has multiple findings; raw prompt bodies never returned.

### 4.2 Latency view

**File / function:** `api/dashboard/service.py::DashboardService.latency`

**Change:** `LatencyRepository.get_snapshot` → rows from `snapshot.rates` (`PerformanceRates`: model, p50/p95/p99, error_rate, tokens).

Fix demo KPI to avoid USD-labeled latency (`demo.py` / demo branch).

**Acceptance:** Per-model grains visible; notes still state percentiles are not averaged globals.

### 4.3 Recommendations metric bridge

**File / function:** `api/dashboard/service.py::DashboardService.recommendations`  
**Also:** `ops/reports.py` metric gather (keep parity)

Add `LatencyRepository` (and optionally inventory-derived labels) to the metrics merge loop.

**Acceptance:** When latency metrics exist on disk, they appear in `build_context(metrics=...)`.

---

## 5. P1 — SQLite additive schema (reuse DB, no DuckDB)

### 5.1 Normalized FinOps cost rows (optional but high value)

**File:** `finops/repository.py`

Add **alongside** existing `finops_snapshots` (do not remove `payload_json`):

```sql
CREATE TABLE IF NOT EXISTS finops_cost_rows (
  snapshot_id TEXT NOT NULL,
  line_id TEXT NOT NULL,
  period TEXT,
  period_start TEXT,
  period_end TEXT,
  account_id TEXT,
  region TEXT,
  model TEXT,
  application TEXT,
  usage_type TEXT,
  operation TEXT,
  category TEXT,
  basis TEXT,
  evidence_source TEXT,
  amount_usd REAL NOT NULL,
  usage_quantity REAL,
  PRIMARY KEY (snapshot_id, line_id)
);
CREATE INDEX IF NOT EXISTS idx_finops_cost_rows_model
  ON finops_cost_rows(snapshot_id, model);
CREATE INDEX IF NOT EXISTS idx_finops_cost_rows_app
  ON finops_cost_rows(snapshot_id, application);
```

**Functions:** extend `save_snapshot` to insert rows; dashboard `models()` / drill-down may query rows for large snapshots with fallback to payload for old snapshots.

**Migration stance:** no separate migration framework required initially — `initialize()` remains idempotent. Document that old DBs gain the table on next process start; historical snapshots keep payload-only until re-collected.

### 5.2 Prompt findings table (alternative to JSON-only)

Only if dashboard performance requires it:

```sql
CREATE TABLE IF NOT EXISTS prompt_findings (
  snapshot_id TEXT NOT NULL,
  finding_id TEXT NOT NULL,
  finding_kind TEXT NOT NULL, -- expensive|duplicate|bloat|growth
  subject TEXT,
  model_id TEXT,
  application TEXT,
  score REAL,
  evidence_json TEXT,
  PRIMARY KEY (snapshot_id, finding_id)
);
```

Prefer **P0 get_snapshot approach first** to avoid premature schema growth.

### 5.3 Soft schema helper (P2)

**New:** `src/aws_ops_daemon/db/schema.py` with `ensure_column(conn, table, name, ddl)` for backward-compatible alters — still SQLite-only.

---

## 6. P1 — Model performance × cost join (in-place analytics)

**Do not** create a new collector. Add a pure function:

- `src/aws_ops_daemon/analytics/model_optimization.py` (or under `latency/` + consumed by dashboard)
  - Inputs: latest FinOps snapshot line items + Latency `rates`
  - Output: rows `{model, actual_usd, estimated_usd, p95_ms, error_rate, cost_per_1k_tokens?}`
  - Missing sides → explicit `MissingDataState` fields

Wire into existing `/models` view as extra columns or a `details.optimization` block — **same API envelope**.

---

## 7. P2 — Inventory Guardrails + remediation clarity

| Change | Path |
|--------|------|
| Add `ResourceKind.GUARDRAIL` | `inventory/models.py` |
| Catalog `ListGuardrails` / `GetGuardrail` if present in botocore | `inventory/api_catalog.py` (validate; mark `optional=True` if preview) |
| Discoverer | `inventory/discoverers/guardrails.py` + orchestrator registration |
| Graph edge to apps/agents when evidence exists | `inventory/graph.py` |
| IAM Allow + Deny unchanged posture | regenerate policy JSON via existing generators |

Recommendations: ensure YAML/security_risks already mention guardrail re-validation on model swap — keep evidence-gated.

---

## 8. P2 — Reduce redundancy

| Action | Detail |
|--------|--------|
| Map legacy stub findings into YAML or delete after parity | `recommendations/bedrock_finops.py`, `prompts.py`, `latency.py`, … |
| Single evaluate path | Dashboard + `ai-lens recommend` + reports use `RecommendationEngineService` only |
| Keep stub registry only if CLI status still needs lens stubs | Avoid dual conflicting savings narratives |

---

## 9. Test plan (synthetic + Stubber only)

| Test file (proposed) | Covers |
|----------------------|--------|
| `tests/prompts/test_cache_metrics.py` | cache_hit_rate math; eligible tokens |
| `tests/finops/test_model_tier_metrics.py` | premium share; no invented prices |
| `tests/recommendations/test_metric_contracts.py` | every enabled YAML metric key exists in a synthetic cross-lens metrics dict fixture |
| `tests/api/test_dashboard_grains.py` | prompts/latency row counts from synthetic snapshots |
| Extend existing Stubber pricing/CE tests | share metrics with Stubber empty/missing rates |

Live AWS: still require `AWS_OPS_DAEMON_ALLOW_LIVE_AWS_TESTS=1`.

---

## 10. Config / IAM reuse (no parallel systems)

- Extend **existing** `FinOpsSettings` / `PromptAnalyticsSettings` in `config/models.py` and `config.example.yaml` only.
- No new auth stack — keep `AWS_OPS_DAEMON_API_TOKENS` + dashboard roles.
- No new IAM identity — regenerate existing `policies/*-readonly.json` if Guardrails reads are added.
- Budgets: reuse `ops` + FinOps CE/Athena caps; do not add Invoke budgets (Invoke remains Deny).

---

## 11. Explicit out-of-scope

- Separate “Bedrock Optimizer” microservice or agent runtime  
- DuckDB / parquet warehouse  
- Auto model routing or Converse/Invoke from this daemon  
- Guaranteed savings or auto-remediation  
- Replacing SQLite snapshot design wholesale  

---

## 12. Suggested implementation order (when coding resumes)

1. Prompt metrics (cache + distributions + spend keys) + unit tests  
2. FinOps premium share metrics + unit tests  
3. YAML metric-contract test (fails CI if dormant keys remain)  
4. Dashboard prompts + latency grain rows  
5. Recommendations bridge includes latency  
6. Optional `finops_cost_rows`  
7. Model cost×latency join columns  
8. Guardrails inventory (optional)  
9. Deprecate redundant stub recommenders after parity  

Each step = one Conventional Commit; keep collectors read-only and invoke-free.
