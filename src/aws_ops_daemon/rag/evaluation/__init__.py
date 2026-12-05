"""Optional authorized RAG evaluation (budget-limited Retrieve only)."""

from aws_ops_daemon.rag.evaluation.dataset import EvaluationDataset, load_evaluation_dataset
from aws_ops_daemon.rag.evaluation.metrics import (
    answer_correctness,
    context_precision,
    mean_reciprocal_rank,
    ndcg_at_k,
    recall_at_k,
)
from aws_ops_daemon.rag.evaluation.runner import EvaluationRunner

__all__ = [
    "EvaluationDataset",
    "EvaluationRunner",
    "answer_correctness",
    "context_precision",
    "load_evaluation_dataset",
    "mean_reciprocal_rank",
    "ndcg_at_k",
    "recall_at_k",
]
