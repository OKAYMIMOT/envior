"""Evidence Observatory backend models and service (PR 19.4).

Supports source, claim, evidence, contradiction, provenance, and freshness
inspection while surfacing uncertainty and avoiding unverified claims.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel, Field


class SourceType(str, Enum):
    PRIMARY = "primary"
    SECONDARY = "secondary"
    DATASET = "dataset"
    EXPERIMENT = "experiment"
    EXPERT_REVIEW = "expert_review"
    OTHER = "other"


class FreshnessStatus(str, Enum):
    FRESH = "fresh"
    AGING = "aging"
    STALE = "stale"
    UNKNOWN = "unknown"


class VerificationState(str, Enum):
    VERIFIED = "verified"
    UNVERIFIED = "unverified"
    CONTESTED = "contested"
    RETRACTED = "retracted"


class ContradictionSeverity(str, Enum):
    MINOR = "minor"
    MODERATE = "moderate"
    CRITICAL = "critical"


class ProvenanceRecord(BaseModel):
    provenance_id: str
    source_id: str
    source_title: str
    source_type: SourceType = SourceType.OTHER
    url: Optional[str] = None
    author: Optional[str] = None
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    published_at: Optional[datetime] = None
    freshness_status: FreshnessStatus = FreshnessStatus.UNKNOWN
    checksum_or_ref: Optional[str] = None


class EvidenceItem(BaseModel):
    evidence_id: str
    claim_id: str
    summary: str
    excerpt: str = ""
    provenance: ProvenanceRecord
    support_direction: Literal["supports", "refutes", "neutral"] = "supports"
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    verification_state: VerificationState = VerificationState.UNVERIFIED


class ContradictionRecord(BaseModel):
    contradiction_id: str
    claim_id: str
    evidence_a_id: str
    evidence_b_id: str
    description: str
    severity: ContradictionSeverity = ContradictionSeverity.MODERATE
    resolved: bool = False
    resolution_note: Optional[str] = None


class ClaimInspection(BaseModel):
    claim_id: str
    statement: str
    domain: str = "general"
    verification_state: VerificationState = VerificationState.UNVERIFIED
    confidence_score: float = Field(default=0.0, ge=0.0, le=1.0)
    uncertainty_note: str = ""
    evidence_items: list[EvidenceItem] = Field(default_factory=list)
    contradictions: list[ContradictionRecord] = Field(default_factory=list)
    freshness_summary: FreshnessStatus = FreshnessStatus.UNKNOWN


class ObservatorySummary(BaseModel):
    total_claims: int = 0
    verified_claims: int = 0
    contested_claims: int = 0
    unverified_claims: int = 0
    total_evidence: int = 0
    stale_sources: int = 0
    unresolved_contradictions: int = 0


class EvidenceObservatoryService:
    """Service for inspecting claims, evidence, provenance, contradictions, and freshness."""

    def __init__(self) -> None:
        self._claims: dict[str, ClaimInspection] = {}

    def register_claim(self, claim: ClaimInspection) -> ClaimInspection:
        self._claims[claim.claim_id] = claim
        return claim

    def get_claim(self, claim_id: str) -> Optional[ClaimInspection]:
        return self._claims.get(claim_id)

    def list_claims(
        self,
        verification_state: Optional[VerificationState] = None,
        domain: Optional[str] = None,
    ) -> list[ClaimInspection]:
        results = list(self._claims.values())
        if verification_state is not None:
            results = [c for c in results if c.verification_state == verification_state]
        if domain is not None:
            results = [c for c in results if c.domain == domain]
        return results

    def add_evidence(self, claim_id: str, evidence: EvidenceItem) -> ClaimInspection:
        claim = self._claims.get(claim_id)
        if claim is None:
            raise KeyError(f"Claim '{claim_id}' not found")
        claim.evidence_items.append(evidence)
        return claim

    def record_contradiction(
        self, claim_id: str, contradiction: ContradictionRecord
    ) -> ClaimInspection:
        claim = self._claims.get(claim_id)
        if claim is None:
            raise KeyError(f"Claim '{claim_id}' not found")
        claim.contradictions.append(contradiction)
        if not contradiction.resolved:
            claim.verification_state = VerificationState.CONTESTED
        return claim

    def resolve_contradiction(
        self, claim_id: str, contradiction_id: str, resolution_note: str
    ) -> ClaimInspection:
        claim = self._claims.get(claim_id)
        if claim is None:
            raise KeyError(f"Claim '{claim_id}' not found")
        for c in claim.contradictions:
            if c.contradiction_id == contradiction_id:
                c.resolved = True
                c.resolution_note = resolution_note
                return claim
        raise KeyError(f"Contradiction '{contradiction_id}' not found on claim '{claim_id}'")

    def inspect_freshness(
        self,
        claim_id: str,
        stale_after_days: int = 90,
        now: Optional[datetime] = None,
    ) -> FreshnessStatus:
        claim = self._claims.get(claim_id)
        if claim is None:
            raise KeyError(f"Claim '{claim_id}' not found")
        if not claim.evidence_items:
            claim.freshness_summary = FreshnessStatus.UNKNOWN
            return FreshnessStatus.UNKNOWN

        ref_now = now or datetime.now(timezone.utc)
        stale_cutoff = ref_now - timedelta(days=stale_after_days)
        aging_cutoff = ref_now - timedelta(days=max(1, stale_after_days // 2))

        statuses: list[FreshnessStatus] = []
        for item in claim.evidence_items:
            ts = item.provenance.published_at or item.provenance.retrieved_at
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            if ts < stale_cutoff:
                item.provenance.freshness_status = FreshnessStatus.STALE
            elif ts < aging_cutoff:
                item.provenance.freshness_status = FreshnessStatus.AGING
            else:
                item.provenance.freshness_status = FreshnessStatus.FRESH
            statuses.append(item.provenance.freshness_status)

        if FreshnessStatus.STALE in statuses:
            claim.freshness_summary = FreshnessStatus.STALE
        elif FreshnessStatus.AGING in statuses:
            claim.freshness_summary = FreshnessStatus.AGING
        else:
            claim.freshness_summary = FreshnessStatus.FRESH
        return claim.freshness_summary

    def get_summary(self) -> ObservatorySummary:
        claims = list(self._claims.values())
        total_evidence = sum(len(c.evidence_items) for c in claims)
        stale_sources = sum(
            1
            for c in claims
            for e in c.evidence_items
            if e.provenance.freshness_status == FreshnessStatus.STALE
        )
        unresolved = sum(
            1
            for c in claims
            for ctr in c.contradictions
            if not ctr.resolved
        )
        return ObservatorySummary(
            total_claims=len(claims),
            verified_claims=sum(
                1 for c in claims if c.verification_state == VerificationState.VERIFIED
            ),
            contested_claims=sum(
                1 for c in claims if c.verification_state == VerificationState.CONTESTED
            ),
            unverified_claims=sum(
                1 for c in claims if c.verification_state == VerificationState.UNVERIFIED
            ),
            total_evidence=total_evidence,
            stale_sources=stale_sources,
            unresolved_contradictions=unresolved,
        )
