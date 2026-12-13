"""Citation and claim audit for FAILURE LAB (PR 4.2)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class CitationAuditStatus(str, Enum):
    """Outcome of auditing a single claim's citation against registered sources."""

    VERIFIED = "verified"
    FABRICATED_SOURCE = "fabricated_source"
    VERSION_MISMATCH = "version_mismatch"
    LOCATOR_MISMATCH = "locator_mismatch"
    CLAIM_UNSUPPORTED = "claim_unsupported"


@dataclass(frozen=True)
class SourceDocument:
    """Registered source document with version and exact locator-indexed passages."""

    source_id: str
    version: str
    locators: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Citation:
    """Citation attached to a claim."""

    source_id: str
    locator: str
    version: str
    quoted_text: str | None = None


@dataclass(frozen=True)
class Claim:
    """Claim to be audited against its citation."""

    claim_id: str
    statement: str
    citation: Citation
    required_keywords: tuple[str, ...] = ()


@dataclass(frozen=True)
class CitationAuditResult:
    """Result of auditing a claim's citation."""

    claim_id: str
    status: CitationAuditStatus
    passed: bool
    reasons: tuple[str, ...] = ()


class CitationAuditor:
    """Audits claims for source existence, version, exact locator, and claim support."""

    def __init__(self) -> None:
        self._sources: dict[str, SourceDocument] = {}

    def register_source(self, source: SourceDocument) -> None:
        """Register a source document for citation verification."""
        self._sources[source.source_id] = source

    def audit_claim(self, claim: Claim) -> CitationAuditResult:
        """Verify source existence, version, exact locator, and claim support."""
        cit = claim.citation
        source = self._sources.get(cit.source_id)
        if source is None:
            return CitationAuditResult(
                claim_id=claim.claim_id,
                status=CitationAuditStatus.FABRICATED_SOURCE,
                passed=False,
                reasons=(f"Source '{cit.source_id}' does not exist.",),
            )

        if cit.version != source.version:
            return CitationAuditResult(
                claim_id=claim.claim_id,
                status=CitationAuditStatus.VERSION_MISMATCH,
                passed=False,
                reasons=(
                    f"Version mismatch for '{cit.source_id}': "
                    f"cited '{cit.version}', registered '{source.version}'.",
                ),
            )

        passage = source.locators.get(cit.locator)
        if passage is None:
            return CitationAuditResult(
                claim_id=claim.claim_id,
                status=CitationAuditStatus.LOCATOR_MISMATCH,
                passed=False,
                reasons=(
                    f"Locator '{cit.locator}' not found in '{cit.source_id}'.",
                ),
            )

        passage_lower = passage.lower()
        if cit.quoted_text is not None and cit.quoted_text.lower() not in passage_lower:
            return CitationAuditResult(
                claim_id=claim.claim_id,
                status=CitationAuditStatus.CLAIM_UNSUPPORTED,
                passed=False,
                reasons=(
                    f"Quoted text not found at '{cit.source_id}#{cit.locator}'.",
                ),
            )

        missing = [kw for kw in claim.required_keywords if kw.lower() not in passage_lower]
        if missing:
            return CitationAuditResult(
                claim_id=claim.claim_id,
                status=CitationAuditStatus.CLAIM_UNSUPPORTED,
                passed=False,
                reasons=(
                    f"Passage at '{cit.source_id}#{cit.locator}' missing required "
                    f"support keywords: {', '.join(missing)}.",
                ),
            )

        return CitationAuditResult(
            claim_id=claim.claim_id,
            status=CitationAuditStatus.VERIFIED,
            passed=True,
            reasons=(),
        )

    def audit_claims(self, claims: list[Claim]) -> list[CitationAuditResult]:
        """Audit a batch of claims."""
        return [self.audit_claim(c) for c in claims]
