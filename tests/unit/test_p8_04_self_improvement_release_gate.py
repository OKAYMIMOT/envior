"""Unit and FastAPI Control Plane API tests for P8-04 Self-Improvement Evaluation & Release Gate."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

_CONTROL_PLANE_DIR = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
if _CONTROL_PLANE_DIR not in sys.path:
    sys.path.insert(0, _CONTROL_PLANE_DIR)

from app.self_improvement_release_gate_routes import (  # noqa: E402
    reset_release_gate_registry,
)

from app.main import app  # noqa: E402
from packages.common_models.engineering_task_benchmark import (  # noqa: E402
    PromotionVerdict,
)
from packages.common_models.self_improvement_proposals import (  # noqa: E402
    ApprovalStatus,
    MetricTarget,
)
from packages.common_models.self_improvement_release_gate import (  # noqa: E402
    P8_04_REUSED_L3_CAPABILITIES,
    BenchmarkComparisonInput,
    EvaluationGateRequest,
    GateStatus,
    GuardrailMetricCheck,
    HumanApprovalDecisionRequest,
    PerformanceCostComparisonInput,
    RegressionSuiteInput,
    RolloutAdvanceRequest,
    RolloutRollbackRequest,
    RolloutStage,
    RolloutStatus,
    SecurityAndVerifierReviewInput,
)
from packages.common_models.self_improvement_signals import SeverityLevel  # noqa: E402
from workers.intelligence.self_improvement_release_gate import (  # noqa: E402
    ReleaseGateRegistry,
)


def _passing_request(**overrides: object) -> EvaluationGateRequest:
    base: dict[str, object] = {
        "proposal_id": "prop-retrieval-01",
        "workspace_id": "ws-self-dev-01",
        "candidate_commit_sha": "abc1234def5678",
        "rollback_ref": "main@e983049",
        "risk_level": SeverityLevel.MEDIUM,
        "benchmark": BenchmarkComparisonInput(
            target_metric=MetricTarget(
                metric_name="retrieval_precision_at_5",
                baseline_value=0.72,
                target_value=0.80,
                unit="ratio",
                direction="increase",
                minimum_improvement_delta=0.05,
                measurement_source="engineering_benchmark",
            ),
            candidate_target_value=0.82,
            guardrails=[
                GuardrailMetricCheck(
                    metric_name="task_completion_rate",
                    baseline_value=0.92,
                    candidate_value=0.92,
                    direction="increase",
                    max_regression_tolerance=0.01,
                ),
                GuardrailMetricCheck(
                    metric_name="false_positive_rate",
                    baseline_value=0.04,
                    candidate_value=0.035,
                    direction="decrease",
                    max_regression_tolerance=0.005,
                ),
            ],
        ),
        "regression_suite": RegressionSuiteInput(
            suite_name="envior-full-regression",
            total_tests=120,
            passed_tests=120,
            failed_tests=0,
            affected_subsystems=["context_pack", "retrieval"],
        ),
        "security_verifier_review": SecurityAndVerifierReviewInput(
            touches_verifier=False,
            touched_files=["workers/intelligence/context_pack_builder.py"],
            security_scan_passed=True,
            critical_vulnerabilities=0,
            high_vulnerabilities=0,
            verifier_review_passed=True,
        ),
        "performance_cost": PerformanceCostComparisonInput(
            baseline_p95_latency_ms=420.0,
            candidate_p95_latency_ms=405.0,
            baseline_cost_per_task_usd=0.08,
            candidate_cost_per_task_usd=0.078,
            max_latency_regression_pct=10.0,
            max_cost_regression_pct=10.0,
        ),
        "require_human_approval": True,
    }
    base.update(overrides)
    return EvaluationGateRequest(**base)  # type: ignore[arg-type]


@pytest.fixture(autouse=True)
def _clean_registry() -> None:
    reset_release_gate_registry()


def test_l3_capabilities_reused() -> None:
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
    assert expected.issubset(set(P8_04_REUSED_L3_CAPABILITIES))


def test_candidate_improves_target_and_awaits_human_approval() -> None:
    registry = ReleaseGateRegistry()
    report = registry.evaluate_and_store(_passing_request())

    assert report.verdict == PromotionVerdict.NEEDS_REVIEW
    assert report.gate_status == GateStatus.PENDING_APPROVAL
    assert report.benchmark_result.passed is True
    assert report.benchmark_result.observed_delta == pytest.approx(0.10)
    assert report.regression_result.passed is True
    assert report.security_verifier_result.passed is True
    assert report.performance_cost_result.passed is True
    assert report.human_approval.status == ApprovalStatus.PENDING_REVIEW
    assert report.rollout_plan is None
    assert report.learning_record_id is None


def test_target_metric_no_improvement_rejected_and_retained_as_learning_record() -> None:
    registry = ReleaseGateRegistry()
    req = _passing_request()
    req.benchmark.candidate_target_value = 0.71  # worse than baseline 0.72

    report = registry.evaluate_and_store(req)
    assert report.verdict == PromotionVerdict.BLOCKED
    assert report.gate_status == GateStatus.FAILED
    assert report.benchmark_result.passed is False
    assert report.learning_record_id is not None

    records = registry.list_learning_records()
    assert len(records) == 1
    assert records[0].record_id == report.learning_record_id
    assert records[0].outcome == "rejected_candidate"
    assert "benchmark_comparison" in records[0].failure_categories


def test_guardrail_violation_blocks_candidate_even_when_target_improves() -> None:
    registry = ReleaseGateRegistry()
    req = _passing_request()
    req.benchmark.guardrails[0].candidate_value = 0.85  # regressed by 0.07 > 0.01

    report = registry.evaluate_and_store(req)
    assert report.verdict == PromotionVerdict.BLOCKED
    assert report.benchmark_result.target_improved is True
    assert report.benchmark_result.passed is False
    assert len(report.benchmark_result.guardrail_violations) == 1
    assert report.learning_record_id is not None


def test_regression_suite_failure_blocks_and_retains_learning_record() -> None:
    registry = ReleaseGateRegistry()
    req = _passing_request(
        regression_suite=RegressionSuiteInput(
            suite_name="envior-full-regression",
            total_tests=120,
            passed_tests=118,
            failed_tests=2,
        )
    )
    report = registry.evaluate_and_store(req)
    assert report.verdict == PromotionVerdict.BLOCKED
    assert report.regression_result.passed is False
    assert report.learning_record_id is not None


def test_verifier_changes_require_independent_adversarial_review() -> None:
    registry = ReleaseGateRegistry()

    # Case 1: touches verifier file without adversarial review -> blocked
    req_missing = _passing_request(
        security_verifier_review=SecurityAndVerifierReviewInput(
            touches_verifier=False,
            touched_files=["workers/intelligence/self_improvement_release_gate.py"],
            security_scan_passed=True,
            verifier_review_passed=True,
            adversarial_review_completed=False,
        )
    )
    report_missing = registry.evaluate_and_store(req_missing)
    assert report_missing.verdict == PromotionVerdict.BLOCKED
    assert report_missing.security_verifier_result.touches_verifier is True
    assert report_missing.security_verifier_result.independent_adversarial_review_required is True
    assert report_missing.security_verifier_result.independent_adversarial_review_satisfied is False
    assert report_missing.learning_record_id is not None

    # Case 2: self-review (same author and reviewer) -> blocked
    req_same = _passing_request(
        security_verifier_review=SecurityAndVerifierReviewInput(
            touches_verifier=True,
            security_scan_passed=True,
            verifier_review_passed=True,
            adversarial_review_completed=True,
            author_agent_id="agent-alpha",
            adversarial_reviewer_id="agent-alpha",
        )
    )
    report_same = registry.evaluate_and_store(req_same)
    assert report_same.verdict == PromotionVerdict.BLOCKED
    assert report_same.security_verifier_result.independent_adversarial_review_satisfied is False

    # Case 3: independent adversarial reviewer with zero findings -> passes security/verifier
    # and forces human approval even if require_human_approval=False
    req_indep = _passing_request(
        require_human_approval=False,
        security_verifier_review=SecurityAndVerifierReviewInput(
            touches_verifier=True,
            security_scan_passed=True,
            verifier_review_passed=True,
            adversarial_review_completed=True,
            author_agent_id="agent-alpha",
            adversarial_reviewer_id="red-team-verifier-01",
            adversarial_findings=[],
        ),
    )
    report_indep = registry.evaluate_and_store(req_indep)
    assert report_indep.security_verifier_result.passed is True
    assert report_indep.security_verifier_result.independent_adversarial_review_satisfied is True
    assert report_indep.verdict == PromotionVerdict.NEEDS_REVIEW
    assert report_indep.human_approval.required is True


def test_performance_and_cost_regression_blocks_candidate() -> None:
    registry = ReleaseGateRegistry()
    req = _passing_request(
        performance_cost=PerformanceCostComparisonInput(
            baseline_p95_latency_ms=400.0,
            candidate_p95_latency_ms=520.0,  # +30% > 10% budget
            baseline_cost_per_task_usd=0.10,
            candidate_cost_per_task_usd=0.13,  # +30% > 10% budget
            max_latency_regression_pct=10.0,
            max_cost_regression_pct=10.0,
        )
    )
    report = registry.evaluate_and_store(req)
    assert report.verdict == PromotionVerdict.BLOCKED
    assert report.performance_cost_result.passed is False
    assert report.performance_cost_result.latency_within_budget is False
    assert report.performance_cost_result.cost_within_budget is False
    assert report.learning_record_id is not None


def test_gradual_rollout_and_reversible_rollback() -> None:
    registry = ReleaseGateRegistry()
    report = registry.evaluate_and_store(_passing_request())

    # Cannot advance before human approval
    with pytest.raises(ValueError, match="not approved"):
        registry.advance_rollout(report.evaluation_id, RolloutAdvanceRequest())

    # Approve -> initializes gradual rollout plan
    approved = registry.record_human_approval(
        report.evaluation_id,
        HumanApprovalDecisionRequest(
            reviewer_id="lead-engineer",
            approved=True,
            decision_note="Verified metrics and diffs; cleared for staged rollout.",
        ),
    )
    assert approved.verdict == PromotionVerdict.APPROVED
    assert approved.rollout_plan is not None
    assert approved.rollout_plan.current_stage == RolloutStage.NOT_STARTED
    assert approved.rollout_plan.reversible is True

    # Advance through SHADOW -> CANARY_10 -> CANARY_50 -> FULL_PRODUCTION
    expected_stages = [
        (RolloutStage.SHADOW, 0, RolloutStatus.IN_PROGRESS),
        (RolloutStage.CANARY_10, 10, RolloutStatus.IN_PROGRESS),
        (RolloutStage.CANARY_50, 50, RolloutStatus.IN_PROGRESS),
        (RolloutStage.FULL_PRODUCTION, 100, RolloutStatus.COMPLETED),
    ]
    for stage, traffic, status_val in expected_stages:
        updated = registry.advance_rollout(
            report.evaluation_id,
            RolloutAdvanceRequest(actor="release-bot", guardrail_healthy=True),
        )
        assert updated.rollout_plan is not None
        assert updated.rollout_plan.current_stage == stage
        assert updated.rollout_plan.current_traffic_percent == traffic
        assert updated.rollout_plan.status == status_val

    # Reversible rollback from FULL_PRODUCTION back to rollback_ref
    rolled_back = registry.rollback_release(
        report.evaluation_id,
        RolloutRollbackRequest(
            actor="oncall-sre",
            reason="Late latency spike observed after full rollout.",
        ),
    )
    assert rolled_back.rollout_plan is not None
    assert rolled_back.rollout_plan.current_stage == RolloutStage.ROLLED_BACK
    assert rolled_back.rollout_plan.current_traffic_percent == 0
    assert rolled_back.rollout_plan.status == RolloutStatus.ROLLED_BACK
    assert rolled_back.learning_record_id is not None
    records = registry.list_learning_records()
    assert records[-1].outcome == "rolled_back_release"


def test_auto_rollback_when_guardrail_unhealthy_during_canary() -> None:
    registry = ReleaseGateRegistry()
    report = registry.evaluate_and_store(_passing_request(require_human_approval=False))
    assert report.verdict == PromotionVerdict.APPROVED

    registry.advance_rollout(report.evaluation_id, RolloutAdvanceRequest(guardrail_healthy=True))
    # Unhealthy guardrail during next advance triggers automatic rollback
    after_breach = registry.advance_rollout(
        report.evaluation_id,
        RolloutAdvanceRequest(
            actor="canary-watcher",
            guardrail_healthy=False,
            note="Error rate exceeded 1% threshold.",
        ),
    )
    assert after_breach.rollout_plan is not None
    assert after_breach.rollout_plan.current_stage == RolloutStage.ROLLED_BACK
    assert after_breach.rollout_plan.status == RolloutStatus.ROLLED_BACK
    assert after_breach.learning_record_id is not None


def test_control_plane_api_end_to_end() -> None:
    client = TestClient(app)

    # 1. List L3 capabilities
    cap_resp = client.get("/api/v1/self-improvement/release-gate/capabilities/l3")
    assert cap_resp.status_code == 200
    assert "unleash-client-python-container-blueprint" in cap_resp.json()

    # 2. Evaluate passing candidate
    payload = _passing_request().model_dump(mode="json")
    eval_resp = client.post("/api/v1/self-improvement/release-gate/evaluate", json=payload)
    assert eval_resp.status_code == 201
    eval_data = eval_resp.json()
    eval_id = eval_data["evaluation_id"]
    assert eval_data["verdict"] == "needs_review"

    # 3. Attempting rollout advance before approval returns 409
    pre_advance = client.post(
        f"/api/v1/self-improvement/release-gate/evaluations/{eval_id}/rollout/advance",
        json={"actor": "ops", "guardrail_healthy": True},
    )
    assert pre_advance.status_code == 409

    # 4. Human approval
    approve_resp = client.post(
        f"/api/v1/self-improvement/release-gate/evaluations/{eval_id}/approval",
        json={
            "reviewer_id": "staff-eng",
            "approved": True,
            "decision_note": "Approved for staged rollout.",
        },
    )
    assert approve_resp.status_code == 200
    assert approve_resp.json()["verdict"] == "approved"

    # 5. Advance to SHADOW, then CANARY_10, then rollback
    adv1 = client.post(
        f"/api/v1/self-improvement/release-gate/evaluations/{eval_id}/rollout/advance",
        json={"actor": "ops", "guardrail_healthy": True},
    )
    assert adv1.status_code == 200
    assert adv1.json()["rollout_plan"]["current_stage"] == "shadow"

    adv2 = client.post(
        f"/api/v1/self-improvement/release-gate/evaluations/{eval_id}/rollout/advance",
        json={"actor": "ops", "guardrail_healthy": True},
    )
    assert adv2.status_code == 200
    assert adv2.json()["rollout_plan"]["current_stage"] == "canary_10"
    assert adv2.json()["rollout_plan"]["current_traffic_percent"] == 10

    rb = client.post(
        f"/api/v1/self-improvement/release-gate/evaluations/{eval_id}/rollout/rollback",
        json={"actor": "ops", "reason": "Canary regression drill"},
    )
    assert rb.status_code == 200
    assert rb.json()["rollout_plan"]["current_stage"] == "rolled_back"

    # 6. Learning records endpoint contains the rollback record
    lr_resp = client.get("/api/v1/self-improvement/release-gate/learning-records")
    assert lr_resp.status_code == 200
    assert len(lr_resp.json()) == 1
    assert lr_resp.json()[0]["outcome"] == "rolled_back_release"

    # 7. Evaluations list and get
    list_resp = client.get("/api/v1/self-improvement/release-gate/evaluations")
    assert list_resp.status_code == 200
    assert any(item["evaluation_id"] == eval_id for item in list_resp.json())

    get_resp = client.get(f"/api/v1/self-improvement/release-gate/evaluations/{eval_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["evaluation_id"] == eval_id
