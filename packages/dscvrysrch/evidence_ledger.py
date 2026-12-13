"""Evidence ledger, claims, citation locators, and provenance (PR 1.7)."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


class EvidenceStance(StrEnum):
    SUPPORTING = "supporting"
    CONTRADICTING = "contradicting"
    NEUTRAL = "neutral"


class ClaimStatus(StrEnum):
    PROPOSED = "proposed"
    SUPPORTED = "supported"
    CONTESTED = "contested"
    REFUTED = "refuted"
    SUPERSEDED = "superseded"
    ARCHIVED = "archived"


_ALLOWED_TRANSITIONS: dict[ClaimStatus, set[ClaimStatus]] = {
    ClaimStatus.PROPOSED: {
        ClaimStatus.SUPPORTED,
        ClaimStatus.CONTESTED,
        ClaimStatus.REFUTED,
        ClaimStatus.ARCHIVED,
    },
    ClaimStatus.SUPPORTED: {
        ClaimStatus.CONTESTED,
        ClaimStatus.REFUTED,
        ClaimStatus.SUPERSEDED,
        ClaimStatus.ARCHIVED,
    },
    ClaimStatus.CONTESTED: {
        ClaimStatus.SUPPORTED,
        ClaimStatus.REFUTED,
        ClaimStatus.SUPERSEDED,
        ClaimStatus.ARCHIVED,
    },
    ClaimStatus.REFUTED: {
        ClaimStatus.CONTESTED,
        ClaimStatus.SUPERSEDED,
        ClaimStatus.ARCHIVED,
    },
    ClaimStatus.SUPERSEDED: {
        ClaimStatus.ARCHIVED,
    },
    ClaimStatus.ARCHIVED: set(),
}


class CitationLocator(BaseModel):
    """Exact location within a specific source version."""

    source_id: str
    source_version: str
    page: int | None = None
    section: str | None = None
    table: str | None = None
    row: int | None = None
    quote: str | None = None
    url: str | None = None


class ProvenanceRecord(BaseModel):
    """Immutable provenance metadata for an evidence item."""

    source_id: str
    source_version: str
    ingestion_job_id: str | None = None
    artifact_hash: str | None = None
    recorded_by: str
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ClaimTransitionRecord(BaseModel):
    """Audit history entry for a claim status transition."""

    from_status: ClaimStatus | None = None
    to_status: ClaimStatus
    actor: str
    reason: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class EvidenceItem(BaseModel):
    """A single piece of evidence linked to a claim and an exact source location."""

    evidence_id: str = Field(default_factory=lambda: f"evd_{uuid4().hex[:12]}")
    claim_id: str
    source_id: str
    source_version: str
    stance: EvidenceStance
    summary: str
    locator: CitationLocator
    provenance: ProvenanceRecord
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class Claim(BaseModel):
    """A research or engineering claim backed by zero or more evidence items."""

    claim_id: str = Field(default_factory=lambda: f"clm_{uuid4().hex[:12]}")
    project_id: str
    statement: str
    status: ClaimStatus = ClaimStatus.PROPOSED
    created_by: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    evidence_ids: list[str] = Field(default_factory=list)
    audit_history: list[ClaimTransitionRecord] = Field(default_factory=list)


class EvidenceLedgerStore:
    """In-memory store for claims, evidence items, citation locators, and audit history."""

    def __init__(self) -> None:
        self._claims: dict[str, Claim] = {}
        self._evidence: dict[str, EvidenceItem] = {}

    def create_claim(
        self,
        *,
        project_id: str,
        statement: str,
        created_by: str,
        reason: str = "Initial claim creation",
    ) -> Claim:
        if not statement.strip():
            raise ValueError("Claim statement must not be empty")
        now = datetime.now(UTC)
        claim = Claim(
            project_id=project_id,
            statement=statement.strip(),
            status=ClaimStatus.PROPOSED,
            created_by=created_by,
            created_at=now,
            updated_at=now,
            audit_history=[
                ClaimTransitionRecord(
                    from_status=None,
                    to_status=ClaimStatus.PROPOSED,
                    actor=created_by,
                    reason=reason,
                    timestamp=now,
                )
            ],
        )
        self._claims[claim.claim_id] = claim
        return claim

    def get_claim(self, claim_id: str) -> Claim:
        claim = self._claims.get(claim_id)
        if claim is None:
            raise KeyError(f"Claim not found: {claim_id}")
        return claim

    def list_claims(
        self,
        *,
        project_id: str | None = None,
        status: ClaimStatus | None = None,
    ) -> list[Claim]:
        results = list(self._claims.values())
        if project_id is not None:
            results = [c for c in results if c.project_id == project_id]
        if status is not None:
            results = [c for c in results if c.status == status]
        return results

    def add_evidence(
        self,
        *,
        claim_id: str,
        source_id: str,
        source_version: str,
        stance: EvidenceStance,
        summary: str,
        locator: CitationLocator,
        recorded_by: str,
        confidence: float = 0.8,
        ingestion_job_id: str | None = None,
        artifact_hash: str | None = None,
    ) -> EvidenceItem:
        claim = self.get_claim(claim_id)
        if not source_id.strip() or not source_version.strip():
            raise ValueError("source_id and source_version are required for provenance")
        if locator.source_id != source_id or locator.source_version != source_version:
            raise ValueError("CitationLocator source_id/source_version must match evidence source")

        provenance = ProvenanceRecord(
            source_id=source_id,
            source_version=source_version,
            ingestion_job_id=ingestion_job_id,
            artifact_hash=artifact_hash,
            recorded_by=recorded_by,
        )
        item = EvidenceItem(
            claim_id=claim_id,
            source_id=source_id,
            source_version=source_version,
            stance=stance,
            summary=summary,
            locator=locator,
            provenance=provenance,
            confidence=confidence,
        )
        self._evidence[item.evidence_id] = item
        claim.evidence_ids.append(item.evidence_id)
        claim.updated_at = datetime.now(UTC)
        return item

    def get_evidence(self, evidence_id: str) -> EvidenceItem:
        item = self._evidence.get(evidence_id)
        if item is None:
            raise KeyError(f"Evidence item not found: {evidence_id}")
        return item

    def list_evidence_for_claim(
        self,
        claim_id: str,
        *,
        stance: EvidenceStance | None = None,
    ) -> list[EvidenceItem]:
        claim = self.get_claim(claim_id)
        items = [self._evidence[eid] for eid in claim.evidence_ids if eid in self._evidence]
        if stance is not None:
            items = [i for i in items if i.stance == stance]
        return items

    def list_claims_for_source(
        self,
        source_id: str,
        *,
        source_version: str | None = None,
    ) -> list[Claim]:
        matching_claim_ids: set[str] = set()
        for item in self._evidence.values():
            if item.source_id == source_id and (
                source_version is None or item.source_version == source_version
            ):
                matching_claim_ids.add(item.claim_id)
        return [self._claims[cid] for cid in matching_claim_ids if cid in self._claims]

    def transition_claim_status(
        self,
        *,
        claim_id: str,
        to_status: ClaimStatus,
        actor: str,
        reason: str,
    ) -> Claim:
        claim = self.get_claim(claim_id)
        if to_status == claim.status:
            raise ValueError(f"Claim {claim_id} is already in status '{to_status}'")
        allowed = _ALLOWED_TRANSITIONS.get(claim.status, set())
        if to_status not in allowed:
            raise ValueError(
                f"Invalid claim status transition from '{claim.status}' to '{to_status}'"
            )
        if not reason.strip():
            raise ValueError("Transition reason must not be empty")

        now = datetime.now(UTC)
        record = ClaimTransitionRecord(
            from_status=claim.status,
            to_status=to_status,
            actor=actor,
            reason=reason.strip(),
            timestamp=now,
        )
        claim.status = to_status
        claim.updated_at = now
        claim.audit_history.append(record)
        return claim

    def get_claim_traceability(self, claim_id: str) -> dict[str, Any]:
        claim = self.get_claim(claim_id)
        evidence_items = self.list_evidence_for_claim(claim_id)
        return {
            "claim": claim.model_dump(mode="json"),
            "evidence_count": len(evidence_items),
            "supporting_count": sum(
                1 for e in evidence_items if e.stance == EvidenceStance.SUPPORTING
            ),
            "contradicting_count": sum(
                1 for e in evidence_items if e.stance == EvidenceStance.CONTRADICTING
            ),
            "neutral_count": sum(
                1 for e in evidence_items if e.stance == EvidenceStance.NEUTRAL
            ),
            "evidence_items": [e.model_dump(mode="json") for e in evidence_items],
            "audit_history": [r.model_dump(mode="json") for r in claim.audit_history],
        }
