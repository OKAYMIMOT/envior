"""Unit and API tests for P7-05 — Dependency-aware scheduler."""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from packages.common_models.dependency_scheduler import (
    OwnershipScope,
    ResourcePoolLimits,
    ResourceProfile,
    ScheduleDecisionReason,
    ScheduledTaskSpec,
    TaskStatus,
)
from workers.foundry.dependency_scheduler import (
    L3_VERIFIED_CAPABILITIES,
    CyclicDependencyError,
    DependencyAwareScheduler,
    QueueLimitExceededError,
    TaskDAG,
    UnknownDependencyError,
)

# Ensure apps/control-plane is importable as `app`
_CONTROL_PLANE_DIR = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
if _CONTROL_PLANE_DIR not in sys.path:
    sys.path.insert(0, _CONTROL_PLANE_DIR)

from app.dependency_scheduler_routes import reset_scheduler_registry  # noqa: E402

from app.main import app  # noqa: E402

# ---------------------------------------------------------------------------
# 1. Task DAG validation & critical-path analysis
# ---------------------------------------------------------------------------


def test_task_dag_topological_order_and_critical_path() -> None:
    tasks = [
        ScheduledTaskSpec(task_id="fetch", estimated_duration_ms=100),
        ScheduledTaskSpec(task_id="heavy_a", dependencies=["fetch"], estimated_duration_ms=500),
        ScheduledTaskSpec(task_id="light_b", dependencies=["fetch"], estimated_duration_ms=150),
        ScheduledTaskSpec(
            task_id="merge",
            dependencies=["heavy_a", "light_b"],
            estimated_duration_ms=200,
        ),
    ]
    dag = TaskDAG(tasks)
    topo = dag.topological_order()
    assert topo.index("fetch") < topo.index("heavy_a") < topo.index("merge")
    assert topo.index("fetch") < topo.index("light_b") < topo.index("merge")

    cp = dag.compute_critical_path()
    assert cp.critical_path_task_ids == ["fetch", "heavy_a", "merge"]
    assert cp.critical_path_duration_ms == 800
    assert cp.total_work_ms == 950
    assert cp.theoretical_speedup > 1.0
    assert cp.slack_ms["fetch"] == 0
    assert cp.slack_ms["heavy_a"] == 0
    assert cp.slack_ms["merge"] == 0
    assert cp.slack_ms["light_b"] == 350


def test_task_dag_rejects_cycles_and_unknown_dependencies() -> None:
    with pytest.raises(CyclicDependencyError):
        TaskDAG(
            [
                ScheduledTaskSpec(task_id="a", dependencies=["b"]),
                ScheduledTaskSpec(task_id="b", dependencies=["a"]),
            ]
        )

    with pytest.raises(UnknownDependencyError):
        TaskDAG([ScheduledTaskSpec(task_id="a", dependencies=["missing"])])

    with pytest.raises(ValueError):
        ScheduledTaskSpec(task_id="self_loop", dependencies=["self_loop"])


# ---------------------------------------------------------------------------
# 2. Critical-path scheduling & concurrent execution of independent tasks
# ---------------------------------------------------------------------------


def test_critical_path_tasks_are_prioritized_first() -> None:
    tasks = [
        ScheduledTaskSpec(task_id="short_leaf", estimated_duration_ms=100),
        ScheduledTaskSpec(task_id="cp_root", estimated_duration_ms=400),
        ScheduledTaskSpec(task_id="cp_child", dependencies=["cp_root"], estimated_duration_ms=400),
    ]
    scheduler = DependencyAwareScheduler(
        tasks=tasks,
        limits=ResourcePoolLimits(max_concurrent_tasks=1, max_cpu_units=4.0),
    )

    dispatched = scheduler.schedule_next()
    assert dispatched == ["cp_root"]

    decisions = scheduler.get_decisions()
    cp_dec = [d for d in decisions if d.task_id == "cp_root" and d.action == "scheduled"]
    assert cp_dec and cp_dec[0].reason == ScheduleDecisionReason.CRITICAL_PATH_PRIORITY

    delayed_short = [d for d in decisions if d.task_id == "short_leaf" and d.action == "delayed"]
    assert delayed_short
    assert delayed_short[0].reason == ScheduleDecisionReason.CONCURRENCY_LIMIT_REACHED
    assert "cp_root" in delayed_short[0].blocking_task_ids


def test_independent_tasks_run_concurrently_in_run_all() -> None:
    barrier = threading.Barrier(3, timeout=3.0)
    max_active = 0
    active_count = 0
    lock = threading.Lock()

    def executor(spec: ScheduledTaskSpec) -> dict[str, object]:
        nonlocal max_active, active_count
        with lock:
            active_count += 1
            max_active = max(max_active, active_count)
        if spec.task_id.startswith("indep_"):
            # Proves all 3 independent tasks are genuinely executing concurrently
            barrier.wait()
            time.sleep(0.02)
        with lock:
            active_count -= 1
        return {"ran": spec.task_id}

    tasks = [
        ScheduledTaskSpec(task_id="indep_1", estimated_duration_ms=200),
        ScheduledTaskSpec(task_id="indep_2", estimated_duration_ms=200),
        ScheduledTaskSpec(task_id="indep_3", estimated_duration_ms=200),
        ScheduledTaskSpec(
            task_id="join",
            dependencies=["indep_1", "indep_2", "indep_3"],
            estimated_duration_ms=100,
        ),
    ]
    scheduler = DependencyAwareScheduler(
        tasks=tasks,
        limits=ResourcePoolLimits(max_concurrent_tasks=4, max_cpu_units=4.0),
    )
    snap = scheduler.run_all(executor)
    assert max_active == 3
    assert all(t.status == TaskStatus.COMPLETED for t in snap.tasks.values())


# ---------------------------------------------------------------------------
# 3. File / schema ownership & migration serialization
# ---------------------------------------------------------------------------


def test_conflicting_file_writes_and_read_write_are_serialized() -> None:
    tasks = [
        ScheduledTaskSpec(
            task_id="writer_a",
            estimated_duration_ms=300,
            ownership=OwnershipScope(write_files=["src/app/router.py"]),
        ),
        ScheduledTaskSpec(
            task_id="writer_b",
            estimated_duration_ms=250,
            ownership=OwnershipScope(write_files=["./src\\app\\router.py"]),
        ),
        ScheduledTaskSpec(
            task_id="reader_on_same",
            estimated_duration_ms=200,
            ownership=OwnershipScope(read_files=["src/app/router.py"]),
        ),
        ScheduledTaskSpec(
            task_id="independent_writer",
            estimated_duration_ms=150,
            ownership=OwnershipScope(write_files=["src/app/other.py"]),
        ),
    ]
    scheduler = DependencyAwareScheduler(
        tasks=tasks,
        limits=ResourcePoolLimits(max_concurrent_tasks=4, max_cpu_units=4.0),
    )

    wave1 = scheduler.schedule_next()
    assert wave1 == ["writer_a", "independent_writer"]

    delayed = scheduler.get_decisions(action="delayed")
    delayed_by_id = {d.task_id: d for d in delayed}
    assert delayed_by_id["writer_b"].reason == ScheduleDecisionReason.FILE_OWNERSHIP_CONFLICT
    assert delayed_by_id["writer_b"].blocking_task_ids == ["writer_a"]
    assert "src/app/router.py" in delayed_by_id["writer_b"].conflicting_resources
    assert delayed_by_id["reader_on_same"].reason == ScheduleDecisionReason.FILE_OWNERSHIP_CONFLICT

    # Once writer_a completes, writer_b can run
    scheduler.complete_task("writer_a")
    wave2 = scheduler.schedule_next()
    assert wave2 == ["writer_b"]


def test_shared_read_only_files_run_concurrently() -> None:
    tasks = [
        ScheduledTaskSpec(
            task_id="reader_1",
            ownership=OwnershipScope(read_files=["docs/spec.md"]),
        ),
        ScheduledTaskSpec(
            task_id="reader_2",
            ownership=OwnershipScope(read_files=["docs/spec.md"]),
        ),
    ]
    scheduler = DependencyAwareScheduler(tasks=tasks)
    assert set(scheduler.schedule_next()) == {"reader_1", "reader_2"}


def test_conflicting_migrations_and_schema_writes_are_serialized() -> None:
    tasks = [
        ScheduledTaskSpec(
            task_id="mig_001",
            estimated_duration_ms=400,
            ownership=OwnershipScope(write_schemas=["public.users"], exclusive_migration=True),
        ),
        ScheduledTaskSpec(
            task_id="mig_002",
            estimated_duration_ms=300,
            ownership=OwnershipScope(write_schemas=["public.orders"], exclusive_migration=True),
        ),
        ScheduledTaskSpec(
            task_id="schema_reader",
            estimated_duration_ms=200,
            ownership=OwnershipScope(read_schemas=["public.users"]),
        ),
        ScheduledTaskSpec(
            task_id="unrelated_lint",
            estimated_duration_ms=100,
            ownership=OwnershipScope(read_files=["README.md"]),
        ),
    ]
    scheduler = DependencyAwareScheduler(
        tasks=tasks,
        limits=ResourcePoolLimits(max_concurrent_tasks=4, max_cpu_units=4.0),
    )

    wave1 = scheduler.schedule_next()
    assert wave1 == ["mig_001", "unrelated_lint"]

    delayed = {d.task_id: d for d in scheduler.get_decisions(action="delayed")}
    assert delayed["mig_002"].reason == ScheduleDecisionReason.MIGRATION_SERIALIZED
    assert delayed["mig_002"].blocking_task_ids == ["mig_001"]
    assert delayed["schema_reader"].reason == ScheduleDecisionReason.MIGRATION_SERIALIZED

    scheduler.complete_task("mig_001")
    wave2 = scheduler.schedule_next()
    assert wave2 == ["mig_002"]


# ---------------------------------------------------------------------------
# 4. Resource-aware concurrency
# ---------------------------------------------------------------------------


def test_resource_aware_concurrency_enforces_cpu_memory_and_gpu_limits() -> None:
    tasks = [
        ScheduledTaskSpec(
            task_id="gpu_job_1",
            estimated_duration_ms=500,
            resources=ResourceProfile(cpu_units=2.0, memory_mb=2048, gpu_units=1.0, io_slots=1),
        ),
        ScheduledTaskSpec(
            task_id="gpu_job_2",
            estimated_duration_ms=400,
            resources=ResourceProfile(cpu_units=2.0, memory_mb=2048, gpu_units=1.0, io_slots=1),
        ),
        ScheduledTaskSpec(
            task_id="light_cpu_job",
            estimated_duration_ms=200,
            resources=ResourceProfile(cpu_units=1.0, memory_mb=512, gpu_units=0.0, io_slots=1),
        ),
    ]
    scheduler = DependencyAwareScheduler(
        tasks=tasks,
        limits=ResourcePoolLimits(
            max_concurrent_tasks=4,
            max_cpu_units=4.0,
            max_memory_mb=3072,
            max_gpu_units=1.0,
            max_io_slots=4,
        ),
    )

    dispatched = scheduler.schedule_next()
    # gpu_job_1 + light_cpu_job fit (3 cpu, 2560 MB, 1 GPU); gpu_job_2 exceeds GPU & memory
    assert dispatched == ["gpu_job_1", "light_cpu_job"]

    delayed = scheduler.get_decisions(task_id="gpu_job_2", action="delayed")
    assert delayed
    assert delayed[0].reason == ScheduleDecisionReason.RESOURCE_CAPACITY_EXCEEDED
    assert any("gpu:" in r for r in delayed[0].conflicting_resources)
    assert any("memory_mb:" in r for r in delayed[0].conflicting_resources)


# ---------------------------------------------------------------------------
# 5. Cancellation of obsolete tasks stops downstream work
# ---------------------------------------------------------------------------


def test_cancellation_stops_all_downstream_tasks() -> None:
    tasks = [
        ScheduledTaskSpec(task_id="root", estimated_duration_ms=100),
        ScheduledTaskSpec(task_id="branch_a", dependencies=["root"], estimated_duration_ms=200),
        ScheduledTaskSpec(task_id="leaf_a1", dependencies=["branch_a"], estimated_duration_ms=100),
        ScheduledTaskSpec(task_id="leaf_a2", dependencies=["leaf_a1"], estimated_duration_ms=100),
        ScheduledTaskSpec(task_id="branch_b", dependencies=["root"], estimated_duration_ms=150),
    ]
    scheduler = DependencyAwareScheduler(tasks=tasks)
    assert scheduler.schedule_next() == ["root"]
    scheduler.complete_task("root")

    # Cancel obsolete branch_a -> leaf_a1 and leaf_a2 must also be cancelled
    cancelled = scheduler.cancel_task("branch_a", reason="superseded by v2 spec", cascade=True)
    assert cancelled == ["branch_a", "leaf_a1", "leaf_a2"]

    snap = scheduler.snapshot()
    assert snap.tasks["branch_a"].status == TaskStatus.CANCELLED
    assert snap.tasks["leaf_a1"].status == TaskStatus.CANCELLED
    assert snap.tasks["leaf_a2"].status == TaskStatus.CANCELLED
    assert snap.tasks["branch_b"].status == TaskStatus.QUEUED

    # Dispatching next wave only runs branch_b, never cancelled downstream tasks
    assert scheduler.schedule_next() == ["branch_b"]

    cancel_decisions = scheduler.get_decisions(action="cancelled")
    reasons = {d.task_id: d.reason for d in cancel_decisions}
    assert reasons["branch_a"] == ScheduleDecisionReason.CANCELLED_OBSOLETE
    assert reasons["leaf_a1"] == ScheduleDecisionReason.CANCELLED_UPSTREAM_CASCADE
    assert reasons["leaf_a2"] == ScheduleDecisionReason.CANCELLED_UPSTREAM_CASCADE


# ---------------------------------------------------------------------------
# 6. Backpressure and queue limits
# ---------------------------------------------------------------------------


def test_backpressure_watermark_and_queue_limit_enforcement() -> None:
    scheduler = DependencyAwareScheduler(
        limits=ResourcePoolLimits(
            max_concurrent_tasks=2,
            max_queue_depth=4,
            backpressure_high_watermark=0.75,
        )
    )
    scheduler.submit_task(ScheduledTaskSpec(task_id="t1"))
    scheduler.submit_task(ScheduledTaskSpec(task_id="t2"))
    assert scheduler.backpressure_status().active is False

    # 3 / 4 = 0.75 -> high watermark reached, backpressure activates
    scheduler.submit_task(ScheduledTaskSpec(task_id="t3"))
    bp = scheduler.backpressure_status()
    assert bp.active is True
    assert bp.queued_count == 3
    assert bp.utilization_ratio == 0.75

    scheduler.submit_task(ScheduledTaskSpec(task_id="t4"))
    # 5th queued task exceeds max_queue_depth=4
    with pytest.raises(QueueLimitExceededError):
        scheduler.submit_task(ScheduledTaskSpec(task_id="t5"))

    rejected = scheduler.get_decisions(task_id="t5", action="rejected")
    assert rejected and rejected[0].reason == ScheduleDecisionReason.QUEUE_LIMIT_EXCEEDED

    # Dispatching tasks drains the queue and clears backpressure
    scheduler.schedule_next()
    assert scheduler.backpressure_status().queued_count == 2
    assert scheduler.backpressure_status().active is False


# ---------------------------------------------------------------------------
# 7. FastAPI Control Plane API routes
# ---------------------------------------------------------------------------


def test_control_plane_scheduler_api_end_to_end() -> None:
    reset_scheduler_registry()
    client = TestClient(app)

    # Verify L3 capabilities endpoint
    cap_resp = client.get("/api/v1/scheduler/capabilities/l3")
    assert cap_resp.status_code == 200
    assert set(cap_resp.json().keys()) == set(L3_VERIFIED_CAPABILITIES.keys())

    # Create a plan with critical path + conflicting file writes + downstream task
    create_resp = client.post(
        "/api/v1/scheduler/plans",
        json={
            "plan_id": "p7-05-demo",
            "limits": {
                "max_concurrent_tasks": 3,
                "max_cpu_units": 4.0,
                "max_memory_mb": 4096,
                "max_queue_depth": 5,
                "backpressure_high_watermark": 0.8,
            },
            "tasks": [
                {
                    "task_id": "build_api",
                    "estimated_duration_ms": 400,
                    "ownership": {"write_files": ["app/routes.py"]},
                },
                {
                    "task_id": "edit_routes_conflict",
                    "estimated_duration_ms": 200,
                    "ownership": {"write_files": ["app/routes.py"]},
                },
                {
                    "task_id": "build_docs",
                    "estimated_duration_ms": 150,
                    "ownership": {"write_files": ["docs/api.md"]},
                },
                {
                    "task_id": "deploy_preview",
                    "dependencies": ["build_api"],
                    "estimated_duration_ms": 250,
                },
            ],
        },
    )
    assert create_resp.status_code == 201
    snap = create_resp.json()
    assert snap["plan_id"] == "p7-05-demo"
    assert snap["critical_path"]["critical_path_task_ids"] == ["build_api", "deploy_preview"]
    assert snap["backpressure"]["active"] is True  # 4/5 == 0.8

    # Dispatch wave 1: build_api + build_docs run concurrently; edit_routes_conflict serialized
    disp_resp = client.post("/api/v1/scheduler/plans/p7-05-demo/dispatch")
    assert disp_resp.status_code == 200
    assert disp_resp.json()["dispatched_task_ids"] == ["build_api", "build_docs"]

    # Check decisions endpoint records why edit_routes_conflict was delayed
    dec_resp = client.get(
        "/api/v1/scheduler/plans/p7-05-demo/decisions",
        params={"task_id": "edit_routes_conflict", "action": "delayed"},
    )
    assert dec_resp.status_code == 200
    assert dec_resp.json()[0]["reason"] == "file_ownership_conflict"

    # Cancel build_api -> cascades to deploy_preview
    cancel_resp = client.post(
        "/api/v1/scheduler/plans/p7-05-demo/tasks/build_api/cancel",
        json={"reason": "replaced by newer commit", "cascade": True},
    )
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["cancelled_task_ids"] == ["build_api", "deploy_preview"]

    # Complete build_docs and dispatch edit_routes_conflict now that build_api is cancelled
    comp_resp = client.post(
        "/api/v1/scheduler/plans/p7-05-demo/tasks/build_docs/complete",
        json={"result": {"pages": 4}},
    )
    assert comp_resp.status_code == 200
    assert comp_resp.json()["status"] == "completed"

    disp2 = client.post("/api/v1/scheduler/plans/p7-05-demo/dispatch")
    assert disp2.status_code == 200
    assert disp2.json()["dispatched_task_ids"] == ["edit_routes_conflict"]
