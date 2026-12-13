"""Unit tests for PR 20.5 — Context and memory retrieval."""

from __future__ import annotations

from pathlib import Path

import pytest

from workers.intelligence.context_retrieval import (
    ContextBudget,
    ContextRetriever,
    ContextSourceType,
    estimate_tokens,
)
from workers.intelligence.durable_memory import DurableEngineeringMemory


def test_estimate_tokens_and_budget_validation() -> None:
    assert estimate_tokens("") == 0
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("abcdefgh") == 2

    budget = ContextBudget(max_tokens=100, reserved_tokens=25, min_relevance=0.2)
    assert budget.available_tokens == 75

    with pytest.raises(ValueError):
        ContextBudget(max_tokens=-1)
    with pytest.raises(ValueError):
        ContextBudget(max_tokens=10, reserved_tokens=-1)
    with pytest.raises(ValueError):
        ContextBudget(max_tokens=10, min_relevance=1.5)


def test_retrieve_context_respects_budget_and_provenance() -> None:
    retriever = ContextRetriever()
    retriever.add_text(
        content="FastAPI authentication middleware with JWT verification.",
        source_id="src-auth",
        source_type=ContextSourceType.CODEBASE,
        location="services/auth.py",
        commit_sha="abc1234",
        verified=True,
        confidence=0.9,
        relevance_score=0.9,
        tags=("auth", "fastapi"),
    )
    retriever.add_text(
        content="Unrelated billing webhook handler for stripe events and invoices. " * 10,
        source_id="src-billing",
        source_type=ContextSourceType.CODEBASE,
        location="services/billing.py",
        verified=False,
        confidence=0.4,
        relevance_score=0.2,
        tags=("billing",),
    )

    budget = ContextBudget(max_tokens=30, reserved_tokens=0)
    pkg = retriever.retrieve_context(
        task_id="task-1",
        query="FastAPI JWT authentication",
        budget=budget,
        task_type="implementation",
    )

    assert pkg.task_id == "task-1"
    assert pkg.task_type == "implementation"
    assert pkg.total_tokens <= pkg.budget_tokens
    assert len(pkg.chunks) == 1
    assert pkg.chunks[0].provenance.source_id == "src-auth"
    assert pkg.chunks[0].provenance.commit_sha == "abc1234"
    assert pkg.dropped_count == 1
    assert len(pkg.provenance_summary) == 1

    serialized = pkg.to_dict()
    assert serialized["task_id"] == "task-1"
    assert serialized["chunks"][0]["provenance"]["source_type"] == "codebase"


def test_retrieve_context_filters_by_tags_and_min_relevance() -> None:
    retriever = ContextRetriever()
    retriever.add_text(
        content="Qdrant vector index configuration",
        source_id="qdrant-1",
        source_type=ContextSourceType.CAPABILITY_CATALOG,
        location="catalog/qdrant",
        relevance_score=0.8,
        tags=("qdrant", "vector"),
    )
    retriever.add_text(
        content="Generic helper note",
        source_id="note-1",
        source_type=ContextSourceType.DOCUMENTATION,
        location="docs/note.md",
        relevance_score=0.1,
        tags=("misc",),
    )

    pkg = retriever.retrieve_context(
        task_id="task-2",
        query="qdrant vector",
        budget=ContextBudget(max_tokens=500, min_relevance=0.4),
        required_tags=("qdrant",),
    )
    assert len(pkg.chunks) == 1
    assert pkg.chunks[0].provenance.source_id == "qdrant-1"


def test_ingest_engineering_memory(tmp_path: Path) -> None:
    db_path = tmp_path / "memory.db"
    memory = DurableEngineeringMemory(db_path)
    lesson = memory.record_lesson(
        project_name="envior",
        requirement="Build resilient retry policy for model gateway",
        architecture="exponential backoff with jitter",
        selected_capabilities=["instructor-api-subsystem"],
        successful_fixes=["cap max delay at 30s"],
        evidence_refs=["pytest:test_model_gateway"],
        verified=True,
        confidence=0.95,
    )

    retriever = ContextRetriever()
    ingested = retriever.ingest_engineering_memory(memory, verified_only=True)
    assert len(ingested) == 1
    assert ingested[0].provenance.source_id == lesson.lesson_id
    assert ingested[0].provenance.source_type == ContextSourceType.ENGINEERING_MEMORY

    pkg = retriever.retrieve_context(
        task_id="task-3",
        query="retry policy model gateway",
        budget=ContextBudget(max_tokens=500),
    )
    assert len(pkg.chunks) == 1
    assert "exponential backoff with jitter" in pkg.chunks[0].content
