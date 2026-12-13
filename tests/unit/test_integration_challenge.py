"""Unit tests for PR 10.9 — Network Integration Challenge (End-to-End Pilot)."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.network_orchestration import (
    L3_VERIFIED_CAPABILITIES,
    DatasetProvenance,
    DataSourceType,
    NetworkIntegrationChallenge,
    PilotConfig,
    PilotNotFoundError,
    PilotPolicyViolationError,
    PilotReviewRequiredError,
    PilotStageName,
    PilotStatus,
    QualityThresholdPolicy,
    ReleaseGateDecision,
    ReviewVerdict,
    create_integration_challenge_router,
)


def _sample_datasets() -> list[DatasetProvenance]:
    return [
        DatasetProvenance(
            dataset_id="ds-municipal-waste-2025",
            name="Public Municipal Bulky Waste Survey 2025",
            source_type=DataSourceType.PUBLIC_DATASET,
            source_uri="https://data.example.gov/waste/bulky-2025.csv",
            collected_date="2025-11-15",
            license="CC0-1.0",
            geographic_coverage="Metro Region A (aggregate census tracts)",
            limitations=["Self-reported tonnage; excludes private haulers."],
        ),
        DatasetProvenance(
            dataset_id="ds-synthetic-donation-flows",
            name="Synthetic Household Goods Redistribution Records",
            source_type=DataSourceType.SYNTHETIC_RECORDS,
            source_uri="envior://synthetic/redistribution-v1.parquet",
            collected_date="2026-01-10",
            license="MIT",
            geographic_coverage="Synthetic 5-zone urban grid",
            limitations=["Synthetic demand elasticity; not calibrated to live charities."],
        ),
    ]


def _sample_config(**overrides) -> PilotConfig:
    defaults = {
        "datasets": _sample_datasets(),
        "unresolved_limitations": [
            "No live partner logistics cost telemetry yet.",
            "Seasonal furniture donation spikes are modeled synthetically.",
        ],
    }
    defaults.update(overrides)
    return PilotConfig(**defaults)


def test_end_to_end_pilot_publishes_reproducibility_package() -> None:
    challenge = NetworkIntegrationChallenge()
    config = _sample_config()

    state = challenge.run_pilot(config)
    assert state.status == PilotStatus.EXECUTED
    assert len(state.stages) == 9
    assert state.prototype_verification is not None
    assert state.prototype_verification.all_tests_passed
    assert set(state.prototype_verification.reused_capabilities) == set(L3_VERIFIED_CAPABILITIES)
    assert state.release_gate is not None
    assert state.release_gate.decision == ReleaseGateDecision.APPROVED
    assert state.human_review_request_id is not None

    # Independent review (FAILURE LAB)
    irev = challenge.record_independent_review(
        state.pilot_id,
        verdict=ReviewVerdict.APPROVED_WITH_LIMITATIONS,
        challenges_raised=["Synthetic demand assumes uniform pickup availability."],
        unresolved_risks=["Volunteer driver churn is not modeled."],
    )
    assert irev.verdict == ReviewVerdict.APPROVED_WITH_LIMITATIONS

    # Human domain review (backed by ApprovalQueue)
    hrev = challenge.record_human_domain_review(
        state.pilot_id,
        reviewer_id="domain-expert-01",
        verdict=ReviewVerdict.APPROVED_WITH_LIMITATIONS,
        rationale="Sound methodology; bounded field pilot justified with partner consent.",
        field_pilot_justified=True,
        additional_limitations=["Requires local municipal storage permit before field test."],
    )
    assert hrev.field_pilot_justified is True

    # Publish reproducibility package
    pkg = challenge.publish_reproducibility_package(state.pilot_id)
    assert pkg.pilot_id == state.pilot_id
    assert pkg.real_world_impact_claimed is False
    assert len(pkg.package_digest) == 64
    assert len(pkg.stages) == 10
    assert pkg.stages[-1].stage == PilotStageName.HUMAN_REVIEW
    assert "Volunteer driver churn is not modeled." in pkg.unresolved_limitations
    assert (
        "Requires local municipal storage permit before field test." in pkg.unresolved_limitations
    )
    assert pkg.cost_report.total_tokens > 0
    assert challenge.get_pilot(state.pilot_id).status == PilotStatus.PUBLISHED


def test_pilot_policy_rejects_real_beneficiary_data() -> None:
    challenge = NetworkIntegrationChallenge()
    bad_dataset = DatasetProvenance(
        dataset_id="ds-pii",
        name="Live Beneficiary Intake",
        source_type=DataSourceType.REAL_BENEFICIARY_DATA,
        source_uri="internal://pii/beneficiaries.csv",
        collected_date="2026-01-01",
        license="Restricted",
        geographic_coverage="City X",
        limitations=["Contains real beneficiary data."],
    )
    with pytest.raises(PilotPolicyViolationError, match="real_beneficiary_data"):
        challenge.run_pilot(_sample_config(datasets=[bad_dataset]))


def test_pilot_policy_rejects_real_world_impact_claim_and_external_contact() -> None:
    challenge = NetworkIntegrationChallenge()
    with pytest.raises(PilotPolicyViolationError, match="real-world impact"):
        challenge.run_pilot(_sample_config(claims_real_world_impact=True))

    with pytest.raises(PilotPolicyViolationError, match="External contact"):
        challenge.run_pilot(_sample_config(allow_external_contact=True))


def test_publish_blocked_without_independent_and_human_reviews() -> None:
    challenge = NetworkIntegrationChallenge()
    state = challenge.run_pilot(_sample_config())

    # Missing both reviews
    with pytest.raises(PilotReviewRequiredError, match="Independent review"):
        challenge.publish_reproducibility_package(state.pilot_id)

    # Add independent review, still missing human review
    challenge.record_independent_review(
        state.pilot_id,
        verdict=ReviewVerdict.APPROVED,
        challenges_raised=["Checked synthetic calibration."],
    )
    with pytest.raises(PilotReviewRequiredError, match="Human domain review"):
        challenge.publish_reproducibility_package(state.pilot_id)


def test_publish_blocked_when_human_reviewer_rejects() -> None:
    challenge = NetworkIntegrationChallenge()
    state = challenge.run_pilot(_sample_config())
    challenge.record_independent_review(
        state.pilot_id,
        verdict=ReviewVerdict.APPROVED,
        challenges_raised=["Checked assumptions."],
    )
    challenge.record_human_domain_review(
        state.pilot_id,
        reviewer_id="domain-expert-02",
        verdict=ReviewVerdict.REJECTED,
        rationale="Transport cost assumptions are unrealistic.",
        field_pilot_justified=False,
    )
    assert challenge.get_pilot(state.pilot_id).status == PilotStatus.BLOCKED
    with pytest.raises(PilotReviewRequiredError, match="Human domain review"):
        challenge.publish_reproducibility_package(state.pilot_id)


def test_publish_blocked_when_release_gate_fails() -> None:
    challenge = NetworkIntegrationChallenge()
    strict_policy = QualityThresholdPolicy(min_scores={"evidence_quality": 0.99})
    state = challenge.run_pilot(_sample_config(), evaluation_policy=strict_policy)
    assert state.status == PilotStatus.BLOCKED
    assert state.release_gate is not None
    assert state.release_gate.decision == ReleaseGateDecision.BLOCKED

    with pytest.raises(PilotReviewRequiredError, match="release gate"):
        challenge.publish_reproducibility_package(state.pilot_id)


def test_get_unknown_pilot_raises_not_found() -> None:
    challenge = NetworkIntegrationChallenge()
    with pytest.raises(PilotNotFoundError):
        challenge.get_pilot("pilot-does-not-exist")


def test_fastapi_router_endpoints() -> None:
    challenge = NetworkIntegrationChallenge()
    app = FastAPI()
    app.include_router(create_integration_challenge_router(challenge))
    client = TestClient(app)

    resp = client.post("/api/v1/network/pilots", json=_sample_config().model_dump(mode="json"))
    assert resp.status_code == 200
    pilot_id = resp.json()["pilot_id"]

    # Publish before reviews should return 409
    pub_fail = client.post(f"/api/v1/network/pilots/{pilot_id}/publish")
    assert pub_fail.status_code == 409

    # Complete reviews and publish
    challenge.record_independent_review(
        pilot_id,
        verdict=ReviewVerdict.APPROVED,
        challenges_raised=["Verified dataset provenance."],
    )
    challenge.record_human_domain_review(
        pilot_id,
        reviewer_id="reviewer-api",
        verdict=ReviewVerdict.APPROVED,
        rationale="Approved for reproducibility archive.",
        field_pilot_justified=True,
    )
    pub_ok = client.post(f"/api/v1/network/pilots/{pilot_id}/publish")
    assert pub_ok.status_code == 200
    assert pub_ok.json()["real_world_impact_claimed"] is False
    assert len(pub_ok.json()["package_digest"]) == 64
