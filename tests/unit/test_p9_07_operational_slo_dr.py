"""Unit and API tests for P9-07 — Operational SLOs, Backup, and Disaster Recovery."""

from __future__ import annotations

import importlib.util
import sqlite3
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.common_models.operational_slo_dr import (
    L3_VERIFIED_CAPABILITIES,
    AlertSeverity,
    AlertState,
    BackupSchedule,
    CapacityObservationCreate,
    IncidentCreateRequest,
    IncidentSeverity,
    IncidentStatus,
    IncidentTimelineEventCreate,
    PostmortemActionItem,
    PostmortemCreateRequest,
    RestoreDrillRequest,
    SloSampleCreate,
    SloStatus,
)
from workers.provisioning.operational_slo_dr import (
    OperationalSloDrManager,
    ResourceNotFoundError,
)


def _create_sample_sqlite_db(db_path: Path, *, rows: int = 3) -> Path:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute("CREATE TABLE capabilities (id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
        conn.execute("CREATE TABLE audit_log (id INTEGER PRIMARY KEY, event TEXT NOT NULL)")
        for i in range(rows):
            conn.execute("INSERT INTO capabilities (name) VALUES (?)", (f"cap-{i}",))
            conn.execute("INSERT INTO audit_log (event) VALUES (?)", (f"evt-{i}",))
        conn.commit()
    return db_path


def _load_routes_module():
    routes_path = (
        Path(__file__).resolve().parents[2]
        / "apps"
        / "control-plane"
        / "app"
        / "operational_slo_dr_routes.py"
    )
    spec = importlib.util.spec_from_file_location("operational_slo_dr_routes", routes_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["operational_slo_dr_routes"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def manager() -> OperationalSloDrManager:
    return OperationalSloDrManager()


@pytest.fixture()
def api_client() -> TestClient:
    routes = _load_routes_module()
    routes.reset_ops_slo_dr_manager()
    app = FastAPI()
    app.include_router(routes.router)
    return TestClient(app)


# ------------------------------------------------------------------
# 1. L3 Capability Reuse & SLO Evaluation + Alerting
# ------------------------------------------------------------------


def test_l3_capabilities_registry_contains_required_eight() -> None:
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


def test_slo_reports_insufficient_data_without_fabricated_metrics(
    manager: OperationalSloDrManager,
) -> None:
    evals = manager.evaluate_all_slos()
    assert len(evals) >= 5
    for ev in evals:
        assert ev.status == SloStatus.INSUFFICIENT_DATA
        assert ev.sample_count == 0
        assert ev.measured_availability_pct is None
        assert ev.measured_p95_ms is None

    dash = manager.get_operational_dashboard()
    assert dash.fabricated_data is False
    assert dash.overall_status == "observing"


def test_slo_healthy_and_breach_triggers_critical_alert_and_lifecycle(
    manager: OperationalSloDrManager,
) -> None:
    for latency in [20.0, 35.0, 40.0, 55.0, 60.0]:
        ev = manager.record_slo_sample(
            SloSampleCreate(workflow_id="control_plane_api", success=True, latency_ms=latency)
        )
    assert ev.status == SloStatus.HEALTHY
    assert ev.measured_availability_pct == 100.0
    assert ev.measured_p95_ms is not None and ev.measured_p95_ms < 250.0
    assert manager.list_alerts(active_only=True) == []

    # Inject error + high latency spike to breach availability and latency SLO
    breach = manager.record_slo_sample(
        SloSampleCreate(
            workflow_id="control_plane_api",
            success=False,
            latency_ms=950.0,
            error_code="UPSTREAM_503",
        )
    )
    assert breach.status == SloStatus.BREACHED
    assert len(breach.breach_reasons) >= 2

    alerts = manager.list_alerts(active_only=True)
    assert len(alerts) == 1
    alert = alerts[0]
    assert alert.severity == AlertSeverity.CRITICAL
    assert alert.workflow_id == "control_plane_api"
    assert alert.state == AlertState.FIRING

    acked = manager.acknowledge_alert(alert.alert_id, actor_id="oncall-alice")
    assert acked.state == AlertState.ACKNOWLEDGED
    assert acked.acknowledged_by == "oncall-alice"

    resolved = manager.resolve_alert(alert.alert_id)
    assert resolved.state == AlertState.RESOLVED
    assert manager.list_alerts(active_only=True) == []


# ------------------------------------------------------------------
# 2. Backup Schedule, Execution & Retention
# ------------------------------------------------------------------


def test_backup_execution_and_retention_pruning(
    manager: OperationalSloDrManager, tmp_path: Path
) -> None:
    source_db = _create_sample_sqlite_db(tmp_path / "catalog.sqlite3")
    backup_dir = tmp_path / "backups"

    schedule = BackupSchedule(
        schedule_id="sched-catalog",
        target_name="catalog",
        source_db_path=str(source_db),
        backup_dir=str(backup_dir),
        interval_minutes=60,
        retention_count=2,
        retention_days=7,
        rpo_target_seconds=3600.0,
        rto_target_seconds=30.0,
    )
    manager.register_backup_schedule(schedule)

    base = datetime(2026, 12, 14, 10, 0, tzinfo=UTC)
    b1 = manager.execute_backup("sched-catalog", created_at=base)
    b2 = manager.execute_backup("sched-catalog", created_at=base + timedelta(hours=1))
    b3 = manager.execute_backup("sched-catalog", created_at=base + timedelta(hours=2))

    assert Path(b1.backup_path).is_file()
    assert len(b1.sha256) == 64
    assert b1.size_bytes > 0

    result = manager.enforce_retention("sched-catalog", now=base + timedelta(hours=3))
    assert result.retained_backup_ids == [b3.backup_id, b2.backup_id]
    assert result.pruned_backup_ids == [b1.backup_id]
    assert not Path(b1.backup_path).exists()
    assert Path(b2.backup_path).is_file()
    assert Path(b3.backup_path).is_file()


def test_backup_freshness_check_alerts_when_rpo_exceeded(
    manager: OperationalSloDrManager, tmp_path: Path
) -> None:
    source_db = _create_sample_sqlite_db(tmp_path / "memory.sqlite3")
    manager.register_backup_schedule(
        BackupSchedule(
            schedule_id="sched-memory",
            target_name="memory",
            source_db_path=str(source_db),
            backup_dir=str(tmp_path / "backups"),
            rpo_target_seconds=600.0,
            rto_target_seconds=60.0,
        )
    )
    created = datetime(2026, 12, 14, 8, 0, tzinfo=UTC)
    manager.execute_backup("sched-memory", created_at=created)

    alerts = manager.check_backup_freshness(now=created + timedelta(minutes=30))
    assert len(alerts) == 1
    assert alerts[0].severity == AlertSeverity.CRITICAL
    assert "RPO exceeded" in alerts[0].title


# ------------------------------------------------------------------
# 3. Restore Drills (Measured RTO/RPO + Fail-Closed Tamper Check)
# ------------------------------------------------------------------


def test_restore_drill_measures_rto_rpo_and_verifies_tables(
    manager: OperationalSloDrManager, tmp_path: Path
) -> None:
    source_db = _create_sample_sqlite_db(tmp_path / "prod.sqlite3", rows=5)
    manager.register_backup_schedule(
        BackupSchedule(
            schedule_id="sched-prod",
            target_name="prod",
            source_db_path=str(source_db),
            backup_dir=str(tmp_path / "backups"),
            rpo_target_seconds=3600.0,
            rto_target_seconds=30.0,
        )
    )
    created = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    backup = manager.execute_backup("sched-prod", created_at=created)

    restore_target = tmp_path / "restored" / "prod_drill.sqlite3"
    drill = manager.run_restore_drill(
        RestoreDrillRequest(
            backup_id=backup.backup_id,
            target_restore_path=str(restore_target),
            operator_id="sre-bob",
            expected_tables=["capabilities", "audit_log"],
        ),
        now=created + timedelta(seconds=120),
    )

    assert drill.passed is True
    assert drill.checksum_verified is True
    assert drill.integrity_ok is True
    assert drill.missing_tables == []
    assert drill.measured_rto_seconds >= 0.0
    assert drill.rto_met is True
    assert drill.measured_rpo_seconds == pytest.approx(120.0, abs=0.01)
    assert drill.rpo_met is True

    with sqlite3.connect(str(restore_target)) as conn:
        count = conn.execute("SELECT COUNT(*) FROM capabilities").fetchone()[0]
    assert count == 5


def test_restore_drill_fails_closed_on_tampered_backup_and_alerts(
    manager: OperationalSloDrManager, tmp_path: Path
) -> None:
    source_db = _create_sample_sqlite_db(tmp_path / "tamper.sqlite3")
    manager.register_backup_schedule(
        BackupSchedule(
            schedule_id="sched-tamper",
            target_name="tamper",
            source_db_path=str(source_db),
            backup_dir=str(tmp_path / "backups"),
        )
    )
    backup = manager.execute_backup("sched-tamper")
    # Corrupt backup bytes on disk
    Path(backup.backup_path).write_bytes(b"corrupted-not-sqlite")

    drill = manager.run_restore_drill(
        RestoreDrillRequest(
            backup_id=backup.backup_id,
            target_restore_path=str(tmp_path / "restored" / "bad.sqlite3"),
            operator_id="sre-bob",
        )
    )
    assert drill.passed is False
    assert drill.checksum_verified is False
    assert drill.integrity_ok is False
    assert drill.failure_reason is not None and "checksum mismatch" in drill.failure_reason.lower()

    alerts = manager.list_alerts(active_only=True)
    assert any(a.source == "restore_drill" and a.severity == AlertSeverity.CRITICAL for a in alerts)


# ------------------------------------------------------------------
# 4. Disaster Recovery Runbook
# ------------------------------------------------------------------


def test_disaster_recovery_runbook_scenarios_and_doc_exist(
    manager: OperationalSloDrManager,
) -> None:
    runbook = manager.get_runbook()
    scenario_ids = {s.scenario_id for s in runbook.scenarios}
    assert {
        "database_corruption",
        "control_plane_outage",
        "worker_queue_stall",
        "credential_compromise",
        "region_failover",
    }.issubset(scenario_ids)

    db_scenario = manager.get_runbook_scenario("database_corruption")
    assert len(db_scenario.steps) >= 3
    assert db_scenario.rto_target_seconds > 0

    doc_file = Path(__file__).resolve().parents[2] / runbook.doc_path
    assert doc_file.is_file()

    with pytest.raises(ResourceNotFoundError):
        manager.get_runbook_scenario("nonexistent_scenario")


# ------------------------------------------------------------------
# 5. Incident Timeline & Blameless Postmortem
# ------------------------------------------------------------------


def test_incident_timeline_mttr_and_postmortem(manager: OperationalSloDrManager) -> None:
    t0 = datetime(2026, 12, 14, 14, 0, tzinfo=UTC)
    inc = manager.create_incident(
        IncidentCreateRequest(
            title="Control Plane Elevated Latency",
            severity=IncidentSeverity.SEV2,
            affected_workflows=["control_plane_api"],
            detected_by="slo_monitor",
            summary="p95 latency crossed 250ms threshold",
            detected_at=t0,
        )
    )
    assert inc.status == IncidentStatus.OPEN
    assert len(inc.timeline) == 1

    manager.append_incident_event(
        inc.incident_id,
        IncidentTimelineEventCreate(
            event_type="mitigated",
            actor_id="oncall-alice",
            message="Rolled back noisy worker revision",
            new_status=IncidentStatus.MITIGATED,
            occurred_at=t0 + timedelta(minutes=10),
        ),
    )
    resolved = manager.append_incident_event(
        inc.incident_id,
        IncidentTimelineEventCreate(
            event_type="resolved",
            actor_id="oncall-alice",
            message="Latency returned to 45ms p95",
            new_status=IncidentStatus.RESOLVED,
            occurred_at=t0 + timedelta(minutes=25),
        ),
    )
    assert resolved.status == IncidentStatus.RESOLVED
    assert resolved.mttr_seconds == pytest.approx(1500.0, abs=0.1)
    assert len(resolved.timeline) == 3

    pm = manager.create_postmortem(
        inc.incident_id,
        PostmortemCreateRequest(
            author_id="oncall-alice",
            root_cause="Unbounded connection pool contention during batch ingestion",
            customer_impact="15 minutes of degraded API latency for 8% of requests",
            contributing_factors=["Missing pool saturation alert"],
            what_went_well=["Automated SLO alert fired within 60 seconds"],
            action_items=[
                PostmortemActionItem(
                    action_id="ai-1",
                    description="Cap ingestion DB pool concurrency to 16",
                    owner="platform-ops",
                    due_days=7,
                )
            ],
        ),
    )
    assert pm.mttr_seconds == pytest.approx(1500.0, abs=0.1)
    assert manager.get_incident(inc.incident_id).postmortem is not None


# ------------------------------------------------------------------
# 6. Capacity & Cost Planning
# ------------------------------------------------------------------


def test_capacity_and_cost_projection_with_alerts(manager: OperationalSloDrManager) -> None:
    proj = manager.record_capacity_observation(
        CapacityObservationCreate(
            service_name="control-plane-rds",
            cpu_utilization_pct=92.0,
            memory_utilization_pct=78.0,
            storage_used_gb=70.0,
            storage_capacity_gb=100.0,
            backup_storage_gb=15.0,
            monthly_cost_usd=420.0,
            monthly_budget_usd=500.0,
            monthly_growth_rate_pct=12.0,
        ),
        horizon_months=6,
    )
    assert proj.headroom_status == "critical"
    assert proj.current_storage_pct == 85.0
    assert proj.projected_monthly_cost_usd > proj.monthly_budget_usd
    assert proj.months_until_storage_saturation is not None
    assert proj.months_until_budget_exceeded is not None
    assert len(proj.recommendations) >= 2
    assert any(a.source == "capacity_planner" for a in manager.list_alerts(active_only=True))


# ------------------------------------------------------------------
# 7. FastAPI Control Plane Route Integration Tests
# ------------------------------------------------------------------


def test_api_routes_end_to_end_and_truthful_dashboard(
    api_client: TestClient, tmp_path: Path
) -> None:
    # L3 capabilities endpoint
    l3_resp = api_client.get("/api/v1/ops/slo-dr/capabilities/l3")
    assert l3_resp.status_code == 200
    assert "instructor-api-subsystem" in l3_resp.json()

    # Record healthy SLO sample
    sample_resp = api_client.post(
        "/api/v1/ops/slo-dr/slos/samples",
        json={"workflow_id": "control_plane_api", "success": True, "latency_ms": 42.5},
    )
    assert sample_resp.status_code == 201
    assert sample_resp.json()["status"] == "healthy"

    # Register backup schedule, run backup, run restore drill
    db_path = _create_sample_sqlite_db(tmp_path / "api_test.sqlite3")
    sched_resp = api_client.post(
        "/api/v1/ops/slo-dr/backups/schedules",
        json={
            "schedule_id": "api-sched",
            "target_name": "api_catalog",
            "source_db_path": str(db_path),
            "backup_dir": str(tmp_path / "api_backups"),
            "rpo_target_seconds": 3600.0,
            "rto_target_seconds": 30.0,
        },
    )
    assert sched_resp.status_code == 201

    bkp_resp = api_client.post("/api/v1/ops/slo-dr/backups/schedules/api-sched/run")
    assert bkp_resp.status_code == 201
    backup_id = bkp_resp.json()["backup_id"]

    drill_resp = api_client.post(
        "/api/v1/ops/slo-dr/restore-drills",
        json={
            "backup_id": backup_id,
            "target_restore_path": str(tmp_path / "api_restored" / "catalog.sqlite3"),
            "operator_id": "ops-ci",
            "expected_tables": ["capabilities"],
        },
    )
    assert drill_resp.status_code == 201
    assert drill_resp.json()["passed"] is True
    assert drill_resp.json()["rto_met"] is True
    assert drill_resp.json()["rpo_met"] is True

    # Runbook endpoint
    rb_resp = api_client.get("/api/v1/ops/slo-dr/runbook/database_corruption")
    assert rb_resp.status_code == 200
    assert rb_resp.json()["scenario_id"] == "database_corruption"

    # Truthful live dashboard reflects real state
    dash_resp = api_client.get("/api/v1/ops/slo-dr/dashboard")
    assert dash_resp.status_code == 200
    dash = dash_resp.json()
    assert dash["fabricated_data"] is False
    assert dash["overall_status"] == "healthy"
    assert dash["backup_schedules_count"] == 1
    assert dash["total_backups_count"] == 1
    assert dash["restore_drills_count"] == 1
    assert dash["latest_restore_drill"]["passed"] is True
