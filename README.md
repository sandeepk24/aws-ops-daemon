# aws-ops-daemon

`aws-ops-daemon` is a production-oriented scaffold for an AWS AI Lens platform with **Amazon Bedrock as the primary focus**:

- Bedrock FinOps (default dashboard landing)
- Prompt / invocation analytics (tokens, components, cache, expensive templates/users/apps)
- Model latency percentiles
- Knowledge Base / RAG expenditure
- Developer-ready remediations and before/after optimization tracking
- Secondary lenses: AgentCore / agents, S3 & vector storage, dependency graph, coverage

Inventory discovery, Bedrock FinOps, AgentOps, latency analysis, prompt/invocation-log analytics, Knowledge Base / RAG analytics, and AI storage optimization are implemented (read-only). A deterministic YAML recommendation engine emits developer-ready remediations (evidence, application/model, root cause, spend, savings range, code/config changes, latency impact, confidence, risks, validation) with anti-double-counting and a what-if simulator (never auto-applies remediations). Before/after optimization outcomes measure realized savings from operator-captured windows only. A reusable application-side `bedrock-telemetry` SDK lives in `packages/bedrock_telemetry`. LLM invocation stays disabled by default.

## Principles

- Read-only by default
- No static AWS credentials in repository config
- Multi-account and multi-region aware
- Explicit feature flags for write actions and LLM calls
- Typed schemas and explicit missing-data states
- Modular Python backend with a React frontend
- Production `ai-lens` CLI with locked, checkpointed collection on Linux build servers (IAM role only)

See `docs/DEPLOYMENT.md` for Docker/Compose, cron, Bamboo, backups, and recovery.

## Repository Layout

```text
aws-ops-daemon/
  src/aws_ops_daemon/
  frontend/
  tests/
```

Detailed architecture and security notes live in `ARCHITECTURE.md` and `SECURITY.md`.

## Quickstart

1. Create a local config from the example:
   `cp config.example.yaml config.yaml`
2. Create a virtual environment and install backend dependencies:
   `python3 -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]"`
3. Validate the config:
   `aws-ops-daemon validate-config --config config.yaml`
4. Generate the least-privilege inventory IAM policy:
   `aws-ops-daemon generate-inventory-policy --config config.yaml`
5. Discover inventory across configured accounts/regions (read-only):
   `aws-ops-daemon discover-inventory --config config.yaml`
6. Generate FinOps IAM policy and run Bedrock cost analytics:
   `aws-ops-daemon generate-finops-policy --config config.yaml`
   `aws-ops-daemon analyze-finops --config config.yaml`
7. Generate latency IAM policy and run CloudWatch performance analytics:
   `aws-ops-daemon generate-latency-policy --config config.yaml`
   `aws-ops-daemon analyze-latency --config config.yaml`
8. Generate prompts IAM policy and run secure invocation-log analytics:
   `export AWS_OPS_DAEMON_PROMPT_HMAC_KEY=...`  # required for stable fingerprints
   `aws-ops-daemon generate-prompts-policy --config config.yaml`
   `aws-ops-daemon analyze-prompts --config config.yaml`
9. Evaluate deterministic recommendations from a metrics JSON file (projected savings only):
   `aws-ops-daemon recommend --config config.yaml --metrics-json metrics.json`
10. Start the API:
   `aws-ops-daemon serve --config config.yaml`
11. Open the React dashboard (proxies `/api` to the API):
   `cd frontend && npm install && npm run dev`
12. Optional synthetic demo: enable the **Synthetic demo mode** toggle in the UI (`?demo=true`) or set `api.demo_mode: true`. Demo payloads are always labeled `SYNTHETIC DEMO DATA`.

Dashboard auth (optional): set `api.auth_enabled: true` and export `AWS_OPS_DAEMON_API_TOKENS` as a JSON array of `{username, token, role}` (`viewer` | `analyst` | `prompt_reader` | `admin`). Prompt analytics requires `prompt_reader` or `admin`.

## Inventory Module

`discover-inventory` walks every enabled account/region via STS AssumeRole and collects:

- Bedrock foundation/custom models, inference profiles, provisioned throughput
- Bedrock Agents (aliases/versions) and AgentCore runtimes/gateways/memories
- Knowledge Bases, data sources, embedding models, OpenSearch Serverless / other vector stores
- Associated S3 buckets/prefixes and model invocation logging configuration
- Resource tags and model capability metadata

It builds a dependency graph with **confirmed** vs **inferred** edges and stores timestamped snapshots in SQLite. AWS resources are never modified.

## Operational Guarantees

- `config.yaml` is local-only and gitignored.
- Static keys such as `AWS_ACCESS_KEY_ID` are forbidden in config files.
- AWS auth is expected to come from the host credential chain plus optional STS `AssumeRole`.
- Inventory discovery is read-only and gated by `app.read_only`.
- Bedrock FinOps uses Cost Explorer / optional CUR Athena / AWS Pricing only; estimated costs are withheld when verified rates are missing.
- Latency analysis discovers CloudWatch metrics/dimensions before collecting; global percentiles are never fabricated by averaging series percentiles.
- Prompt analytics reads CloudWatch Logs / approved S3 invocation logs only; raw prompts are not persisted by default and shared-role sessions are not used to infer end users.
- `bedrock-telemetry` attaches sanitized requestMetadata and OpenTelemetry spans without changing app responses or retry behavior.
- AgentOps reconstructs graphs from observed spans only and never fabricates missing steps.
- RAG analytics never starts ingestion or RetrieveAndGenerate; evaluation Retrieve is opt-in and budget-limited.
- Storage optimization prefers S3 Inventory/Storage Lens, never deletes AWS resources, and never downloads source documents unless explicitly authorized.
- The recommendation engine never claims guaranteed savings, never auto-applies remediations, and allocates overlapping findings through exclusivity-group budgets.
- Optimization tracking stores planned baselines and measured post-change spend; realized savings are never invented.
- The Bedrock-first dashboard lands on cost overview KPIs (spend, trends, models, apps, users, prompts, tokens, cache, latency, RAG, anomalies, opportunities) with AgentCore/S3/vector under secondary navigation.
- Anomaly and cost drill-down support month → model → application → user → invocation (plus template/agent) when telemetry permits.
- SQLite uses WAL mode, busy timeouts, short write transactions, batched inserts, and ops single-writer locks — not DuckDB.
- The dashboard API labels actual vs estimated vs projected vs missing costs, supports CSV/JSON/Markdown exports, and keeps synthetic demo mode separate from live snapshots.

## Application telemetry SDK

```bash
pip install -e "packages/bedrock_telemetry[dev]"
pytest packages/bedrock_telemetry/tests_sdk -q
```

See `packages/bedrock_telemetry/README.md` for Boto3, Strands Agents, AgentCore, and FastAPI examples.
