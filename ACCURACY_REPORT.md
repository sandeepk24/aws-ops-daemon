# Accuracy Report — AWS AI Lens (`aws-ops-daemon`)

**Audit date:** 2026-12-05  
**Scope:** AWS API fidelity, pricing freshness, cost attribution, statistics, and recommendation evidence.

## Executive summary

Collectors are constrained to catalogued botocore operations. FinOps prefers CUR over Cost Explorer for actuals, marks stale Price List rates `MISSING`, and refuses invalid percentile aggregation. Recommendation findings must carry measurable evidence, affected resource, observation period, and calculation method — unsupported conclusions are flagged explicitly.

## AWS API accuracy

| Control | Implementation |
|---------|----------------|
| Operation allowlists | Per-lens `api_catalog.py` + `assert_*_operation_allowed` before calls |
| Botocore validation | Unit tests compare catalog ops to botocore service models |
| Fabricated APIs | Audit removed/avoided invented operations; AgentCore/X-Ray/CW ops verified present in botocore |
| Regional capability | Cost Explorer forced to `us-east-1`; Pricing API region configurable (`pricing_region`); Athena/CW use target region |

**Residual:** Non-inventory lenses rely on call-site asserts rather than a universal client proxy. New calls without an assert can bypass the catalog until tests catch them.

## Cost calculation and pricing freshness

| Rule | Behavior |
|------|----------|
| Pricing age | `finops.pricing_max_age_hours` (default 7d); `mark_stale_rates_missing` sets availability to `MISSING` |
| Never invent Bedrock prices | Estimates only use verified Price List rows; otherwise `MISSING` |
| Actuals precedence | CUR / CUR 2.0 preferred over Cost Explorer via `prevent_double_counting` |
| Estimates vs actuals | Invocation/AgentCore estimates never enter FinOps **actual** totals |
| AgentCore costs | Labeled estimates only; excluded from FinOps actual sums |

## Double-counting controls

1. **FinOps line items:** `prevent_double_counting` collapses overlapping CUR/CE grains for the same period/dimensions.
2. **Recommendation savings:** Exclusivity groups allocate shared savings budgets; `prevent_double_counting` defaults true on the engine.
3. **Telemetry vs billing:** Prompt/AgentOps estimated USD is provenance-labeled and not mixed into unlabeled actual KPIs (dashboard latency KPIs use ms, not fabricated USD actuals).

## Statistical aggregation

- Latency window percentiles require a single CloudWatch ExtendedStatistics query source.
- `refuse_averaged_global_percentile` returns `MISSING` rather than averaging series percentiles.
- Prompt/RAG percentiles are computed from raw synthetic or collected sample distributions with explicit notes.

## Recommendations — evidence requirements

Every emitted finding must include:

- `observed_evidence` (non-empty measurable dict)
- `affected_resource`
- `measurement_period`
- `calculation_method`

Findings without evidence are skipped by the evaluator. Dashboard recommendation rows now surface these fields. Savings are always `projected_range` with `savings_guaranteed=false`; remediations are never auto-applied.

## Unsupported / removed assumptions

- No fabricated Bedrock unit prices when Price List data is absent or stale.
- No global P95 computed by averaging per-model P95s.
- No classification of “unused” S3 objects from `LastModified` alone (storage_opt guardrails).
- Incomplete AgentOps traces marked incomplete — spans/steps are never fabricated.

## Tests (synthetic + Botocore Stubber)

- `tests/security/test_accuracy_stubber_and_sql.py` — empty Pricing responses, stale rates, CUR>CE, percentile refusal, recommendation evidence
- `tests/finops/test_attribution.py`, `test_pricing_semantics.py`, `test_reconciliation_anomalies.py`
- `tests/latency/test_percentiles_and_rates.py`
- `tests/recommendations/test_engine_allocator_simulator.py`

Live AWS integration tests require `AWS_OPS_DAEMON_ALLOW_LIVE_AWS_TESTS=1`.
