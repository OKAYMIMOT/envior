"""Unit and live API tests for LM-12 — Evidence-Based Routing and Learning."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.common_models.evidence_routing_learning import (
    BenchmarkSnapshot,
    ExperimentStage,
    RoutingChangeType,
    TaskEvaluationRecord,
)
from workers.intelligence.evidence_routing_learning import (
    EvidenceRoutingLearningService,
)

_CONTROL_PLANE_DIR = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
if _CONTROL_PLANE_DIR not in sys.path:
    sys.path.insert(0, _CONTROL_PLANE_DIR)

from app.evidence_routing_learning_routes import (  # noqa: E402
    router as routing_learning_router,
)
from app.evidence_routing_learning_routes import (  # noqa: E402
    set_routing_learning_service,
)


def _make_record(
    task_id: str,
    profile_id: str = "coding",
    model_id: str = "qwen2.5-coder:14b",
    task_category: str = "backend_api",
    score: float = 0.90,
    tests_passed: bool = True,
    evaluator_id: str | None = "verifier-independent-1",
    failure_category: str | None = None,
    final_outcome: str = "completed",
) -> TaskEvaluationRecord:
    return TaskEvaluationRecord(
        task_id=task_id,
        task_category=task_category,
        profile_id=profile_id,
        model_id=model_id,
        routing_reason="qualified_primary",
        tests_passed=tests_passed,
        independent_eval_score=score,
        independent_evaluator_id=evaluator_id,
        latency_ms=420.0,
        memory_mb=4096.0,
        failure_category=failure_category,
        final_outcome=final_outcome,
    )


def test_one_successful_task_cannot_automatically_qualify_model() -> None:
    svc = EvidenceRoutingLearningService(min_samples_for_qualification=3)
    svc.record_evaluation(
        _make_record("t1", model_id="qwen2.5-coder:32b", score=0.99, tests_passed=True)
    )
    summaries = svc.summarize_performance(profile_id="coding")
    assert len(summaries) == 1
    assert summaries[0].sample_count == 1
    assert summaries[0].qualified_for_promotion is False

    # Also blocked at canary stage with only 1 sample
    exp = svc.propose_experiment(
        change_type=RoutingChangeType.PROFILE_REASSIGNMENT,
        profile_id="coding",
        task_category="backend_api",
        description="Single-sample candidate",
        candidate_patch={"profile_primary_models": {"coding": "qwen2.5-coder:32b"}},
    )
    evaluated = svc.evaluate_canary(
        exp.experiment_id,
        baseline=BenchmarkSnapshot(sample_count=5, avg_eval_score=0.80, test_pass_rate=0.80),
        canary=BenchmarkSnapshot(sample_count=1, avg_eval_score=0.99, test_pass_rate=1.0),
    )
    assert evaluated.stage == ExperimentStage.CANARY_FAILED
    assert evaluated.canary_result is not None
    assert evaluated.canary_result.passed is False
    assert any(
        "one successful task" in r.lower() for r in evaluated.canary_result.regression_reasons
    )


def test_auto_fine_tuning_is_prohibited() -> None:
    svc = EvidenceRoutingLearningService()
    with pytest.raises(ValueError, match="fine-tuning is prohibited"):
        svc.propose_experiment(
            change_type=RoutingChangeType.AUTO_FINE_TUNE,
            profile_id="coding",
            task_category="backend_api",
            description="Attempt auto fine-tune",
            candidate_patch={"dataset": "logs"},
        )

    with pytest.raises(ValueError, match="forbidden fine-tuning"):
        svc.propose_experiment(
            change_type=RoutingChangeType.PROMPT_CONTRACT_UPDATE,
            profile_id="coding",
            task_category="backend_api",
            description="Sneak fine-tune key",
            candidate_patch={"lora_train": True},
        )


def test_recommendations_identify_better_qualified_specialist() -> None:
    svc = EvidenceRoutingLearningService(min_samples_for_qualification=3)
    # Current primary (qwen2.5-coder:14b) underperforming on backend_api
    for i in range(3):
        svc.record_evaluation(
            _make_record(
                f"base-{i}",
                model_id="qwen2.5-coder:14b",
                score=0.68,
                tests_passed=False,
                failure_category="test_failure",
                final_outcome="failed",
            )
        )
    # Alternative model independently evaluated and qualified
    for i in range(3):
        svc.record_evaluation(
            _make_record(
                f"alt-{i}",
                model_id="qwen2.5-coder:32b",
                score=0.92,
                tests_passed=True,
            )
        )

    recs = svc.generate_recommendations()
    assert len(recs) == 1
    assert recs[0].change_type == RoutingChangeType.PROFILE_REASSIGNMENT
    assert recs[0].current_model_id == "qwen2.5-coder:14b"
    assert recs[0].recommended_model_id == "qwen2.5-coder:32b"
    assert recs[0].expected_score_delta > 0.20
    assert len(recs[0].supporting_record_ids) == 6


def test_regression_detected_blocks_promotion() -> None:
    svc = EvidenceRoutingLearningService(min_samples_for_qualification=3)
    exp = svc.propose_experiment(
        change_type=RoutingChangeType.ROUTING_WEIGHT_ADJUSTMENT,
        profile_id="review",
        task_category="security_review",
        description="Increase latency weight aggressively",
        candidate_patch={"routing_weights": {"quality": 0.20, "latency": 0.60}},
    )
    evaluated = svc.evaluate_canary(
        exp.experiment_id,
        baseline=BenchmarkSnapshot(
            sample_count=10, avg_eval_score=0.88, test_pass_rate=0.90, failure_rate=0.05
        ),
        canary=BenchmarkSnapshot(
            sample_count=10, avg_eval_score=0.79, test_pass_rate=0.80, failure_rate=0.18
        ),
    )
    assert evaluated.stage == ExperimentStage.CANARY_FAILED
    assert evaluated.canary_result is not None
    assert evaluated.canary_result.regression_detected is True
    assert evaluated.canary_result.passed is False

    with pytest.raises(ValueError, match="cannot be promoted"):
        svc.promote_experiment(exp.experiment_id)
    assert svc.active_policy.version == 1


def test_canary_promotion_retains_baseline_and_rollback_restores_policy() -> None:
    svc = EvidenceRoutingLearningService(min_samples_for_qualification=3)
    original_model = svc.active_policy.profile_primary_models["coding"]
    assert original_model == "qwen2.5-coder:14b"

    exp = svc.propose_experiment(
        change_type=RoutingChangeType.PROFILE_REASSIGNMENT,
        profile_id="coding",
        task_category="backend_api",
        description="Promote qwen2.5-coder:32b for coding",
        candidate_patch={"profile_primary_models": {"coding": "qwen2.5-coder:32b"}},
    )
    svc.evaluate_canary(
        exp.experiment_id,
        baseline=BenchmarkSnapshot(
            sample_count=5, avg_eval_score=0.82, test_pass_rate=0.80, failure_rate=0.10
        ),
        canary=BenchmarkSnapshot(
            sample_count=5, avg_eval_score=0.93, test_pass_rate=0.95, failure_rate=0.02
        ),
    )

    promoted_exp, new_policy = svc.promote_experiment(exp.experiment_id)
    assert promoted_exp.stage == ExperimentStage.PROMOTED
    assert new_policy.version == 2
    assert new_policy.profile_primary_models["coding"] == "qwen2.5-coder:32b"
    # Baseline v1 is retained immutably
    v1 = svc.get_policy_version(1)
    assert v1 is not None
    assert v1.profile_primary_models["coding"] == "qwen2.5-coder:14b"

    # Rollback restores previous policy
    rb_exp, restored_policy = svc.rollback_experiment(
        exp.experiment_id, reason="Post-promotion memory spike"
    )
    assert rb_exp.stage == ExperimentStage.ROLLED_BACK
    assert restored_policy.version == 3
    assert restored_policy.profile_primary_models["coding"] == "qwen2.5-coder:14b"
    assert svc.active_policy.profile_primary_models["coding"] == "qwen2.5-coder:14b"
    assert len(svc.list_policy_versions()) == 3


def test_live_control_plane_routes_end_to_end() -> None:
    fresh_service = EvidenceRoutingLearningService(min_samples_for_qualification=3)
    set_routing_learning_service(fresh_service)

    app = FastAPI()
    app.include_router(routing_learning_router)
    client = TestClient(app)

    # Record evaluations
    for i in range(3):
        resp = client.post(
            "/api/v1/routing-learning/evaluations",
            json={
                "task_id": f"api-t-{i}",
                "task_category": "backend_api",
                "profile_id": "coding",
                "model_id": "qwen2.5-coder:14b",
                "tests_passed": True,
                "independent_eval_score": 0.85,
                "independent_evaluator_id": "verifier-1",
            },
        )
        assert resp.status_code == 200

    perf_resp = client.get("/api/v1/routing-learning/performance?profile_id=coding")
    assert perf_resp.status_code == 200
    assert len(perf_resp.json()) == 1
    assert perf_resp.json()[0]["qualified_for_promotion"] is True

    # Auto fine-tune rejected with 400
    bad_exp = client.post(
        "/api/v1/routing-learning/experiments",
        json={
            "change_type": "auto_fine_tune",
            "profile_id": "coding",
            "task_category": "backend_api",
            "description": "Disallowed",
            "candidate_patch": {},
        },
    )
    assert bad_exp.status_code == 400

    # Propose -> Canary -> Promote -> Rollback via HTTP
    exp_resp = client.post(
        "/api/v1/routing-learning/experiments",
        json={
            "change_type": "routing_weight_adjustment",
            "profile_id": "coding",
            "task_category": "backend_api",
            "description": "Favor quality",
            "candidate_patch": {"routing_weights": {"quality": 0.65}},
        },
    )
    assert exp_resp.status_code == 200
    exp_id = exp_resp.json()["experiment_id"]

    canary_resp = client.post(
        f"/api/v1/routing-learning/experiments/{exp_id}/canary",
        json={
            "baseline": {"sample_count": 4, "avg_eval_score": 0.80, "test_pass_rate": 0.80},
            "canary": {"sample_count": 4, "avg_eval_score": 0.91, "test_pass_rate": 0.95},
        },
    )
    assert canary_resp.status_code == 200
    assert canary_resp.json()["stage"] == "canary_passed"

    promote_resp = client.post(f"/api/v1/routing-learning/experiments/{exp_id}/promote")
    assert promote_resp.status_code == 200
    assert promote_resp.json()["active_policy"]["routing_weights"]["quality"] == 0.65

    rb_resp = client.post(
        f"/api/v1/routing-learning/experiments/{exp_id}/rollback",
        json={"reason": "Verify rollback"},
    )
    assert rb_resp.status_code == 200
    assert rb_resp.json()["active_policy"]["routing_weights"]["quality"] == 0.50
