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
| AgentOps | Scaffold only (stub collector / analytics / recommendations) |
| Prompt analytics | Scaffold only |
| RAG optimization | Scaffold only |
| Latency analysis | Scaffold only |

**Hard defaults**

- Read-only mode (`app.read_only: true`)
- Zero LLM invocations (`allow_llm_invocations: false`)
- No static AWS credentials in config (IAM credential chain + STS AssumeRole only)
- Explicit missing-data states (`AVAILABLE` / `PARTIAL` / `MISSING` / `ERROR`)
- Never invent Bedrock prices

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
│   └── aws-ops-daemon-finops-readonly.json
├── src/aws_ops_daemon/
│   ├── config/          # Pydantic settings + YAML loader
│   ├── aws/             # STS AssumeRole session factory + guards
│   ├── inventory/       # Resource discovery + dependency graph
│   ├── finops/          # Bedrock cost analytics engine
│   ├── collectors/      # Lens collectors (FinOps real; others stubs)
│   ├── analytics/       # Lens engines (FinOps real; others stubs)
│   ├── recommendations/ # Rules (FinOps real; others stubs)
│   ├── db/              # Generic SQLite lens snapshot scaffold
│   ├── api/             # FastAPI routes
│   ├── cli/             # Typer commands
│   ├── di/              # Application container
│   ├── logging/         # Structured JSON logging
│   └── schemas/         # MissingDataEnvelope, shared types
├── frontend/            # Vite React TS dashboard scaffold
└── tests/               # Unit tests (config, inventory, finops, api, session)
```

---

## 3. Phase A — Platform scaffold

Created as a new **public** GitHub repo under `sandeepk24`, with modular boundaries and staged commits.

### Delivered

- `pyproject.toml`, package layout, MIT license, `.gitignore`
- Docs: `README.md`, `ARCHITECTURE.md`, `SECURITY.md`, `AGENTS.md`
- `.cursor/rules` for backend/frontend conventions
- Config validation (Pydantic) + rejection of static AWS keys
- Structured logging + simple DI container
- AWS session factory (host credential chain → STS AssumeRole)
- Collector / analytics / recommendation **interfaces** and registries
- FastAPI health / config / status routes
- Typer CLI: `validate-config`, `serve`, `collect` (dry-run), `analyze`
- React/Vite frontend with FinOps, AgentOps, Prompts, RAG, Latency pages
- Initial unit tests for config, schemas, session mocking, API health

### Not in scaffold

- No collector AWS calls yet (at that stage)
- No pricing/cost logic yet

---

## 4. Phase B — AWS resource discovery & inventory

Implemented a full **read-only inventory** module.

### Discovers

- Bedrock foundation + custom models
- Application / system inference profiles
- Provisioned throughput
- Bedrock Agents, aliases, versions
- AgentCore runtimes, gateways, memories
- Knowledge Bases, data sources, embedding models
- OpenSearch Serverless + other vector stores / S3 Vectors
- Associated S3 buckets/prefixes (from KB data sources only)
- Model invocation logging configuration
- Resource tags and model capabilities

### Platform behaviors

- Multi-account / multi-region via STS AssumeRole
- Pagination, bounded concurrency, adaptive retries
- Credential refresh before STS expiry
- Regional availability detection + partial-failure handling
- Dependency graph with **confirmed** vs **inferred** edges
- Timestamped SQLite snapshots (`inventory_*` tables)
- Botocore-validated API allowlist + generated least-privilege IAM policy
- Never modifies AWS resources

### CLI / API

```bash
aws-ops-daemon discover-inventory --config config.yaml
aws-ops-daemon generate-inventory-policy --config config.yaml
# GET /inventory/latest
```

---

## 5. Phase C — Bedrock cost analytics (FinOps)

Implemented the **Bedrock FinOps** engine in `src/aws_ops_daemon/finops/`.

### Data sources

- AWS Cost Explorer (`ce:GetCostAndUsage`, forecasts, tags/dimensions)
- Configurable CUR / CUR 2.0 Athena datasets
- AWS Price List API (`pricing:GetProducts`) for a **versioned** model pricing catalog

### Cost semantics

| Concept | Meaning |
|---|---|
| `actual` | Billed dollars from CE/CUR |
| `estimated` | Usage × verified price rates |
| `allocated` | Actual dollars attributed via tags/dimensions |
| `unattributed` | Actual dollars that could not be attributed |

Categories separated where attribution is supported:

- Inference, embedding, reranking, guardrails
- Provisioned throughput
- AgentCore
- Vector storage, S3, observability

### Analytics features

- Daily / weekly / monthly aggregations
- Grouping by account, region, model, usage type, operation, inference profile, cost allocation tags
- Per-invocation cost estimates (input/output/cache/context) using verified rates only
- Reconciliation of estimated vs actual at compatible grains
- Anomalies: spend growth, spikes, expensive models, idle provisioned capacity
- Monthly forecasts, historical trends, cost per successful request
- **Double-counting prevention:** CUR preferred over CE for actuals; invocation / AgentCore estimates never enter actual totals
- Missing prices stay `MISSING` — never invented

### CLI / API

```bash
aws-ops-daemon generate-finops-policy --config config.yaml
aws-ops-daemon analyze-finops --config config.yaml
aws-ops-daemon analyze --lens bedrock_finops --config config.yaml
aws-ops-daemon collect --lens bedrock_finops --execute --config config.yaml
# GET /finops/latest
```

---

## 6. Configuration surface

`config.example.yaml` includes:

- App safety flags (`read_only`, `allow_llm_invocations`)
- Multi-account AWS topology (`role_arn`, regions, parallelism)
- Feature flags per lens
- `finops.*` block:
  - Cost Explorer / Pricing toggles
  - Pricing service codes + region
  - Granularities and group-by dimensions
  - Cost allocation tag keys
  - Anomaly / forecast thresholds
  - Optional CUR Athena (`workgroup`, `database`, `table`, `output_s3_uri`, CUR 1.0 vs 2.0)

---

## 7. IAM policies generated

| File | Purpose |
|---|---|
| `policies/aws-ops-daemon-inventory-readonly.json` | Inventory discovery read APIs + AssumeRole |
| `policies/aws-ops-daemon-finops-readonly.json` | CE / Pricing / Athena read APIs + AssumeRole |

Both are derived from botocore-validated allowlists (`inventory/api_catalog.py`, `finops/api_catalog.py`).

---

## 8. Tests

As of the FinOps landing commit, the suite reports **21 passed** tests covering:

- Config validation (including FinOps defaults + static-key rejection)
- Session AssumeRole metadata
- Missing-data schemas
- API health / inventory empty / FinOps catalog
- Inventory graph confidence (confirmed vs inferred)
- Inventory SQLite persistence
- FinOps attribution / dedup
- Pricing semantics (withhold when rates missing; compute when verified)
- Reconciliation + anomaly detection
- FinOps snapshot repository round-trip

---

## 9. Commit history (high level)

### Scaffold
- Project bootstrap, docs, config, core AWS/session, collector/analytics stubs, API/CLI, frontend, initial tests

### Inventory
- STS credential metadata refresh
- Inventory models / API catalog / read-only clients
- Discoverers (Bedrock, AgentCore, KB, vector, S3)
- Dependency graph + SQLite snapshots
- CLI/API wiring + docs/tests

### FinOps
- FinOps config (CE + CUR Athena)
- Cost models + API catalog + IAM policy
- Versioned pricing catalog (no invented rates)
- CE + CUR sources + dedup attribution
- Reconciliation, anomalies, forecasts, persistence
- Collector / analytics / recommendations / CLI / API wiring
- FinOps tests + docs

---

## 10. Still not built (next candidates)

- AgentOps, prompt, RAG, and latency **collectors/engines** (still stubs)
- Frontend wiring to live `/finops/latest` and `/inventory/latest` data (pages are scaffold/mock)
- Invocation-log and AgentCore-span **ingestion pipelines** (estimate hooks exist; producers not built)
- Deeper inventory → FinOps join (e.g. automatic idle-PT utilization from CloudWatch)
- CI workflow, packaging/release automation, deployment manifests

---

## 11. Quickstart reminder

```bash
cd /Users/sandeepkgoru/aws-ops-daemon
cp config.example.yaml config.yaml
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"

aws-ops-daemon validate-config --config config.yaml
aws-ops-daemon discover-inventory --config config.yaml
aws-ops-daemon analyze-finops --config config.yaml
aws-ops-daemon serve --config config.yaml
```

For deeper design notes see `ARCHITECTURE.md` and `SECURITY.md`.
