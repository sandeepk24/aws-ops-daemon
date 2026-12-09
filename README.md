# AWS AI Lens (`aws-ops-daemon`)

**Bedrock-first AWS AI FinOps and Optimization Platform**

`aws-ops-daemon` is a read-only analytics platform that discovers Amazon Bedrock and related AI resources, attributes spend, analyzes prompts and latency, ranks Knowledge Base / RAG cost drivers, and produces **developer-ready remediations** with projected savings ranges. AgentCore, S3, and vector-storage analytics remain available as secondary lenses.

Default operation performs **zero Bedrock model invocations** (`app.allow_llm_invocations: false`). Remediations are **never auto-applied**. Projected savings are **never guaranteed**. Persistence is **SQLite (WAL)** — not DuckDB.

![AWS AI Lens Bedrock Cost Overview dashboard](docs/images/dashboard-overview.png)

*Bedrock Cost Overview (synthetic demo mode): primary/secondary navigation, filters, labeled demo banners, and KPI cards for actual / estimated / projected spend.*

| Status | Meaning |
|---|---|
| **Implemented** | Collectors, analytics, API/dashboard views, and tests exist in this repository |
| **Partial** | Feature exists behind flags, optional telemetry, or incomplete attribution without app instrumentation |
| **Planned** | Documented intent only; not claimed as product capability |

---

## Project overview and business objectives

Organizations running Bedrock applications need trustworthy answers to:

- How much are we spending on Bedrock (actual CE/CUR vs estimated token spend)?
- Which models, applications, users, and prompt templates drive cost?
- Where do tokens, cache misses, RAG context, and agent loops inflate spend?
- What concrete code/config changes should developers make — and how do we measure realized savings afterward?

**Business objectives**

1. **Visibility** — Bedrock-first executive overview with labeled actual / estimated / projected / missing costs.
2. **Attribution** — Spend by model, application, environment, and (when telemetry exists) pseudonymous users and templates.
3. **Optimization** — Deterministic YAML recommendations with exclusivity-group budgets and a what-if simulator.
4. **Accountability** — Before/after optimization tracking from operator-captured spend windows only.
5. **Safety** — Least-privilege IAM, no static keys in config, no silent AWS mutations, no invented prices.

Package version: `0.1.0` (`pyproject.toml`). Python `>=3.12`.

---

## Key capabilities and supported AWS services

### Capability maturity

| Capability | Status |
|---|---|
| Multi-account inventory discovery (Bedrock, Agents, AgentCore, KBs, vector backends) | Implemented |
| Bedrock FinOps (Cost Explorer, optional CUR Athena, Pricing API) | Implemented |
| Prompt / invocation-log analytics | Implemented (attribution **Partial** without app telemetry) |
| Model latency (CloudWatch; optional X-Ray) | Implemented |
| Knowledge Base / RAG analytics | Implemented (`Retrieve` evaluation opt-in; `RetrieveAndGenerate` never used) |
| S3 / vector storage optimization | Implemented |
| AgentOps (X-Ray / logs / AgentCore insights) | Implemented |
| Deterministic recommendation engine + what-if simulator | Implemented |
| Optimization outcomes (before/after tracking) | Implemented |
| React dashboard (Bedrock primary nav) | Implemented |
| Production `ai-lens` collect/report/doctor | Implemented |
| Auto-apply remediations / mutate AWS | **Not implemented** (hard-forbidden) |
| DuckDB / OLAP warehouse | **Not present** (SQLite only) |

### AWS services touched (read-only)

| Service | Used by |
|---|---|
| Amazon Bedrock / Bedrock Agents / AgentCore control plane | Inventory, RAG, AgentOps |
| AWS Cost Explorer | FinOps actuals / forecasts |
| AWS Price List (`pricing`) | Verified token rates for estimates |
| Athena (+ CUR / CUR 2.0 tables) | Optional FinOps actuals |
| CloudWatch Metrics / Logs | Latency, prompts, RAG, AgentOps |
| AWS X-Ray | Optional latency / AgentOps / RAG traces |
| S3 / S3 Control (Inventory, Storage Lens) | Prompt log destinations; storage optimization |
| OpenSearch Serverless / OpenSearch / RDS (describe) | Vector backend discovery |
| STS | AssumeRole into configured accounts |

---

## Bedrock cost and model intelligence

**Implemented** in `src/aws_ops_daemon/finops/` and dashboard views `overview`, `models`, `applications`, `anomalies`, `drilldown`.

- **Actual spend** — Cost Explorer and/or CUR / CUR 2.0 (Athena). Dedup preference: CUR > CE for overlapping actual grains.
- **Estimated spend** — Invocation / token estimates using **verified** Pricing API rates. Missing rates are `MISSING`; rates are never invented.
- **Allocated / unattributed** — Tag and dimension attribution when present.
- **Never double-counted** — Invocation estimates and AgentCore span estimates do **not** enter FinOps actual totals.
- **Model intelligence** — Spend by model, usage-mode classification, premium vs standard tier signals, growth decomposition, anomalies (growth spikes, expensive model share, idle provisioned throughput signals).
- **Forecasts** — CE `GetCostForecast` when available; surfaced with explicit missing/partial states.

CLI: `aws-ops-daemon analyze-finops`, `aws-ops-daemon generate-finops-policy`.  
API: `GET /finops/latest`, `GET /api/v1/dashboard/overview`, `.../costs/models`, `.../applications`, `.../anomalies`.

---

## Prompt, user and application analytics

**Implemented** in `src/aws_ops_daemon/prompts/`. Dashboard: `/prompts`, `/users`, `/applications`.

- Reads Bedrock **model invocation logs** from CloudWatch Logs and/or approved S3 destinations discovered via `GetModelInvocationLoggingConfiguration`.
- Ranks expensive prompts, applications, and **HMAC-fingerprinted** principals.
- Detects duplicates, context bloat, session amplification, and correlations with cost/latency/cache metrics.
- **Raw prompts/responses are not persisted by default** (`prompts.persist_raw_content: false`).
- API access is role-gated (`prompt_reader` or `admin` when auth is enabled).

### Telemetry requirements for prompt- and user-level attribution

Without application instrumentation, analytics remain **Partial**: token and cost aggregates may exist, but template / session / user grains are incomplete.

To enable rich attribution, applications should emit Bedrock `requestMetadata` via `packages/bedrock_telemetry` (fail-open SDK):

| Field | Purpose |
|---|---|
| `app_id` / environment / agent_id / tenant_id | Application and environment attribution |
| `prompt_template_id` / `prompt_version` | Template-level spend |
| `session_id` / `trace_id` | Session amplification and correlation |
| `user_id` | Pseudonymized before emission; daemon fingerprints with HMAC |

Daemon-side:

- Set `AWS_OPS_DAEMON_PROMPT_HMAC_KEY` (env var name configurable via `prompts.hmac_key_env_var`).
- Shared IAM roles are **never** turned into individual user identities (assumed-role session names are stripped before fingerprinting).

---

## Token consumption and caching analysis

**Implemented** across FinOps estimates, prompt analytics, and Bedrock overview KPIs.

- Input / output token distributions and estimated USD (when Pricing rates verify).
- Prompt **component decomposition** of measured input tokens (system, history, tools, RAG context shares — estimated allocations, not AWS-billed line items).
- Cache metrics when published: cache read/write tokens, cache hit rate, cache-eligible input tokens.
- Ruleset findings: `excessive_prompt_tokens`, `oversized_outputs`, `repeated_prompt_prefixes`, `low_cache_utilization`.

---

## Model latency and performance analysis

**Implemented** in `src/aws_ops_daemon/latency/`. Dashboard: `/latency`.

- Discovers CloudWatch metric names/dimensions **before** collecting (does not assume identical telemetry across models).
- Window-scoped P50 / P95 / P99 via ExtendedStatistics.
- **Does not** fabricate a global percentile by averaging series percentiles.
- Throughput, error, and throttle rates; bottleneck findings; optional X-Ray span classification (`latency.xray_spans_enabled`, default `false`).
- Model cost ↔ latency join on the Models dashboard when both snapshots exist.

---

## Knowledge Base and RAG optimization

**Implemented** in `src/aws_ops_daemon/rag/` (+ storage KB attribution). Dashboard: `/rag`.

- KB / data-source / ingestion discovery; passive retrieval metrics; empty/failure rates; context size; embedding and RAG-context spend estimates (Pricing-backed when configured).
- Correlation with prompt analytics and ranked spend drivers.
- Evaluation metrics (`recall_at_k`, MRR, nDCG, context precision, lexical answer correctness) behind `rag.evaluation` flags.
- **`bedrock:Retrieve`** only when `rag.evaluation.allow_retrieve: true`.
- **`RetrieveAndGenerate` is never called** and is IAM-denied in generated policies.

---

## Root-cause analysis and remediation recommendations

**Implemented** in `src/aws_ops_daemon/recommendations/` with ruleset `recommendations/rulesets/v1/default.yaml` (12 rules, version `1.0.0`).

Each finding includes (when evaluable from metrics/labels):

- Observed evidence and calculation method  
- Affected resource / application / model  
- Root-cause hypothesis  
- Current estimated expenditure  
- Projected savings **range** (low–high × conservative factor; exclusivity-group allocation)  
- Specific code or configuration change hints  
- Latency impact, quality/security risks, validation and rollback steps  
- Confidence / effort / operational risk  

**Hard guarantees in code/config validators**

- `auto_apply_remediations` cannot be `true`
- `claim_guaranteed_savings` cannot be `true`

Dashboard: `/recommendations` (Developer Remediations) and `/optimization-tracking` (before/after realized savings from operator-captured windows only).

Rule IDs: `excessive_prompt_tokens`, `oversized_outputs`, `repeated_prompt_prefixes`, `low_cache_utilization`, `expensive_model_selection`, `excessive_agent_iterations`, `repeated_tool_calls`, `rag_context_inflation`, `unnecessary_retries`, `ingestion_churn`, `oversized_vector_databases`, `storage_inefficiencies`.

---

## Cost savings simulator

**Implemented** in `recommendations/engine/simulator.py`. Dashboard: `/simulator`.

What-if scenarios: model substitution, input/output token reduction, prompt caching, reduced agent invocations, RAG context reduction. Results are **projected**, must not be stacked with exclusivity-allocated finding totals, and are never treated as guaranteed savings.

---

## AgentCore and other supporting capabilities

| Lens | Status | Notes |
|---|---|---|
| AgentOps / AgentCore | Implemented | Graphs from observed spans only; incomplete traces marked; costs are **estimates** only |
| S3 & vector storage | Implemented | Prefers S3 Inventory / Storage Lens; never deletes; never classifies unused from `LastModified` alone |
| Dependency graph | Implemented | Inventory edges labeled `confirmed` vs `inferred` |
| Data coverage | Implemented | Snapshot presence and config posture |
| `bedrock-telemetry` SDK | Implemented | Optional app-side package under `packages/bedrock_telemetry` |

Secondary dashboard navigation: AgentCore / Agents, S3 & Vector Storage, Savings Simulator, Dependency Graph, Data Coverage.

---

## System architecture

```mermaid
flowchart LR
  subgraph Apps
    App[Bedrock applications]
    SDK[bedrock-telemetry SDK]
  end
  subgraph AWS
    CE[Cost Explorer / CUR]
    CW[CloudWatch Metrics / Logs]
    BR[Bedrock / Agents / AgentCore / KB APIs]
    S3[S3 Inventory / Storage Lens]
    PR[AWS Pricing]
  end
  subgraph Daemon
    CLI[aws-ops-daemon / ai-lens CLI]
    COL[Collectors]
    AN[Analytics]
    REC[Recommendation engine]
    DB[(SQLite WAL)]
    API[FastAPI]
    UI[React dashboard]
  end
  App --> SDK
  SDK -->|requestMetadata| BR
  CLI --> COL
  COL --> CE
  COL --> CW
  COL --> BR
  COL --> S3
  COL --> PR
  COL --> DB
  DB --> AN
  AN --> REC
  REC --> DB
  DB --> API
  API --> UI
```

```mermaid
flowchart TD
  Overview[Bedrock Cost Overview]
  Overview --> Models
  Overview --> Applications
  Overview --> Users
  Overview --> Prompts
  Overview --> Latency
  Overview --> RAG
  Overview --> Anomalies
  Anomalies --> Drilldown[Cost drill-down]
  Drilldown --> Models
  Drilldown --> Applications
  Drilldown --> Users
  Drilldown --> Invocations
  Overview --> Remediations
  Remediations --> OptTrack[Optimization tracking]
  subgraph Secondary
    Agents
    Storage
    Simulator
    Graph
    Coverage
  end
```

Data boundaries:

- Collectors own AWS acquisition; analytics consume normalized records.
- Recommendations never call AWS APIs.
- API/dashboard read repositories only.
- Ops single-writer lock serializes collect/publish cycles.

---

## Technology stack

| Layer | Technology |
|---|---|
| Language | Python 3.12+ |
| API | FastAPI + Uvicorn |
| Config | YAML + Pydantic (`extra="forbid"`) |
| AWS SDK | boto3 / botocore (API catalogs validated against botocore) |
| Persistence | **SQLite** with WAL, `busy_timeout`, short `BEGIN IMMEDIATE` transactions, batched inserts |
| CLI | Typer (`aws-ops-daemon`, `ai-lens`) |
| Frontend | React + TypeScript + Vite |
| Telemetry SDK | Optional `bedrock-telemetry` package |
| Tests | pytest |

---

## Repository structure

```text
aws-ops-daemon/
  src/aws_ops_daemon/
    api/                 # FastAPI app + /api/v1 dashboard
    aws/                 # Sessions, AssumeRole, read-only guards
    cli/                 # aws-ops-daemon + ai-lens entrypoints
    collectors/          # Lens collectors
    analytics/           # Lens analytics helpers
    config/              # AppConfig models + loader
    db/                  # SQLite helpers (WAL)
    finops/ latency/ prompts/ rag/ storage_opt/ agentops/ inventory/
    recommendations/     # YAML engine + outcomes tracking
    ops/                 # Locks, checkpoints, budgets, reports
    security/            # IAM deny helpers
  packages/bedrock_telemetry/
  frontend/              # React dashboard
  policies/              # Generated least-privilege JSON templates
  deploy/                # Docker, cron, Bamboo, scripts
  docs/DEPLOYMENT.md
  tests/
  config.example.yaml
```

---

## AWS IAM roles and required permissions

### Model

1. Build host / runtime uses an **instance profile or task role** (no static access keys in YAML).
2. That identity `sts:AssumeRole`s into per-account read-only roles listed under `aws.accounts`.
3. Attach generated policies from `policies/` (or regenerate via CLI) after review.

### Policy templates (checked into `policies/`)

| File | Lens |
|---|---|
| `aws-ops-daemon-inventory-readonly.json` | Inventory |
| `aws-ops-daemon-finops-readonly.json` | FinOps |
| `aws-ops-daemon-latency-readonly.json` | Latency |
| `aws-ops-daemon-prompts-readonly.json` | Prompts (S3 ARNs are placeholders until approved destinations are set) |
| `aws-ops-daemon-rag-readonly.json` | RAG |
| `aws-ops-daemon-storage-opt-readonly.json` | Storage |
| `aws-ops-daemon-agentops-readonly.json` | AgentOps |

Every template includes an explicit **Deny** for model invoke / Converse / RetrieveAndGenerate / mutating S3/Athena/CE operations (`security/iam_denies.py`).

Regenerate after catalog changes:

```bash
aws-ops-daemon generate-inventory-policy --config config.yaml
aws-ops-daemon generate-finops-policy --config config.yaml
aws-ops-daemon generate-latency-policy --config config.yaml
aws-ops-daemon generate-prompts-policy --config config.yaml
aws-ops-daemon generate-rag-policy --config config.yaml
aws-ops-daemon generate-storage-policy --config config.yaml
aws-ops-daemon generate-agentops-policy --config config.yaml
```

Do not paste real account IDs or role ARNs into documentation or git-tracked examples beyond the fictional placeholders in `config.example.yaml`.

---

## Configuration

Copy and edit locally (gitignored as `config.yaml`):

```bash
cp config.example.yaml config.yaml
```

### Complete example (`config.yaml`)

The following mirrors `config.example.yaml`. Replace placeholder account IDs and role ARNs with your own **outside** public docs. Keep `read_only: true` and `allow_llm_invocations: false` unless you intentionally change safety posture.

```yaml
app:
  name: aws-ops-daemon
  env: development
  log_level: INFO
  read_only: true
  allow_llm_invocations: false

storage:
  # SQLite (WAL) — not DuckDB.
  sqlite_path: ./data/aws_ops_daemon.sqlite3

aws:
  default_region: us-east-1
  accounts:
    - name: shared-services
      account_id: "111122223333"   # fictional placeholder
      role_arn: arn:aws:iam::111122223333:role/aws-ops-daemon-readonly
      external_id: null
      regions: [us-east-1, us-west-2]
      enabled: true
  collection:
    incremental: true
    default_lookback_hours: 24
    max_parallel_accounts: 2
    max_parallel_regions: 2

features:
  bedrock_finops: true
  agentops: true
  prompt_analytics: true
  rag_optimization: true
  latency_analysis: true
  storage_optimization: true

finops:
  cost_explorer_enabled: true
  pricing_api_enabled: true
  pricing_region: us-east-1
  pricing_service_codes: [AmazonBedrock, AmazonBedrockService]
  granularities: [DAILY, MONTHLY]
  cost_allocation_tag_keys: [Application, Environment, Team]
  group_by_dimensions: [LINKED_ACCOUNT, REGION, USAGE_TYPE, OPERATION]
  bedrock_service_filter_values:
    - Amazon Bedrock
    - AmazonBedrock
    - Amazon Bedrock AgentCore
  anomaly_growth_pct_threshold: 35.0
  idle_provisioned_utilization_threshold: 0.15
  expensive_model_share_pct_threshold: 40.0
  forecast_months: 1
  max_cost_explorer_requests_per_run: 40
  pricing_max_age_hours: 168
  cur_athena:
    enabled: false
    cur_version: CUR_2_0
    workgroup: null
    database: null
    table: null
    output_s3_uri: null
    catalog: AwsDataCatalog
    query_timeout_seconds: 120
    max_queries_per_run: 20

latency:
  cloudwatch_enabled: true
  xray_spans_enabled: false
  max_query_window_hours: 24
  max_metric_queries_per_run: 120
  max_datapoints_per_run: 20000
  extended_statistics: [p50, p95, p99]
  high_latency_p95_ms_threshold: 5000.0

prompts:
  cloudwatch_logs_enabled: true
  s3_logs_enabled: true
  cloudwatch_log_group_names: []
  approved_s3_destinations: []
  discover_from_inventory_logging_config: true
  persist_raw_content: false
  allow_content_inspection: false
  allow_insecure_hmac_fallback: false
  hmac_key_env_var: AWS_OPS_DAEMON_PROMPT_HMAC_KEY
  attach_pricing_estimates: true

rag:
  discover_knowledge_bases: true
  evaluation:
    enabled: false
    allow_retrieve: false
    allow_answer_correctness_llm: false

storage_optimization:
  prefer_s3_inventory: true
  prefer_storage_lens: true
  allow_download_source_documents: false

agentops:
  xray_traces_enabled: true
  cloudwatch_logs_enabled: true
  agentcore_insights_enabled: true
  include_event_payloads: false

recommendation_engine:
  enabled: true
  conservative_factor: 0.7
  prevent_double_counting: true
  auto_apply_remediations: false
  claim_guaranteed_savings: false

api:
  host: 127.0.0.1
  port: 8080
  auth_enabled: false
  demo_mode: false
  cors_origins:
    - http://127.0.0.1:5173
    - http://localhost:5173

ops:
  data_dir: ./data
  lock_path: ./data/locks/ai-lens.lock
  checkpoint_dir: ./data/checkpoints
  report_dir: ./data/reports
  staging_dir: ./data/staging
  published_dir: ./data/published
  require_host_iam_credentials: true
  require_external_id_on_assume_role: false
  frequencies:
    inventory: 24
    bedrock_finops: 24
    latency_analysis: 6
    prompt_analytics: 6
    rag_optimization: 24
    storage_optimization: 24
    agentops: 6
  budgets:
    athena_max_queries_per_run: 20
    cloudwatch_max_metric_queries_per_run: 120
    cost_explorer_max_requests_per_run: 40
```

**Secrets never belong in YAML**

| Secret | Environment variable |
|---|---|
| Dashboard API tokens | `AWS_OPS_DAEMON_API_TOKENS` (JSON array of `{username,token,role}`) |
| Prompt HMAC key | `AWS_OPS_DAEMON_PROMPT_HMAC_KEY` (or `prompts.hmac_key_env_var`) |

Full field commentary lives in `config.example.yaml`.

---

## Build-server prerequisites

- Linux build host (or Docker) with Python **3.12+**
- Host IAM role / instance profile that can assume configured account roles
- Outbound HTTPS to AWS APIs for enabled lenses
- Durable disk for SQLite, checkpoints, reports (`ops.data_dir`)
- Optional: Docker Compose, cron, Bamboo (see `docs/DEPLOYMENT.md`, `deploy/`)
- **No** static `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` in config, containers, cron, or CI variables

---

## Installation and quick-start

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"

cp config.example.yaml config.yaml
# Edit aws.accounts / regions. Keep read_only and allow_llm_invocations defaults.

aws-ops-daemon validate-config --config config.yaml
mkdir -p data/{locks,checkpoints,reports,staging,published}

# Generate and attach IAM policies in AWS (review JSON under policies/)
aws-ops-daemon generate-inventory-policy --config config.yaml
aws-ops-daemon generate-finops-policy --config config.yaml

aws-ops-daemon discover-inventory --config config.yaml
aws-ops-daemon analyze-finops --config config.yaml

# Prompt analytics requires a stable HMAC key
export AWS_OPS_DAEMON_PROMPT_HMAC_KEY="$(openssl rand -hex 32)"
aws-ops-daemon analyze-prompts --config config.yaml

aws-ops-daemon recommend --config config.yaml --metrics-json metrics.json

aws-ops-daemon serve --config config.yaml
# Frontend (proxies /api to the API):
cd frontend && npm install && npm run dev
```

Synthetic UI demo (never mixed with live provenance): `api.demo_mode: true` or `?demo=true`.

Production path uses `ai-lens` (`validate`, `doctor`, `collect`, `report`, `serve`) — see `docs/DEPLOYMENT.md`.

---

## CLI commands and usage examples

### `aws-ops-daemon`

| Command | Purpose |
|---|---|
| `validate-config` | Validate YAML |
| `serve` | Start FastAPI |
| `collect --lens <name> --dry-run\|--execute` | Single-lens collector |
| `discover-inventory` | Read-only inventory |
| `analyze-finops` / `analyze-latency` / `analyze-prompts` / `analyze-rag` / `analyze-storage` / `analyze-agentops` | Lens analytics |
| `generate-*-policy` | Write least-privilege JSON under `policies/` |
| `recommend` | Evaluate YAML engine (`--metrics-json`, `--what-if`) |
| `analyze --lens <name>` | Analytics registry entrypoint |

### `ai-lens` (production)

| Command | Purpose |
|---|---|
| `validate` / `doctor` | Config + readiness |
| `discover` | Inventory |
| `collect` | Due lenses under single-writer lock + checkpoints + budgets |
| `analyze` / `recommend` | Analytics / recommendations |
| `report --type daily-anomaly\|weekly-optimization` | Published reports |
| `serve` | API server |

Examples:

```bash
ai-lens collect --config config.yaml
ai-lens collect --config config.yaml --lens bedrock_finops --force
ai-lens report --config config.yaml --type weekly-optimization
aws-ops-daemon recommend --config config.yaml --metrics-json metrics.json --json
```

---

## Dashboard features and navigation

Serve API on `api.host:api.port`, then open the Vite app.

**Primary (Bedrock-first)**

| Route | View |
|---|---|
| `/` | Bedrock Cost Overview |
| `/models` | Cost by model |
| `/applications` | Most expensive applications |
| `/users` | Pseudonymous user spend |
| `/prompts` | Templates, components, cache (role-gated) |
| `/latency` | Latency percentiles |
| `/rag` | KB / RAG expenditure |
| `/anomalies` | Top cost anomalies |
| `/recommendations` | Developer remediations |
| `/optimization-tracking` | Before/after realized savings |
| `/drilldown` | month → model → application → user → invocation (+ template/agent) |

**Secondary**

`/agents`, `/storage`, `/simulator`, `/graph`, `/coverage`

Selected API prefixes: `/api/v1/dashboard/*`, `/api/v1/auth/me`, `/api/v1/filters/options`, plus lens summaries `/finops/latest`, `/prompts/latest` (gated), `/recommendations/ruleset`, `POST /recommendations/evaluate`.

Exports: `GET /api/v1/dashboard/export/{view}?format=csv|json|markdown` (analyst role when auth enabled).

---

## Data collection and refresh mechanisms

| Mechanism | Behavior |
|---|---|
| Incremental collection | Watermarks / lookback windows per lens |
| Frequencies | `ops.frequencies` hours between successful runs (`ai-lens collect`) |
| Single-writer lock | `ops.lock_path` (fcntl) |
| Checkpoints | `ops.checkpoint_dir` per lens/account/region |
| Budgets | Athena queries, CloudWatch metric queries, Cost Explorer requests per run |
| Reports | Atomic staging → published |

### Estimated AWS costs incurred by the collection tool itself

The daemon does **not** invoke Bedrock models by default, so it does not incur Bedrock **token** charges for analysis.

It **does** call other AWS APIs that bill according to AWS pricing, including for example:

- Cost Explorer requests  
- Athena bytes scanned (when CUR is enabled)  
- CloudWatch `GetMetricData` / `ListMetrics`  
- CloudWatch Logs filter/query APIs  
- S3 `GetObject` for approved inventory/invocation-log objects  
- Optional X-Ray trace APIs  

**This repository does not publish a fixed dollar cost per run** — charges depend on account size, lookback windows, enabled lenses, and AWS list prices. Control spend with:

- `ops.budgets.*` and per-lens `max_*_per_run` ceilings  
- Shorter `default_lookback_hours` / `max_query_window_hours`  
- Disabling optional X-Ray, S3 object samples, and RAG evaluation Retrieve  
- Preferring S3 Inventory / Storage Lens over full-bucket listing  

---

## Security, privacy and data retention

- Read-only default; LLM invocations disabled by default.
- No static AWS keys in config models; host IAM + AssumeRole.
- Explicit IAM Deny of invoke / mutate actions in generated policies.
- Prompt bodies treated as untrusted; not logged; not persisted by default.
- Pseudonymous HMAC fingerprints; no end-user inference from shared roles.
- Dashboard tokens only via `AWS_OPS_DAEMON_API_TOKENS`.
- SQLite and `config.yaml` are local artifacts (gitignored); retain/back up per your policy using `deploy/scripts/backup.sh`.
- See `SECURITY.md` and `SECURITY_AUDIT.md`.

---

## Troubleshooting and known limitations

| Symptom | Check |
|---|---|
| Empty overview | Run `analyze-finops` / `ai-lens collect`; or enable labeled demo mode |
| Prompt view 403 | Need `prompt_reader`/`admin` when `api.auth_enabled` |
| Missing user/template rows | Instrument apps with `bedrock-telemetry`; set HMAC key |
| Estimated costs missing | Pricing API rates `MISSING` or stale (`pricing_max_age_hours`) |
| Latency P95 empty | Metrics not published for that model/dimension; discovery-first |
| Lock timeouts | Ensure no hung collect; inspect `ops.lock_path` |
| Budget exceeded | Raise ceilings carefully or reduce lookback |

**Known limitations (honest)**

- Prompt/user attribution is **Partial** without invocation logging + `requestMetadata`.
- AgentCore Insights APIs may soft-skip on older botocore builds.
- Global latency percentiles are refused when only incompatible series aggregates exist.
- Legacy per-lens recommendation helpers still exist alongside the YAML engine (YAML path is the dashboard/CLI primary).
- Collection **dollar** cost is not auto-metered inside the app — only request/query budgets.

---

## Testing and production deployment

```bash
pytest -q
pytest packages/bedrock_telemetry/tests_sdk -q
```

Production: follow `docs/DEPLOYMENT.md` (venv or Compose, cron/`deploy/cron/ai-lens.crontab`, Bamboo `deploy/bamboo/ai-lens-plan.yaml`, backups, recovery). Related audits: `PRODUCTION_READINESS.md`, `ACCURACY_REPORT.md`, `PERFORMANCE_REPORT.md`, `SECURITY_AUDIT.md`.

---

## Future roadmap

Tracked as **Planned** / enhancement intent (see also `BEDROCK_ENHANCEMENT_PLAN.md`, `BEDROCK_GAP_ANALYSIS.md`) — not current product claims:

- Deeper guardrails / provisioned-throughput operational views
- Stronger migration helpers and schema lifecycle tooling
- Deprecation of redundant legacy per-lens recommendation stubs once YAML parity is complete
- Optional automated dependency scanning in CI
- Richer operator UX for capturing optimization baseline/post windows via API

Not planned: DuckDB, automatic AWS resource mutation, guaranteed savings claims, or default Bedrock model invocations for analysis.

---

## Related documents

| Document | Purpose |
|---|---|
| `ARCHITECTURE.md` | Module boundaries and lens design |
| `SECURITY.md` | Security posture |
| `AGENTS.md` | Contributor guardrails |
| `docs/DEPLOYMENT.md` | Production install and ops |
| `CHANGELOG.md` | Bedrock-first enhancement history |
| `config.example.yaml` | Authoritative config template |
