"""PR 0.3 validation tests for Discovery Network canonical domain models."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from packages.discovery_contracts import (
    SCHEMA_VERSION,
    Claim,
    ClaimStatus,
    EngineeringRequest,
    EvidenceItem,
    ExperimentProtocol,
    Hypothesis,
    Investigation,
    LearningRecord,
    Opportunity,
    Outcome,
    Pattern,
    ProblemCandidate,
    Scenario,
    SourceRecord,
    UnknownSchemaVersionError,
    Workflow,
    is_supported_schema_version,
    migrate_research_record,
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


def test_extended_research_models_and_serialization() -> None:
    inv = Investigation(title="Cold-Chain Investigation", problem_id="prob-1")
    wf = Workflow(name="Surplus Triage Workflow", steps=["ingest", "verify", "route"])
    pat = Pattern(
        name="Peak Spoilage Window",
        description="Spoilage spikes 48h after harvest without pre-cooling.",
        evidence_ids=["ev-1"],
        confidence=0.81,
    )
    scen = Scenario(
        title="High Summer Demand",
        description="30% higher ambient temperature across county A.",
        assumptions=["Grid power remains stable"],
        parameters={"temp_c": 36.0},
    )
    opp = Opportunity(
        title="Mobile Pre-Cooling Units",
        problem_id="prob-1",
        description="Deploy shared mobile pre-cooling trailers at farm cooperatives.",
        expected_impact="Reduce post-harvest loss by 25%",
        confidence=0.75,
    )
    req = EngineeringRequest(
        opportunity_id=opp.id,
        title="Build Route Optimizer",
        specification="API service that schedules mobile pre-cooling pickups.",
        acceptance_criteria=["p95 latency < 200ms", "100% deterministic schedule"],
    )
    out = Outcome(
        subject_id=req.id,
        subject_type="engineering_request",
        summary="Pilot reduced spoilage by 22% over 4 weeks.",
        metrics={"spoilage_reduction_pct": 22.0},
    )
    lr = LearningRecord(
        outcome_id=out.id,
        lesson="Driver handoff delays account for 40% of remaining loss.",
        actionable_recommendation="Add 15-minute buffer windows to pickup slots.",
        tags=["logistics", "cold-chain"],
    )

    for obj in (inv, wf, pat, scen, opp, req, out, lr):
        dumped = obj.model_dump()
        restored = type(obj).model_validate(dumped)
        assert restored == obj
        assert restored.schema_version == SCHEMA_VERSION


def test_unknown_schema_version_fails_safely_and_migration() -> None:
    assert is_supported_schema_version(SCHEMA_VERSION) is True
    assert is_supported_schema_version("99.0.0") is False

    with pytest.raises(ValidationError, match="Unsupported schema_version"):
        SourceRecord(
            schema_version="99.0.0",
            source_uri="https://example.org/data.csv",
            source_type="csv",
            content_hash="sha256:12345678",
        )

    valid_payload = SourceRecord(
        source_uri="https://example.org/data.csv",
        source_type="csv",
        content_hash="sha256:12345678",
    ).model_dump()

    migrated = migrate_research_record(valid_payload, SourceRecord)
    assert migrated.schema_version == SCHEMA_VERSION

    bad_payload = dict(valid_payload)
    bad_payload["schema_version"] = "2.5.0"
    with pytest.raises(UnknownSchemaVersionError):
        migrate_research_record(bad_payload, SourceRecord)

    with pytest.raises(UnknownSchemaVersionError):
        migrate_research_record(valid_payload, SourceRecord, target_version="2.5.0")
