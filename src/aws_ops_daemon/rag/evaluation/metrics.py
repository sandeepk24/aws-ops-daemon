"""Ranking and answer-quality metrics for authorized RAG evaluation."""

from __future__ import annotations

import math
import re
from typing import Iterable


def recall_at_k(retrieved_ids: list[str], relevant_ids: Iterable[str], k: int) -> float | None:
    relevant = {str(item) for item in relevant_ids if item}
    if not relevant:
        return None
    hit = sum(1 for item in retrieved_ids[:k] if item in relevant)
    return hit / len(relevant)


def mean_reciprocal_rank(retrieved_ids: list[str], relevant_ids: Iterable[str]) -> float | None:
    relevant = {str(item) for item in relevant_ids if item}
    if not relevant:
        return None
    for index, item in enumerate(retrieved_ids, start=1):
        if item in relevant:
            return 1.0 / index
    return 0.0


def ndcg_at_k(retrieved_ids: list[str], relevant_ids: Iterable[str], k: int) -> float | None:
    relevant = {str(item) for item in relevant_ids if item}
    if not relevant:
        return None
    dcg = 0.0
    for index, item in enumerate(retrieved_ids[:k], start=1):
        if item in relevant:
            dcg += 1.0 / math.log2(index + 1)
    ideal_hits = min(k, len(relevant))
    idcg = sum(1.0 / math.log2(index + 1) for index in range(1, ideal_hits + 1))
    if idcg <= 0:
        return 0.0
    return dcg / idcg


def context_precision(retrieved_ids: list[str], relevant_ids: Iterable[str], k: int | None = None) -> float | None:
    relevant = {str(item) for item in relevant_ids if item}
    if not relevant:
        return None
    subset = retrieved_ids if k is None else retrieved_ids[:k]
    if not subset:
        return 0.0
    hits = sum(1 for item in subset if item in relevant)
    return hits / len(subset)


def answer_correctness(predicted: str | None, expected: str | None) -> float | None:
    """Lexical overlap correctness when ground-truth answers exist (no LLM required)."""
    if predicted is None or expected is None:
        return None
    pred_tokens = _tokenize(predicted)
    exp_tokens = _tokenize(expected)
    if not exp_tokens:
        return None
    if not pred_tokens:
        return 0.0
    overlap = len(pred_tokens & exp_tokens)
    return overlap / len(exp_tokens)


def _tokenize(text: str) -> set[str]:
    return {token for token in re.findall(r"[a-z0-9]+", text.lower()) if token}
