"""In-memory versioned and searchable store for PR 1.6 — Research memory."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from packages.discovery_memory.models import (
    MemoryEntry,
    MemoryEntryKind,
    MemoryProvenance,
    PromotionStatus,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class ResearchMemoryStore:
    """Versioned, traceable, searchable store for research memory entries."""

    def __init__(self) -> None:
        self._versions: dict[str, list[MemoryEntry]] = {}

    def add(self, entry: MemoryEntry) -> MemoryEntry:
        """Persist a new memory entry (always starts as MEMORY_ONLY)."""
        if entry.entry_id in self._versions:
            raise ValueError(f"Memory entry '{entry.entry_id}' already exists")
        stored = entry.model_copy(
            update={
                "version": 1,
                "previous_version_id": None,
                "promotion_status": PromotionStatus.MEMORY_ONLY,
                "promoted_by": None,
                "promotion_justification": None,
            }
        )
        self._versions[entry.entry_id] = [stored]
        return stored

    def update(
        self,
        entry_id: str,
        *,
        title: Optional[str] = None,
        summary: Optional[str] = None,
        applicability_scope: Optional[str] = None,
        tags: Optional[list[str]] = None,
        provenance: Optional[MemoryProvenance] = None,
    ) -> MemoryEntry:
        """Create a new version of an existing memory entry.

        Updating a memory entry resets promotion_status to MEMORY_ONLY so
        modified entries are never silently promoted to facts.
        """
        versions = self._versions.get(entry_id)
        if not versions:
            raise KeyError(f"Memory entry '{entry_id}' not found")
        latest = versions[-1]
        updated = latest.model_copy(
            update={
                "title": title if title is not None else latest.title,
                "summary": summary if summary is not None else latest.summary,
                "applicability_scope": (
                    applicability_scope
                    if applicability_scope is not None
                    else latest.applicability_scope
                ),
                "tags": list(tags) if tags is not None else list(latest.tags),
                "provenance": provenance if provenance is not None else latest.provenance,
                "version": latest.version + 1,
                "previous_version_id": f"{latest.entry_id}@v{latest.version}",
                "promotion_status": PromotionStatus.MEMORY_ONLY,
                "promoted_by": None,
                "promotion_justification": None,
                "updated_at": _utc_now(),
            }
        )
        versions.append(updated)
        return updated

    def get(self, entry_id: str, version: Optional[int] = None) -> Optional[MemoryEntry]:
        """Retrieve the latest version (or a specific version) of a memory entry."""
        versions = self._versions.get(entry_id)
        if not versions:
            return None
        if version is None:
            return versions[-1]
        for item in versions:
            if item.version == version:
                return item
        return None

    def history(self, entry_id: str) -> list[MemoryEntry]:
        """Return all versions of a memory entry in ascending version order."""
        return list(self._versions.get(entry_id, []))

    def search(
        self,
        query: str = "",
        *,
        kind: Optional[MemoryEntryKind] = None,
        tag: Optional[str] = None,
        investigation_id: Optional[str] = None,
        include_all_versions: bool = False,
    ) -> list[MemoryEntry]:
        """Search memory entries deterministically by text, kind, tag, or investigation."""
        q = query.strip().lower()
        candidates: list[MemoryEntry] = []
        for versions in self._versions.values():
            if include_all_versions:
                candidates.extend(versions)
            else:
                candidates.append(versions[-1])

        results: list[MemoryEntry] = []
        for entry in candidates:
            if kind is not None and entry.kind != kind:
                continue
            if tag is not None and tag not in entry.tags:
                continue
            if (
                investigation_id is not None
                and entry.provenance.investigation_id != investigation_id
            ):
                continue
            if q:
                haystack = " ".join(
                    [
                        entry.title,
                        entry.summary,
                        entry.applicability_scope,
                        " ".join(entry.tags),
                    ]
                ).lower()
                if q not in haystack:
                    continue
            results.append(entry)
        return results

    def promote_to_fact(
        self,
        entry_id: str,
        *,
        reviewer: str,
        justification: str,
    ) -> MemoryEntry:
        """Explicitly promote an accepted finding to a fact with reviewer & justification."""
        versions = self._versions.get(entry_id)
        if not versions:
            raise KeyError(f"Memory entry '{entry_id}' not found")
        if not reviewer.strip():
            raise ValueError("reviewer must be non-empty")
        if not justification.strip():
            raise ValueError("justification must be non-empty")
        latest = versions[-1]
        if latest.kind != MemoryEntryKind.ACCEPTED_FINDING:
            raise ValueError(
                f"Only ACCEPTED_FINDING entries can be promoted to facts (got {latest.kind.value})"
            )
        promoted = latest.model_copy(
            update={
                "promotion_status": PromotionStatus.PROMOTED_TO_FACT,
                "promoted_by": reviewer.strip(),
                "promotion_justification": justification.strip(),
                "updated_at": _utc_now(),
            }
        )
        versions[-1] = promoted
        return promoted
