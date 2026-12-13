"""Versioned, provenance-linked Pattern Library (PR 5.2)."""

from __future__ import annotations

from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field

from packages.pattern.extractor import EvidenceRecord
from packages.pattern.mechanism import MechanismRepresentation


class ProvenanceLink(BaseModel):
    """Immutable provenance reference linking an entry or example to its source."""

    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(..., min_length=1)
    source_type: str = Field(..., min_length=1)
    reference_uri: str | None = None
    commit_or_hash: str | None = None
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class PatternExample(BaseModel):
    """An observed example or counterexample of a mechanism in a domain."""

    model_config = ConfigDict(extra="forbid")

    example_id: str = Field(..., min_length=1)
    domain: str = Field(..., min_length=1)
    summary: str = Field(..., min_length=1)
    is_counterexample: bool = False
    conditions_met: list[str] = Field(default_factory=list)
    conditions_violated: list[str] = Field(default_factory=list)
    provenance: list[ProvenanceLink] = Field(default_factory=list)


class PatternCondition(BaseModel):
    """An enabling or boundary condition for a pattern entry."""

    model_config = ConfigDict(extra="forbid")

    condition_id: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    required: bool = True
    evidence_ids: list[str] = Field(default_factory=list)


class PatternLibraryEntry(BaseModel):
    """A versioned, provenance-linked entry in the Pattern Library."""

    model_config = ConfigDict(extra="forbid")

    entry_id: str = Field(..., min_length=1)
    version: int = Field(default=1, ge=1)
    parent_version: int | None = None
    mechanism: MechanismRepresentation
    examples: list[PatternExample] = Field(default_factory=list)
    counterexamples: list[PatternExample] = Field(default_factory=list)
    conditions: list[PatternCondition] = Field(default_factory=list)
    evidence: list[EvidenceRecord] = Field(default_factory=list)
    provenance: list[ProvenanceLink] = Field(..., min_length=1)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class PatternLibrary:
    """In-memory versioned store for mechanisms, examples, counterexamples, and evidence."""

    def __init__(self) -> None:
        self._versions: dict[str, dict[int, PatternLibraryEntry]] = {}

    def add_entry(self, entry: PatternLibraryEntry) -> PatternLibraryEntry:
        """Store a new pattern entry (version 1)."""
        if entry.entry_id in self._versions:
            raise ValueError(
                f"Entry '{entry.entry_id}' already exists; use update_entry() for a new version."
            )
        stored = entry.model_copy(update={"version": 1, "parent_version": None})
        self._versions[entry.entry_id] = {1: stored}
        return stored

    def update_entry(
        self,
        entry_id: str,
        *,
        mechanism: MechanismRepresentation | None = None,
        examples: list[PatternExample] | None = None,
        counterexamples: list[PatternExample] | None = None,
        conditions: list[PatternCondition] | None = None,
        evidence: list[EvidenceRecord] | None = None,
        provenance: list[ProvenanceLink] | None = None,
    ) -> PatternLibraryEntry:
        """Create a new versioned snapshot of an existing pattern entry."""
        if entry_id not in self._versions:
            raise KeyError(f"Entry '{entry_id}' not found.")
        latest_ver = max(self._versions[entry_id])
        latest = self._versions[entry_id][latest_ver]
        next_ver = latest_ver + 1
        updated = latest.model_copy(
            update={
                "version": next_ver,
                "parent_version": latest_ver,
                "mechanism": mechanism if mechanism is not None else latest.mechanism,
                "examples": examples if examples is not None else latest.examples,
                "counterexamples": (
                    counterexamples if counterexamples is not None else latest.counterexamples
                ),
                "conditions": conditions if conditions is not None else latest.conditions,
                "evidence": evidence if evidence is not None else latest.evidence,
                "provenance": provenance if provenance is not None else latest.provenance,
                "updated_at": datetime.now(UTC),
            }
        )
        self._versions[entry_id][next_ver] = updated
        return updated

    def get_entry(self, entry_id: str, version: int | None = None) -> PatternLibraryEntry:
        """Retrieve the latest version (or a specific version) of a pattern entry."""
        if entry_id not in self._versions:
            raise KeyError(f"Entry '{entry_id}' not found.")
        versions = self._versions[entry_id]
        target_ver = max(versions) if version is None else version
        if target_ver not in versions:
            raise KeyError(f"Version {target_ver} of entry '{entry_id}' not found.")
        return versions[target_ver]

    def list_versions(self, entry_id: str) -> list[int]:
        """Return sorted version numbers for an entry."""
        if entry_id not in self._versions:
            raise KeyError(f"Entry '{entry_id}' not found.")
        return sorted(self._versions[entry_id].keys())

    def list_entries(self) -> list[PatternLibraryEntry]:
        """Return the latest version of every entry in the library."""
        return [self.get_entry(entry_id) for entry_id in self._versions]

    def find_by_domain(self, domain: str) -> list[PatternLibraryEntry]:
        """Return latest entries whose examples or counterexamples match the given domain."""
        domain_lower = domain.lower()
        results: list[PatternLibraryEntry] = []
        for entry in self.list_entries():
            all_examples = entry.examples + entry.counterexamples
            if any(ex.domain.lower() == domain_lower for ex in all_examples):
                results.append(entry)
        return results
