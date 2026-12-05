"""Approved evaluation datasets for RAG relevance scoring."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class EvaluationQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query_id: str
    query: str
    knowledge_base_id: str | None = None
    relevant_chunk_ids: list[str] = Field(default_factory=list)
    relevant_document_ids: list[str] = Field(default_factory=list)
    expected_answer: str | None = None
    metadata_filter: dict[str, Any] = Field(default_factory=dict)


class EvaluationDataset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_id: str
    description: str | None = None
    queries: list[EvaluationQuery] = Field(default_factory=list)


def load_evaluation_dataset(path: Path) -> EvaluationDataset:
    raw = json.loads(path.read_text())
    if not isinstance(raw, dict):
        raise ValueError("evaluation dataset must be a JSON object")
    return EvaluationDataset.model_validate(raw)
