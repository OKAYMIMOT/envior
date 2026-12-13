from packages.discovery_contracts.claim_verification import (
    Claim,
    ClaimStatus,
    EvidenceItem,
    EvidenceStance,
    verify_claim,
)


def test_verify_claim_with_independent_corroboration():
    claim = Claim(
        claim_id="claim-1",
        statement="API latency drops by 40% with connection pooling.",
        evidence=[
            EvidenceItem(
                evidence_id="ev-1",
                source_id="src-a",
                origin_group="benchmark-lab-1",
                stance=EvidenceStance.CORROBORATING,
                summary="Independent benchmark 1 confirms 40% drop.",
            ),
            EvidenceItem(
                evidence_id="ev-2",
                source_id="src-b",
                origin_group="benchmark-lab-2",
                stance=EvidenceStance.CORROBORATING,
                summary="Independent benchmark 2 confirms 38-42% drop.",
            ),
        ],
    )

    result = verify_claim(claim)

    assert result.status == ClaimStatus.VERIFIED
    assert result.independent_corroborating_count == 2
    assert result.raw_corroborating_count == 2
    assert result.repeated_sources_ignored == 0
    assert result.corroborating_evidence_ids == ["ev-1", "ev-2"]


def test_repetition_not_equated_with_independent_corroboration():
    claim = Claim(
        claim_id="claim-2",
        statement="Syndicated rumor about outage.",
        evidence=[
            EvidenceItem(
                evidence_id="ev-1",
                source_id="blog-1",
                origin_group="wire-origin-x",
                stance=EvidenceStance.CORROBORATING,
            ),
            EvidenceItem(
                evidence_id="ev-2",
                source_id="blog-2",
                origin_group="wire-origin-x",
                stance=EvidenceStance.CORROBORATING,
            ),
            EvidenceItem(
                evidence_id="ev-3",
                source_id="blog-3",
                origin_group="wire-origin-x",
                stance=EvidenceStance.CORROBORATING,
            ),
        ],
    )

    result = verify_claim(claim)

    assert result.status == ClaimStatus.UNVERIFIED
    assert result.raw_corroborating_count == 3
    assert result.independent_corroborating_count == 1
    assert result.repeated_sources_ignored == 2


def test_contested_claim_with_corroborating_and_contradicting_evidence():
    claim = Claim(
        claim_id="claim-3",
        statement="Feature X improves retention.",
        evidence=[
            EvidenceItem(
                evidence_id="ev-1",
                source_id="study-a",
                stance=EvidenceStance.CORROBORATING,
            ),
            EvidenceItem(
                evidence_id="ev-2",
                source_id="study-b",
                stance=EvidenceStance.CONTRADICTING,
            ),
        ],
    )

    result = verify_claim(claim)

    assert result.status == ClaimStatus.CONTESTED
    assert result.independent_corroborating_count == 1
    assert result.independent_contradicting_count == 1
    assert result.contradicting_evidence_ids == ["ev-2"]


def test_refuted_claim_with_only_contradicting_evidence():
    claim = Claim(
        claim_id="claim-4",
        statement="Zero-config mode supports clustering.",
        evidence=[
            EvidenceItem(
                evidence_id="ev-1",
                source_id="release-notes",
                stance=EvidenceStance.CONTRADICTING,
            ),
            EvidenceItem(
                evidence_id="ev-2",
                source_id="release-notes",
                stance=EvidenceStance.CONTRADICTING,
            ),
        ],
    )

    result = verify_claim(claim)

    assert result.status == ClaimStatus.REFUTED
    assert result.independent_contradicting_count == 1
    assert result.raw_contradicting_count == 2
    assert result.repeated_sources_ignored == 1
