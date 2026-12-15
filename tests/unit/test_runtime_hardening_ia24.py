"""Unit tests for PR IA-24: Performance, Reliability, and Regression Hardening."""

from __future__ import annotations

from pathlib import Path

from packages.common_models.runtime_hardening import HardeningCategory, HardeningReport
from workers.intelligence.runtime_hardening import RuntimeHardeningSuite


def test_repeated_workflow_and_long_running(tmp_path: Path) -> None:
    suite = RuntimeHardeningSuite(workspace_root=tmp_path)
    repeated = suite.run_repeated_workflow_check(iterations=12)
    assert repeated.passed is True
    assert repeated.category == HardeningCategory.REPEATED_WORKFLOW
    assert repeated.details["completed"] == 12

    long_running = suite.run_long_running_check(cycles=20)
    assert long_running.passed is True
    assert long_running.resource_limit_respected is True
    assert long_running.details["active_sessions"] == 1


def test_model_restart_and_interrupted_inference(tmp_path: Path) -> None:
    suite = RuntimeHardeningSuite(workspace_root=tmp_path)
    restart = suite.run_model_restart_check()
    assert restart.passed is True
    assert restart.recovery_verified is True
    assert restart.error_trace is not None

    interrupted = suite.run_interrupted_inference_check()
    assert interrupted.passed is True
    assert interrupted.recovery_verified is True
    assert interrupted.error_trace is not None
    assert "interrupted" in interrupted.error_trace


def test_task_cancellation_and_workflow_recovery(tmp_path: Path) -> None:
    suite = RuntimeHardeningSuite(workspace_root=tmp_path)
    cancel = suite.run_task_cancellation_check()
    assert cancel.passed is True
    assert cancel.details["token_cancelled"] is True
    assert cancel.details["request_status"] == "cancelled"

    recovery = suite.run_workflow_recovery_check()
    assert recovery.passed is True
    assert recovery.recovery_verified is True
    assert recovery.details["resumed_steps"] == ["execute", "validate"]


def test_resource_exhaustion_and_concurrent_requests(tmp_path: Path) -> None:
    suite = RuntimeHardeningSuite(workspace_root=tmp_path)
    exhaustion = suite.run_resource_exhaustion_check()
    assert exhaustion.passed is True
    assert exhaustion.resource_limit_respected is True
    assert exhaustion.error_trace is not None

    concurrent = suite.run_concurrent_requests_check(concurrency=8)
    assert concurrent.passed is True
    assert concurrent.details["successes"] == 8


def test_provider_unavailability_and_corrupted_output(tmp_path: Path) -> None:
    suite = RuntimeHardeningSuite(workspace_root=tmp_path)
    fallback = suite.run_provider_unavailability_check()
    assert fallback.passed is True
    assert fallback.details["selected_fallback"] == "qwen2.5:7b"

    corrupted = suite.run_corrupted_output_check()
    assert corrupted.passed is True
    assert corrupted.error_trace is not None
    assert "JSONDecodeError" in corrupted.error_trace


def test_permission_violation_and_memory_regression(tmp_path: Path) -> None:
    suite = RuntimeHardeningSuite(workspace_root=tmp_path)
    perm = suite.run_permission_violation_check()
    assert perm.passed is True
    assert perm.details["workspace_blocked"] is True
    assert perm.details["memory_blocked"] is True

    mem = suite.run_memory_regression_check()
    assert mem.passed is True
    assert mem.details["verified_returned"] == 1


def test_benchmarks_and_full_hardening_report(tmp_path: Path) -> None:
    suite = RuntimeHardeningSuite(workspace_root=tmp_path)
    report = suite.run_full_suite()
    assert isinstance(report, HardeningReport)
    assert report.overall_passed is True
    assert report.critical_regressions == 0
    assert len(report.scenarios) == 12
    assert len(report.benchmarks) == 3
    assert len(report.baselines) == 3
    assert len(report.limitations) >= 2
    assert all(b.within_target for b in report.baselines)

    # Verify JSON round-trip serialization
    dumped = report.model_dump_json()
    restored = HardeningReport.model_validate_json(dumped)
    assert restored.run_id == report.run_id
    assert restored.overall_passed is True
