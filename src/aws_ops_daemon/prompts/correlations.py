"""Correlate prompt characteristics with cost, latency, and cache utilization."""

from __future__ import annotations

import math
import uuid

from aws_ops_daemon.prompts.models import NormalizedInvocationRecord, PromptCorrelationFinding
from aws_ops_daemon.schemas.common import MissingDataState


def build_prompt_correlations(
    records: list[NormalizedInvocationRecord],
) -> list[PromptCorrelationFinding]:
    findings: list[PromptCorrelationFinding] = []
    findings.extend(
        _correlate(
            records,
            driver="input_tokens",
            outcome="estimated_usd",
            x_fn=lambda r: r.input_tokens,
            y_fn=lambda r: r.estimated_usd,
        )
    )
    findings.extend(
        _correlate(
            records,
            driver="input_tokens",
            outcome="latency_ms",
            x_fn=lambda r: r.input_tokens,
            y_fn=lambda r: r.latency_ms,
        )
    )
    findings.extend(
        _correlate(
            records,
            driver="cache_read_tokens",
            outcome="latency_ms",
            x_fn=lambda r: r.cache_read_tokens,
            y_fn=lambda r: r.latency_ms,
        )
    )
    findings.extend(
        _correlate(
            records,
            driver="cache_read_share",
            outcome="estimated_usd",
            x_fn=_cache_read_share,
            y_fn=lambda r: r.estimated_usd,
        )
    )
    findings.extend(
        _correlate(
            records,
            driver="system_prompt_chars",
            outcome="input_tokens",
            x_fn=lambda r: r.system_prompt_chars,
            y_fn=lambda r: r.input_tokens,
        )
    )
    findings.extend(
        _correlate(
            records,
            driver="history_chars",
            outcome="input_tokens",
            x_fn=lambda r: r.history_chars,
            y_fn=lambda r: r.input_tokens,
        )
    )
    return findings


def _cache_read_share(record: NormalizedInvocationRecord) -> float | None:
    if record.input_tokens is None or record.input_tokens <= 0:
        return None
    return float(record.cache_read_tokens or 0) / float(record.input_tokens)


def _correlate(
    records: list[NormalizedInvocationRecord],
    *,
    driver: str,
    outcome: str,
    x_fn,
    y_fn,
) -> list[PromptCorrelationFinding]:
    pairs: list[tuple[float, float]] = []
    for record in records:
        x = x_fn(record)
        y = y_fn(record)
        if x is None or y is None:
            continue
        pairs.append((float(x), float(y)))
    if len(pairs) < 5:
        return [
            PromptCorrelationFinding(
                finding_id=str(uuid.uuid4()),
                driver=driver,
                outcome=outcome,
                coefficient=None,
                sample_size=len(pairs),
                interpretation=f"insufficient samples to correlate {driver} with {outcome}",
                status=MissingDataState.MISSING,
                evidence={"required_samples": 5},
            )
        ]
    coeff = _pearson([p[0] for p in pairs], [p[1] for p in pairs])
    return [
        PromptCorrelationFinding(
            finding_id=str(uuid.uuid4()),
            driver=driver,
            outcome=outcome,
            coefficient=coeff,
            sample_size=len(pairs),
            interpretation=_interpret(driver, outcome, coeff),
            status=MissingDataState.AVAILABLE if coeff is not None else MissingDataState.PARTIAL,
            evidence={"method": "pearson"},
        )
    ]


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 2:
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
