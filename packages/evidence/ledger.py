"""Evidence ledger for PR 1.4: provenance-backed evidence and claim tracing."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator

from packages.discovery_contracts.models import Claim, ClaimStatus, EvidenceItem


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:12]}"


class MissingProvenanceError(ValueError):
    """Raised when evidence or a claim lacks required provenance."""


class ReviewStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    NEEDS_REVISION = "needs_revision"


class EvidenceLedgerEntry(BaseModel):
    """Canonical ledger record for an evidence excerpt with full provenance."""

    evidence_id: str = Field(default_factory=lambda: _new_id("ev"))
    source_id: str
    source_link: str
    excerpt: str
    location: str
    extraction_method: str
    confidence: float = Field(ge=0.0, le=1.0)
    limitations: list[str] = Field(default_factory=list)
    review_status: ReviewStatus = ReviewStatus.PENDING
    created_at: datetime = Field(default_factory=_utcnow)

    @field_validator("source_id", "source_link", "excerpt", "location", "extraction_method")
    @classmethod
    def _require_non_empty_provenance(cls, value: str, info: Any) -> str:
        if not value or not value.strip():
            raise MissingProvenanceError(f"Missing required provenance field: {info.field_name}")
        return value.strip()

    def to_evidence_item(self) -> EvidenceItem:
        """Convert to canonical discovery_contracts EvidenceItem."""
        return EvidenceItem(
            id=self.evidence_id,
            source_id=self.source_id,
            excerpt=self.excerpt,
            citation_locator=self.location,
            extraction_method=self.extraction_method,
            quality_score=self.confidence,
            limitations=list(self.limitations),
            created_at=self.created_at,
        )

    @classmethod
    def from_evidence_item(
        cls,
        item: EvidenceItem,
        *,
        source_link: str,
        review_status: ReviewStatus = ReviewStatus.PENDING,
    ) -> EvidenceLedgerEntry:
        """Create a ledger entry from a canonical EvidenceItem."""
        return cls(
            evidence_id=item.id,
            source_id=item.source_id,
            source_link=source_link,
            excerpt=item.excerpt,
            location=item.citation_locator,
            extraction_method=item.extraction_method,
            confidence=item.quality_score,
            limitations=list(item.limitations),
            review_status=review_status,
            created_at=item.created_at,
        )


class ClaimTraceRecord(BaseModel):
    """A claim linked to its supporting and contradicting evidence entries."""

    claim_id: str = Field(default_factory=lambda: _new_id("clm"))
    statement: str = Field(min_length=5)
    confidence: float = Field(ge=0.0, le=1.0)
    uncertainty_note: str = Field(default="none")
    status: ClaimStatus = ClaimStatus.PROPOSED
    supporting_evidence_ids: list[str] = Field(min_length=1)
    contradicting_evidence_ids: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=_utcnow)

    def to_claim(self) -> Claim:
        """Convert to canonical discovery_contracts Claim."""
        return Claim(
            id=self.claim_id,
            statement=self.statement,
            evidence_ids=list(self.supporting_evidence_ids),
            confidence=self.confidence,
            uncertainty_note=self.uncertainty_note,
            status=self.status,
        )


class ClaimTrace(BaseModel):
    """Resolved trace of a claim to its supporting and contradicting evidence."""

    claim: ClaimTraceRecord
    supporting_evidence: list[EvidenceLedgerEntry]
    contradicting_evidence: list[EvidenceLedgerEntry]


class EvidenceLedger:
    """In-memory evidence ledger enforcing provenance and claim traceability."""

    def __init__(self) -> None:
        self._evidence: dict[str, EvidenceLedgerEntry] = {}
        self._claims: dict[str, ClaimTraceRecord] = {}

    def record_evidence(self, entry: EvidenceLedgerEntry) -> EvidenceLedgerEntry:
        """Store an evidence entry after validating provenance."""
        self._evidence[entry.evidence_id] = entry
        return entry

    def get_evidence(self, evidence_id: str) -> EvidenceLedgerEntry | None:
        return self._evidence.get(evidence_id)

    def list_evidence(
        self,
        *,
        source_id: str | None = None,
        review_status: ReviewStatus | None = None,
    ) -> list[EvidenceLedgerEntry]:
        items = list(self._evidence.values())
        if source_id is not None:
            items = [item for item in items if item.source_id == source_id]
        if review_status is not None:
            items = [item for item in items if item.review_status == review_status]
        return items

    def update_review_status(self, evidence_id: str, status: ReviewStatus) -> EvidenceLedgerEntry:
        entry = self._evidence.get(evidence_id)
        if entry is None:
            raise KeyError(f"Unknown evidence_id: {evidence_id}")
        updated = entry.model_copy(update={"review_status": status})
        self._evidence[evidence_id] = updated
        return updated

    def record_claim(
        self,
        *,
        statement: str,
        supporting_evidence_ids: list[str],
        contradicting_evidence_ids: list[str] | None = None,
        confidence: float = 0.5,
        uncertainty_note: str = "none",
        status: ClaimStatus = ClaimStatus.PROPOSED,
        claim_id: str | None = None,
    ) -> ClaimTraceRecord:
        """Register a claim and verify all referenced evidence exists in the ledger."""
        if not supporting_evidence_ids:
            raise MissingProvenanceError("Claim must reference at least one supporting evidence_id")

        contradicting_ids = list(contradicting_evidence_ids or [])
        for ev_id in [*supporting_evidence_ids, *contradicting_ids]:
            if ev_id not in self._evidence:
                raise MissingProvenanceError(f"Referenced evidence_id not found in ledger: {ev_id}")

        record = ClaimTraceRecord(
            claim_id=claim_id or _new_id("clm"),
            statement=statement,
            confidence=confidence,
            uncertainty_note=uncertainty_note,
            status=status,
            supporting_evidence_ids=list(supporting_evidence_ids),
            contradicting_evidence_ids=contradicting_ids,
        )
        self._claims[record.claim_id] = record
        return record

    def trace_claim(self, claim_id: str) -> ClaimTrace:
        """Resolve a claim to its supporting and contradicting evidence entries."""
        record = self._claims.get(claim_id)
        if record is None:
            raise KeyError(f"Unknown claim_id: {claim_id}")
        return ClaimTrace(
            claim=record,
            supporting_evidence=[self._evidence[eid] for eid in record.supporting_evidence_ids],
            contradicting_evidence=[
                self._evidence[eid] for eid in record.contradicting_evidence_ids
            ],
        )
