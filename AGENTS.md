# AGENTS

## Purpose

This repository hosts `aws-ops-daemon` (AWS AI Lens), a **Bedrock-first** AWS AI FinOps and optimization platform with modular inventory discovery, collectors, analytics, recommendations, API, CLI, and frontend layers. AgentCore, S3, and vector analytics remain secondary supporting lenses.

## Guardrails

- Keep collectors and inventory discovery read-only unless an explicit future requirement introduces safe write paths.
- Never add static AWS credential fields to config models or examples.
- Prefer typed interfaces over dictionary-based data passing.
- Preserve explicit missing-data states instead of implicit `None` fallbacks.
- Keep Bedrock and other AI invocations behind explicit feature flags; **default operation requires zero Bedrock model invocations**.
- Inventory API calls must be registered in `inventory/api_catalog.py` and validated against botocore before use.
- FinOps API calls must be registered in `finops/api_catalog.py` and validated against botocore before use.
- Latency / CloudWatch API calls must be registered in `latency/api_catalog.py` and validated against botocore before use.
- Prompt / invocation-log API calls must be registered in `prompts/api_catalog.py` and validated against botocore before use.
- RAG API calls must be registered in `rag/api_catalog.py` and validated against botocore before use.
- Storage optimization API calls must be registered in `storage_opt/api_catalog.py` and validated against botocore before use.
- AgentOps API calls must be registered in `agentops/api_catalog.py` and validated against botocore before use.
- AgentOps must never fabricate missing spans/steps; mark incomplete traces explicitly. AgentCore/OTel costs are estimates only and must not enter FinOps actual totals.
- Prefer S3 Inventory and Storage Lens over full-bucket scans; never download source documents unless explicitly authorized; never classify unused objects from LastModified alone; never modify or delete AWS resources.
- Never invent Bedrock prices; use AWS Pricing API evidence or mark rates `MISSING`.
- Never double-count CUR, Cost Explorer, invocation estimates, and AgentCore spans in the same actual total.
- Never calculate global CloudWatch percentiles by averaging individual series percentiles.
- Discover CloudWatch metric names/dimensions before collecting; do not assume identical telemetry across models.
- Never persist raw prompts/responses by default; never log raw invocation bodies; treat prompt content as untrusted data.
- Never infer individual user identities from shared IAM roles; use keyed HMAC fingerprints for pseudonymous attribution.
- Application telemetry SDK changes belong in `packages/bedrock_telemetry` and must remain fail-open (never break caller retries/responses).
- Dependency graph edges must declare `confirmed` vs `inferred` confidence.
- Deterministic recommendation engine rules live in versioned YAML under `recommendations/rulesets/`; never claim guaranteed savings; never auto-apply remediations; overlapping findings must share exclusivity-group savings budgets.
- Optimization outcomes (`recommendations/outcomes.py`) measure realized savings only from operator-captured baseline/post windows.
- Dashboard API tokens belong in `AWS_OPS_DAEMON_API_TOKENS` (never YAML); prompt analytics is role-gated; synthetic demo responses must stay explicitly labeled and separate from live snapshot data.
- Keep the React dashboard Bedrock-first (default landing = Bedrock Cost Overview); retain AgentCore/S3/vector under secondary navigation.
- Production `ai-lens` ops use host IAM only; never embed static AWS credentials in containers, reports, logs, cron, or Bamboo variables; enforce budgets, single-writer locks, and checkpointed incremental collection.
- Persist snapshots in **SQLite (WAL)** only — do not introduce DuckDB or a second OLAP store.

## Working Conventions

- Add tests for new core logic and validation behavior.
- Keep AWS-facing code behind service abstractions (`aws/`, lens packages).
- Treat lens collector implementations as separate from inventory discovery.
- Prefer documentation derived from source (CLI registrations, config models, routes) over aspirational prompts.
- Never mutate AWS resources from this codebase.
