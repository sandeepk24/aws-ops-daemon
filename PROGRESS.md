# aws-ops-daemon — Progress So Far

**Repo:** https://github.com/sandeepk24/aws-ops-daemon  
**Local path:** `/Users/sandeepkgoru/aws-ops-daemon`  
**Last updated:** 2026-12-05

This document summarizes what has been built to date for the AWS AI Lens / Bedrock FinOps platform.

---

## 1. Project intent

`aws-ops-daemon` is a production-oriented platform for:

| Lens | Status |
|---|---|
| Bedrock FinOps | **Implemented** (Cost Explorer, CUR/Athena, Pricing, analytics) |
| Inventory / resource discovery | **Implemented** (read-only multi-account discovery + graph) |
| Latency analysis | **Implemented** (CloudWatch discovery/collection + performance analytics) |
| Prompt analytics | **Implemented** (secure Bedrock invocation-log analytics) |
| AgentOps | **Implemented** (AgentCore/OTel/X-Ray graphs, anti-patterns, waterfalls) |
| RAG optimization | **Implemented** (KB discovery, passive retrieval analytics, optional eval) |
| Storage optimization | **Implemented** (AI S3 + vector backends, Inventory/Lens-first) |
| Deterministic recommendations | **Implemented** (versioned YAML rules, what-if, ranked projected savings) |

**Hard defaults**

- Read-only mode (`app.read_only: true`)
- Zero LLM invocations (`allow_llm_invocations: false`)
- No static AWS credentials in config (IAM credential chain + STS AssumeRole only)
- Explicit missing-data states (`AVAILABLE` / `PARTIAL` / `MISSING` / `ERROR`)
- Never invent Bedrock prices
- Never invent global percentiles by averaging series percentiles
- Never persist raw prompts/responses by default; never infer users from shared roles

---

## 2. Stack and layout

**Backend:** Python 3.12+, FastAPI, SQLite, Boto3, Pydantic v2, Typer  
**Frontend:** React + TypeScript + Vite (scaffold pages for each lens)  
**Config:** `config.example.yaml` (committed) / `config.yaml` (local, gitignored)

```text
aws-ops-daemon/
├── README.md, ARCHITECTURE.md, SECURITY.md, AGENTS.md, PROGRESS.md
├── config.example.yaml
├── pyproject.toml
├── policies/
│   ├── aws-ops-daemon-inventory-readonly.json
│   ├── aws-ops-daemon-finops-readonly.json
│   ├── aws-ops-daemon-latency-readonly.json
│   ├── aws-ops-daemon-prompts-readonly.json
│   ├── aws-ops-daemon-rag-readonly.json
│   ├── aws-ops-daemon-storage-opt-readonly.json
│   └── aws-ops-daemon-agentops-readonly.json
├── src/aws_ops_daemon/
│   ├── config/          # Pydantic settings + YAML loader
│   ├── aws/             # STS AssumeRole session factory + guards
│   ├── inventory/       # Resource discovery + dependency graph
│   ├── finops/          # Bedrock cost analytics engine
│   ├── latency/         # CloudWatch metrics + model performance analytics
│   ├── prompts/         # Secure Bedrock invocation-log analytics
│   ├── collectors/      # FinOps + latency + prompts real; others stubs
│   ├── analytics/       # FinOps + latency + prompts real; others stubs
│   ├── recommendations/ # Per-lens rules + deterministic YAML engine/rulesets
│   ├── db/              # Generic SQLite lens snapshot scaffold
│   ├── api/             # FastAPI routes
│   ├── cli/             # Typer commands
│   ├── di/              # Application container
│   ├── logging/         # Structured JSON logging
│   └── schemas/         # MissingDataEnvelope, shared types
├── frontend/            # Vite React TS dashboard scaffold
└── tests/               # Unit tests (config, inventory, finops, latency, prompts, api)
```

---

## 3–5. Phases A–C (scaffold, inventory, FinOps)

Unchanged in substance from prior progress: platform scaffold, read-only inventory discovery, and Bedrock FinOps cost analytics are implemented. See git history and earlier sections in ARCHITECTURE.md for details.

---

## 6. Phase D — CloudWatch metrics & latency analysis

Implemented in `src/aws_ops_daemon/latency/`:

- Discovery-first CloudWatch metrics for Bedrock / AgentCore / Knowledge Base namespaces
- Window-scoped P50/P95/P99 (never averaged across series), rates, correlations, span breakdowns, bottlenecks
- Bounded query windows, incremental watermarks, query/datapoint budgets
- CLI: `analyze-latency`, `generate-latency-policy`; API: `GET /latency/latest`

---

## 7. Phase E — Secure Bedrock invocation-log analytics (prompt lens)

Implemented in `src/aws_ops_daemon/prompts/`.

### Sources

- CloudWatch Logs (`FilterLogEvents`) for configured / discovered log groups
- Approved S3 destinations only (`ListObjectsV2` / `GetObject`); discovered buckets are refused until allowlisted

### Parsing

- Converse, ConverseStream, InvokeModel, InvokeModelWithResponseStream
- Model-specific adapters (Anthropic, Titan, Llama, Mistral, generic)
- Extracts request ID, model ID, timestamp, IAM principal fingerprint, request metadata, input/output/cache tokens, latency, structural prompt metrics

### Security

- Keyed HMAC fingerprints (`AWS_OPS_DAEMON_PROMPT_HMAC_KEY`) for prompts, prefixes, templates, and principals
- Shared/assumed roles fingerprint to the role only — session names never become user identity
- Raw prompts/responses not persisted by default; raw principal ARNs omitted
- `UntrustedText` opaque wrapper; log filter blocks payload dumps
- Prompt content treated as untrusted data, never executable instructions

### Analytics

- Most expensive prompts / templates
- Top users (pseudonymous) and applications by estimated spend / token proxy
- System prompt size and conversation history growth
- Repeated static prefixes and duplicate requests
- Excessive tools, tool-result context, output generation, identifiable RAG context
- Prompt cost and latency distributions from raw samples
- Coverage reports: missing metadata, missing logs, unattributed estimated costs

### SQL + tests

- Reusable SQL library in `prompts/sql/queries.py` over redacted tables
- Synthetic invocation-record fixtures drive automated tests

### CLI / API

```bash
export AWS_OPS_DAEMON_PROMPT_HMAC_KEY=...
aws-ops-daemon generate-prompts-policy --config config.yaml
aws-ops-daemon analyze-prompts --config config.yaml
aws-ops-daemon analyze --lens prompt_analytics --config config.yaml
aws-ops-daemon collect --lens prompt_analytics --execute --config config.yaml
# GET /prompts/latest
```

---

## 8. Configuration surface

`config.example.yaml` includes `finops.*`, `latency.*`, `prompts.*`, `rag.*`, `storage_optimization.*`, `agentops.*`, and `recommendation_engine.*` blocks (thresholds, budgets, optional evaluation gates, Inventory/Lens preferences, ruleset path/version, conservative factor).

---

## 8b. Deterministic recommendation engine

Implemented in `src/aws_ops_daemon/recommendations/engine/` with ruleset `recommendations/rulesets/v1/default.yaml`:

- Rules: excessive prompt tokens, oversized outputs, repeated prefixes, low cache utilization, expensive model selection, excessive agent iterations, repeated tool calls, RAG context inflation, unnecessary retries, ingestion churn, oversized vector DBs, storage inefficiencies
- Findings include severity, account/environment/resource, evidence, period, root cause, cost, projected savings range, confidence, effort, quality/security risks, remediation, validation, rollback
- What-if: model substitution, input/output token reduction, prompt caching, reduced agent invocations, RAG context reduction
- Conservative factor + exclusivity groups prevent double-counted savings; `auto_apply_remediations` and `claim_guaranteed_savings` are hard-false
- CLI: `recommend`; API: `GET /recommendations/ruleset`, `POST /recommendations/evaluate`

---

## 9. IAM policies generated

| File | Purpose |
|---|---|
| `policies/aws-ops-daemon-inventory-readonly.json` | Inventory discovery |
| `policies/aws-ops-daemon-finops-readonly.json` | CE / Pricing / Athena |
| `policies/aws-ops-daemon-latency-readonly.json` | CloudWatch metrics (+ optional X-Ray) |
| `policies/aws-ops-daemon-prompts-readonly.json` | CloudWatch Logs + approved S3 invocation logs |
| `policies/aws-ops-daemon-rag-readonly.json` | Bedrock KB reads + CloudWatch/logs (+ optional Retrieve for eval) |
| `policies/aws-ops-daemon-storage-opt-readonly.json` | AI S3 / vector storage reads (deny deletes/mutations) |
| `policies/aws-ops-daemon-agentops-readonly.json` | AgentCore insights + X-Ray/logs (deny InvokeAgentRuntime) |

---

## 10. Tests

`pytest` covers config, inventory, FinOps, latency, prompt analytics, RAG analytics, storage optimization, AgentOps (graph incompleteness, anti-patterns, waterfalls, `/agentops/latest`), and the deterministic recommendation engine (ruleset load, allocation, what-if, ranking, API).

---

## 11. Commit history (high level)

### Scaffold / Inventory / FinOps / Latency
As previously documented.

### Prompt analytics
- Secure invocation-log config settings
- Models + API catalog + IAM policy
- Secure parsers, HMAC fingerprints, redaction
- CloudWatch Logs + approved S3 collectors
- Analytics, coverage reports, SQL query library
- Orchestration + redacted snapshot persistence
- Collector / analytics / recommendations / CLI / API wiring
- Synthetic tests + docs

### Telemetry SDK
- Package scaffold
- Context + sanitized requestMetadata
- OTel spans + usage/size helpers
- Boto3 stream/unary wrappers
- Strands / FastAPI / AgentCore hooks
- Examples, unit tests, overhead measurement
- Platform docs

### RAG analytics
- Config settings + models + API catalog/IAM
- KB/data-source/chunking/ingestion discovery
- Passive CloudWatch/logs/trace retrieval analytics
- Optional authorized evaluation metrics
- Recommendations with risks/migration/validation
- Service/repo + collector/analytics/CLI/API wiring
- Tests + docs

### Storage optimization
- Config settings + models + API catalog/IAM
- AI S3 association + Inventory/Storage Lens collectors
- Duplicate detection with ETag caveats
- Vector backend utilization analytics
- Dependency-validated recommendations
- Service/repo + collector/analytics/CLI/API wiring
- Tests + docs

### AgentOps
- Config settings + models + API catalog/IAM
- AgentCore/X-Ray/log collectors
- Execution graph reconstruction (no fabricated steps)
- Anti-pattern + cost/critical-path analytics
- Waterfalls, dependency graphs, recommendations
- Service/repo + collector/analytics/CLI/API wiring
- Tests + docs

---

## 12. Phase F — Application Bedrock telemetry SDK

Implemented as installable package `packages/bedrock_telemetry` (`bedrock-telemetry`):

- Optional Boto3 bedrock-runtime wrappers (stream + unary)
- Hooks for Strands Agents, FastAPI, AgentCore, ECS/EKS runtime context
- Sanitized `requestMetadata` + OpenTelemetry spans
- Fail-open design; no response/retry behavior changes
- Unit tests + overhead measurement; examples under `packages/bedrock_telemetry/examples/`

```bash
pip install -e "packages/bedrock_telemetry[dev]"
pytest packages/bedrock_telemetry/tests_sdk -q
```

---

## 13. Phase G — Knowledge Base / RAG analytics

Implemented in `src/aws_ops_daemon/rag/`.

### Discovery (read-only)

- Knowledge Bases, embedding models, vector stores, data sources
- Ingestion jobs with scanned/indexed/modified/deleted/failed counts
- Parsing strategies, chunk size/overlap, hierarchical levels, metadata-filter signals

### Passive retrieval analysis

- CloudWatch KB metrics, FilterLogEvents, optional X-Ray spans
- Top-K, returned context size, empty/failure rates, duplicate chunks
- Rerank latency signals; RAG context token contribution
- Never calls `RetrieveAndGenerate` or `StartIngestionJob`

### Optional authorized evaluation

- Disabled by default; requires approved dataset + `allow_retrieve` + hard query budget
- Metrics: Recall@K, MRR, nDCG, context precision, lexical answer correctness
- `Retrieve` only — never generation

### Recommendations

- Chunking, metadata filtering, Top-K, hybrid search, reranking, context budgeting, ingestion churn
- Each recommendation includes quality risks, migration requirements, and validation steps

### CLI / API

```bash
aws-ops-daemon generate-rag-policy --config config.yaml
aws-ops-daemon analyze-rag --config config.yaml
aws-ops-daemon analyze --lens rag_optimization --config config.yaml
aws-ops-daemon collect --lens rag_optimization --execute --config config.yaml
# GET /rag/latest
```

---

## 14. Phase H — AI storage optimization

Implemented in `src/aws_ops_daemon/storage_opt/`.

### Scope

- Identify S3 linked to Knowledge Bases, invocation logs, AgentCore, and RAG apps
- Prefer S3 Inventory and Storage Lens over full-bucket scans
- Analyze object counts/sizes/classes, versioning, noncurrent versions, lifecycle, incomplete multipart uploads, and access activity
- Detect duplicate candidates via checksums/metadata; ETag-only matches are inconclusive
- Analyze OpenSearch Serverless/managed, Aurora PostgreSQL, and S3 Vectors utilization
- Find overlapping Knowledge Base datasets
- Recommend lifecycle, dedupe, retention, consolidation, and right-sizing with dependency validation

### Hard guards

- Never classify unused from LastModified alone
- Never download source documents unless explicitly authorized
- Never modify or delete AWS resources

### CLI / API

```bash
aws-ops-daemon generate-storage-policy --config config.yaml
aws-ops-daemon analyze-storage --config config.yaml
aws-ops-daemon analyze --lens storage_optimization --config config.yaml
# GET /storage/latest
```

---

## 15. Phase I — AgentOps analytics

Implemented in `src/aws_ops_daemon/agentops/`.

### Sources

- AgentCore observability insights (`ListAgentInsights` / `GetAgentInsight`)
- X-Ray traces (`GetTraceSummaries` / `BatchGetTraces`)
- Application / OpenTelemetry logs via `FilterLogEvents`
- Optional provided OTel spans for offline/synthetic analysis

### Graphs and visuals

- Reconstruct parent-child execution graphs from observed span IDs only
- Incomplete traces marked when parents are missing; **never fabricate steps**
- Mermaid waterfalls and agent dependency graphs

### Analytics

- Excessive model invocations, repeated identical tool calls, loops, retry amplification
- Unnecessary planner/supervisor spans, multi-agent overhead, sequential independent tools
- Large tool results, failed spans that still consume tokens, long-running sessions
- Estimated cost per execution / successful task, tokens per iteration, critical-path latency
- Span-derived costs are estimates and excluded from FinOps actual totals

### Recommendations

- Deterministic workflows, bounded iterations, selective tool registration
- Safe parallel execution, state compression / reduced handoff chatter

### CLI / API

```bash
aws-ops-daemon generate-agentops-policy --config config.yaml
aws-ops-daemon analyze-agentops --config config.yaml
aws-ops-daemon analyze --lens agentops --config config.yaml
# GET /agentops/latest
```

---

## 16. Phase J — Deterministic recommendation engine

Implemented in `src/aws_ops_daemon/recommendations/engine/` + `recommendations/rulesets/v1/default.yaml`.

```bash
aws-ops-daemon recommend --config config.yaml --metrics-json metrics.json
# GET /recommendations/ruleset
# POST /recommendations/evaluate
```

### AgentOps / recommendation engine commits (high level)

- Finding models + YAML schema + config safety defaults
- Versioned twelve-rule pack with exclusivity groups
- Evaluator + anti-double-count allocator
- What-if simulator
- Ranking + CLI/API wiring
- Tests + docs

---

## 16b. Phase K — Dashboard API + React UI

- `/api/v1` dashboard: overview, models, applications, users, prompts (restricted), agents, latency, RAG, storage, anomalies, recommendations, simulator, graph, coverage, drill-down, exports
- Global filters: account, region, environment, application, model, user fingerprint, date range
- Auth/RBAC via env tokens; labeled synthetic demo mode
- React pages with sortable/paginated tables, trend charts, waterfalls, cost-basis badges, CSV/JSON/Markdown export

## 16c. Phase L — Production deploy + scheduled collection

- `ops.*` config: frequencies, Athena/CW/CE budgets, lock/checkpoint/report dirs
- Single-writer flock, incremental checkpoints, atomic publish, failure recovery
- `ai-lens` CLI: validate, discover, collect, analyze, recommend, report, serve, doctor
- Docker/Compose, validate-env/deploy/backup scripts, cron + Bamboo specs
- Daily anomaly + weekly optimization reports (projected savings never guaranteed)
- Docs: `docs/DEPLOYMENT.md`

## 17. Still not built (next candidates)

- Deeper inventory → FinOps join (e.g. idle-PT utilization from CloudWatch)
- CI workflow, packaging/release automation, deployment manifests
- Richer canvas/graph visualization beyond edge lists

---

## 18. Quickstart reminder

```bash
cd /Users/sandeepkgoru/aws-ops-daemon
cp config.example.yaml config.yaml
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"

export AWS_OPS_DAEMON_PROMPT_HMAC_KEY=replace-me

aws-ops-daemon validate-config --config config.yaml
aws-ops-daemon discover-inventory --config config.yaml
aws-ops-daemon analyze-finops --config config.yaml
aws-ops-daemon analyze-latency --config config.yaml
aws-ops-daemon analyze-prompts --config config.yaml
aws-ops-daemon analyze-rag --config config.yaml
aws-ops-daemon analyze-storage --config config.yaml
aws-ops-daemon analyze-agentops --config config.yaml
aws-ops-daemon recommend --config config.yaml --metrics-json metrics.json
aws-ops-daemon serve --config config.yaml
```

For deeper design notes see `ARCHITECTURE.md` and `SECURITY.md`.
