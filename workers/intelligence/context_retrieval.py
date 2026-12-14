"""PR 20.5 — Context and memory retrieval.

Constructs task-specific context packages with explicit provenance and token budgets,
reusing DurableEngineeringMemory when available.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from workers.intelligence.durable_memory import DurableEngineeringMemory


class ContextSourceType(StrEnum):
    """Origin category for retrieved context."""

    ENGINEERING_MEMORY = "engineering_memory"
    CAPABILITY_CATALOG = "capability_catalog"
    CODEBASE = "codebase"
    DOCUMENTATION = "documentation"
    USER_INPUT = "user_input"


@dataclass(frozen=True)
class ProvenanceRecord:
    """Immutable provenance metadata for a context chunk."""

    source_id: str
    source_type: ContextSourceType
    location: str
    commit_sha: str | None = None
    verified: bool = False
    confidence: float = 0.5
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["source_type"] = self.source_type.value
        return data


@dataclass(frozen=True)
class ContextChunk:
    """A unit of retrievable context with token count and provenance."""

    chunk_id: str
    content: str
    provenance: ProvenanceRecord
    token_count: int
    relevance_score: float = 0.5
    tags: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "chunk_id": self.chunk_id,
            "content": self.content,
            "token_count": self.token_count,
            "relevance_score": self.relevance_score,
            "tags": list(self.tags),
            "provenance": self.provenance.to_dict(),
        }


@dataclass(frozen=True)
class ContextBudget:
    """Token budget constraints for context assembly."""

    max_tokens: int
    reserved_tokens: int = 0
    min_relevance: float = 0.0

    def __post_init__(self) -> None:
        if self.max_tokens < 0:
            raise ValueError("max_tokens must be non-negative")
        if self.reserved_tokens < 0:
            raise ValueError("reserved_tokens must be non-negative")
        if not 0.0 <= self.min_relevance <= 1.0:
            raise ValueError("min_relevance must be between 0.0 and 1.0")

    @property
    def available_tokens(self) -> int:
        return max(0, self.max_tokens - self.reserved_tokens)


@dataclass(frozen=True)
class ContextPackage:
    """Assembled task-specific context with provenance and budget accounting."""

    task_id: str
    query: str
    chunks: tuple[ContextChunk, ...]
    total_tokens: int
    budget_tokens: int
    dropped_count: int
    task_type: str | None = None
    provenance_summary: tuple[ProvenanceRecord, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "task_type": self.task_type,
            "query": self.query,
            "total_tokens": self.total_tokens,
            "budget_tokens": self.budget_tokens,
            "dropped_count": self.dropped_count,
            "chunks": [c.to_dict() for c in self.chunks],
            "provenance_summary": [p.to_dict() for p in self.provenance_summary],
        }


def estimate_tokens(text: str) -> int:
    """Estimate token count deterministically (~4 chars per token)."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def _tokenize(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9_]+", text.lower()))


def _lesson_to_chunk(lesson: dict[str, Any]) -> ContextChunk:
    parts = [
        f"Project: {lesson.get('project_name', '')}",
        f"Requirement: {lesson.get('requirement', '')}",
        f"Architecture: {lesson.get('architecture', '')}",
    ]
    selected_capabilities = tuple(lesson.get("selected_capabilities") or ())
    if selected_capabilities:
        parts.append(f"Capabilities: {', '.join(selected_capabilities)}")
    successful_fixes = lesson.get("successful_fixes") or ()
    if successful_fixes:
        parts.append(f"Fixes: {'; '.join(successful_fixes)}")
    known_failure_conditions = lesson.get("known_failure_conditions") or ()
    if known_failure_conditions:
        parts.append(f"Pitfalls: {'; '.join(known_failure_conditions)}")
    content = "\n".join(parts)
    lesson_id = str(lesson["lesson_id"])
    confidence = float(lesson.get("confidence", 0.5))
    provenance = ProvenanceRecord(
        source_id=lesson_id,
        source_type=ContextSourceType.ENGINEERING_MEMORY,
        location=f"engineering_lessons/{lesson_id}",
        verified=bool(lesson.get("verified", False)),
        confidence=confidence,
        created_at=str(lesson.get("created_at", "")),
    )
    return ContextChunk(
        chunk_id=f"mem-{lesson_id}",
        content=content,
        provenance=provenance,
        token_count=estimate_tokens(content),
        relevance_score=confidence,
        tags=selected_capabilities,
    )


class ContextRetriever:
    """Retrieves and packs task-specific context within a token budget."""

    def __init__(self) -> None:
        self._chunks: dict[str, ContextChunk] = {}

    def register_chunk(self, chunk: ContextChunk) -> None:
        """Register a context chunk for retrieval."""
        self._chunks[chunk.chunk_id] = chunk

    def add_text(
        self,
        *,
        content: str,
        source_id: str,
        source_type: ContextSourceType,
        location: str,
        commit_sha: str | None = None,
        verified: bool = False,
        confidence: float = 0.5,
        relevance_score: float = 0.5,
        tags: tuple[str, ...] = (),
    ) -> ContextChunk:
        """Create and register a ContextChunk from raw text."""
        chunk = ContextChunk(
            chunk_id=f"ctx-{uuid.uuid4().hex[:12]}",
            content=content,
            provenance=ProvenanceRecord(
                source_id=source_id,
                source_type=source_type,
                location=location,
                commit_sha=commit_sha,
                verified=verified,
                confidence=confidence,
            ),
            token_count=estimate_tokens(content),
            relevance_score=relevance_score,
            tags=tags,
        )
        self.register_chunk(chunk)
        return chunk

    def ingest_engineering_memory(
        self,
        memory: DurableEngineeringMemory,
        *,
        query: str = "",
        verified_only: bool = True,
        limit: int = 20,
    ) -> list[ContextChunk]:
        """Load lessons from DurableEngineeringMemory into the retriever."""
        lessons = memory.query_lessons(
            query=query,
            verified_only=verified_only,
        )[:limit]
        added: list[ContextChunk] = []
        for lesson in lessons:
            chunk = _lesson_to_chunk(lesson)
            self.register_chunk(chunk)
            added.append(chunk)
        return added

    def _score_chunk(self, chunk: ContextChunk, query_tokens: set[str]) -> float:
        if not query_tokens:
            overlap = 0.0
        else:
            chunk_tokens = _tokenize(chunk.content) | _tokenize(" ".join(chunk.tags))
            overlap = len(query_tokens & chunk_tokens) / len(query_tokens)
        verified_bonus = 0.1 if chunk.provenance.verified else 0.0
        return min(1.0, (0.5 * overlap) + (0.4 * chunk.relevance_score) + verified_bonus)

    def retrieve_context(
        self,
        *,
        task_id: str,
        query: str,
        budget: ContextBudget,
        task_type: str | None = None,
        required_tags: tuple[str, ...] = (),
    ) -> ContextPackage:
        """Retrieve ranked context chunks fitting within the token budget."""
        query_tokens = _tokenize(query)
        required_set = set(required_tags)

        scored: list[tuple[float, ContextChunk]] = []
        for chunk in self._chunks.values():
            if required_set and not required_set.issubset(set(chunk.tags)):
                continue
            score = self._score_chunk(chunk, query_tokens)
            if score < budget.min_relevance:
                continue
            scored.append((score, chunk))

        scored.sort(key=lambda item: (-item[0], item[1].token_count, item[1].chunk_id))

        selected: list[ContextChunk] = []
        total_tokens = 0
        dropped = 0
        available = budget.available_tokens

        for _, chunk in scored:
            if total_tokens + chunk.token_count <= available:
                selected.append(chunk)
                total_tokens += chunk.token_count
            else:
                dropped += 1

        provenance_summary = tuple(c.provenance for c in selected)
        return ContextPackage(
            task_id=task_id,
            task_type=task_type,
            query=query,
            chunks=tuple(selected),
            total_tokens=total_tokens,
            budget_tokens=available,
            dropped_count=dropped,
            provenance_summary=provenance_summary,
        )
