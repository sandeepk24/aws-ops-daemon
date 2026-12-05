import json
from pathlib import Path

import pytest

from aws_ops_daemon.aws.session import SessionTarget
from aws_ops_daemon.config.models import (
    AppConfig,
    AppSettings,
    AwsAccountConfig,
    AwsCollectionSettings,
    AwsSettings,
    RagEvaluationSettings,
    RagSettings,
    StorageSettings,
)
from aws_ops_daemon.rag.evaluation.dataset import load_evaluation_dataset
from aws_ops_daemon.rag.evaluation.metrics import (
    answer_correctness,
    context_precision,
    mean_reciprocal_rank,
    ndcg_at_k,
    recall_at_k,
)
from aws_ops_daemon.rag.evaluation.runner import EvaluationRunner


def test_ranking_metrics() -> None:
    retrieved = ["a", "x", "b", "y"]
    relevant = ["a", "b", "c"]
    assert recall_at_k(retrieved, relevant, 3) == pytest.approx(2 / 3)
    assert mean_reciprocal_rank(retrieved, relevant) == pytest.approx(1.0)
    assert ndcg_at_k(retrieved, relevant, 3) is not None
    assert context_precision(retrieved, relevant, 3) == pytest.approx(2 / 3)
    assert answer_correctness("the capital is paris france", "Paris is the capital of France") > 0.5


def test_load_dataset_and_authorized_runner(tmp_path: Path) -> None:
    dataset_path = tmp_path / "eval.json"
    dataset_path.write_text(
        json.dumps(
            {
                "dataset_id": "demo",
                "queries": [
                    {
                        "query_id": "q1",
                        "query": "what is rag?",
                        "knowledge_base_id": "kb1",
                        "relevant_chunk_ids": ["c1"],
                        "expected_answer": "retrieval augmented generation",
                    }
                ],
            }
        )
    )
    dataset = load_evaluation_dataset(dataset_path)
    assert dataset.dataset_id == "demo"
    assert len(dataset.queries) == 1

    config = AppConfig(
        app=AppSettings(name="test"),
        storage=StorageSettings(sqlite_path=tmp_path / "db.sqlite3"),
        aws=AwsSettings(
            default_region="us-east-1",
            accounts=[
                AwsAccountConfig(
                    name="acct",
                    account_id="123456789012",
                    role_arn="arn:aws:iam::123456789012:role/readonly",
                    regions=["us-east-1"],
                )
            ],
            collection=AwsCollectionSettings(),
        ),
        rag=RagSettings(
            evaluation=RagEvaluationSettings(
                enabled=True,
                allow_retrieve=True,
                approved_dataset_path=dataset_path,
                max_queries_per_run=5,
                top_k_values=[3],
                knowledge_base_ids=["kb1"],
            )
        ),
    )

    def fake_retrieve(*, target, knowledge_base_id, query, top_k):
        assert knowledge_base_id == "kb1"
        assert top_k == 3
        return ["c1", "c9"], None

    runner = EvaluationRunner(config, session_factory=object())  # type: ignore[arg-type]
    metrics, skip = runner.run(
        target=SessionTarget(account=config.aws.accounts[0], region="us-east-1"),
        provided_dataset=dataset,
        retrieve_fn=fake_retrieve,
    )
    assert skip is None
    assert metrics
    assert metrics[0].recall_at_k == 1.0
    assert metrics[0].mrr == 1.0


def test_evaluation_disabled_by_default() -> None:
    settings = RagEvaluationSettings()
    assert settings.enabled is False
    assert settings.allow_retrieve is False
