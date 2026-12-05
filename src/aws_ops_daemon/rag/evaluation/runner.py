"""Authorized, budget-limited evaluation runner.

Calls bedrock-agent-runtime.Retrieve only when explicitly enabled.
Never calls RetrieveAndGenerate or StartIngestionJob.
"""

from __future__ import annotations

import logging
from typing import Any

from aws_ops_daemon.aws.session import AwsSessionFactory, SessionTarget
from aws_ops_daemon.config.models import AppConfig
from aws_ops_daemon.rag.api_catalog import assert_retrieve_authorized
from aws_ops_daemon.rag.evaluation.dataset import EvaluationDataset, EvaluationQuery, load_evaluation_dataset
from aws_ops_daemon.rag.evaluation.metrics import (
    answer_correctness,
    context_precision,
    mean_reciprocal_rank,
    ndcg_at_k,
    recall_at_k,
)
from aws_ops_daemon.rag.models import EvaluationMetrics
from aws_ops_daemon.schemas.common import MissingDataState

LOGGER = logging.getLogger("aws_ops_daemon.rag.evaluation")


class EvaluationRunner:
    def __init__(self, config: AppConfig, session_factory: AwsSessionFactory) -> None:
        self._config = config
        self._settings = config.rag.evaluation
        self._session_factory = session_factory

    def run(
        self,
        *,
        target: SessionTarget,
        provided_dataset: EvaluationDataset | None = None,
        retrieve_fn: Any | None = None,
    ) -> tuple[list[EvaluationMetrics], str | None]:
        """Execute evaluation. Returns (metrics, skip_reason)."""
        if not self._settings.enabled:
            return [], "evaluation.disabled"
        if self._settings.approved_dataset_path is None and provided_dataset is None:
            return [], "evaluation.missing_approved_dataset_path"

        try:
            assert_retrieve_authorized(allow_retrieve=self._settings.allow_retrieve)
        except PermissionError as exc:
            return [], str(exc)

        dataset = provided_dataset or load_evaluation_dataset(self._settings.approved_dataset_path)
        queries = self._select_queries(dataset)
        if not queries:
            return [], "evaluation.no_queries_selected"

        retrieve = retrieve_fn or self._default_retrieve
        by_kb_k: dict[tuple[str, int], list[dict[str, float | None]]] = {}
        issued = 0

        for query in queries:
            kb_id = query.knowledge_base_id
            if not kb_id:
                continue
            if self._settings.knowledge_base_ids and kb_id not in self._settings.knowledge_base_ids:
                continue
            for top_k in self._settings.top_k_values:
                if issued >= self._settings.max_queries_per_run:
                    break
                try:
                    retrieved_ids, predicted_answer = retrieve(
                        target=target,
                        knowledge_base_id=kb_id,
                        query=query,
                        top_k=top_k,
                    )
                except Exception as exc:
                    LOGGER.warning("Retrieve failed for %s: %s", query.query_id, exc)
                    continue
                issued += 1
                relevant = query.relevant_chunk_ids or query.relevant_document_ids
                row = {
                    "recall_at_k": recall_at_k(retrieved_ids, relevant, top_k),
                    "mrr": mean_reciprocal_rank(retrieved_ids, relevant),
                    "ndcg": ndcg_at_k(retrieved_ids, relevant, top_k),
                    "context_precision": context_precision(retrieved_ids, relevant, top_k),
                    "answer_correctness": self._score_answer(predicted_answer, query.expected_answer),
                }
                by_kb_k.setdefault((kb_id, top_k), []).append(row)
            if issued >= self._settings.max_queries_per_run:
                break

        results: list[EvaluationMetrics] = []
        for (kb_id, top_k), rows in sorted(by_kb_k.items()):
            results.append(
                EvaluationMetrics(
                    dataset_id=dataset.dataset_id,
                    knowledge_base_id=kb_id,
                    top_k=top_k,
                    query_count=len(rows),
                    recall_at_k=_mean_optional([r["recall_at_k"] for r in rows]),
                    mrr=_mean_optional([r["mrr"] for r in rows]),
                    ndcg=_mean_optional([r["ndcg"] for r in rows]),
                    context_precision=_mean_optional([r["context_precision"] for r in rows]),
                    answer_correctness=_mean_optional([r["answer_correctness"] for r in rows]),
                    status=MissingDataState.AVAILABLE if rows else MissingDataState.MISSING,
                    notes=(
                        "Answer correctness uses lexical overlap unless LLM scoring is authorized; "
                        "RetrieveAndGenerate is never invoked."
                    ),
                    evidence={"queries_issued": issued, "rows": len(rows)},
                )
            )
        if not results:
            return [], "evaluation.no_successful_retrieve_calls"
        return results, None

    def _select_queries(self, dataset: EvaluationDataset) -> list[EvaluationQuery]:
        selected = list(dataset.queries)
        if self._settings.knowledge_base_ids:
            selected = [
                q
                for q in selected
                if q.knowledge_base_id is None or q.knowledge_base_id in self._settings.knowledge_base_ids
            ]
        return selected[: self._settings.max_queries_per_run]

    def _score_answer(self, predicted: str | None, expected: str | None) -> float | None:
        if self._settings.allow_answer_correctness_llm:
            if not self._config.app.allow_llm_invocations:
                # Fail closed: do not call LLMs without global authorization.
                return answer_correctness(predicted, expected)
            # LLM answer scoring intentionally omitted in this release; keep lexical fallback.
            return answer_correctness(predicted, expected)
        return answer_correctness(predicted, expected)

    def _default_retrieve(
        self,
        *,
        target: SessionTarget,
        knowledge_base_id: str,
        query: EvaluationQuery,
        top_k: int,
    ) -> tuple[list[str], str | None]:
        session = self._session_factory.create_target_session(target)
        client = session.client("bedrock-agent-runtime", region_name=target.region)
        vector_config: dict[str, Any] = {"numberOfResults": top_k}
        if query.metadata_filter:
            vector_config["filter"] = query.metadata_filter
        response = client.retrieve(
            knowledgeBaseId=knowledge_base_id,
            retrievalQuery={"text": query.query},
            retrievalConfiguration={"vectorSearchConfiguration": vector_config},
        )
        ids: list[str] = []
        for item in response.get("retrievalResults") or []:
            metadata = item.get("metadata") or {}
            chunk_id = (
                metadata.get("x-amz-bedrock-kb-chunk-id")
                or metadata.get("chunkId")
                or item.get("location", {}).get("s3Location", {}).get("uri")
                or metadata.get("x-amz-bedrock-kb-source-uri")
            )
            if chunk_id:
                ids.append(str(chunk_id))
        # Retrieve returns passages only — no generated answer.
        return ids, None


def _mean_optional(values: list[float | None]) -> float | None:
    present = [value for value in values if value is not None]
    if not present:
        return None
    return sum(present) / len(present)
