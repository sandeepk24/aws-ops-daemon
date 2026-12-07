# Changelog

All notable changes to AWS AI Lens (`aws-ops-daemon`) are documented here.
This project uses Conventional Commits; versions follow `pyproject.toml` (`0.1.0` at time of writing).

## [Unreleased]

### Documentation

- Rewrote `README.md` as a Bedrock-first FinOps and optimization platform guide derived from source.
- Synchronized `ARCHITECTURE.md`, `SECURITY.md`, `AGENTS.md`, `docs/DEPLOYMENT.md`, `config.example.yaml`, and `.cursor/rules/`.
- Clarified Implemented / Partial / Planned maturity, actual vs estimated costs, telemetry requirements, and collector API cost controls (no fabricated USD collector fees).

## [0.1.0] — 2026-12-06

### Bedrock-first dashboard and remediations

- Default React landing is **Bedrock Cost Overview** with primary KPIs for spend, trends, tokens, cache, latency, RAG, anomalies, and optimization opportunities.
- Secondary navigation retains AgentCore / agents, S3 & vector storage, savings simulator, dependency graph, and data coverage.
- Dashboard API adds `/api/v1/dashboard/optimization-tracking` and expanded drill-down levels (`month`, `model`, `application`, `user`, `template`, `agent`, `invocation`).
- Cross-lens metric merge feeds overview KPIs and recommendation evaluation context.
- Recommendation findings include affected application/model, latency impact, and concrete code/config change hints across all 12 default rules.
- Optimization outcomes repository tracks planned → baseline → measured spend windows; realized savings only from operator captures.
- SQLite helpers add WAL autocheckpoint, short `write_transaction`, and `executemany_batched`.

### Knowledge Base / RAG and storage attribution

- KB cost attribution, embedding consumption, ingestion/churn analytics, retrieval latency signals.
- Correlation of KB retrieval with inference and ranked spend drivers.
- S3 / vector storage attribution to Knowledge Bases without auto-deleting resources.

### Prompt analytics depth

- Measured input-token decomposition into context components.
- Pricing-catalog-backed invocation USD estimates (verified rates only).
- Correlations with cost, latency, and cache; ranked expensive prompts/users/apps; amplification detection.
- Deterministic prompt optimization recommendations; dashboard spend views with attribution fields when telemetry exists.

### FinOps depth

- Usage-mode and token-kind classification on CE/CUR line items.
- Model tiers, dimensional spend metrics, growth decomposition, daily/weekly/monthly anomalies.
- Verified input/output/cache component costs on estimates; normalized `finops_cost_rows` migrations.
- Model spend joined with latency for dashboard grains.

### Platform safety (baseline retained)

- Read-only collectors; no static AWS credentials in config.
- Default `allow_llm_invocations: false` (zero Bedrock model invocations for analysis).
- IAM deny of Invoke/Converse/RetrieveAndGenerate and selected mutations.
- No DuckDB; SQLite WAL only.
- Recommendations never claim guaranteed savings and never auto-apply remediations.

### Known Partial areas (documented, not claimed as complete)

- Prompt/user/template attribution without `bedrock-telemetry` `requestMetadata` and invocation logging.
- Optional AgentCore Insights soft-skip on older botocore.
- Legacy per-lens recommendation helper modules still coexist with the YAML engine.
