"""PR 16.5 — Memory retrieval for research, planning, and engineering."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field

from packages.discovery_memory.models import (
    MemoryEntry,
    MemoryEntryKind,
    MemoryProvenance,
)
from packages.discovery_memory.store import ResearchMemoryStore


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _tokenize(text: str) -> list[str]:
    return [tok for tok in re.split(r"[^a-z0-9_]+", text.lower()) if len(tok) >= 2]


class RetrievalPhase(str, Enum):
    """Workflow phase requesting memory retrieval."""

    RESEARCH = "research"
    PLANNING = "planning"
    ENGINEERING = "engineering"


_PHASE_KIND_WEIGHTS: dict[RetrievalPhase, dict[MemoryEntryKind, float]] = {
    RetrievalPhase.RESEARCH: {
        MemoryEntryKind.ACCEPTED_FINDING: 1.2,
        MemoryEntryKind.UNRESOLVED_QUESTION: 1.15,
        MemoryEntryKind.REJECTED_CLAIM: 1.1,
        MemoryEntryKind.NEGATIVE_RESULT: 1.1,
        MemoryEntryKind.APPLICABILITY_LIMIT: 1.05,
    },
    RetrievalPhase.PLANNING: {
        MemoryEntryKind.APPLICABILITY_LIMIT: 1.25,
        MemoryEntryKind.NEGATIVE_RESULT: 1.2,
        MemoryEntryKind.REJECTED_CLAIM: 1.15,
        MemoryEntryKind.ACCEPTED_FINDING: 1.1,
        MemoryEntryKind.UNRESOLVED_QUESTION: 1.0,
    },
    RetrievalPhase.ENGINEERING: {
        MemoryEntryKind.APPLICABILITY_LIMIT: 1.25,
        MemoryEntryKind.NEGATIVE_RESULT: 1.25,
        MemoryEntryKind.ACCEPTED_FINDING: 1.15,
        MemoryEntryKind.REJECTED_CLAIM: 1.1,
        MemoryEntryKind.UNRESOLVED_QUESTION: 0.95,
    },
}


class RetrievedMemory(BaseModel):
    """Retrieved memory lesson with applicability, provenance, and staleness flags."""

    entry: MemoryEntry
    relevance_score: float = Field(..., ge=0.0)
    applicability_scope: str
    provenance: MemoryProvenance
    is_stale: bool = False
    staleness_reason: Optional[str] = None
    matched_terms: list[str] = Field(default_factory=list)


class MemoryRetriever:
    """Retrieves relevant lessons during research, planning, and engineering."""

    def __init__(
        self,
        store: ResearchMemoryStore,
        *,
        stale_after_days: int = 90,
    ) -> None:
        if stale_after_days < 1:
            raise ValueError("stale_after_days must be >= 1")
        self._store = store
        self._stale_after = timedelta(days=stale_after_days)

    def _check_staleness(
        self, entry: MemoryEntry, now: datetime
    ) -> tuple[bool, Optional[str]]:
        if "stale" in [t.lower() for t in entry.tags]:
            return True, "explicitly tagged as stale"
        age = now - entry.updated_at
        if age > self._stale_after:
            return (
                True,
                f"last updated {age.days} days ago (threshold: {self._stale_after.days} days)",
            )
        return False, None

    def retrieve(
        self,
        query: str,
        *,
        phase: RetrievalPhase = RetrievalPhase.RESEARCH,
        applicability_scope: Optional[str] = None,
        kinds: Optional[list[MemoryEntryKind]] = None,
        limit: int = 10,
        include_stale: bool = True,
        now: Optional[datetime] = None,
    ) -> list[RetrievedMemory]:
        """Retrieve relevant lessons ordered by relevance, flagging stale lessons."""
        if limit < 1:
            raise ValueError("limit must be >= 1")

        reference_now = now or _utc_now()
        query_terms = _tokenize(query)
        allowed_kinds = set(kinds) if kinds is not None else None
        phase_weights = _PHASE_KIND_WEIGHTS[phase]

        results: list[RetrievedMemory] = []
        for entry in self._store.search():
            if allowed_kinds is not None and entry.kind not in allowed_kinds:
                continue
            if (
                applicability_scope is not None
                and entry.applicability_scope != "general"
                and entry.applicability_scope.lower() != applicability_scope.lower()
            ):
                continue

            is_stale, staleness_reason = self._check_staleness(entry, reference_now)
            if is_stale and not include_stale:
                continue

            haystack_tokens = set(
                _tokenize(
                    " ".join(
                        [
                            entry.title,
                            entry.summary,
                            entry.applicability_scope,
                            " ".join(entry.tags),
                        ]
                    )
                )
            )
            matched = [t for t in query_terms if t in haystack_tokens]
            if query_terms and not matched:
                continue

            base_score = (
                len(matched) / len(query_terms) if query_terms else 1.0
            )
            score = round(base_score * phase_weights.get(entry.kind, 1.0), 4)
            if is_stale:
                score = round(score * 0.85, 4)

            results.append(
                RetrievedMemory(
                    entry=entry,
                    relevance_score=score,
                    applicability_scope=entry.applicability_scope,
                    provenance=entry.provenance,
                    is_stale=is_stale,
                    staleness_reason=staleness_reason,
                    matched_terms=matched,
                )
            )

        results.sort(key=lambda r: (-r.relevance_score, r.entry.entry_id))
        return results[:limit]
