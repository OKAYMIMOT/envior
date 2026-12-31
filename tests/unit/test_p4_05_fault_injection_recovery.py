"""Unit and API tests for P4-05 Reliability, Fault Injection, and Recovery."""

from __future__ import annotations

import errno
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from packages.common_models.fault_injection import (
    ALL_FAULT_SCENARIOS,
    MAX_SAFE_DISK_QUOTA_BYTES,
    ExecutionEnvironmentTier,
    FaultInjectionPlan,
    FaultScenarioType,
    IsolationContext,
    RetryPolicy,
)
from workers.testing.fault_injection import (
    L3_VERIFIED_CAPABILITIES,
    BoundedRetryExecutor,
    DurableJobStore,
    FaultInjectionRunner,
    IsolationGuardError,
    SafeQuotaStorage,
    assert_isolated_environment,
    to_independent_gate_evidence,
)

# Ensure apps/control-plane is importable for TestClient API tests.
_CP_DIR = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
if _CP_DIR not in sys.path:
    sys.path.insert(0, _CP_DIR)


def _isolated_plan(
    scenarios: list[FaultScenarioType] | None = None,
    max_attempts: int = 3,
) -> FaultInjectionPlan:
    return FaultInjectionPlan(
        project_slug="envior-reliability-poc",
        build_revision="git-sha-p405-test",
        isolation=IsolationContext(
            environment_tier=ExecutionEnvironmentTier.ISOLATED_TEST,
            isolated=True,
            sandbox_id="sandbox-p405-unit",
            max_disk_quota_bytes=8192,
            allow_production_mutation=False,
        ),
        retry_policy=RetryPolicy(
            max_attempts=max_attempts,
            base_backoff_ms=0.5,
            max_backoff_ms=5.0,
            require_idempotency_key=True,
        ),
        scenarios=scenarios if scenarios is not None else list(ALL_FAULT_SCENARIOS),
    )


@pytest.mark.parametrize(
    "scenario", ALL_FAULT_SCENARIOS, ids=[s.value for s in ALL_FAULT_SCENARIOS]
)
def test_each_fault_scenario_passes_with_integrity_and_recovery_metrics(
    scenario: FaultScenarioType,
) -> None:
    """Every P4-05 fault scenario must pass with bounded retries, idempotency, and zero data loss."""
    runner = FaultInjectionRunner()
    report = runner.run(_isolated_plan(scenarios=[scenario]))

    assert report.passed is True
    assert report.scenarios_executed == 1
    assert report.scenarios_passed == 1
    assert report.scenarios_failed == 0
    assert report.silent_data_loss_count == 0
    assert report.all_retries_bounded is True
    assert report.all_idempotent is True
    assert report.all_failed_jobs_visible_and_recoverable is True

    result = report.results[0]
    assert result.scenario == scenario
    assert result.passed is True
    assert result.retry_bounded is True
    assert result.idempotent is True
    assert result.failed_jobs_visible is True
    assert result.failed_jobs_recoverable is True
    assert result.recovery_time_ms >= 0.0
    assert result.data_integrity.silent_data_loss_detected is False
    assert result.data_integrity.integrity_verified is True
    assert result.data_integrity.checksum_before == result.data_integrity.checksum_after
    assert result.data_integrity.persisted_records == result.data_integrity.expected_records


def test_full_nine_scenario_suite_and_gate_evidence() -> None:
    """Full P4-05 suite executes all 9 scenarios, records environment, and emits GateEvidence."""
    runner = FaultInjectionRunner()
    report = runner.run(_isolated_plan())

    assert report.passed is True
    assert report.scenarios_executed == 9
    assert report.scenarios_passed == 9
    assert report.scenarios_failed == 0
    assert report.total_recovery_time_ms >= 0.0
    assert len(report.artifact_sha256) == 64
    assert report.environment["metadata"]["sandbox_id"] == "sandbox-p405-unit"

    expected_l3 = {
        "instructor-container-blueprint",
        "instructor-data-models",
        "instructor-api-subsystem",
        "resend-python-container-blueprint",
        "openai-swarm-data-models",
        "qdrant-client-data-models",
        "unleash-client-python-container-blueprint",
        "stripe-python-api-subsystem",
    }
    assert expected_l3.issubset(set(report.reused_capabilities))
    assert expected_l3.issubset(set(L3_VERIFIED_CAPABILITIES.keys()))

    evidence_map = to_independent_gate_evidence(report)
    assert "reliability_retries_recovery" in evidence_map
    evidence = evidence_map["reliability_retries_recovery"]
    assert evidence.passed is True
    assert "9/9 scenarios passed" in evidence.evidence_summary
    assert "silent_data_loss=0" in evidence.evidence_summary


def test_bounded_retry_and_dlq_visibility_and_recovery() -> None:
    """Retries never exceed max_attempts; exhausted jobs appear in DLQ and recover cleanly."""
    store = DurableJobStore()
    policy = RetryPolicy(max_attempts=4, base_backoff_ms=0.0, max_backoff_ms=0.0)
    executor = BoundedRetryExecutor(policy, store)

    calls = 0
    healthy = False
    payload = {"invoice": "inv-42"}

    def _op(_attempt: int) -> None:
        nonlocal calls
        calls += 1
        if not healthy:
            raise RuntimeError("Injected downstream failure")
        store.commit_idempotent("inv-42", payload)

    ok, attempts, err = executor.execute(
        job_id="job-bounded-1",
        idempotency_key="inv-42",
        scenario=FaultScenarioType.DATABASE_UNAVAILABLE,
        payload=payload,
        operation=_op,
    )
    assert ok is False
    assert attempts == 4
    assert calls == 4
    assert err is not None and "Injected downstream failure" in err

    dlq_jobs = store.list_failed_jobs()
    assert len(dlq_jobs) == 1
    assert dlq_jobs[0].job_id == "job-bounded-1"
    assert dlq_jobs[0].visible_in_dlq is True
    assert dlq_jobs[0].recoverable is True
    assert dlq_jobs[0].status == "dead_letter"

    healthy = True
    rec_ok, rec_attempts, rec_err = executor.recover_failed_job(
        job_id="job-bounded-1",
        operation=_op,
    )
    assert rec_ok is True
    assert rec_attempts == 1
    assert rec_err is None
    assert store.dlq["job-bounded-1"].status == "recovered"
    assert store.dlq["job-bounded-1"].recovered_at is not None

    # Idempotency check on duplicate replay.
    assert store.commit_idempotent("inv-42", payload) is False
    assert store.duplicate_writes_prevented == 1
    assert len(store.committed_records) == 1


def test_missing_idempotency_key_rejected() -> None:
    """BoundedRetryExecutor rejects blank idempotency keys when required."""
    store = DurableJobStore()
    executor = BoundedRetryExecutor(RetryPolicy(require_idempotency_key=True), store)
    with pytest.raises(ValueError, match="Idempotency key is required"):
        executor.execute(
            job_id="job-no-key",
            idempotency_key="   ",
            scenario=FaultScenarioType.DUPLICATE_EVENT_DELIVERY,
            payload={},
            operation=lambda _a: None,
        )


@pytest.mark.parametrize(
    "bad_ctx",
    [
        IsolationContext(
            environment_tier=ExecutionEnvironmentTier.PRODUCTION,
            isolated=True,
            sandbox_id="prod-1",
        ),
        IsolationContext(
            environment_tier=ExecutionEnvironmentTier.STAGING,
            isolated=True,
            sandbox_id="stage-1",
        ),
        IsolationContext(
            environment_tier=ExecutionEnvironmentTier.ISOLATED_TEST,
            isolated=False,
            sandbox_id="not-isolated",
        ),
        IsolationContext(
            environment_tier=ExecutionEnvironmentTier.SANDBOX,
            isolated=True,
            sandbox_id="sb-1",
            allow_production_mutation=True,
        ),
        IsolationContext(
            environment_tier=ExecutionEnvironmentTier.ISOLATED_TEST,
            isolated=True,
            sandbox_id="sb-2",
            max_disk_quota_bytes=MAX_SAFE_DISK_QUOTA_BYTES + 1,
        ),
    ],
)
def test_isolation_guard_blocks_non_isolated_contexts(bad_ctx: IsolationContext) -> None:
    """Fault injection must be strictly blocked outside isolated environments."""
    with pytest.raises(IsolationGuardError):
        assert_isolated_environment(bad_ctx)

    runner = FaultInjectionRunner()
    plan = FaultInjectionPlan(
        project_slug="blocked-project",
        build_revision="rev-blocked",
        isolation=bad_ctx,
        scenarios=[FaultScenarioType.DATABASE_UNAVAILABLE],
    )
    with pytest.raises(IsolationGuardError):
        runner.run(plan)


def test_isolation_guard_blocks_production_host_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Host environment variable ENVIOR_ENV=production must block fault injection."""
    monkeypatch.setenv("ENVIOR_ENV", "production")
    with pytest.raises(IsolationGuardError, match="ENVIOR_ENV='production'"):
        assert_isolated_environment(IsolationContext())


def test_safe_quota_storage_atomic_enospc_and_reclaim(tmp_path: Path) -> None:
    """SafeQuotaStorage raises ENOSPC atomically without leaving partial files, then recovers."""
    storage = SafeQuotaStorage(tmp_path, max_bytes=1024)
    storage.write_atomic("filler.bin", b"a" * 900)

    with pytest.raises(OSError) as exc_info:
        storage.write_atomic("payload.bin", b"b" * 300)
    assert exc_info.value.errno == errno.ENOSPC
    assert not (tmp_path / "payload.bin").exists()

    storage.reclaim("filler.bin")
    written = storage.write_atomic("payload.bin", b"b" * 300)
    assert written.exists()
    assert written.read_bytes() == b"b" * 300


def test_control_plane_fault_injection_api_routes() -> None:
    """FastAPI Control Plane exposes P4-05 routes and enforces 403 on non-isolated plans."""
    from app.fault_injection_routes import reset_fault_injection_registry

    from app.main import app

    reset_fault_injection_registry()
    client = TestClient(app)

    caps_resp = client.get("/api/v1/testing/fault-injection/capabilities/l3")
    assert caps_resp.status_code == 200
    assert "stripe-python-api-subsystem" in caps_resp.json()

    scenarios_resp = client.get("/api/v1/testing/fault-injection/scenarios")
    assert scenarios_resp.status_code == 200
    assert len(scenarios_resp.json()) == 9

    # Non-isolated production request must be rejected with 403 Forbidden.
    blocked_resp = client.post(
        "/api/v1/testing/fault-injection/run",
        json={
            "project_slug": "api-test-blocked",
            "build_revision": "rev-1",
            "isolation": {
                "environment_tier": "production",
                "isolated": False,
                "sandbox_id": "prod",
            },
        },
    )
    assert blocked_resp.status_code == 403
    assert blocked_resp.json()["detail"]["error"] == "isolation_guard_violation"

    # Valid isolated request runs all 9 scenarios and returns 201 Created.
    run_resp = client.post(
        "/api/v1/testing/fault-injection/run",
        json={
            "project_slug": "api-test-isolated",
            "build_revision": "rev-p405-api",
            "isolation": {
                "environment_tier": "sandbox",
                "isolated": True,
                "sandbox_id": "sandbox-api-1",
                "max_disk_quota_bytes": 4096,
            },
        },
    )
    assert run_resp.status_code == 201
    body = run_resp.json()
    assert body["passed"] is True
    assert body["scenarios_executed"] == 9
    report_id = body["report_id"]

    list_resp = client.get("/api/v1/testing/fault-injection/reports")
    assert list_resp.status_code == 200
    assert any(r["report_id"] == report_id for r in list_resp.json())

    get_resp = client.get(f"/api/v1/testing/fault-injection/reports/{report_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["report_id"] == report_id

    ev_resp = client.get(f"/api/v1/testing/fault-injection/reports/{report_id}/gate-evidence")
    assert ev_resp.status_code == 200
    ev_body = ev_resp.json()
    assert "reliability_retries_recovery" in ev_body
    assert ev_body["reliability_retries_recovery"]["passed"] is True

    missing_resp = client.get("/api/v1/testing/fault-injection/reports/nonexistent-id")
    assert missing_resp.status_code == 404
