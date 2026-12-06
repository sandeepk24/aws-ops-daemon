"""Correlate Knowledge Base retrieval with application inference costs."""

from __future__ import annotations

import math
import uuid
from collections import defaultdict

from aws_ops_daemon.prompts.models import NormalizedInvocationRecord
from aws_ops_daemon.rag.models import InferenceCorrelationFinding, RetrievalPassiveStats
from aws_ops_daemon.schemas.common import MissingDataState


def correlate_kb_with_inference(
    *,
    retrieval_stats: list[RetrievalPassiveStats],
    prompt_records: list[NormalizedInvocationRecord] | None,
) -> list[InferenceCorrelationFinding]:
    """Join on knowledge_base_id when present; else application grain.

    Returns explicit MISSING findings when telemetry cannot support correlation.
    """
    records = prompt_records or []
    if not records:
        return [
            InferenceCorrelationFinding(
                finding_id=str(uuid.uuid4()),
                interpretation="prompt_analytics_records_unavailable_for_correlation",
                status=MissingDataState.MISSING,
                evidence={"required": "NormalizedInvocationRecord list with tokens/cost"},
            )
        ]

    by_kb: dict[str, list[NormalizedInvocationRecord]] = defaultdict(list)
    by_app: dict[str, list[NormalizedInvocationRecord]] = defaultdict(list)
    for record in records:
        if record.knowledge_base_id:
            by_kb[record.knowledge_base_id].append(record)
        if record.application:
            by_app[record.application].append(record)

    findings: list[InferenceCorrelationFinding] = []
    for stats in retrieval_stats:
        if stats.knowledge_base_id and stats.knowledge_base_id in by_kb:
            findings.append(
                _finding_for_group(
                    knowledge_base_id=stats.knowledge_base_id,
                    application=stats.application,
                    stats=stats,
                    records=by_kb[stats.knowledge_base_id],
                    grain="knowledge_base_id",
                )
            )
        elif stats.application and stats.application in by_app:
            findings.append(
                _finding_for_group(
                    knowledge_base_id=stats.knowledge_base_id,
                    application=stats.application,
                    stats=stats,
                    records=by_app[stats.application],
                    grain="application",
                )
            )

    if not findings:
        # Cross-grain: correlate avg_rag_context_tokens vs estimated_usd across apps with both.
        pairs: list[tuple[float, float]] = []
        for app, items in by_app.items():
            rag_tokens = [
                float(r.context_components.estimated_rag_tokens)
                for r in items
                if r.context_components and r.context_components.estimated_rag_tokens is not None
            ]
            if not rag_tokens:
                rag_tokens = [
                    float(r.rag_context_chars) / 4.0
                    for r in items
                    if r.rag_context_chars is not None
                ]
            usd = [float(r.estimated_usd) for r in items if r.estimated_usd is not None]
            if rag_tokens and usd:
                pairs.append((sum(rag_tokens) / len(rag_tokens), sum(usd) / len(usd)))
        if len(pairs) >= 3:
            coeff = _pearson([p[0] for p in pairs], [p[1] for p in pairs])
            findings.append(
                InferenceCorrelationFinding(
                    finding_id=str(uuid.uuid4()),
                    method="pearson",
                    coefficient=coeff,
                    sample_size=len(pairs),
                    interpretation=_interpret("avg_rag_tokens", "avg_estimated_usd", coeff),
                    status=MissingDataState.AVAILABLE if coeff is not None else MissingDataState.PARTIAL,
                    evidence={"grain": "application_aggregate", "pairs": len(pairs)},
                )
            )
        else:
            findings.append(
                InferenceCorrelationFinding(
                    finding_id=str(uuid.uuid4()),
                    interpretation=(
                        "insufficient overlapping knowledge_base_id/application telemetry "
                        "to correlate retrieval with inference spend"
                    ),
                    status=MissingDataState.MISSING,
                    evidence={
                        "prompt_records": len(records),
                        "retrieval_stat_rows": len(retrieval_stats),
                        "kb_tagged_prompts": sum(1 for r in records if r.knowledge_base_id),
                    },
                )
            )
    return findings


def _finding_for_group(
    *,
    knowledge_base_id: str | None,
    application: str | None,
    stats: RetrievalPassiveStats,
    records: list[NormalizedInvocationRecord],
    grain: str,
) -> InferenceCorrelationFinding:
    usd_vals = [float(r.estimated_usd) for r in records if r.estimated_usd is not None]
    input_tokens = [float(r.input_tokens) for r in records if r.input_tokens is not None]
    rag_chars = [float(r.rag_context_chars) for r in records if r.rag_context_chars is not None]
    rag_component = [
        float(r.context_components.estimated_rag_tokens)
        for r in records
        if r.context_components and r.context_components.estimated_rag_tokens is not None
    ]
    x = rag_component or ([c / 4.0 for c in rag_chars] if rag_chars else input_tokens)
    y = usd_vals
    coeff = None
    if len(x) >= 3 and len(y) >= 3:
        n = min(len(x), len(y))
        coeff = _pearson(x[:n], y[:n])
    estimated = sum(usd_vals) if usd_vals else None
    return InferenceCorrelationFinding(
        finding_id=str(uuid.uuid4()),
        knowledge_base_id=knowledge_base_id,
        application=application,
        method="pearson" if coeff is not None else "share",
        coefficient=coeff,
        sample_size=len(records),
        avg_rag_context_tokens=stats.avg_rag_context_tokens,
        estimated_inference_usd=estimated,
        interpretation=_interpret("rag_context", "estimated_usd", coeff)
        if coeff is not None
        else (
            f"{grain} join found {len(records)} invocation(s); "
            f"avg_rag_context_tokens={stats.avg_rag_context_tokens}"
        ),
        status=MissingDataState.AVAILABLE if estimated is not None or coeff is not None else MissingDataState.PARTIAL,
        evidence={
            "grain": grain,
            "avg_input_tokens": (sum(input_tokens) / len(input_tokens)) if input_tokens else None,
            "rag_char_samples": len(rag_chars),
        },
    )


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 2 or n != len(ys):
        return None
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    num = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys, strict=True))
    den_x = math.sqrt(sum((x - mean_x) ** 2 for x in xs))
    den_y = math.sqrt(sum((y - mean_y) ** 2 for y in ys))
    if den_x == 0 or den_y == 0:
        return None
    return num / (den_x * den_y)


def _interpret(driver: str, outcome: str, coeff: float | None) -> str:
    if coeff is None:
        return f"no correlation computable between {driver} and {outcome}"
    strength = "weak"
    if abs(coeff) >= 0.7:
        strength = "strong"
    elif abs(coeff) >= 0.4:
        strength = "moderate"
    direction = "positive" if coeff >= 0 else "negative"
    return f"{strength} {direction} correlation ({coeff:.2f}) between {driver} and {outcome}"
