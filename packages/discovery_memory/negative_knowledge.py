"""PR 16.4 — Negative knowledge registry.

Records failed approaches, rejected components, failed hypotheses, and known
limitations so retrieval can warn against repeating failures without treating
context-specific failures as universal.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class NegativeKnowledgeKind(StrEnum):
    FAILED_APPROACH = "failed_approach"
    REJECTED_COMPONENT = "rejected_component"
    FAILED_HYPOTHESIS = "failed_hypothesis"
    KNOWN_LIMITATION = "known_limitation"


class FailureScope(StrEnum):
    CONTEXT_SPECIFIC = "context_specific"
    CONDITIONAL = "conditional"
    UNIVERSAL = "universal"


class NegativeKnowledgeEntry(BaseModel):
    entry_id: str
    project_id: str
    kind: NegativeKnowledgeKind
    title: str
    summary: str
    failure_reason: str
    scope: FailureScope = FailureScope.CONTEXT_SPECIFIC
    context_conditions: dict[str, str] = Field(default_factory=dict)
    applicable_domains: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class NegativeKnowledgeWarning(BaseModel):
    entry_id: str
    kind: NegativeKnowledgeKind
    title: str
    failure_reason: str
    scope: FailureScope
    is_universal: bool
    context_match: bool
    warning_message: str
    context_conditions: dict[str, str] = Field(default_factory=dict)


class NegativeKnowledgeRegistry:
    """In-memory registry for negative knowledge and context-aware warnings."""

    def __init__(self) -> None:
        self._entries: dict[str, NegativeKnowledgeEntry] = {}

    def record(self, entry: NegativeKnowledgeEntry) -> NegativeKnowledgeEntry:
        if not entry.entry_id.strip():
            raise ValueError("entry_id must not be empty")
        if not entry.project_id.strip():
            raise ValueError("project_id must not be empty")
        if not entry.title.strip():
            raise ValueError("title must not be empty")
        if not entry.failure_reason.strip():
            raise ValueError("failure_reason must not be empty")
        if (
            entry.scope == FailureScope.CONTEXT_SPECIFIC
            and not entry.context_conditions
        ):
            raise ValueError(
                "context_conditions must be provided for context_specific failures"
            )
        self._entries[entry.entry_id] = entry
        return entry

    def get(self, entry_id: str) -> NegativeKnowledgeEntry | None:
        return self._entries.get(entry_id)

    def list_entries(
        self,
        *,
        project_id: str | None = None,
        kind: NegativeKnowledgeKind | None = None,
    ) -> list[NegativeKnowledgeEntry]:
        results = list(self._entries.values())
        if project_id is not None:
            results = [e for e in results if e.project_id == project_id]
        if kind is not None:
            results = [e for e in results if e.kind == kind]
        return results

    def check_warnings(
        self,
        *,
        project_id: str | None = None,
        query: str = "",
        context: dict[str, str] | None = None,
        domain: str | None = None,
        tags: list[str] | None = None,
        include_non_matching_context: bool = False,
    ) -> list[NegativeKnowledgeWarning]:
        """Return warnings for matching negative knowledge entries.

        Context-specific and conditional failures only warn when the provided
        context matches ``entry.context_conditions`` (unless
        ``include_non_matching_context=True``), preventing context-specific
        failures from being treated as universal.
        """
        q = query.strip().lower()
        ctx = context or {}
        tag_set = {t.lower() for t in (tags or [])}
        warnings: list[NegativeKnowledgeWarning] = []

        for entry in self._entries.values():
            if project_id is not None and entry.project_id != project_id:
                continue
            if domain is not None and entry.applicable_domains:
                if domain not in entry.applicable_domains:
                    continue
            if tag_set:
                entry_tags = {t.lower() for t in entry.tags}
                if not (tag_set & entry_tags):
                    continue
            if q:
                haystack = " ".join(
                    [entry.title, entry.summary, entry.failure_reason, *entry.tags]
                ).lower()
                if q not in haystack:
                    continue

            is_universal = entry.scope == FailureScope.UNIVERSAL
            if is_universal:
                context_match = True
                msg = (
                    f"[UNIVERSAL {entry.kind.value}] {entry.title}: "
                    f"{entry.failure_reason}"
                )
            else:
                context_match = bool(entry.context_conditions) and all(
                    ctx.get(k) == v for k, v in entry.context_conditions.items()
                )
                if not context_match and not include_non_matching_context:
                    continue
                if context_match:
                    msg = (
                        f"[{entry.scope.value.upper()} {entry.kind.value}] "
                        f"{entry.title}: {entry.failure_reason} "
                        f"(matched context: {entry.context_conditions})"
                    )
                else:
                    msg = (
                        f"[{entry.scope.value.upper()} {entry.kind.value} - "
                        f"different context] {entry.title}: {entry.failure_reason} "
                        f"(requires context: {entry.context_conditions})"
                    )

            warnings.append(
                NegativeKnowledgeWarning(
                    entry_id=entry.entry_id,
                    kind=entry.kind,
                    title=entry.title,
                    failure_reason=entry.failure_reason,
                    scope=entry.scope,
                    is_universal=is_universal,
                    context_match=context_match,
                    warning_message=msg,
                    context_conditions=dict(entry.context_conditions),
                )
            )

        return warnings
