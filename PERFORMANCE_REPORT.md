# Performance Report — AWS AI Lens (`aws-ops-daemon`)

**Audit date:** 2026-12-05  
**Scope:** Collector API budgets, SQLite concurrency, Athena/CloudWatch cost controls, frontend/API pagination, latency/memory posture.

## Executive summary

Costly AWS query surfaces are budget-capped at the FinOps source and ops orchestrator layers. SQLite uses WAL + busy timeout under a single-writer collect lock. Dashboard tables paginate server-side; dependency graphs remain hard-capped. Synthetic performance tests guard pagination and SQLite write/read cycles without live AWS.

## AWS throttling and unnecessary API calls

| Control | Detail |
|---------|--------|
| Cost Explorer | `max_cost_explorer_requests_per_run` enforced per `GetCostAndUsage` (incl. pagination) |
| Athena CUR | `cur_athena.max_queries_per_run` enforced before `StartQueryExecution` |
| Ops budgets | `RunBudgetTracker` caps Athena/CE/CW lens debits during `ai-lens collect` |
| CloudWatch | Per-lens query_controls (latency/RAG/storage/agentops) limit metric queries |
| Weekly CE | Derived from daily CE results — no extra CE call for weekly rollups |
| Inventory | Discovery uses catalogued read APIs only; prefer S3 Inventory/Storage Lens over full scans |

**Residual:** Orchestrator still counts one CE/Athena debit per lens in some paths while CE pagination can issue many calls — source-level CE counter is the hard stop. Prefer `ai-lens collect` over legacy `cli/main.py` analyze paths so locks/budgets apply.

## Athena scans and CloudWatch costs

- Athena workgroup + output location required when CUR is enabled.
- Optional `max_scanned_bytes_per_run` is configured for operator policy; operators should also set Athena workgroup data-scan limits in AWS.
- CloudWatch: discover metric names/dimensions before batching; avoid assuming identical telemetry across models.

## SQLite concurrency and integrity

> Note: this platform uses **SQLite**, not DuckDB.

- `connect_sqlite`: `journal_mode=WAL`, `busy_timeout=30000`, `foreign_keys=ON`, `synchronous=NORMAL`.
- Collect path: `SingleWriterLock` (fcntl) around multi-lens collection and atomic publish.
- API reads can proceed during WAL checkpoints with bounded busy waits.

## Collector latency and memory

- Collectors stream/page AWS responses; prompt analytics stores fingerprints and metrics, not full bodies.
- Synthetic Stubber tests avoid network RTT; production latency dominated by AWS API quotas and Athena runtime.
- Recommendation evaluation is in-process YAML rules — no LLM round-trips in default mode.

## Frontend performance and API pagination

- Dashboard views accept `page` / `page_size` (capped by `api.max_page_size`).
- Server `_paginate` sorts then slices; SortableTable consumes page rows.
- Dependency graph returns at most 500 nodes / 1000 edges (hard cap, not cursor pagination).

## Performance tests (synthetic)

- `tests/security/test_performance.py`
  - Paginate 50k synthetic rows under 2s
  - WAL rapid write/read cycle under 2s
  - Assert WAL + busy_timeout pragmas

## Operator knobs

```yaml
finops:
  max_cost_explorer_requests_per_run: 40
  pricing_max_age_hours: 168
  cur_athena:
    max_queries_per_run: 20
    max_scanned_bytes_per_run: null  # set in AWS workgroup too
ops:
  athena_max_queries_per_run: 20
api:
  default_page_size: 25
  max_page_size: 200
```
