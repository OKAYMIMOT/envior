"""Software Knowledge Library for storing and querying engineering knowledge.

Supports components, capabilities, patterns, blueprints, and architecture decisions
with provenance, versioning, licence, and status tracking.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class KnowledgeEntryType(str, Enum):
    """Supported categories in the software knowledge library."""

    COMPONENT = "component"
    CAPABILITY = "capability"
    PATTERN = "pattern"
    BLUEPRINT = "blueprint"
    ARCHITECTURE_DECISION = "architecture_decision"


class KnowledgeStatus(str, Enum):
    """Lifecycle status of a knowledge entry."""

    DRAFT = "draft"
    VERIFIED = "verified"
    DEPRECATED = "deprecated"
    ARCHIVED = "archived"


@dataclass
class ProvenanceRecord:
    """Immutable-style provenance metadata for a knowledge entry."""

    source_repo: str
    commit_sha: str
    author: str = ""
    recorded_at: str = ""
    evidence_refs: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.source_repo.strip():
            raise ValueError("provenance.source_repo must be non-empty")
        if not self.commit_sha.strip():
            raise ValueError("provenance.commit_sha must be non-empty")
        if not self.recorded_at:
            self.recorded_at = datetime.now(timezone.utc).isoformat()


@dataclass
class KnowledgeEntry:
    """A versioned entry in the software knowledge library."""

    entry_id: str
    name: str
    entry_type: KnowledgeEntryType
    version: str
    licence: str
    status: KnowledgeStatus
    provenance: ProvenanceRecord
    summary: str = ""
    tags: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.entry_id.strip():
            raise ValueError("entry_id must be non-empty")
        if not self.name.strip():
            raise ValueError("name must be non-empty")
        if not self.version.strip():
            raise ValueError("version must be non-empty")
        if not self.licence.strip():
            raise ValueError("licence must be non-empty")


class SoftwareKnowledgeLibrary:
    """In-memory store for versioned software knowledge entries."""

    def __init__(self) -> None:
        self._entries: dict[str, dict[str, KnowledgeEntry]] = {}
        self._latest_version: dict[str, str] = {}

    def add(self, entry: KnowledgeEntry) -> KnowledgeEntry:
        """Store a knowledge entry under its entry_id and version."""
        versions = self._entries.setdefault(entry.entry_id, {})
        if entry.version in versions:
            raise ValueError(
                f"Entry '{entry.entry_id}' version '{entry.version}' already exists"
            )
        versions[entry.version] = entry
        self._latest_version[entry.entry_id] = entry.version
        return entry

    def get(self, entry_id: str, version: str | None = None) -> KnowledgeEntry | None:
        """Retrieve a knowledge entry by id and optional version (defaults to latest)."""
        versions = self._entries.get(entry_id)
        if not versions:
            return None
        target_version = version or self._latest_version.get(entry_id)
        if target_version is None:
            return None
        return versions.get(target_version)

    def list_versions(self, entry_id: str) -> list[str]:
        """Return all stored versions for an entry_id in insertion order."""
        return list(self._entries.get(entry_id, {}).keys())

    def update_status(
        self,
        entry_id: str,
        status: KnowledgeStatus,
        version: str | None = None,
    ) -> KnowledgeEntry:
        """Update the lifecycle status of a stored knowledge entry."""
        entry = self.get(entry_id, version=version)
        if entry is None:
            raise KeyError(f"Knowledge entry '{entry_id}' (version={version}) not found")
        entry.status = status
        return entry

    def search(
        self,
        query: str = "",
        entry_type: KnowledgeEntryType | None = None,
        status: KnowledgeStatus | None = None,
        licence: str | None = None,
        tags: list[str] | None = None,
    ) -> list[KnowledgeEntry]:
        """Search entries by text query, type, status, licence, and required tags."""
        q = query.strip().lower()
        required_tags = {t.lower() for t in (tags or [])}
        results: list[KnowledgeEntry] = []

        for versions in self._entries.values():
            for entry in versions.values():
                if entry_type is not None and entry.entry_type != entry_type:
                    continue
                if status is not None and entry.status != status:
                    continue
                if licence is not None and entry.licence.lower() != licence.lower():
                    continue
                if required_tags:
                    entry_tags = {t.lower() for t in entry.tags}
                    if not required_tags.issubset(entry_tags):
                        continue
                if q:
                    haystack = " ".join(
                        [entry.entry_id, entry.name, entry.summary, *entry.tags]
                    ).lower()
                    if q not in haystack:
                        continue
                results.append(entry)

        return results
