# Architecture

## Overview

`aws-ops-daemon` separates concerns into independently testable modules:

- `config`: YAML-backed application configuration and validation
- `aws`: session creation, role assumption, and read-only safety boundaries
- `collectors`: interfaces and registries for data acquisition
- `analytics`: engines that derive metrics from collected datasets
- `recommendations`: rules that emit action guidance from analytics outputs
- `db`: persistence models and repository contracts
- `api`: FastAPI application surface
- `cli`: operational entrypoints
- `frontend`: React and TypeScript dashboard
- `packages/bedrock_telemetry`: lightweight application-side Bedrock telemetry SDK

## Execution Model

1. Load and validate `config.yaml`.
2. Build an application container with typed dependencies.
3. Resolve AWS account and region targets from config.
4. Invoke collectors in incremental mode.
5. Persist normalized snapshots and derived metrics.
6. Run recommendation rules against analytics outputs.
7. Expose health, config status, and lens data through the API and frontend.

## Lens Domains

### Bedrock FinOps

Implemented in the `finops` package:

- Cost Explorer and optional CUR / CUR 2.0 Athena sources
- Versioned AWS Price List catalog (`pricing:GetProducts`) — missing rates stay `MISSING` (never invented)
- Category split: inference, embedding, reranking, guardrails, provisioned throughput, AgentCore, vector storage, S3, observability
- Cost bases: `actual`, `estimated`, `allocated`, `unattributed`
- Dedup rule: CUR > Cost Explorer for actuals; invocation/AgentCore estimates never enter actual totals
- Reconciliation, anomaly detection, monthly forecasts, cost/successful-request, historical trends
- CLI: `analyze-finops`, `generate-finops-policy`; API: `GET /finops/latest`

### AgentOps

Implemented in the `agentops` package:

- AgentCore observability insights, X-Ray traces, and application/OTel logs
- Reconstructs parent-child execution graphs; incomplete traces are marked and never fabricated
- Detects excessive model calls, repeated tools, loops, retries, planner/supervisor overhead, multi-agent chatter, sequential independent work, large tool results, failed token spend, long sessions
- Estimates cost/tokens per execution and critical-path latency (estimates excluded from FinOps actuals)
- Emits Mermaid waterfalls and dependency graphs
- Recommends deterministic workflows, bounded iterations, selective tools, safe parallelism, and state compression
- CLI: `analyze-agentops`, `generate-agentops-policy`; API: `GET /agentops/latest`

### Prompt Analytics

Implemented in the `prompts` package as secure Bedrock invocation-log analytics:

- CloudWatch Logs and **approved** S3 invocation-log destinations only
- Parsers for Converse, ConverseStream, InvokeModel, InvokeModelWithResponseStream with model-specific adapters
- Extracts request ID, model ID, timestamp, IAM principal fingerprint, metadata, tokens, cache tokens, latency
- Keyed HMAC fingerprints for repeated prompts / prefixes and pseudonymous attribution
- Never infers individual users from shared IAM role sessions; raw principal ARNs are not persisted
- Raw prompts/responses are not persisted by default; application logs block raw payload dumps
- Prompt content is treated as untrusted data (opaque `UntrustedText`), never as executable instructions
- Analytics: expensive templates, top spenders, system/history growth, duplicates, tool/RAG/output bloat, cost/latency distributions, coverage gaps
- Reusable SQL library over redacted fingerprint tables
- CLI: `analyze-prompts`, `generate-prompts-policy`; API: `GET /prompts/latest`

### RAG Optimization

Implemented in the `rag` package: Knowledge Base discovery, passive retrieval analytics, optional evaluation, and ingestion/churn indicators. CLI: `analyze-rag`; API: `GET /rag/latest`.

### Deterministic Recommendation Engine

Implemented in `recommendations/engine` with versioned YAML rulesets (`recommendations/rulesets/v1/default.yaml`):

- Twelve anti-pattern rules (prompt tokens, outputs, prefixes, cache, model selection, agent iterations, tool repeats, RAG context, retries, ingestion churn, vector DB size, storage inefficiencies)
- Developer-ready findings: ID, severity, account/environment/resource, **affected application/model**, observed evidence, period, root-cause hypothesis, current estimated cost, projected savings range, confidence, effort, **latency impact**, quality/security risks, remediation steps, **code/config changes**, validation, rollback
- Exclusivity groups + conservative factor prevent overlapping findings from double-counting savings
- What-if simulator for model substitution, input/output token reduction, prompt caching, reduced agent invocations, and RAG context reduction
- Ranked by allocated financial impact, confidence, implementation effort, and operational risk
- `recommendations/outcomes.py`: before/after optimization tracking (planned → baseline → measured); realized savings only from operator-captured spend windows
- Never claims guaranteed savings; never auto-applies remediations; never mutates AWS resources
- CLI: `recommend`; API: `GET /recommendations/ruleset`, `POST /recommendations/evaluate`; dashboard: `/dashboard/recommendations`, `/dashboard/optimization-tracking`

### Latency Analysis

Implemented in the `latency` package:

- CloudWatch `ListMetrics` discovery for AWS/Bedrock, AgentCore, and Knowledge Base namespaces (candidates only; presence is never assumed)
- Collects invocation counts, input/output/cache tokens, invocation latency, TTFT, throttles, client/server errors, and quota utilization when published
- Window-scoped P50/P95/P99 via CloudWatch ExtendedStatistics — never averages series percentiles into a fake global percentile
- Throughput, error-rate, throttle-rate, and output tokens/sec (when compatible telemetry exists)
- Correlations vs prompt size, output size, model choice, time windows, and throttling
- Optional X-Ray span classification into model / retrieval / tool / orchestration / application latency
- Bounded query windows, incremental watermarks, and GetMetricData query/datapoint budgets
- Model- and application-level bottleneck findings with supporting evidence
- CLI: `analyze-latency`, `generate-latency-policy`; API: `GET /latency/latest`

## Application Telemetry SDK

`packages/bedrock_telemetry` is an installable SDK for existing Bedrock apps (Boto3,
Strands Agents, FastAPI, ECS/EKS, AgentCore):

- Optional wrappers/hooks attach sanitized Bedrock `requestMetadata`
  (`app_id`, `environment`, `agent_id`, `tenant_id`, pseudonymous `user_id`,
  `session_id`, `trace_id`, `prompt_template_id`, `prompt_version`)
- OpenTelemetry spans for model calls, retrieval, tools, retries, and agent executions
- Captures tokens, cache tokens, latency, success, and prompt-component size estimates
- Never emits raw identities / passwords / PII / PHI in metadata
- Does not change response content or retry semantics; telemetry is fail-open
- Supports streaming and non-streaming invocations

See `packages/bedrock_telemetry/README.md` and `examples/`.

## Dashboard API and UI

FastAPI mounts `/api/v1/*` dashboard routes (auth, filters, Bedrock-primary and secondary lens views, cost drill-down, optimization tracking, exports). The React TypeScript frontend lands on **Bedrock Cost Overview** by default; AgentCore, S3/vector, simulator, graph, and coverage sit under secondary navigation. Cross-lens metrics merge feeds overview KPIs (total Bedrock spend, token spend, cache hit rate, latency P95, RAG spend, anomaly counts, allocated optimization opportunities). Drill-down levels: month, model, application, user, template, agent, invocation. The UI consumes these APIs only — no hardcoded lens metrics. `api.demo_mode` / `demo=true` returns separately labeled synthetic payloads. Bearer tokens come from `AWS_OPS_DAEMON_API_TOKENS` (never YAML). Prompt analytics is role-gated.

### SQLite persistence

Lens snapshots and optimization outcomes persist in SQLite (not DuckDB). Connections enable WAL, `busy_timeout`, `synchronous=NORMAL`, and `wal_autocheckpoint`. Writers prefer `write_transaction` (short `BEGIN IMMEDIATE`) and `executemany_batched` for bulk inserts. Ops single-writer locks remain the concurrency control for collection/publish cycles.

## Data Boundaries

- Collectors own source-specific acquisition contracts.
- Analytics engines consume normalized records rather than raw boto3 responses.
- Recommendation rules never invoke AWS APIs directly.
- The API layer reads service outputs and repository abstractions only.
- The telemetry SDK is application-side instrumentation; the daemon remains read-only.

## Inventory Discovery

The `inventory` package performs **read-only** multi-account / multi-region discovery:

1. Resolve enabled account/region targets from config.
2. Assume each role with STS using the host credential chain (no static keys).
3. Discover Bedrock models, inference profiles, provisioned throughput, agents, AgentCore resources, Knowledge Bases, vector stores, associated S3 prefixes, invocation logging, tags, and model capabilities.
4. Build a dependency graph that labels every edge as `confirmed` (API-backed) or `inferred` (heuristic, e.g. shared `Application` tags).
5. Persist a timestamped snapshot to SQLite (`inventory_snapshots`, `inventory_resources`, `inventory_edges`, `inventory_target_results`).

Operational controls:

- Pagination via botocore paginators / `nextToken`
- Bounded concurrency from `aws.collection.max_parallel_*`
- Adaptive retries on inventory clients
- Credential refresh before STS session expiry
- Regional availability detection (`available`, `unavailable`, `access_denied`, `unknown`)
- Partial-failure envelopes using `MissingDataState`

CLI:

- `aws-ops-daemon discover-inventory --config config.yaml`
- `aws-ops-daemon generate-inventory-policy --config config.yaml`

Least-privilege IAM policy is generated from the validated API catalog in `inventory/api_catalog.py` and checked against installed botocore service models. Mutating APIs are rejected.

## AWS Service Expectations

Read-oriented integrations:

- Amazon Bedrock / Bedrock Agent / AgentCore control-plane inventory
- OpenSearch Serverless and S3 Vectors metadata for RAG stores
- Associated S3 bucket/prefix references from Knowledge Base data sources
- Amazon CloudWatch metrics (latency collector; ListMetrics / GetMetricData)
- Optional AWS X-Ray traces for span latency classification
- AWS Cost Explorer / Pricing / Athena CUR (FinOps collector)
- AWS CloudTrail audit events (future)
- AWS STS role assumption

## Verified boto3 Service Models (inventory allowlist)

Inventory discovery validates and uses these installed botocore services/operations (non-exhaustive labels):

- `sts`: `AssumeRole`, `GetCallerIdentity`
- `bedrock`: `ListFoundationModels`, `ListCustomModels`, `ListInferenceProfiles`, `GetInferenceProfile`, `ListProvisionedModelThroughputs`, `GetModelInvocationLoggingConfiguration`, `ListTagsForResource`
- `bedrock-agent`: `ListAgents`, `GetAgent`, `ListAgentAliases`, `ListAgentVersions`, `ListAgentKnowledgeBases`, `ListKnowledgeBases`, `GetKnowledgeBase`, `ListDataSources`, `GetDataSource`, `ListTagsForResource`
- `bedrock-agentcore-control`: `ListAgentRuntimes`, `GetAgentRuntime`, `ListGateways`, `GetGateway`, `ListMemories`, `GetMemory`, `ListTagsForResource`
- `opensearchserverless`: `ListCollections`, `BatchGetCollection`, `ListTagsForResource`
- `s3vectors`: `ListVectorBuckets`
- `s3`: `GetBucketTagging` (only for buckets referenced by Knowledge Base data sources)

Bedrock FinOps, AgentOps, latency analysis, prompt analytics, RAG optimization, and storage optimization collectors are implemented and must not perform writes or LLM invocations by default. RAG analytics never calls `StartIngestionJob` or `RetrieveAndGenerate`; `Retrieve` is evaluation-only behind explicit config gates. Storage optimization prefers S3 Inventory and Storage Lens over full-bucket scans, never classifies unused objects from LastModified alone, validates dependencies before delete/archive recommendations, and never modifies AWS resources.
