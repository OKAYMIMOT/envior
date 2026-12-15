"""Unit tests for PR IA-16 — Research-to-Engineering Handoff."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from packages.common_models.research_engineering_handoff import (
    AdditionalResearchRequest,
    HandoffLifecycleStatus,
    HandoffRecord,
    ProductIdentifier,
    ResearchContradiction,
    ResearchEvidence,
    ResearchFinding,
    ResearchRequestPriority,
    ResearchRequestStatus,
    ResearchSource,
    ResearchToEngineeringHandoff,
    ValidationStatus,
)
from workers.intelligence.research_engineering_handoff import (
    HandoffDeliveryError,
    HandoffNotFoundError,
    ResearchEngineeringHandoffService,
    ResearchRequestNotFoundError,
)


def _make_handoff(
    *,
    validation_status: ValidationStatus = ValidationStatus.VALIDATED,
    confidence: float = 0.88,
    evidence_verified: bool = True,
    finding_verified: bool = True,
    contradictions: list[ResearchContradiction] | None = None,
) -> ResearchToEngineeringHandoff:
    source = ResearchSource(
        source_id="src_qdrant_bench",
        uri="https://qdrant.tech/benchmarks/",
        title="Qdrant Vector Search Benchmarks",
        source_type="benchmark",
        reliability_score=0.92,
    )
    evidence = ResearchEvidence(
        evidence_id="evd_p99_latency",
        source_id=source.source_id,
        claim_text="Qdrant achieves sub-15ms p99 latency at 1M vectors with HNSW.",
        excerpt="p99 latency measured at 12.4ms on 1M 768-dim vectors.",
        verified=evidence_verified,
        confidence=0.9,
    )
    finding = ResearchFinding(
        finding_id="fnd_vector_store",
        summary="Qdrant meets ENVIOR latency targets for shared memory retrieval.",
        evidence_ids=[evidence.evidence_id],
        confidence=0.88,
        verified=finding_verified,
    )
    return ResearchToEngineeringHandoff(
        request_id="req_vector_eval_01",
        source_product=ProductIdentifier.DSCVRY_SRCH,
        destination_product=ProductIdentifier.ENVIOR,
        objective="Evaluate vector database options for ENVIOR shared intelligence memory",
        findings=[finding],
        sources=[source],
        evidence=[evidence],
        contradictions=contradictions or [],
        confidence=confidence,
        validation_status=validation_status,
        technical_recommendations=["Use qdrant-client with HNSW m=16, ef_construct=100"],
        constraints=["Must run locally in Docker without cloud lock-in"],
    )


def test_validated_handoff_accepted_and_promoted() -> None:
    service = ResearchEngineeringHandoffService()
    handoff = _make_handoff()

    receipt = service.submit_handoff(handoff)

    assert receipt.status == HandoffLifecycleStatus.PROMOTED
    assert receipt.promoted_to_engineering_knowledge is True
    assert receipt.promotion_rejection_reason is None
    assert receipt.request_id == "req_vector_eval_01"
    assert len(receipt.evidence_digest) == 64
    assert service.verify_evidence_integrity(receipt.handoff_id) is True

    record = service.get_handoff(receipt.handoff_id)
    assert record.handoff.source_product == ProductIdentifier.DSCVRY_SRCH
    assert record.handoff.destination_product == ProductIdentifier.ENVIOR
    assert len(record.attempts) == 1


def test_traceability_rejects_unknown_source_or_evidence_ids() -> None:
    source = ResearchSource(
        source_id="src_known",
        uri="https://example.org/doc",
        title="Known Source",
    )
    bad_evidence = ResearchEvidence(
        evidence_id="evd_orphan",
        source_id="src_missing",
        claim_text="Orphan claim",
        excerpt="Excerpt",
        verified=True,
    )
    finding = ResearchFinding(
        finding_id="fnd_1",
        summary="Summary",
        evidence_ids=["evd_orphan"],
        verified=True,
    )

    with pytest.raises(ValidationError, match="unknown source_id"):
        ResearchToEngineeringHandoff(
            objective="Test source traceability",
            findings=[finding],
            sources=[source],
            evidence=[bad_evidence],
            confidence=0.9,
            validation_status=ValidationStatus.VALIDATED,
        )

    good_evidence = ResearchEvidence(
        evidence_id="evd_good",
        source_id="src_known",
        claim_text="Good claim",
        excerpt="Excerpt",
        verified=True,
    )
    bad_finding = ResearchFinding(
        finding_id="fnd_bad",
        summary="References missing evidence",
        evidence_ids=["evd_missing"],
        verified=True,
    )
    with pytest.raises(ValidationError, match="unknown evidence_id"):
        ResearchToEngineeringHandoff(
            objective="Test evidence traceability",
            findings=[bad_finding],
            sources=[source],
            evidence=[good_evidence],
            confidence=0.9,
            validation_status=ValidationStatus.VALIDATED,
        )


@pytest.mark.parametrize(
    ("kwargs", "expected_reason_fragment"),
    [
        ({"validation_status": ValidationStatus.UNVERIFIED}, "Validation status"),
        ({"evidence_verified": False}, "unverified evidence"),
        ({"finding_verified": False}, "unverified findings"),
        ({"confidence": 0.45}, "below minimum promotion threshold"),
    ],
)
def test_unverified_claims_are_not_automatically_promoted(
    kwargs: dict,
    expected_reason_fragment: str,
) -> None:
    service = ResearchEngineeringHandoffService(min_promotion_confidence=0.7)
    handoff = _make_handoff(**kwargs)

    receipt = service.submit_handoff(handoff, auto_promote=True)

    assert receipt.status == HandoffLifecycleStatus.ACCEPTED
    assert receipt.promoted_to_engineering_knowledge is False
    assert receipt.promotion_rejection_reason is not None
    assert expected_reason_fragment in receipt.promotion_rejection_reason
    assert service.verify_evidence_integrity(receipt.handoff_id) is True


def test_unresolved_high_severity_contradiction_blocks_promotion() -> None:
    service = ResearchEngineeringHandoffService()
    contradiction = ResearchContradiction(
        contradiction_id="cnt_latency_conflict",
        description="Independent benchmark reports 45ms p99 under cold cache",
        conflicting_source_ids=["src_qdrant_bench"],
        severity="high",
        resolved=False,
    )
    handoff = _make_handoff(contradictions=[contradiction])

    receipt = service.submit_handoff(handoff)

    assert receipt.status == HandoffLifecycleStatus.ACCEPTED
    assert receipt.promoted_to_engineering_knowledge is False
    assert "unresolved high-severity contradictions" in (receipt.promotion_rejection_reason or "")


def test_failure_retry_and_dead_letter_handling() -> None:
    service = ResearchEngineeringHandoffService(default_max_retries=2)
    handoff = _make_handoff()
    call_count = 0

    def flaky_delivery(_record: HandoffRecord) -> None:
        nonlocal call_count
        call_count += 1
        if call_count < 2:
            raise HandoffDeliveryError("Transient memory store timeout", retriable=True)

    first = service.submit_handoff(handoff, delivery_hook=flaky_delivery)
    assert first.status == HandoffLifecycleStatus.RETRYING
    assert first.retry_count == 0

    second = service.retry_handoff(first.handoff_id, delivery_hook=flaky_delivery)
    assert second.status == HandoffLifecycleStatus.PROMOTED
    assert second.retry_count == 1
    assert second.promoted_to_engineering_knowledge is True

    # Exhaust retries -> dead-lettered
    def always_fail(_record: HandoffRecord) -> None:
        raise HandoffDeliveryError("Downstream unavailable", retriable=True)

    r0 = service.submit_handoff(_make_handoff(), max_retries=1, delivery_hook=always_fail)
    assert r0.status == HandoffLifecycleStatus.RETRYING
    r1 = service.retry_handoff(r0.handoff_id, delivery_hook=always_fail)
    assert r1.status == HandoffLifecycleStatus.DEAD_LETTERED
    assert r1.retry_count == 1


def test_end_to_end_envior_research_request_and_fulfillment() -> None:
    service = ResearchEngineeringHandoffService()

    req = AdditionalResearchRequest(
        objective="Verify license compatibility for Qdrant and Unleash clients",
        questions=[
            "Is qdrant-client Apache-2.0 licensed?",
            "Does unleash-client-python require any GPL transitive dependencies?",
        ],
        constraints=["Only permissive OSI-approved licenses allowed"],
        priority=ResearchRequestPriority.HIGH,
    )
    created = service.request_additional_research(req)
    assert created.status == ResearchRequestStatus.OPEN
    assert created.source_product == ProductIdentifier.ENVIOR
    assert created.destination_product == ProductIdentifier.DSCVRY_SRCH

    open_requests = service.list_research_requests(status=ResearchRequestStatus.OPEN)
    assert len(open_requests) == 1

    handoff = _make_handoff()
    receipt = service.fulfill_research_request(created.request_id, handoff)

    assert receipt.status == HandoffLifecycleStatus.PROMOTED
    assert receipt.request_id == created.request_id

    updated_req = service.get_research_request(created.request_id)
    assert updated_req.status == ResearchRequestStatus.FULFILLED
    assert updated_req.fulfilled_handoff_id == receipt.handoff_id


def test_not_found_errors() -> None:
    service = ResearchEngineeringHandoffService()
    with pytest.raises(HandoffNotFoundError):
        service.get_handoff("hnd_missing")
    with pytest.raises(ResearchRequestNotFoundError):
        service.get_research_request("rreq_missing")
