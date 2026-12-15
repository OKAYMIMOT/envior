"""Unit and Control Plane API tests for P8-05 — Outcome-based learning flywheel."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
CONTROL_PLANE_DIR = ROOT / "apps" / "control-plane"
if str(CONTROL_PLANE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE_DIR))

from app.learning_flywheel_routes import (  # noqa: E402
    reset_learning_flywheel,
)
from app.learning_flywheel_routes import (  # noqa: E402
    router as learning_flywheel_router,
)

from packages.common_models.learning_flywheel import (  # noqa: E402
    L3_VERIFIED_CAPABILITIES,
    DownstreamTrialRequest,
    HeldOutCase,
    MemoryProposalRequest,
    OutcomeCaptureRequest,
    OutcomeMetrics,
    OutcomeStatus,
    ProposalStatus,
    RegressionSeverity,
)
from workers.intelligence.learning_flywheel import OutcomeLearningFlywheel  # noqa: E402


@pytest.fixture()
def flywheel(tmp_path: Path) -> OutcomeLearningFlywheel:
    return OutcomeLearningFlywheel(memory_db_path=tmp_path / "flywheel.sqlite3")


@pytest.fixture()
def api_client() -> TestClient:
    reset_learning_flywheel()
    app = FastAPI()
    app.include_router(learning_flywheel_router)
    return TestClient(app)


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


def test_failed_and_neutral_outcomes_are_retained(flywheel: OutcomeLearningFlywheel) -> None:
    success = flywheel.capture_outcome(
        OutcomeCaptureRequest(
            task_id="task-1",
            status=OutcomeStatus.SUCCESS,
            summary="Cached AST parsing reduced build latency.",
            evidence_refs=["run:task-1:pytest"],
            metrics=OutcomeMetrics(pass_rate=1.0, rework_count=0, latency_ms=120.0),
        )
    )
    failure = flywheel.capture_outcome(
        OutcomeCaptureRequest(
            task_id="task-2",
            status=OutcomeStatus.FAILURE,
            summary="Retry storm occurred when backoff jitter was omitted.",
            evidence_refs=["run:task-2:logs"],
            metrics=OutcomeMetrics(pass_rate=0.0, rework_count=3, latency_ms=4500.0),
        )
    )
    neutral = flywheel.capture_outcome(
        OutcomeCaptureRequest(
            task_id="task-3",
            status=OutcomeStatus.NEUTRAL,
            summary="Alternative prompt formatting showed no measurable change.",
            evidence_refs=["run:task-3:metrics"],
            metrics=OutcomeMetrics(pass_rate=0.8, rework_count=1, latency_ms=300.0),
        )
    )

    assert success.retained is True
    assert failure.retained is True
    assert neutral.retained is True

    all_outcomes = flywheel.list_outcomes()
    assert len(all_outcomes) == 3
    assert len(flywheel.list_outcomes(status=OutcomeStatus.FAILURE)) == 1
    assert len(flywheel.list_outcomes(status=OutcomeStatus.NEUTRAL)) == 1


def test_memory_update_not_successful_until_later_task_demonstrates_benefit(
    flywheel: OutcomeLearningFlywheel,
) -> None:
    outcome = flywheel.capture_outcome(
        OutcomeCaptureRequest(
            task_id="task-source-100",
            project_id="proj-alpha",
            status=OutcomeStatus.SUCCESS,
            summary="Use exponential backoff with jitter for webhook retries.",
            evidence_refs=["ci:build-100:pass"],
            metrics=OutcomeMetrics(pass_rate=1.0, rework_count=0),
        )
    )
    proposal = flywheel.propose_memory_update(
        MemoryProposalRequest(
            source_outcome_ids=[outcome.outcome_id],
            memory_type="engineering",
            subject="Webhook retry backoff with jitter",
            summary="Always add bounded jitter to exponential backoff on webhook retries.",
            typed_payload={
                "pattern_name": "jittered-backoff",
                "implementation_lesson": "Prevents thundering herd retries.",
                "successful_fixes": ["Add full jitter up to 30s"],
            },
            pattern_kind="successful_pattern",
            initial_confidence=0.45,
        )
    )
    assert proposal.status == ProposalStatus.PROPOSED
    assert proposal.demonstrated_benefit is False

    validated = flywheel.validate_proposal(proposal.proposal_id)
    assert validated.status == ProposalStatus.VALIDATED
    assert validated.demonstrated_benefit is False
    assert validated.memory_id is not None

    # Backing memory must still be unverified until a later task shows benefit
    mem_before = flywheel.memory.get_entry(validated.memory_id)
    assert mem_before is not None
    assert mem_before.verified is False

    # Same source task cannot count as downstream benefit
    with pytest.raises(ValueError, match="distinct from source tasks"):
        flywheel.record_downstream_trial(
            proposal.proposal_id,
            DownstreamTrialRequest(
                task_id="task-source-100",
                helped=True,
                status=OutcomeStatus.SUCCESS,
                baseline_pass_rate=0.6,
                observed_pass_rate=0.95,
            ),
        )

    # Neutral trial on a later task does NOT mark proposal successful
    after_neutral = flywheel.record_downstream_trial(
        proposal.proposal_id,
        DownstreamTrialRequest(
            task_id="task-later-101",
            helped=False,
            status=OutcomeStatus.NEUTRAL,
            baseline_pass_rate=0.8,
            observed_pass_rate=0.8,
            notes="No noticeable difference on simple endpoint.",
        ),
    )
    assert after_neutral.status == ProposalStatus.VALIDATED
    assert after_neutral.demonstrated_benefit is False

    # Later task demonstrating measurable benefit promotes proposal to SUCCESSFUL
    after_benefit = flywheel.record_downstream_trial(
        proposal.proposal_id,
        DownstreamTrialRequest(
            task_id="task-later-102",
            helped=True,
            status=OutcomeStatus.SUCCESS,
            baseline_pass_rate=0.7,
            observed_pass_rate=0.98,
            rework_avoided=2,
            cost_saved_usd=0.42,
            notes="Eliminated retry storm on high-throughput webhook worker.",
        ),
    )
    assert after_benefit.status == ProposalStatus.SUCCESSFUL
    assert after_benefit.demonstrated_benefit is True
    assert "task-later-102" in after_benefit.beneficial_task_ids

    mem_after = flywheel.memory.get_entry(validated.memory_id)
    assert mem_after is not None
    assert mem_after.verified is True
    assert mem_after.status == "promoted"


def test_failed_outcome_cannot_become_successful_pattern(
    flywheel: OutcomeLearningFlywheel,
) -> None:
    failed = flywheel.capture_outcome(
        OutcomeCaptureRequest(
            task_id="task-fail-1",
            status=OutcomeStatus.FAILURE,
            summary="Disabling TLS verification caused security gate failure.",
            evidence_refs=["scan:sec-1"],
        )
    )
    bad_proposal = flywheel.propose_memory_update(
        MemoryProposalRequest(
            source_outcome_ids=[failed.outcome_id],
            subject="Skip TLS check",
            summary="Skip TLS check to avoid cert errors.",
            pattern_kind="successful_pattern",
        )
    )
    validated = flywheel.validate_proposal(bad_proposal.proposal_id)
    assert validated.status == ProposalStatus.REJECTED
    assert validated.validation is not None
    assert validated.validation.valid is False
    assert validated.memory_id is None

    # Failure lesson IS allowed
    good_proposal = flywheel.propose_memory_update(
        MemoryProposalRequest(
            source_outcome_ids=[failed.outcome_id],
            subject="Never disable TLS verification",
            summary="Disabling TLS verification fails security verification gates.",
            pattern_kind="failure_lesson",
        )
    )
    validated_good = flywheel.validate_proposal(good_proposal.proposal_id)
    assert validated_good.status == ProposalStatus.VALIDATED
    assert validated_good.memory_id is not None


def test_held_out_contamination_blocked_and_read_only_evaluation(
    flywheel: OutcomeLearningFlywheel,
) -> None:
    flywheel.register_held_out_cases(
        [
            HeldOutCase(
                case_id="ho-case-1",
                benchmark_id="bench-held-out-v1",
                query="Prevent webhook retry storm with jittered exponential backoff",
                expected_keywords=["jitter", "backoff", "webhook"],
                baseline_score=0.55,
            )
        ]
    )

    # Attempt 1: Outcome directly referencing held-out case_id is blocked
    ho_outcome = flywheel.capture_outcome(
        OutcomeCaptureRequest(
            task_id="ho-case-1",
            status=OutcomeStatus.SUCCESS,
            summary="Solved held-out case directly.",
            evidence_refs=["bench:ho-case-1"],
        )
    )
    assert ho_outcome.is_held_out is True
    ho_prop = flywheel.propose_memory_update(
        MemoryProposalRequest(
            source_outcome_ids=[ho_outcome.outcome_id],
            subject="Held-out answer leak",
            summary="Direct answer to held-out case.",
        )
    )
    ho_validated = flywheel.validate_proposal(ho_prop.proposal_id)
    assert ho_validated.status == ProposalStatus.REJECTED
    assert ho_validated.validation is not None
    assert ho_validated.validation.contamination_detected is True
    assert ho_validated.memory_id is None

    # Legitimate non-held-out learning improves held-out evaluation cleanly
    train_outcome = flywheel.capture_outcome(
        OutcomeCaptureRequest(
            task_id="train-task-50",
            status=OutcomeStatus.SUCCESS,
            summary="Use jittered exponential backoff for webhook delivery retries.",
            evidence_refs=["ci:train-50"],
        )
    )
    train_prop = flywheel.propose_memory_update(
        MemoryProposalRequest(
            source_outcome_ids=[train_outcome.outcome_id],
            subject="Webhook retry jittered backoff",
            summary="Apply exponential backoff with jitter to prevent webhook retry storms.",
            pattern_kind="successful_pattern",
        )
    )
    flywheel.validate_proposal(train_prop.proposal_id)
    flywheel.record_downstream_trial(
        train_prop.proposal_id,
        DownstreamTrialRequest(
            task_id="train-task-51",
            helped=True,
            status=OutcomeStatus.SUCCESS,
            baseline_pass_rate=0.6,
            observed_pass_rate=0.95,
            rework_avoided=1,
        ),
    )

    # Held-out case cannot be used as a downstream learning trial
    with pytest.raises(ValueError, match="Held-out benchmark cases cannot be used"):
        flywheel.record_downstream_trial(
            train_prop.proposal_id,
            DownstreamTrialRequest(
                task_id="ho-case-1",
                helped=True,
                status=OutcomeStatus.SUCCESS,
                baseline_pass_rate=0.55,
                observed_pass_rate=0.9,
            ),
        )

    outcomes_before = len(flywheel.list_outcomes())
    eval_report = flywheel.evaluate_held_out("bench-held-out-v1")
    outcomes_after = len(flywheel.list_outcomes())

    assert eval_report.contamination_free is True
    assert eval_report.mean_delta > 0.0
    assert eval_report.improved_cases == 1
    # Strictly read-only: evaluation must not mutate outcome log
    assert outcomes_after == outcomes_before


def test_shared_knowledge_excludes_private_user_data_unless_authorized(
    flywheel: OutcomeLearningFlywheel,
) -> None:
    # Outcome with PII (email) without explicit authorization is forced private_user
    private_outcome = flywheel.capture_outcome(
        OutcomeCaptureRequest(
            task_id="task-priv-1",
            status=OutcomeStatus.SUCCESS,
            summary="Configured custom alert routing for alice.smith@example.com.",
            evidence_refs=["run:priv-1"],
            scope="shared",
            explicit_share_authorized=False,
        )
    )
    assert private_outcome.contains_private_user_data is True
    assert private_outcome.scope == "private_user"

    # Proposing to shared scope without explicit authorization is rejected
    unauth_prop = flywheel.propose_memory_update(
        MemoryProposalRequest(
            source_outcome_ids=[private_outcome.outcome_id],
            subject="Alert routing email pattern",
            summary="Send alerts to alice.smith@example.com.",
            requested_scope="shared",
            explicit_share_authorized=False,
        )
    )
    unauth_val = flywheel.validate_proposal(unauth_prop.proposal_id)
    assert unauth_val.status == ProposalStatus.REJECTED
    assert unauth_val.validation is not None
    assert unauth_val.validation.privacy_violation is True
    assert flywheel.query_shared_knowledge("alice.smith") == []

    # Explicitly authorized sanitized sharing succeeds
    auth_outcome = flywheel.capture_outcome(
        OutcomeCaptureRequest(
            task_id="task-auth-2",
            status=OutcomeStatus.SUCCESS,
            summary="Sanitized alert routing template approved for team sharing.",
            evidence_refs=["run:auth-2"],
            scope="shared",
            contains_private_user_data=True,
            explicit_share_authorized=True,
        )
    )
    auth_prop = flywheel.propose_memory_update(
        MemoryProposalRequest(
            source_outcome_ids=[auth_outcome.outcome_id],
            subject="Team alert routing template",
            summary="Use role-based routing templates for production alerts.",
            requested_scope="shared",
            explicit_share_authorized=True,
        )
    )
    auth_val = flywheel.validate_proposal(auth_prop.proposal_id)
    assert auth_val.status == ProposalStatus.VALIDATED
    assert auth_val.scope == "shared"
    shared_hits = flywheel.query_shared_knowledge("Team alert routing template")
    assert len(shared_hits) == 1


def test_confidence_calibration_and_regression_monitoring_rollback(
    flywheel: OutcomeLearningFlywheel,
) -> None:
    outcome = flywheel.capture_outcome(
        OutcomeCaptureRequest(
            task_id="task-cal-1",
            status=OutcomeStatus.SUCCESS,
            summary="Aggressive query cache TTL=3600s reduced DB load.",
            evidence_refs=["run:cal-1"],
        )
    )
    proposal = flywheel.propose_memory_update(
        MemoryProposalRequest(
            source_outcome_ids=[outcome.outcome_id],
            subject="Aggressive 1h query cache",
            summary="Set cache TTL to 3600 seconds on read queries.",
            initial_confidence=0.5,
        )
    )
    flywheel.validate_proposal(proposal.proposal_id)

    # Downstream trials reveal stale reads causing pass-rate regression
    flywheel.record_downstream_trial(
        proposal.proposal_id,
        DownstreamTrialRequest(
            task_id="task-cal-2",
            helped=False,
            status=OutcomeStatus.REGRESSION,
            baseline_pass_rate=0.95,
            observed_pass_rate=0.60,
            notes="Stale cache caused integration test failures.",
        ),
    )

    cal_report = flywheel.calibrate_confidence()
    assert cal_report.total_trials == 1
    assert cal_report.brier_score > 0.0
    assert proposal.proposal_id in cal_report.overconfident_proposals

    reg_report = flywheel.monitor_regressions(auto_rollback=True)
    assert reg_report.healthy is False
    assert len(reg_report.alerts) == 1
    assert reg_report.alerts[0].severity == RegressionSeverity.CRITICAL
    assert reg_report.alerts[0].rolled_back is True
    assert proposal.proposal_id in reg_report.rolled_back_proposal_ids

    updated = flywheel.get_proposal(proposal.proposal_id)
    assert updated is not None
    assert updated.status == ProposalStatus.ROLLED_BACK
    assert updated.demonstrated_benefit is False
    # Rollback itself is retained as a regression outcome
    assert len(flywheel.list_outcomes(status=OutcomeStatus.REGRESSION)) >= 1


def test_control_plane_api_end_to_end(api_client: TestClient) -> None:
    caps_resp = api_client.get("/api/v1/self-improvement/learning-flywheel/capabilities/l3")
    assert caps_resp.status_code == 200
    assert "instructor-data-models" in caps_resp.json()

    # Register held-out benchmark case
    ho_resp = api_client.post(
        "/api/v1/self-improvement/learning-flywheel/held-out/cases",
        json=[
            {
                "case_id": "api-ho-1",
                "benchmark_id": "api-bench-1",
                "query": "Idempotent Stripe webhook deduplication",
                "expected_keywords": ["idempotent", "webhook", "deduplication"],
                "baseline_score": 0.5,
            }
        ],
    )
    assert ho_resp.status_code == 201

    # Capture outcome
    out_resp = api_client.post(
        "/api/v1/self-improvement/learning-flywheel/outcomes",
        json={
            "task_id": "api-task-1",
            "status": "success",
            "summary": "Use idempotent event ID deduplication for Stripe webhooks.",
            "evidence_refs": ["ci:api-1"],
            "metrics": {"pass_rate": 1.0, "rework_count": 0},
        },
    )
    assert out_resp.status_code == 201
    outcome_id = out_resp.json()["outcome_id"]

    # Propose & validate
    prop_resp = api_client.post(
        "/api/v1/self-improvement/learning-flywheel/proposals",
        json={
            "source_outcome_ids": [outcome_id],
            "subject": "Idempotent Stripe webhook deduplication",
            "summary": "Persist processed Stripe event IDs for idempotent webhook handling.",
            "pattern_kind": "successful_pattern",
        },
    )
    assert prop_resp.status_code == 201
    proposal_id = prop_resp.json()["proposal_id"]
    assert prop_resp.json()["demonstrated_benefit"] is False

    val_resp = api_client.post(
        f"/api/v1/self-improvement/learning-flywheel/proposals/{proposal_id}/validate"
    )
    assert val_resp.status_code == 200
    assert val_resp.json()["status"] == "validated"

    # Record beneficial downstream trial
    trial_resp = api_client.post(
        f"/api/v1/self-improvement/learning-flywheel/proposals/{proposal_id}/trials",
        json={
            "task_id": "api-task-2",
            "helped": True,
            "status": "success",
            "baseline_pass_rate": 0.6,
            "observed_pass_rate": 1.0,
            "rework_avoided": 1,
        },
    )
    assert trial_resp.status_code == 201
    assert trial_resp.json()["status"] == "successful"
    assert trial_resp.json()["demonstrated_benefit"] is True

    # Calibration, held-out evaluation, regression monitor, shared knowledge
    cal_resp = api_client.get("/api/v1/self-improvement/learning-flywheel/calibration")
    assert cal_resp.status_code == 200
    assert cal_resp.json()["total_trials"] == 1

    eval_resp = api_client.post(
        "/api/v1/self-improvement/learning-flywheel/held-out/api-bench-1/evaluate"
    )
    assert eval_resp.status_code == 200
    assert eval_resp.json()["contamination_free"] is True
    assert eval_resp.json()["mean_delta"] > 0.0

    mon_resp = api_client.post("/api/v1/self-improvement/learning-flywheel/regressions/monitor")
    assert mon_resp.status_code == 200
    assert mon_resp.json()["healthy"] is True

    shared_resp = api_client.get(
        "/api/v1/self-improvement/learning-flywheel/shared-knowledge",
        params={"query": "Stripe webhook deduplication"},
    )
    assert shared_resp.status_code == 200
    assert len(shared_resp.json()) >= 1
