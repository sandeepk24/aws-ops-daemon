"""Clearly labeled synthetic demo payloads for the AI Lens dashboard."""

from __future__ import annotations

from aws_ops_daemon.api.dashboard.schemas import (
    CostAmount,
    DataProvenance,
    MissingDataBanner,
    TrendPoint,
    WaterfallSegment,
)

DEMO_PROVENANCE = DataProvenance(
    mode="synthetic_demo",
    demo_label="SYNTHETIC DEMO DATA — not from your AWS account",
    notes=[
        "All figures on this response are synthetic and labeled for UI demos only.",
        "Disable api.demo_mode and omit demo=true to use live snapshot APIs.",
    ],
)


def demo_trends() -> list[TrendPoint]:
    return [
        TrendPoint(period="2026-09", actual_usd=4200.0, estimated_usd=4050.0, invocations=120000),
        TrendPoint(period="2026-10", actual_usd=5100.0, estimated_usd=4980.0, invocations=145000),
        TrendPoint(period="2026-11", actual_usd=6300.0, estimated_usd=6120.0, invocations=172000),
        TrendPoint(period="2026-12", actual_usd=5800.0, estimated_usd=5710.0, invocations=160000),
    ]


def demo_kpis_overview() -> list[CostAmount]:
    return [
        CostAmount(amount_usd=5800.0, basis="actual", label="MTD actual spend"),
        CostAmount(amount_usd=5710.0, basis="estimated", label="MTD estimated (tokens × rates)"),
        CostAmount(amount_usd=920.0, basis="projected", label="Projected monthly savings (not guaranteed)"),
        CostAmount(amount_usd=None, basis="missing", label="Unattributed CUR lines"),
    ]


def demo_waterfall() -> list[WaterfallSegment]:
    return [
        WaterfallSegment(name="planner", start_ms=0, duration_ms=120, category="orchestration"),
        WaterfallSegment(name="retrieve", start_ms=120, duration_ms=340, category="retrieval"),
        WaterfallSegment(name="tool:search", start_ms=460, duration_ms=210, category="tool"),
        WaterfallSegment(name="model", start_ms=670, duration_ms=890, category="model"),
        WaterfallSegment(name="supervisor", start_ms=1560, duration_ms=95, category="orchestration"),
    ]


def demo_missing_partial() -> MissingDataBanner:
    return MissingDataBanner(
        state="PARTIAL",
        message="Demo mode intentionally shows a PARTIAL banner alongside synthetic rows.",
    )


def demo_filter_options() -> dict[str, list[str]]:
    return {
        "accounts": ["111122223333", "444455556666"],
        "regions": ["us-east-1", "us-west-2"],
        "environments": ["prod", "staging", "dev"],
        "applications": ["claims-assistant", "support-bot", "rag-search"],
        "models": [
            "anthropic.claude-3-5-sonnet",
            "amazon.titan-text-express-v1",
            "amazon.titan-embed-text-v2",
        ],
        "user_fingerprints": ["hmac:user:a1b2", "hmac:user:c3d4", "hmac:role:shared"],
    }


def demo_table_rows(view: str) -> list[dict]:
    if view == "models":
        return [
            {
                "model": "anthropic.claude-3-5-sonnet",
                "actual_usd": 3200.0,
                "estimated_usd": 3100.0,
                "invocations": 42000,
                "cost_basis": "actual",
            },
            {
                "model": "amazon.titan-embed-text-v2",
                "actual_usd": 480.0,
                "estimated_usd": 470.0,
                "invocations": 900000,
                "cost_basis": "actual",
            },
            {
                "model": "amazon.titan-text-express-v1",
                "actual_usd": None,
                "estimated_usd": 210.0,
                "invocations": 15000,
                "cost_basis": "estimated",
            },
        ]
    if view == "applications":
        return [
            {
                "application": "claims-assistant",
                "actual_usd": 2100.0,
                "estimated_usd": 2050.0,
                "environment": "prod",
                "cost_basis": "actual",
            },
            {
                "application": "support-bot",
                "actual_usd": 1400.0,
                "estimated_usd": 1380.0,
                "environment": "prod",
                "cost_basis": "actual",
            },
            {
                "application": "rag-search",
                "actual_usd": 900.0,
                "estimated_usd": 880.0,
                "environment": "staging",
                "cost_basis": "actual",
            },
        ]
    if view == "users":
        return [
            {
                "user_fingerprint": "hmac:user:a1b2",
                "estimated_usd": 640.0,
                "invocations": 8200,
                "cost_basis": "estimated",
                "identity_note": "pseudonymous HMAC fingerprint — not a raw IAM user",
            },
            {
                "user_fingerprint": "hmac:role:shared",
                "estimated_usd": 1200.0,
                "invocations": 21000,
                "cost_basis": "estimated",
                "identity_note": "shared role — individual users not inferred",
            },
        ]
    if view == "prompts":
        return [
            {
                "template_id": "tmpl-claims-v3",
                "avg_input_tokens": 9200,
                "avg_output_tokens": 640,
                "estimated_usd": 880.0,
                "duplicate_share": 0.32,
                "cost_basis": "estimated",
                "confidence": "medium",
            },
            {
                "template_id": "tmpl-support-v1",
                "avg_input_tokens": 4100,
                "avg_output_tokens": 1200,
                "estimated_usd": 420.0,
                "duplicate_share": 0.11,
                "cost_basis": "estimated",
                "confidence": "high",
            },
        ]
    if view == "agents":
        return [
            {
                "agent_id": "claims-agent",
                "executions": 420,
                "avg_model_invocations": 9.2,
                "estimated_usd": 760.0,
                "incomplete_traces": 12,
                "cost_basis": "estimated",
            },
            {
                "agent_id": "support-agent",
                "executions": 310,
                "avg_model_invocations": 5.1,
                "estimated_usd": 410.0,
                "incomplete_traces": 4,
                "cost_basis": "estimated",
            },
        ]
    if view == "latency":
        return [
            {
                "model": "anthropic.claude-3-5-sonnet",
                "p50_ms": 820,
                "p95_ms": 2100,
                "p99_ms": 4100,
                "error_rate": 0.012,
                "state": "AVAILABLE",
            },
            {
                "model": "amazon.titan-text-express-v1",
                "p50_ms": 410,
                "p95_ms": 980,
                "p99_ms": None,
                "error_rate": 0.004,
                "state": "PARTIAL",
            },
        ]
    if view == "rag":
        return [
            {
                "knowledge_base_id": "kb-claims",
                "avg_context_tokens": 5200,
                "empty_rate": 0.04,
                "estimated_usd": 310.0,
                "cost_basis": "estimated",
            },
            {
                "knowledge_base_id": "kb-support",
                "avg_context_tokens": 2800,
                "empty_rate": 0.08,
                "estimated_usd": 140.0,
                "cost_basis": "estimated",
            },
        ]
    if view == "storage":
        return [
            {
                "resource": "s3://ai-artifacts/claims/",
                "storage_gb": 420.0,
                "reclaimable_gb": 95.0,
                "estimated_usd": 88.0,
                "cost_basis": "estimated",
            },
            {
                "resource": "aoss:collection/claims-vectors",
                "storage_gb": 180.0,
                "reclaimable_gb": 40.0,
                "estimated_usd": 210.0,
                "cost_basis": "estimated",
            },
        ]
    if view == "anomalies":
        return [
            {
                "anomaly_id": "demo-growth-1",
                "type": "cost_growth",
                "severity": "HIGH",
                "actual_usd": 1200.0,
                "description": "Synthetic MoM growth spike for demo",
                "cost_basis": "actual",
            },
            {
                "anomaly_id": "demo-model-1",
                "type": "expensive_model",
                "severity": "MEDIUM",
                "actual_usd": 3200.0,
                "description": "Premium model share above threshold (demo)",
                "cost_basis": "actual",
            },
        ]
    if view == "recommendations":
        return [
            {
                "finding_id": "demo:excessive_prompt_tokens",
                "severity": "HIGH",
                "title": "Excessive prompt / input tokens",
                "affected_application": "claims-assistant",
                "affected_model": "anthropic.claude-3-5-sonnet",
                "root_cause_hypothesis": "System prompts and history exceed task needs.",
                "current_estimated_cost_usd": 1200.0,
                "projected_savings_low": 120.0,
                "projected_savings_high": 280.0,
                "confidence": "medium",
                "latency_impact": "Lower input tokens usually reduce TTFT.",
                "observed_evidence": {"avg_input_tokens": 9200},
                "code_or_config_changes": [
                    "Trim system blocks and history windows in the orchestrator.",
                    "Pass requestMetadata.prompt_template_id via bedrock-telemetry.",
                ],
                "validation_plan": ["Compare input-token distributions pre/post."],
                "quality_risks": ["Aggressive truncation may drop instructions."],
                "security_risks": ["Do not drop safety clauses."],
                "operational_risk": "medium",
                "savings_guaranteed": False,
            },
            {
                "finding_id": "demo:rag_context_inflation",
                "severity": "HIGH",
                "title": "RAG context inflation",
                "affected_application": "claims-assistant",
                "affected_model": "anthropic.claude-3-5-sonnet",
                "root_cause_hypothesis": "Oversized retrieved context stuffed into prompts.",
                "current_estimated_cost_usd": 450.0,
                "projected_savings_low": 80.0,
                "projected_savings_high": 190.0,
                "confidence": "medium",
                "latency_impact": "Smaller contexts usually reduce TTFT.",
                "observed_evidence": {"avg_retrieved_context_tokens": 6200},
                "code_or_config_changes": [
                    "Lower Retrieve numberOfResults.",
                    "Cap max context tokens before Converse.",
                ],
                "validation_plan": ["Track avg_retrieved_context_tokens and groundedness."],
                "quality_risks": ["Lower top-k may omit grounding passages."],
                "security_risks": [],
                "operational_risk": "medium",
                "savings_guaranteed": False,
            },
        ]
    if view == "simulator":
        return [
            {
                "scenario": "model_substitution",
                "baseline_usd": 3200.0,
                "projected_savings_low": 448.0,
                "projected_savings_high": 896.0,
                "savings_guaranteed": False,
            },
            {
                "scenario": "prompt_caching",
                "baseline_usd": 2100.0,
                "projected_savings_low": 252.0,
                "projected_savings_high": 529.0,
                "savings_guaranteed": False,
            },
        ]
    if view == "coverage":
        return [
            {"lens": "bedrock_finops", "state": "AVAILABLE", "snapshot": "demo-finops"},
            {"lens": "prompt_analytics", "state": "PARTIAL", "snapshot": "demo-prompts"},
            {"lens": "agentops", "state": "AVAILABLE", "snapshot": "demo-agentops"},
            {"lens": "rag_optimization", "state": "MISSING", "snapshot": None},
            {"lens": "latency_analysis", "state": "AVAILABLE", "snapshot": "demo-latency"},
            {"lens": "storage_optimization", "state": "PARTIAL", "snapshot": "demo-storage"},
        ]
    return []
