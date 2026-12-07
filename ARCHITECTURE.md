# Architecture

## Overview

`aws-ops-daemon` (AWS AI Lens) is a **Bedrock-first** FinOps and optimization platform. Concerns are separated into independently testable modules:

| Module | Responsibility |
|---|---|
| `config` | YAML-backed `AppConfig` validation (`extra="forbid"`; no static credential fields) |
| `aws` | Sessions, STS AssumeRole, read-only / LLM guards |
| `collectors` | Lens data acquisition against allowlisted APIs |
| `inventory` / `finops` / `prompts` / `latency` / `rag` / `storage_opt` / `agentops` | Domain collectors + repositories |
| `analytics` | Cross-cutting joins (e.g., model cost × latency) |
| `recommendations` | Deterministic YAML engine, simulator, optimization outcomes |
| `db` | SQLite WAL helpers (`connect_sqlite`, `write_transaction`, `executemany_batched`) |
| `api` | FastAPI health/lens summaries + `/api/v1` dashboard |
| `cli` | `aws-ops-daemon` and production `ai-lens` entrypoints |
| `ops` | Single-writer lock, checkpoints, budgets, published reports |
| `frontend` | React + TypeScript Bedrock-first dashboard |
| `packages/bedrock_telemetry` | Fail-open application-side `requestMetadata` / OTel helpers |

**Persistence:** SQLite only (not DuckDB).

## Execution model

```mermaid
sequenceDiagram
  participant Op as Operator / cron
  participant CLI as ai-lens / aws-ops-daemon
  participant Lock as SingleWriterLock
  participant Col as Collectors
  participant AWS as AWS APIs
  participant DB as SQLite
  participant Eng as Recommendation engine
  participant API as FastAPI
  participant UI as Dashboard
  Op->>CLI: collect / analyze
  CLI->>Lock: acquire
  CLI->>Col: due lenses
  Col->>AWS: read-only allowlisted calls
  Col->>DB: snapshot write (short txn)
  CLI->>Lock: release
  Op->>CLI: recommend / report
  CLI->>Eng: evaluate metrics
  Eng->>DB: optional outcomes seed
  Op->>API: serve
  UI->>API: /api/v1/dashboard/*
  API->>DB: read snapshots
```

1. Load and validate `config.yaml` (reject static AWS key fields).
2. Build `ApplicationContainer` with typed dependencies.
3. Resolve enabled accounts/regions; AssumeRole as configured.
4. Collect incrementally under budgets and (for `ai-lens collect`) a single-writer lock.
5. Persist timestamped snapshots + metrics in SQLite.
6. Evaluate YAML recommendations (projected savings only).
7. Serve API / dashboard; demo mode returns separately labeled synthetic payloads.

## Lens domains

### Inventory — Implemented

Multi-account discovery of Bedrock models, inference profiles, provisioned throughput, Agents, AgentCore runtimes/gateways/memories, Knowledge Bases, vector backends, associated tags, and invocation-logging configuration. Builds a dependency graph with **confirmed** vs **inferred** edges. CLI: `discover-inventory` / `ai-lens discover`.

### Bedrock FinOps — Implemented

Cost Explorer and optional CUR / CUR 2.0 Athena; AWS Price List catalog (never invent rates). Cost bases: `actual`, `estimated`, `allocated`, `unattributed`. CUR > CE for actuals; invocation/AgentCore estimates excluded from actual totals. Anomalies, forecasts, dimensional/tier/growth metrics. CLI: `analyze-finops`. API: `GET /finops/latest`.

### Prompt analytics — Implemented (attribution Partial without telemetry)

CloudWatch Logs / approved S3 invocation logs. Expensive prompts/users/apps, duplicates, context bloat, cache metrics, component token estimates, pricing-backed USD estimates. Raw content off by default. Requires HMAC env key. API gated: `GET /prompts/latest`, `/api/v1/dashboard/prompts`.

### Latency analysis — Implemented

CloudWatch discovery-first collection; window P50/P95/P99; refuses averaged global percentiles. Optional X-Ray (`latency.xray_spans_enabled`, default false). CLI: `analyze-latency`.

### RAG / Knowledge Bases — Implemented

KB discovery, ingestion/churn, passive retrieval stats, embedding/RAG-context estimates, spend drivers, optional evaluation Retrieve behind flags. **RetrieveAndGenerate never used.** CLI: `analyze-rag`.

### Storage optimization — Implemented

S3 Inventory / Storage Lens preferred; vector backend profiles; reclaimable estimates; dependency validation before delete/archive **recommendations**. Never mutates AWS. CLI: `analyze-storage`.

### AgentOps — Implemented

X-Ray / logs / AgentCore insights → execution graphs; incomplete traces marked; estimated costs only. CLI: `analyze-agentops`.

### Deterministic recommendation engine — Implemented

Ruleset: `recommendations/rulesets/v1/default.yaml` (12 rules). Findings include evidence, application/model, root cause, spend, savings range, code/config changes, latency impact, risks, validation/rollback. Exclusivity groups + `conservative_factor`. Simulator scenarios for model/token/cache/agent/RAG what-ifs. Outcomes: `recommendations/outcomes.py` (`PLANNED` → `BASELINE_CAPTURED` → `MEASURED`). Never auto-applies; never claims guaranteed savings.

## Dashboard API and UI

FastAPI mounts:

- Health / config / per-lens `/*/latest`
- `GET|POST /recommendations/*`
- `/api/v1/*` dashboard (overview, models, applications, users, prompts, agents, latency, rag, storage, anomalies, recommendations, optimization-tracking, simulator, graph, coverage, drilldown, export)

React UI lands on **Bedrock Cost Overview**. AgentCore, S3/vector, simulator, graph, and coverage are secondary navigation. Cross-lens metrics merge feeds overview KPIs. Drill-down: month → model → application → user → invocation (plus template/agent). Auth: Bearer tokens from `AWS_OPS_DAEMON_API_TOKENS` when `api.auth_enabled`. Prompt analytics role-gated.

## SQLite persistence

Connections set `journal_mode=WAL`, `busy_timeout=30000`, `foreign_keys=ON`, `synchronous=NORMAL`, `wal_autocheckpoint=1000`. Writers use short `BEGIN IMMEDIATE` transactions and batched `executemany`. Ops single-writer lock remains the collect/publish concurrency control.

## Application telemetry SDK

`packages/bedrock_telemetry` attaches sanitized Bedrock `requestMetadata` and optional OTel spans without changing caller responses or retries (fail-open). Required for high-quality prompt/user/template attribution.

## Data boundaries

- Collectors own AWS acquisition contracts (API catalogs + botocore validation).
- Analytics consume normalized records, not raw boto3 responses.
- Recommendation rules never invoke AWS APIs.
- API layer reads repositories only.
- Default: **zero Bedrock model invocations** for platform operation.

## Safety invariants

- Read-only collectors; explicit denies for Invoke/Converse/RetrieveAndGenerate/mutations.
- No static credentials in config.
- No invented Bedrock prices.
- No double-counting CE/CUR with estimates in actual totals.
- No fabricated spans or averaged global percentiles.
- No raw prompt persistence by default.
- No auto-applied remediations.

## Related docs

`README.md`, `SECURITY.md`, `AGENTS.md`, `docs/DEPLOYMENT.md`, `CHANGELOG.md`.
