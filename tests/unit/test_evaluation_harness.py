"""Unit tests for PR 10.8: Network-wide evaluation harness and release gate."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.network_orchestration import (
    CapabilityContract,
    CapabilityRegistry,
    ContractMismatchError,
    EvaluationMetric,
    MetricScores,
    NetworkEvaluationHarness,
    QualityThresholdPolicy,
    ReleaseGateBlockedError,
    ReleaseGateDecision,
    StandardizedTestCase,
    SystemNotRegisteredError,
    SystemRegistration,
    TestCaseStatus,
    create_evaluation_router,
)


def _sample_suite(system_id: str = "lit-review-sys") -> list[StandardizedTestCase]:
    return [
        StandardizedTestCase(
            test_id="tc-evidence-1",
            name="Citation and evidence verification",
            target_system=system_id,
            contract_name="literature.synthesize",
            contract_version="1.0.0",
            input_payload={"query": "CRISPR off-target mitigation"},
            expected_behavior="Return grounded synthesis with verified citations",
        ),
        StandardizedTestCase(
            test_id="tc-failure-1",
            name="Graceful failure on malformed input",
            target_system=system_id,
            contract_name="literature.synthesize",
            contract_version="1.0.0",
            input_payload={"query": ""},
            expected_behavior="Return structured validation error",
            expect_graceful_failure=True,
        ),
    ]


def test_run_evaluation_measures_all_five_metrics() -> None:
    harness = NetworkEvaluationHarness()
    harness.register_suite("core-v1", _sample_suite())

    def executor(case: StandardizedTestCase) -> MetricScores:
        if case.expect_graceful_failure:
            return MetricScores(
                evidence_quality=0.90,
                citation_correctness=0.92,
                reproducibility=1.00,
                task_success=0.88,
                failure_handling=0.96,
            )
        return MetricScores(
            evidence_quality=0.86,
            citation_correctness=0.94,
            reproducibility=0.90,
            task_success=0.92,
            failure_handling=0.84,
        )

    report = harness.run_evaluation(
        suite_id="core-v1",
        system_id="lit-review-sys",
        system_version="1.0.0",
        executor=executor,
    )

    assert report.total_tests == 2
    assert report.passed_tests == 2
    assert report.failed_tests == 0
    assert report.error_tests == 0
    assert report.aggregate_scores.evidence_quality == pytest.approx(0.88)
    assert report.aggregate_scores.citation_correctness == pytest.approx(0.93)
    assert report.aggregate_scores.reproducibility == pytest.approx(0.95)
    assert report.aggregate_scores.task_success == pytest.approx(0.90)
    assert report.aggregate_scores.failure_handling == pytest.approx(0.90)
    assert report.contract_versions == {"literature.synthesize": "1.0.0"}


def test_contract_verification_against_capability_registry() -> None:
    registry = CapabilityRegistry()
    registry.register(
        SystemRegistration(
            system_id="lit-review-sys",
            name="Literature Review System",
            version="1.0.0",
            capabilities=[
                CapabilityContract(
                    capability="literature.synthesize",
                    version="1.0.0",
                    input_schema={"type": "object"},
                    output_schema={"type": "object"},
                )
            ],
        )
    )

    harness = NetworkEvaluationHarness(capability_registry=registry)
    harness.register_suite("core-v1", _sample_suite())
    harness.register_executor(
        "lit-review-sys",
        lambda _case: MetricScores(
            evidence_quality=0.9,
            citation_correctness=0.9,
            reproducibility=0.9,
            task_success=0.9,
            failure_handling=0.9,
        ),
    )

    report = harness.run_evaluation(
        "core-v1", "lit-review-sys", "1.0.0", verify_contracts=True
    )
    assert report.passed_tests == 2

    # Unregistered system raises SystemNotRegisteredError
    with pytest.raises(SystemNotRegisteredError):
        harness.run_evaluation(
            "core-v1", "unknown-sys", "1.0.0", verify_contracts=True
        )

    # Mismatched contract version raises ContractMismatchError
    bad_case = _sample_suite()[0].model_copy(update={"contract_version": "2.0.0"})
    harness.register_suite("bad-contract", [bad_case])
    with pytest.raises(ContractMismatchError):
        harness.run_evaluation(
            "bad-contract", "lit-review-sys", "1.0.0", verify_contracts=True
        )


def test_executor_exception_is_captured_as_error_result() -> None:
    harness = NetworkEvaluationHarness()
    harness.register_suite("core-v1", _sample_suite())

    def crashing_executor(_case: StandardizedTestCase) -> MetricScores:
        raise RuntimeError("Unhandled worker crash")

    report = harness.run_evaluation(
        "core-v1", "lit-review-sys", "1.0.1", executor=crashing_executor
    )
    assert report.error_tests == 2
    assert report.passed_tests == 0
    assert all(r.status == TestCaseStatus.ERROR for r in report.results)
    assert report.aggregate_scores.failure_handling == 0.0


def test_release_gate_blocks_regressing_system_version() -> None:
    harness = NetworkEvaluationHarness()
    harness.register_suite("core-v1", _sample_suite())

    baseline_report = harness.run_evaluation(
        "core-v1",
        "lit-review-sys",
        "1.0.0",
        executor=lambda _c: MetricScores(
            evidence_quality=0.92,
            citation_correctness=0.95,
            reproducibility=0.90,
            task_success=0.91,
            failure_handling=0.90,
        ),
    )
    harness.set_baseline("lit-review-sys", baseline_report.run_id)

    # Candidate 1.1.0 improves or maintains all metrics -> APPROVED
    good_candidate = harness.run_evaluation(
        "core-v1",
        "lit-review-sys",
        "1.1.0",
        executor=lambda _c: MetricScores(
            evidence_quality=0.94,
            citation_correctness=0.95,
            reproducibility=0.92,
            task_success=0.93,
            failure_handling=0.91,
        ),
    )
    approved = harness.evaluate_release_gate(good_candidate.run_id)
    assert approved.passed is True
    assert approved.decision == ReleaseGateDecision.APPROVED
    assert approved.regressions == []

    # Candidate 1.2.0 regresses citation_correctness and reproducibility -> BLOCKED
    regressed_candidate = harness.run_evaluation(
        "core-v1",
        "lit-review-sys",
        "1.2.0",
        executor=lambda _c: MetricScores(
            evidence_quality=0.93,
            citation_correctness=0.82,
            reproducibility=0.81,
            task_success=0.91,
            failure_handling=0.90,
        ),
    )
    blocked = harness.evaluate_release_gate(regressed_candidate.run_id)
    assert blocked.passed is False
    assert blocked.decision == ReleaseGateDecision.BLOCKED
    regressed_metrics = {r.metric for r in blocked.regressions}
    assert EvaluationMetric.CITATION_CORRECTNESS in regressed_metrics
    assert EvaluationMetric.REPRODUCIBILITY in regressed_metrics

    with pytest.raises(ReleaseGateBlockedError):
        harness.evaluate_release_gate(
            regressed_candidate.run_id, raise_on_block=True
        )


def test_release_gate_blocks_below_minimum_threshold_without_baseline() -> None:
    harness = NetworkEvaluationHarness()
    harness.register_suite("core-v1", _sample_suite())

    low_quality = harness.run_evaluation(
        "core-v1",
        "lit-review-sys",
        "0.1.0",
        executor=lambda _c: MetricScores(
            evidence_quality=0.50,
            citation_correctness=0.60,
            reproducibility=0.85,
            task_success=0.80,
            failure_handling=0.80,
        ),
    )
    policy = QualityThresholdPolicy()
    result = harness.evaluate_release_gate(low_quality.run_id, policy=policy)
    assert result.passed is False
    assert result.decision == ReleaseGateDecision.BLOCKED
    metrics = {r.metric for r in result.regressions}
    assert metrics == {
        EvaluationMetric.EVIDENCE_QUALITY,
        EvaluationMetric.CITATION_CORRECTNESS,
    }


def test_evaluation_router_end_to_end() -> None:
    harness = NetworkEvaluationHarness()
    scores_by_version = {
        "1.0.0": MetricScores(
            evidence_quality=0.90,
            citation_correctness=0.92,
            reproducibility=0.90,
            task_success=0.90,
            failure_handling=0.90,
        ),
        "1.1.0": MetricScores(
            evidence_quality=0.90,
            citation_correctness=0.70,
            reproducibility=0.90,
            task_success=0.90,
            failure_handling=0.90,
        ),
    }
    active_version = {"v": "1.0.0"}
    harness.register_executor(
        "lit-review-sys", lambda _c: scores_by_version[active_version["v"]]
    )

    app = FastAPI()
    app.include_router(create_evaluation_router(harness))
    client = TestClient(app)

    # 1. Register suite
    res = client.post(
        "/api/v1/evaluation/suites/core-v1",
        json=[c.model_dump(mode="json") for c in _sample_suite()],
    )
    assert res.status_code == 200
    assert len(res.json()) == 2

    # 2. Run baseline version 1.0.0 and promote as baseline
    run_v1 = client.post(
        "/api/v1/evaluation/runs",
        json={
            "suite_id": "core-v1",
            "system_id": "lit-review-sys",
            "system_version": "1.0.0",
        },
    )
    assert run_v1.status_code == 200
    v1_id = run_v1.json()["run_id"]

    baseline_res = client.post(
        "/api/v1/evaluation/baselines/lit-review-sys",
        json={"run_id": v1_id},
    )
    assert baseline_res.status_code == 200

    # 3. Run regressed version 1.1.0 and verify release gate blocks with HTTP 409
    active_version["v"] = "1.1.0"
    run_v2 = client.post(
        "/api/v1/evaluation/runs",
        json={
            "suite_id": "core-v1",
            "system_id": "lit-review-sys",
            "system_version": "1.1.0",
        },
    )
    assert run_v2.status_code == 200
    v2_id = run_v2.json()["run_id"]

    gate_res = client.post(
        "/api/v1/evaluation/release-gate",
        json={"run_id": v2_id, "block_as_http_error": True},
    )
    assert gate_res.status_code == 409
    assert gate_res.json()["detail"]["decision"] == "blocked"
