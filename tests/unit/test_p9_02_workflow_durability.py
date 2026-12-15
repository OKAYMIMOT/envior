"""Unit, local/production parity, recovery, reconciliation, and API tests for P9-02."""

from __future__ import annotations

import sys
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

_CONTROL_PLANE_DIR = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
if _CONTROL_PLANE_DIR not in sys.path:
    sys.path.insert(0, _CONTROL_PLANE_DIR)

from app.workflow_durability_routes import (  # noqa: E402
    reset_workflow_durability_engine,
)

from app.main import app  # noqa: E402
from packages.common_models.lifecycle import InvalidStateTransitionError  # noqa: E402
from packages.common_models.workflow_durability import (  # noqa: E402
    DEFAULT_STATE_OWNERSHIP_RULES,
    P9_02_REUSED_L3_CAPABILITIES,
    ConflictResolutionStrategy,
    ConflictType,
    DurableJobContract,
    ExecutionMode,
    RetryPolicy,
    StateBackend,
    StateDomain,
    StateSnapshot,
    WorkflowCheckpoint,
    WorkflowRecord,
    WorkflowStatus,
    assert_backend_owns_domain,
    get_authoritative_backend,
)
from workers.jobs.workflow_durability import (  # noqa: E402
    DurableWorkflowEngine,
    InMemorySQSClient,
    LocalQueueAdapter,
    QueueAdapter,
    SQSQueueAdapter,
    WorkflowReconciler,
    WorkflowStore,
)


def _build_engine(
    tmp_path: Path,
    mode: ExecutionMode,
    *,
    db_name: str = "durability.sqlite3",
    sqs_client: InMemorySQSClient | None = None,
) -> tuple[DurableWorkflowEngine, InMemorySQSClient | None]:
    """Build either a local (SQLite + LocalQueue) or production (RDS + SQS) engine."""
    db_url = f"sqlite:///{(tmp_path / db_name).as_posix()}"
    if mode == ExecutionMode.LOCAL:
        store = WorkflowStore(db_url, mode=ExecutionMode.LOCAL, backend=StateBackend.SQLITE)
        queue: QueueAdapter = LocalQueueAdapter(store)
        return DurableWorkflowEngine(store, queue), None

    store = WorkflowStore(db_url, mode=ExecutionMode.PRODUCTION, backend=StateBackend.RDS)
    client = sqs_client or InMemorySQSClient()
    queue = SQSQueueAdapter(client, queue_url="https://sqs.us-west-2.amazonaws.com/123/envior-jobs")
    return DurableWorkflowEngine(store, queue), client


# --- 1. State Ownership Rules ---


def test_state_ownership_rules_and_enforcement() -> None:
    assert len(P9_02_REUSED_L3_CAPABILITIES) == 8
    assert len(DEFAULT_STATE_OWNERSHIP_RULES) == 6

    assert (
        get_authoritative_backend(StateDomain.WORKFLOW_STATE, ExecutionMode.LOCAL)
        == StateBackend.SQLITE
    )
    assert (
        get_authoritative_backend(StateDomain.WORKFLOW_STATE, ExecutionMode.PRODUCTION)
        == StateBackend.RDS
    )
    assert (
        get_authoritative_backend(StateDomain.QUEUE_DELIVERY, ExecutionMode.PRODUCTION)
        == StateBackend.SQS
    )

    assert_backend_owns_domain(StateBackend.SQLITE, StateDomain.WORKFLOW_STATE, ExecutionMode.LOCAL)
    assert_backend_owns_domain(
        StateBackend.RDS, StateDomain.WORKFLOW_STATE, ExecutionMode.PRODUCTION
    )

    with pytest.raises(PermissionError, match="does not own domain"):
        assert_backend_owns_domain(
            StateBackend.SQS, StateDomain.WORKFLOW_STATE, ExecutionMode.PRODUCTION
        )
    with pytest.raises(PermissionError, match="does not own domain"):
        assert_backend_owns_domain(
            StateBackend.SQLITE, StateDomain.WORKFLOW_STATE, ExecutionMode.PRODUCTION
        )


def test_retry_policy_exponential_backoff_bounds() -> None:
    policy = RetryPolicy(
        max_attempts=5,
        base_backoff_seconds=2.0,
        max_backoff_seconds=10.0,
        backoff_multiplier=2.0,
    )
    assert policy.compute_backoff_seconds(1) == 2.0
    assert policy.compute_backoff_seconds(2) == 4.0
    assert policy.compute_backoff_seconds(3) == 8.0
    assert policy.compute_backoff_seconds(4) == 10.0


# --- 2. Local / Production Parity Tests (Idempotency, Retries, Pause/Resume/Cancel, Restart) ---


@pytest.mark.parametrize("mode", [ExecutionMode.LOCAL, ExecutionMode.PRODUCTION])
def test_parity_no_duplicate_side_effects_after_retry(
    tmp_path: Path, mode: ExecutionMode
) -> None:
    engine, _ = _build_engine(tmp_path, mode, db_name=f"retry_{mode.value}.sqlite3")
    try:
        contract = DurableJobContract(
            name="build-and-deploy",
            idempotency_key=f"idem-retry-{mode.value}",
            steps=["charge_quota", "compile_artifact", "publish_report"],
            retry_policy=RetryPolicy(max_attempts=3, base_backoff_seconds=0.5),
        )
        wf = engine.submit_workflow(contract)
        # Duplicate submit must return the exact same workflow without re-enqueueing.
        wf_dup = engine.submit_workflow(contract)
        assert wf_dup.workflow_id == wf.workflow_id

        side_effects: Counter[str] = Counter()
        fail_once = {"compile_artifact": True}

        def executor(
            rec: WorkflowRecord, step: str, cp: WorkflowCheckpoint
        ) -> dict[str, Any]:
            _ = (rec, cp)
            if step == "compile_artifact" and fail_once["compile_artifact"]:
                fail_once["compile_artifact"] = False
                raise RuntimeError("transient compiler timeout")
            side_effects[step] += 1
            return {"step": step, "ok": True}

        # Attempt 1: step 1 commits, step 2 fails transiently -> re-queued.
        out1 = engine.execute_next("worker-1", executor)
        assert out1 is not None
        assert out1["status"] == WorkflowStatus.QUEUED.value
        assert out1["retry_scheduled"] is True
        assert side_effects == {"charge_quota": 1}

        # Attempt 2: resumes from checkpoint; step 1 is NOT re-executed.
        out2 = engine.execute_next("worker-1", executor)
        assert out2 is not None
        assert out2["status"] == WorkflowStatus.SUCCEEDED.value
        assert side_effects == {
            "charge_quota": 1,
            "compile_artifact": 1,
            "publish_report": 1,
        }

        # Duplicate redelivery after SUCCEEDED must be a no-op with zero side effects.
        engine.queue.enqueue(wf.workflow_id, wf.job_id, {"duplicate_delivery": True})
        out3 = engine.execute_next("worker-2", executor)
        assert out3 is not None
        assert out3["skipped"] is True
        assert side_effects == {
            "charge_quota": 1,
            "compile_artifact": 1,
            "publish_report": 1,
        }
        assert engine.store.verify_event_chain(wf.workflow_id) is True
    finally:
        engine.store.dispose()


@pytest.mark.parametrize("mode", [ExecutionMode.LOCAL, ExecutionMode.PRODUCTION])
def test_parity_pause_resume_and_cancel_semantics(
    tmp_path: Path, mode: ExecutionMode
) -> None:
    engine, _ = _build_engine(tmp_path, mode, db_name=f"lifecycle_{mode.value}.sqlite3")
    try:
        wf = engine.submit_workflow(
            DurableJobContract(
                name="pausable-pipeline",
                idempotency_key=f"idem-pause-{mode.value}",
                steps=["step_a", "step_b"],
            )
        )
        paused = engine.pause_workflow(wf.workflow_id, reason="maintenance window")
        assert paused.status == WorkflowStatus.PAUSED
        assert paused.pause_reason == "maintenance window"

        executed: list[str] = []

        def executor(rec: WorkflowRecord, step: str, cp: WorkflowCheckpoint) -> dict[str, Any]:
            _ = (rec, cp)
            executed.append(step)
            return {"done": True}

        # Queued message while paused must be skipped.
        skipped = engine.execute_next("worker-1", executor)
        assert skipped is not None
        assert skipped["skipped"] is True
        assert executed == []

        # Resume re-enqueues and runs to completion.
        resumed = engine.resume_workflow(wf.workflow_id)
        assert resumed.status == WorkflowStatus.QUEUED
        done = engine.execute_next("worker-1", executor)
        assert done is not None
        assert done["status"] == WorkflowStatus.SUCCEEDED.value
        assert executed == ["step_a", "step_b"]

        # Cannot cancel a SUCCEEDED workflow.
        with pytest.raises(InvalidStateTransitionError):
            engine.cancel_workflow(wf.workflow_id, reason="too late")

        # Mid-flight cancellation stops remaining steps and preserves CANCELLED.
        wf2 = engine.submit_workflow(
            DurableJobContract(
                name="cancellable-pipeline",
                idempotency_key=f"idem-cancel-{mode.value}",
                steps=["s1", "s2", "s3"],
            )
        )
        mid_steps: list[str] = []

        def cancel_mid_flight(
            rec: WorkflowRecord, step: str, cp: WorkflowCheckpoint
        ) -> dict[str, Any]:
            _ = cp
            mid_steps.append(step)
            if step == "s1":
                engine.cancel_workflow(rec.workflow_id, reason="operator abort")
            return {"ok": True}

        res_cancel = engine.execute_next("worker-1", cancel_mid_flight)
        assert res_cancel is not None
        assert res_cancel["status"] == WorkflowStatus.CANCELLED.value
        assert mid_steps == ["s1"]
        final_wf2 = engine.store.get_workflow(wf2.workflow_id)
        assert final_wf2 is not None
        assert final_wf2.status == WorkflowStatus.CANCELLED
        assert engine.store.verify_event_chain(wf2.workflow_id) is True
    finally:
        engine.store.dispose()


@pytest.mark.parametrize("mode", [ExecutionMode.LOCAL, ExecutionMode.PRODUCTION])
def test_parity_state_survives_worker_restart_without_duplicate_steps(
    tmp_path: Path, mode: ExecutionMode
) -> None:
    db_name = f"restart_{mode.value}.sqlite3"
    engine1, shared_sqs = _build_engine(tmp_path, mode, db_name=db_name)
    side_effects: Counter[str] = Counter()

    try:
        wf = engine1.submit_workflow(
            DurableJobContract(
                name="crash-resilient-job",
                idempotency_key=f"idem-restart-{mode.value}",
                steps=["provision_env", "run_tests", "archive_artifacts"],
                retry_policy=RetryPolicy(max_attempts=3),
                lease_ttl_seconds=30,
            )
        )

        # Simulate Worker 1 claiming the job, committing step 1, then crashing abruptly
        # (without updating status out of RUNNING).
        t0 = datetime.now(UTC)
        claimed = engine1.store.claim_workflow(wf.workflow_id, "worker-crashed", now=t0)
        assert claimed is not None
        # Consume original queue message as worker 1 would have done upon claiming.
        msgs = engine1.queue.receive(max_messages=1)
        for m in msgs:
            engine1.queue.delete(m.receipt_handle)

        side_effects["provision_env"] += 1
        cp = WorkflowCheckpoint(
            step_index=1,
            completed_steps=["provision_env"],
            side_effect_keys=["step:0:provision_env"],
            cursor={"provision_env": {"env_id": "env-42"}},
        )
        engine1.store.commit_side_effect_and_checkpoint(
            wf.workflow_id,
            side_effect_key="step:0:provision_env",
            result={"env_id": "env-42"},
            checkpoint=cp,
        )
    finally:
        # Worker 1 process dies & closes DB connections.
        engine1.store.dispose()

    # Worker 2 boots fresh against the same persistent DB & queue.
    engine2, _ = _build_engine(tmp_path, mode, db_name=db_name, sqs_client=shared_sqs)
    try:
        # Before lease expiry, force_expired_only=True should NOT prematurely steal lease.
        not_yet = engine2.recover_after_worker_restart(
            force_expired_only=True, now=t0 + timedelta(seconds=5)
        )
        assert not_yet == []

        # After lease expiry, worker 2 recovers the interrupted workflow.
        recovered = engine2.recover_after_worker_restart(
            force_expired_only=True, now=t0 + timedelta(seconds=45)
        )
        assert len(recovered) == 1
        assert recovered[0].workflow_id == wf.workflow_id
        assert recovered[0].status == WorkflowStatus.QUEUED
        assert recovered[0].checkpoint.step_index == 1

        def executor2(rec: WorkflowRecord, step: str, cp_in: WorkflowCheckpoint) -> dict[str, Any]:
            _ = (rec, cp_in)
            side_effects[step] += 1
            return {"step": step, "recovered_worker": True}

        outcome = engine2.execute_next("worker-2", executor2)
        assert outcome is not None
        assert outcome["status"] == WorkflowStatus.SUCCEEDED.value
        # Step 1 was NOT re-executed; steps 2 & 3 ran exactly once.
        assert side_effects == {
            "provision_env": 1,
            "run_tests": 1,
            "archive_artifacts": 1,
        }
        final_wf = engine2.store.get_workflow(wf.workflow_id)
        assert final_wf is not None
        assert final_wf.status == WorkflowStatus.SUCCEEDED
        assert final_wf.checkpoint.completed_steps == [
            "provision_env",
            "run_tests",
            "archive_artifacts",
        ]
        assert engine2.store.verify_event_chain(wf.workflow_id) is True
    finally:
        engine2.store.dispose()


# --- 3. Conflict Detection, Explicit Reconciliation & Store Migration ---


def test_reconciler_detects_and_resolves_sqlite_rds_sqs_conflicts() -> None:
    reconciler = WorkflowReconciler()
    sqlite_snaps = [
        # Status divergence: SQLite says RUNNING v2, RDS says SUCCEEDED v4 (terminal)
        StateSnapshot(
            backend=StateBackend.SQLITE,
            workflow_id="wf-diverge",
            status=WorkflowStatus.RUNNING,
            version=2,
            step_index=1,
            completed_steps=["s1"],
        ),
        # Missing in RDS
        StateSnapshot(
            backend=StateBackend.SQLITE,
            workflow_id="wf-local-only",
            status=WorkflowStatus.QUEUED,
            version=1,
        ),
    ]
    rds_snaps = [
        StateSnapshot(
            backend=StateBackend.RDS,
            workflow_id="wf-diverge",
            status=WorkflowStatus.SUCCEEDED,
            version=4,
            step_index=3,
            completed_steps=["s1", "s2", "s3"],
        ),
        # Stale in-flight lease in RDS
        StateSnapshot(
            backend=StateBackend.RDS,
            workflow_id="wf-stale-lease",
            status=WorkflowStatus.RUNNING,
            version=2,
            lease_expired=True,
        ),
    ]
    sqs_snaps = [
        # Orphan SQS message for terminal RDS workflow
        StateSnapshot(
            backend=StateBackend.SQS,
            workflow_id="wf-diverge",
            status=WorkflowStatus.QUEUED,
            queue_message_id="sqs-stale-001",
        ),
        # Orphan SQS message for unknown workflow
        StateSnapshot(
            backend=StateBackend.SQS,
            workflow_id="wf-ghost",
            status=WorkflowStatus.QUEUED,
            queue_message_id="sqs-ghost-002",
        ),
    ]

    report = reconciler.reconcile(sqlite_snaps, rds_snaps, sqs_snaps, dry_run=False)
    conflict_types = {c.conflict_type for c in report.conflicts_detected}

    assert ConflictType.STATUS_DIVERGENCE in conflict_types
    assert ConflictType.CHECKPOINT_DIVERGENCE in conflict_types
    assert ConflictType.MISSING_IN_TARGET in conflict_types
    assert ConflictType.STALE_INFLIGHT_LEASE in conflict_types
    assert ConflictType.ORPHAN_SQS_MESSAGE in conflict_types
    assert report.unresolved_count == 0
    assert all(a.applied for a in report.actions_taken)

    # Verify terminal RDS state wins for wf-diverge & orphan SQS messages are dropped.
    diverge_actions = [
        a for a in report.actions_taken if a.workflow_id == "wf-diverge"
    ]
    assert any(
        a.strategy == ConflictResolutionStrategy.PREFER_TERMINAL_STATE
        and a.resolved_status == WorkflowStatus.SUCCEEDED
        for a in diverge_actions
    )
    assert any(
        a.strategy == ConflictResolutionStrategy.DROP_STALE_QUEUE_MSG
        and a.drop_queue_message_id == "sqs-stale-001"
        for a in diverge_actions
    )

    # Manual strategy leaves conflicts explicitly unresolved.
    manual_report = reconciler.reconcile(
        sqlite_snaps,
        rds_snaps,
        sqs_snaps,
        strategy=ConflictResolutionStrategy.MANUAL_REQUIRED,
    )
    assert manual_report.unresolved_count == len(manual_report.conflicts_detected)
    assert all(not a.applied for a in manual_report.actions_taken)


def test_store_migration_from_local_sqlite_to_prod_rds(tmp_path: Path) -> None:
    local_engine, _ = _build_engine(tmp_path, ExecutionMode.LOCAL, db_name="src_local.sqlite3")
    prod_engine, _ = _build_engine(tmp_path, ExecutionMode.PRODUCTION, db_name="dst_rds.sqlite3")
    try:
        wf = local_engine.submit_workflow(
            DurableJobContract(
                name="migrate-me",
                idempotency_key="idem-migrate-1",
                steps=["init", "build"],
            )
        )
        local_engine.execute_next("local-w1", lambda _r, s, _c: {"step": s})

        reconciler = WorkflowReconciler()
        report = reconciler.migrate_store(
            local_engine.store,
            prod_engine.store,
            strategy=ConflictResolutionStrategy.PREFER_HIGHER_VERSION,
        )
        assert len(report.conflicts_detected) == 1
        assert report.conflicts_detected[0].conflict_type == ConflictType.MISSING_IN_TARGET

        migrated = prod_engine.store.get_workflow(wf.workflow_id)
        assert migrated is not None
        assert migrated.status == WorkflowStatus.SUCCEEDED
        assert migrated.backend == StateBackend.RDS
        assert prod_engine.store.get_side_effect(wf.workflow_id, "step:0:init") == {
            "step": "init"
        }
        assert prod_engine.store.get_side_effect(wf.workflow_id, "step:1:build") == {
            "step": "build"
        }
    finally:
        local_engine.store.dispose()
        prod_engine.store.dispose()


# --- 4. FastAPI Control Plane API Tests ---


def test_workflow_durability_control_plane_api(tmp_path: Path) -> None:
    db_url = f"sqlite:///{(tmp_path / 'api_durability.sqlite3').as_posix()}"
    engine = reset_workflow_durability_engine(db_url)
    client = TestClient(app)

    try:
        # 1. Ownership rules endpoint
        rules_resp = client.get("/api/v1/workflow-durability/ownership-rules")
        assert rules_resp.status_code == 200
        rules_body = rules_resp.json()
        assert len(rules_body["ownership_rules"]) == 6
        assert "instructor-data-models" in rules_body["reused_l3_capabilities"]

        # 2. Submit workflow (idempotent)
        payload = {
            "name": "api-durable-flow",
            "idempotency_key": "api-idem-001",
            "steps": ["plan", "execute"],
            "max_attempts": 3,
        }
        r1 = client.post("/api/v1/workflow-durability/workflows", json=payload)
        assert r1.status_code == 201
        wf_id = r1.json()["workflow_id"]

        r2 = client.post("/api/v1/workflow-durability/workflows", json=payload)
        assert r2.status_code == 201
        assert r2.json()["workflow_id"] == wf_id

        # 3. Pause -> Resume -> Inspect
        rp = client.post(
            f"/api/v1/workflow-durability/workflows/{wf_id}/pause",
            json={"reason": "deploy freeze"},
        )
        assert rp.status_code == 200
        assert rp.json()["status"] == "PAUSED"

        rr = client.post(f"/api/v1/workflow-durability/workflows/{wf_id}/resume")
        assert rr.status_code == 200
        assert rr.json()["status"] == "QUEUED"

        rg = client.get(f"/api/v1/workflow-durability/workflows/{wf_id}")
        assert rg.status_code == 200
        assert rg.json()["event_chain_valid"] is True
        assert len(rg.json()["events"]) >= 3

        # 4. Simulate worker crash -> /recover endpoint
        engine.store.claim_workflow(wf_id, "api-worker-1")
        rec_resp = client.post(
            "/api/v1/workflow-durability/recover",
            json={"worker_id": "api-worker-1", "force_expired_only": False},
        )
        assert rec_resp.status_code == 200
        assert rec_resp.json()["recovered_count"] == 1
        assert rec_resp.json()["workflows"][0]["status"] == "QUEUED"

        # 5. Cancel -> repeat cancel returns 409
        rc = client.post(
            f"/api/v1/workflow-durability/workflows/{wf_id}/cancel",
            json={"reason": "done testing"},
        )
        assert rc.status_code == 200
        assert rc.json()["status"] == "CANCELLED"

        rc_again = client.post(
            f"/api/v1/workflow-durability/workflows/{wf_id}/cancel",
            json={"reason": "duplicate cancel"},
        )
        assert rc_again.status_code == 409

        # 6. Reconcile endpoint
        reconcile_resp = client.post(
            "/api/v1/workflow-durability/reconcile",
            json={
                "sqlite_snapshots": [
                    {
                        "backend": "sqlite",
                        "workflow_id": "wf-api-1",
                        "status": "RUNNING",
                        "version": 1,
                    }
                ],
                "rds_snapshots": [
                    {
                        "backend": "rds",
                        "workflow_id": "wf-api-1",
                        "status": "SUCCEEDED",
                        "version": 3,
                    }
                ],
                "sqs_snapshots": [
                    {
                        "backend": "sqs",
                        "workflow_id": "wf-api-1",
                        "status": "QUEUED",
                        "queue_message_id": "sqs-999",
                    }
                ],
            },
        )
        assert reconcile_resp.status_code == 200
        rec_data = reconcile_resp.json()
        assert len(rec_data["conflicts_detected"]) >= 2
        assert rec_data["unresolved_count"] == 0
    finally:
        engine.store.dispose()
