"""Unit and API tests for P5-04 Opportunity Validation & Outcome Tracking."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.common_models.opportunity_validation import (
    DESK_ONLY_EVIDENCE_TYPES,
    REAL_WORLD_EVIDENCE_TYPES,
    CompetingSolution,
    EvidencePolarity,
    EvidenceType,
    ExperimentPlan,
    ExperimentStatus,
    FeasibilityAssessment,
    FindingStatus,
    OutcomeRecord,
    UserProblemEvidence,
)
from packages.discovery_contracts.models import OutcomeStatus
from packages.frontier.opportunity_validation import ValidationDecision
from workers.intelligence.opportunity_validation import (
    DESK_ONLY_CONFIDENCE_CAP,
    L3_VERIFIED_CAPABILITIES,
    HypothesisNotFoundError,
    OpportunityValidationTracker,
    ValidationGateError,
)

# Ensure apps/control-plane is importable for TestClient API tests.
_CP_DIR = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
if _CP_DIR not in sys.path:
    sys.path.insert(0, _CP_DIR)


def _create_sample_hypothesis(
    tracker: OpportunityValidationTracker,
    *,
    requires_real_world_validation: bool = True,
) -> str:
    record = tracker.create_hypothesis(
        title="Cold-Chain Excursion Alerting for Regional Food Hubs",
        problem_statement="Regional food hubs lose 18% of perishable surplus due to unmonitored transit temps.",
        opportunity_statement="Low-cost telemetry adapters with automated alerting reduce spoilage by >=40%.",
        affected_stakeholders=["regional food banks", "smallholder farms"],
        requires_real_world_validation=requires_real_world_validation,
        initial_confidence=0.35,
    )
    return record.hypothesis_id


def test_l3_verified_capabilities_reused() -> None:
    expected = {
        "instructor-container-blueprint",
        "instructor-data-models",
        "instructor-api-subsystem",
        "resend-python-container-blueprint",
        "openai-swarm-data-models",
        "qdrant-client-data-models",
        "unleash-client-python-container-blueprint",
        "stripe-python-api-subsystem",
    }
    assert expected.issubset(set(L3_VERIFIED_CAPABILITIES.keys()))
    for cap in expected:
        assert L3_VERIFIED_CAPABILITIES[cap]["maturity"] == "L3"


def test_desk_research_alone_cannot_become_verified_finding() -> None:
    """Acceptance 1: Desk research alone cannot promote a market/opportunity hypothesis."""
    tracker = OpportunityValidationTracker()
    hyp_id = _create_sample_hypothesis(tracker, requires_real_world_validation=True)

    # Add multiple high-reliability desk-only evidence sources
    for idx, ev_type in enumerate(
        [EvidenceType.DESK_RESEARCH, EvidenceType.MARKET_SIGNAL, EvidenceType.COMPETITOR_ANALYSIS]
    ):
        tracker.add_evidence(
            hyp_id,
            UserProblemEvidence(
                evidence_type=ev_type,
                summary=f"Desk research finding #{idx + 1} showing spoilage problem.",
                source_ref=f"https://example.org/report-{idx + 1}",
                polarity=EvidencePolarity.SUPPORTING,
                reliability=0.95,
            ),
        )

    # Add strong feasibility
    tracker.set_feasibility(
        hyp_id,
        FeasibilityAssessment(
            market_feasibility=0.90,
            technical_feasibility=0.90,
            estimated_build_cost_usd=10000.0,
            estimated_annual_benefit_usd=50000.0,
            time_to_first_value_days=21,
            assumptions=["Hubs have cellular coverage or offline buffering."],
        ),
    )

    record = tracker.get(hyp_id)
    assert record.status == FindingStatus.DESK_VALIDATED
    # Confidence from desk research alone must remain capped below verification threshold
    assert record.confidence <= DESK_ONLY_CONFIDENCE_CAP

    gate = tracker.evaluate_verification_readiness(hyp_id)
    assert gate.allowed is False
    assert gate.real_world_evidence_count == 0
    assert gate.desk_research_evidence_count == 3
    assert any(
        "desk_research_only_insufficient_for_verified_finding" in r
        for r in gate.blocking_reasons
    )

    with pytest.raises(ValidationGateError):
        tracker.promote_to_verified(
            hyp_id,
            revised_by="analyst@envior",
            rationale="Attempting to verify from desk research only",
        )

    # Also blocked via revise_finding attempting to force VERIFIED_FINDING
    with pytest.raises(ValidationGateError):
        tracker.revise_finding(
            hyp_id,
            new_status=FindingStatus.VERIFIED_FINDING,
            revised_by="analyst@envior",
            rationale="Bypass attempt",
        )

    assert tracker.get(hyp_id).status == FindingStatus.DESK_VALIDATED


def test_distinct_evidence_types_for_interviews_experiments_and_outcomes() -> None:
    """Acceptance 2: User interviews, experiments, and outcomes have distinct evidence types."""
    assert EvidenceType.USER_INTERVIEW != EvidenceType.EXPERIMENT
    assert EvidenceType.EXPERIMENT != EvidenceType.OUTCOME
    assert EvidenceType.USER_INTERVIEW != EvidenceType.OUTCOME
    assert DESK_ONLY_EVIDENCE_TYPES.isdisjoint(REAL_WORLD_EVIDENCE_TYPES)

    tracker = OpportunityValidationTracker()
    hyp_id = _create_sample_hypothesis(tracker)

    tracker.add_evidence(
        hyp_id,
        UserProblemEvidence(
            evidence_type=EvidenceType.DESK_RESEARCH,
            summary="USDA cold-chain loss statistics report.",
            source_ref="https://usda.gov/cold-chain-2025",
            reliability=0.90,
        ),
    )
    tracker.add_evidence(
        hyp_id,
        UserProblemEvidence(
            evidence_type=EvidenceType.USER_INTERVIEW,
            summary="12 food hub managers confirmed weekly temperature excursion losses.",
            source_ref="interview://cohort-2026-q1",
            reliability=0.88,
            sample_size=12,
            participant_segment="regional_food_hub_managers",
        ),
    )
    plan = ExperimentPlan(
        hypothesis_id=hyp_id,
        title="4-Week Pilot Telemetry Trial",
        objective="Measure spoilage reduction across 5 refrigerated vans.",
        method="pilot_deployment",
        baseline_metric="18% perishable loss rate",
        target_metric="<=10% perishable loss rate",
        success_criteria=["Spoilage reduced by at least 40%", "Alert latency < 5 minutes"],
        sample_size_target=5,
        duration_days=28,
    )
    tracker.add_experiment_plan(hyp_id, plan)
    assert tracker.get(hyp_id).status == FindingStatus.IN_EXPERIMENT

    tracker.add_evidence(
        hyp_id,
        UserProblemEvidence(
            evidence_type=EvidenceType.EXPERIMENT,
            summary="Pilot telemetry vans logged 14 excursion alerts with 100% delivery.",
            source_ref=f"experiment://{plan.experiment_id}",
            reliability=0.92,
            sample_size=5,
        ),
    )

    outcome = OutcomeRecord(
        hypothesis_id=hyp_id,
        experiment_id=plan.experiment_id,
        status=OutcomeStatus.VERIFIED,
        summary="Spoilage dropped from 18.0% to 8.5% across all 5 pilot vans.",
        observed_metrics={"spoilage_pct": 8.5, "alert_latency_sec": 42.0},
        expected_metrics={"spoilage_pct": 10.0, "alert_latency_sec": 300.0},
        decision_taken="proceed_to_mvp",
        lessons_learned=["Offline ring buffer prevented data gaps in rural corridors."],
    )
    tracker.record_outcome(hyp_id, outcome)

    grouped = tracker.get_evidence_by_type(hyp_id)
    assert set(grouped.keys()) == {
        "desk_research",
        "user_interview",
        "experiment",
        "outcome",
    }
    assert len(grouped["user_interview"]) == 1
    assert len(grouped["experiment"]) == 1
    assert len(grouped["outcome"]) == 1
    assert tracker.get(hyp_id).experiment_plans[0].status == ExperimentStatus.COMPLETED

    # Now verification readiness passes and promotion succeeds
    gate = tracker.evaluate_verification_readiness(hyp_id)
    assert gate.allowed is True
    assert gate.real_world_evidence_count == 3

    verified = tracker.promote_to_verified(
        hyp_id,
        revised_by="lead@envior",
        rationale="Pilot outcome verified >=50% spoilage reduction.",
    )
    assert verified.status == FindingStatus.VERIFIED_FINDING
    assert verified.confidence >= 0.70


def test_findings_can_be_revised_without_erasing_history() -> None:
    """Acceptance 3: Revising findings preserves full append-only revision & confidence history."""
    tracker = OpportunityValidationTracker()
    hyp_id = _create_sample_hypothesis(tracker)

    # Bring to verified finding with interviews + experiment + verified outcome
    tracker.add_evidence(
        hyp_id,
        UserProblemEvidence(
            evidence_type=EvidenceType.USER_INTERVIEW,
            summary="10 interviews confirmed manual temperature logging gaps.",
            source_ref="interview://batch-1",
            reliability=0.90,
            sample_size=10,
        ),
    )
    tracker.add_evidence(
        hyp_id,
        UserProblemEvidence(
            evidence_type=EvidenceType.EXPERIMENT,
            summary="Concierge MVP trial logged 100% alert delivery across 5 vans.",
            source_ref="experiment://concierge-1",
            reliability=0.92,
            sample_size=5,
        ),
    )
    tracker.record_outcome(
        hyp_id,
        OutcomeRecord(
            hypothesis_id=hyp_id,
            status=OutcomeStatus.VERIFIED,
            summary="Concierge MVP reduced excursions by 45%.",
            observed_metrics={"excursion_reduction_pct": 45.0},
            decision_taken="verified_opportunity",
        ),
    )
    tracker.promote_to_verified(
        hyp_id,
        revised_by="pm@envior",
        rationale="Verified after concierge MVP outcome.",
    )

    before_rev_count = len(tracker.get(hyp_id).revision_history)
    before_conf_count = len(tracker.get(hyp_id).confidence_history)
    before_ev_count = len(tracker.get(hyp_id).evidence)
    original_problem = tracker.get(hyp_id).problem_statement

    # Revise finding statement & confidence without erasing prior history
    revised_1 = tracker.revise_finding(
        hyp_id,
        new_problem_statement="Regional food hubs lose 18% of surplus primarily during last-mile transfers.",
        new_confidence=0.82,
        rationale="Refined scope to last-mile transfers after deeper cohort analysis.",
        revised_by="researcher@envior",
    )
    assert revised_1.status == FindingStatus.REVISED
    assert len(revised_1.revision_history) == before_rev_count + 1
    assert len(revised_1.confidence_history) == before_conf_count + 1
    assert len(revised_1.evidence) == before_ev_count

    last_rev = revised_1.revision_history[-1]
    assert last_rev.previous_problem_statement == original_problem
    assert last_rev.new_problem_statement == revised_1.problem_statement
    assert last_rev.previous_status == FindingStatus.VERIFIED_FINDING
    assert last_rev.new_status == FindingStatus.REVISED

    v1 = revised_1.version
    # Second revision preserves the first revision intact
    revised_2 = tracker.revise_finding(
        hyp_id,
        new_opportunity_statement="Offline-first BLE loggers + SMS gateway cut last-mile spoilage by 50%.",
        rationale="Narrowed hardware architecture after field feedback.",
        revised_by="architect@envior",
    )
    assert len(revised_2.revision_history) == before_rev_count + 2
    assert revised_2.revision_history[-2].new_problem_statement == revised_1.problem_statement
    assert revised_2.version == v1 + 1


def test_failed_outcome_blocks_verification_and_lowers_confidence() -> None:
    tracker = OpportunityValidationTracker()
    hyp_id = _create_sample_hypothesis(tracker)

    tracker.add_evidence(
        hyp_id,
        UserProblemEvidence(
            evidence_type=EvidenceType.USER_INTERVIEW,
            summary="Users expressed initial interest in automated alerts.",
            source_ref="interview://initial-5",
            reliability=0.85,
            sample_size=5,
        ),
    )
    conf_before_failure = tracker.get(hyp_id).confidence

    tracker.record_outcome(
        hyp_id,
        OutcomeRecord(
            hypothesis_id=hyp_id,
            status=OutcomeStatus.FAILED,
            summary="Paid pilot had 0% conversion due to hardware installation friction.",
            observed_metrics={"conversion_rate": 0.0},
            decision_taken="pivot_or_falsify",
        ),
    )
    assert tracker.get(hyp_id).confidence < conf_before_failure

    gate = tracker.evaluate_verification_readiness(hyp_id)
    assert gate.allowed is False
    assert any("latest_outcome_failed" in r for r in gate.blocking_reasons)


def test_competing_solutions_and_frontier_validator_reuse() -> None:
    tracker = OpportunityValidationTracker()
    hyp_id = _create_sample_hypothesis(tracker)

    tracker.add_evidence(
        hyp_id,
        UserProblemEvidence(
            evidence_type=EvidenceType.DESK_RESEARCH,
            summary="USDA report on regional hub losses.",
            source_ref="usda.gov",
            reliability=0.92,
        ),
    )
    tracker.add_evidence(
        hyp_id,
        UserProblemEvidence(
            evidence_type=EvidenceType.USER_INTERVIEW,
            summary="Food bank ops directors confirmed gap.",
            source_ref="interview.local",
            reliability=0.88,
            sample_size=8,
        ),
    )
    tracker.set_feasibility(
        hyp_id,
        FeasibilityAssessment(
            market_feasibility=0.82,
            technical_feasibility=0.85,
            estimated_build_cost_usd=10000.0,
            estimated_annual_benefit_usd=45000.0,
            assumptions=["Pilot hubs accept BLE gateway."],
        ),
    )
    tracker.add_competing_solution(
        hyp_id,
        CompetingSolution(
            name="Enterprise ColdTrack Pro",
            category="enterprise_saas",
            coverage_score=0.30,
            strengths=["Full fleet analytics"],
            gaps=["Too expensive for small regional food hubs"],
            pricing_model="$800/mo per hub",
        ),
    )

    report = tracker.run_frontier_precheck(hyp_id)
    assert report.decision == ValidationDecision.ACCEPTED
    assert report.independent_source_count == 2
    assert report.roi_ratio >= 4.0


def test_missing_hypothesis_raises_not_found() -> None:
    tracker = OpportunityValidationTracker()
    with pytest.raises(HypothesisNotFoundError):
        tracker.get("hyp_nonexistent")


def test_control_plane_api_routes_e2e() -> None:
    from app.opportunity_validation_routes import reset_opportunity_tracker
    from app.opportunity_validation_routes import router as opp_router

    reset_opportunity_tracker()
    test_app = FastAPI()
    test_app.include_router(opp_router)
    client = TestClient(test_app)

    # L3 capabilities endpoint
    caps_resp = client.get("/api/v1/discovery/opportunities/capabilities/l3")
    assert caps_resp.status_code == 200
    assert "instructor-api-subsystem" in caps_resp.json()

    # Create hypothesis
    create_resp = client.post(
        "/api/v1/discovery/opportunities/hypotheses",
        json={
            "title": "Automated Lab Inventory Reorder Alerts",
            "problem_statement": "Small biotech labs run out of critical reagents mid-experiment.",
            "opportunity_statement": "Barcode + usage-rate alerts prevent 80% of mid-run stockouts.",
            "affected_stakeholders": ["lab managers", "bench scientists"],
            "requires_real_world_validation": True,
        },
    )
    assert create_resp.status_code == 201
    hyp_id = create_resp.json()["hypothesis_id"]

    # Add desk research only -> verify must return 422
    ev_resp = client.post(
        f"/api/v1/discovery/opportunities/hypotheses/{hyp_id}/evidence",
        json={
            "evidence_type": "desk_research",
            "summary": "Industry survey notes frequent lab reagent stockouts.",
            "source_ref": "https://biotech-survey.example.org/2026",
            "reliability": 0.9,
        },
    )
    assert ev_resp.status_code == 201

    blocked_resp = client.post(
        f"/api/v1/discovery/opportunities/hypotheses/{hyp_id}/verify",
        json={"revised_by": "analyst@envior", "rationale": "Desk research looks good"},
    )
    assert blocked_resp.status_code == 422
    assert blocked_resp.json()["detail"]["error"] == "verification_gate_blocked"

    # Add user interview + experiment plan + verified outcome
    assert (
        client.post(
            f"/api/v1/discovery/opportunities/hypotheses/{hyp_id}/evidence",
            json={
                "evidence_type": "user_interview",
                "summary": "9 of 10 lab managers confirmed mid-run stockouts in past quarter.",
                "source_ref": "interview://lab-cohort-1",
                "reliability": 0.9,
                "sample_size": 10,
            },
        ).status_code
        == 201
    )

    exp_resp = client.post(
        f"/api/v1/discovery/opportunities/hypotheses/{hyp_id}/experiments",
        json={
            "hypothesis_id": hyp_id,
            "title": "3-Lab Reagent Alert Pilot",
            "objective": "Validate stockout reduction across 3 active labs.",
            "method": "pilot_deployment",
            "baseline_metric": "4 stockouts/month",
            "target_metric": "<=1 stockout/month",
            "success_criteria": ["<=1 stockout/month across 3 labs"],
        },
    )
    assert exp_resp.status_code == 201
    exp_id = exp_resp.json()["experiment_plans"][0]["experiment_id"]

    out_resp = client.post(
        f"/api/v1/discovery/opportunities/hypotheses/{hyp_id}/outcomes",
        json={
            "hypothesis_id": hyp_id,
            "experiment_id": exp_id,
            "status": "verified",
            "summary": "Stockouts fell from 4/mo to 0.5/mo across all 3 labs.",
            "observed_metrics": {"stockouts_per_month": 0.5},
            "expected_metrics": {"stockouts_per_month": 1.0},
            "decision_taken": "greenlight_build",
        },
    )
    assert out_resp.status_code == 201

    # Verify now succeeds
    verify_resp = client.post(
        f"/api/v1/discovery/opportunities/hypotheses/{hyp_id}/verify",
        json={"revised_by": "lead@envior", "rationale": "3-lab pilot verified outcome."},
    )
    assert verify_resp.status_code == 200
    assert verify_resp.json()["status"] == "verified_finding"

    # Revise finding and verify history is preserved
    rev_resp = client.post(
        f"/api/v1/discovery/opportunities/hypotheses/{hyp_id}/revise",
        json={
            "revised_by": "pm@envior",
            "rationale": "Focus v1 on PCR and ELISA reagent kits.",
            "new_opportunity_statement": "PCR/ELISA barcode reorder alerts prevent 85% of stockouts.",
        },
    )
    assert rev_resp.status_code == 200
    assert rev_resp.json()["status"] == "revised"

    hist_resp = client.get(f"/api/v1/discovery/opportunities/hypotheses/{hyp_id}/history")
    assert hist_resp.status_code == 200
    hist = hist_resp.json()
    assert len(hist["revision_history"]) >= 3  # experiment start + verify + revise
    assert len(hist["confidence_history"]) >= 4

    # 404 check
    assert client.get("/api/v1/discovery/opportunities/hypotheses/hyp_missing").status_code == 404
