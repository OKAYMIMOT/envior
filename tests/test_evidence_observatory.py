"""Tests for Evidence Observatory (PR 19.4)."""

from datetime import datetime, timedelta, timezone
import pytest

from packages.foundry_ui.evidence_observatory import (
    ClaimInspection,
    ContradictionRecord,
    ContradictionSeverity,
    EvidenceItem,
    EvidenceObservatoryService,
    FreshnessStatus,
    ProvenanceRecord,
    SourceType,
    VerificationState,
)


def _make_provenance(
    source_id: str = "src-1",
    published_at: datetime | None = None,
) -> ProvenanceRecord:
    return ProvenanceRecord(
        provenance_id=f"prov-{source_id}",
        source_id=source_id,
        source_title=f"Source {source_id}",
        source_type=SourceType.PRIMARY,
        published_at=published_at or datetime.now(timezone.utc),
    )


def test_register_and_list_claims():
    svc = EvidenceObservatoryService()
    c1 = ClaimInspection(
        claim_id="claim-1",
        statement="Local solar microgrids reduce outage duration.",
        domain="energy",
        verification_state=VerificationState.VERIFIED,
        confidence_score=0.85,
    )
    c2 = ClaimInspection(
        claim_id="claim-2",
        statement="Unverified battery chemistry doubles cycle life.",
        domain="storage",
        verification_state=VerificationState.UNVERIFIED,
        confidence_score=0.2,
        uncertainty_note="Single lab report only.",
    )
    svc.register_claim(c1)
    svc.register_claim(c2)

    assert svc.get_claim("claim-1") is not None
    assert svc.get_claim("missing") is None
    assert len(svc.list_claims()) == 2
    assert len(svc.list_claims(verification_state=VerificationState.VERIFIED)) == 1
    assert len(svc.list_claims(domain="storage")) == 1


def test_add_evidence_and_contradiction_lifecycle():
    svc = EvidenceObservatoryService()
    svc.register_claim(
        ClaimInspection(
            claim_id="claim-1",
            statement="Filter X removes 99% of particulates.",
            domain="water",
        )
    )
    ev_a = EvidenceItem(
        evidence_id="ev-a",
        claim_id="claim-1",
        summary="Lab test A confirms 99.1% removal.",
        provenance=_make_provenance("lab-a"),
        support_direction="supports",
        confidence=0.9,
        verification_state=VerificationState.VERIFIED,
    )
    ev_b = EvidenceItem(
        evidence_id="ev-b",
        claim_id="claim-1",
        summary="Field test B observed 78% removal under high turbidity.",
        provenance=_make_provenance("field-b"),
        support_direction="refutes",
        confidence=0.75,
        verification_state=VerificationState.VERIFIED,
    )
    svc.add_evidence("claim-1", ev_a)
    svc.add_evidence("claim-1", ev_b)

    ctr = ContradictionRecord(
        contradiction_id="ctr-1",
        claim_id="claim-1",
        evidence_a_id="ev-a",
        evidence_b_id="ev-b",
        description="Lab vs field turbidity discrepancy.",
        severity=ContradictionSeverity.CRITICAL,
    )
    updated = svc.record_contradiction("claim-1", ctr)
    assert updated.verification_state == VerificationState.CONTESTED
    assert len(updated.contradictions) == 1

    resolved = svc.resolve_contradiction(
        "claim-1", "ctr-1", "Scoped claim to low-turbidity water."
    )
    assert resolved.contradictions[0].resolved is True
    assert resolved.contradictions[0].resolution_note == "Scoped claim to low-turbidity water."


def test_inspect_freshness_and_summary():
    svc = EvidenceObservatoryService()
    now = datetime(2026, 12, 13, tzinfo=timezone.utc)
    svc.register_claim(
        ClaimInspection(
            claim_id="claim-fresh",
            statement="Fresh claim",
            verification_state=VerificationState.VERIFIED,
            evidence_items=[
                EvidenceItem(
                    evidence_id="ev-1",
                    claim_id="claim-fresh",
                    summary="Recent study",
                    provenance=_make_provenance("s1", published_at=now - timedelta(days=5)),
                )
            ],
        )
    )
    svc.register_claim(
        ClaimInspection(
            claim_id="claim-stale",
            statement="Stale claim",
            verification_state=VerificationState.UNVERIFIED,
            evidence_items=[
                EvidenceItem(
                    evidence_id="ev-2",
                    claim_id="claim-stale",
                    summary="Old report",
                    provenance=_make_provenance("s2", published_at=now - timedelta(days=120)),
                )
            ],
        )
    )

    assert svc.inspect_freshness("claim-fresh", stale_after_days=90, now=now) == FreshnessStatus.FRESH
    assert svc.inspect_freshness("claim-stale", stale_after_days=90, now=now) == FreshnessStatus.STALE

    summary = svc.get_summary()
    assert summary.total_claims == 2
    assert summary.verified_claims == 1
    assert summary.unverified_claims == 1
    assert summary.total_evidence == 2
    assert summary.stale_sources == 1
    assert summary.unresolved_contradictions == 0


def test_missing_claim_raises_key_error():
    svc = EvidenceObservatoryService()
    with pytest.raises(KeyError):
        svc.inspect_freshness("nonexistent")
