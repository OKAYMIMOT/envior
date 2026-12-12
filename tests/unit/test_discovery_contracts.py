"""PR 0.3 validation tests for Discovery Network canonical domain models."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from packages.discovery_contracts import (
    SCHEMA_VERSION,
    Claim,
    ClaimStatus,
    EvidenceItem,
    ExperimentProtocol,
    Hypothesis,
    ProblemCandidate,
    SourceRecord,
)


def test_canonical_research_object_lifecycle() -> None:
    src = SourceRecord(
        source_uri="https://data.gov/resource-recovery-2026.csv",
        source_type="public_dataset",
        publisher="EPA",
        content_hash="sha256:abcdef1234567890",
        license_terms="CC0-1.0",
    )
    ev = EvidenceItem(
        source_id=src.id,
        excerpt="34% of edible surplus in county A is landfilled due to cold-chain routing gaps.",
        citation_locator="row:42,col:surplus_pct",
        quality_score=0.88,
        limitations=["Self-reported municipal data"],
    )
    claim = Claim(
        statement="Cold-chain routing gaps drive measurable edible surplus loss in County A.",
        evidence_ids=[ev.id],
        confidence=0.72,
        uncertainty_note="Single-county dataset; cross-county replication required.",
    )
    prob = ProblemCandidate(
        title="County A Cold-Chain Surplus Loss",
        description="Unmatched cold-chain transport capacity causes recurring edible food loss.",
        affected_groups=["local food banks", "small grocers"],
        evidence_ids=[ev.id],
    )
    hyp = Hypothesis(
        problem_id=prob.id,
        statement="Shared dynamic pickup routing reduces surplus spoilage by >= 20%.",
        assumptions=["Grocers report surplus >= 4h before closing"],
        predictions=["Synthetic simulation shows >= 20% reduction in spoiled pallets"],
        competing_explanations=["Lack of refrigerated storage at receiving hubs"],
        confidence=0.60,
    )
    proto = ExperimentProtocol(
        hypothesis_id=hyp.id,
        baseline_metric="current_spoilage_rate=0.34",
        success_criteria=["simulated_spoilage_rate <= 0.27"],
    )

    assert src.schema_version == SCHEMA_VERSION
    assert claim.status == ClaimStatus.PROPOSED
    assert proto.hypothesis_id == hyp.id


def test_claim_requires_evidence_and_bounded_confidence() -> None:
    with pytest.raises(ValidationError):
        Claim(
            statement="Unsupported claim without evidence.",
            evidence_ids=[],
            confidence=0.5,
            uncertainty_note="None",
        )
    with pytest.raises(ValidationError):
        Claim(
            statement="Overconfident claim.",
            evidence_ids=["ev-1"],
            confidence=1.5,
            uncertainty_note="Invalid bound",
        )
