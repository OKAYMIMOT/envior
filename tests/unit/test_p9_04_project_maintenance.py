"""Unit and Control Plane API tests for P9-04 — Project maintenance and lifecycle manager."""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
CONTROL_PLANE_DIR = ROOT / "apps" / "control-plane"
if str(CONTROL_PLANE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE_DIR))

from app.project_maintenance_routes import (  # noqa: E402
    reset_maintenance_manager,
)
from app.project_maintenance_routes import (  # noqa: E402
    router as project_maintenance_router,
)

from packages.common_models.project_maintenance import (  # noqa: E402
    L3_VERIFIED_CAPABILITIES,
    AlertAcknowledgeRequest,
    AlertStatus,
    ApiDeprecationInput,
    ApplyTaskRequest,
    BackupRestoreSnapshot,
    DependencySpec,
    DocDriftInput,
    IsolatedTestRunRequest,
    LifecycleTransitionRequest,
    MaintenanceCadence,
    MaintenanceCheckType,
    MaintenancePermission,
    MaintenanceTaskStatus,
    PolicyUpdateRequest,
    ProjectLifecycleState,
    ProjectMaintenanceScanRequest,
    RegisterProjectRequest,
    SecurityAdvisoryInput,
    SemverChangeType,
    SeverityLevel,
    TaskApprovalRequest,
    TestSuiteSnapshot,
)
from workers.intelligence.project_maintenance import (  # noqa: E402
    ApprovalRequiredError,
    InvalidLifecycleTransitionError,
    IsolatedTestRequiredError,
    MaintenancePermissionError,
    MaintenancePolicyError,
    ProjectMaintenanceManager,
    classify_semver_change,
)


@pytest.fixture()
def manager() -> ProjectMaintenanceManager:
    return ProjectMaintenanceManager()


@pytest.fixture()
def api_client() -> TestClient:
    reset_maintenance_manager()
    app = FastAPI()
    app.include_router(project_maintenance_router)
    return TestClient(app)


# ---------------------------------------------------------------------------
# L3 Capabilities & Semver helpers
# ---------------------------------------------------------------------------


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
    assert expected.issubset(L3_VERIFIED_CAPABILITIES.keys())
    for name in expected:
        assert L3_VERIFIED_CAPABILITIES[name]["maturity"] == "L3"


def test_classify_semver_change() -> None:
    assert classify_semver_change("1.2.3", "1.2.4") == SemverChangeType.PATCH
    assert classify_semver_change("1.2.3", "1.3.0") == SemverChangeType.MINOR
    assert classify_semver_change("1.2.3", "2.0.0") == SemverChangeType.MAJOR
    assert classify_semver_change("2.0.0", "2.0.0") == SemverChangeType.UNKNOWN
    assert classify_semver_change("2.1.0", "1.9.0") == SemverChangeType.UNKNOWN


# ---------------------------------------------------------------------------
# Owner-controlled cadence, permissions, and lifecycle state machine
# ---------------------------------------------------------------------------


def test_owner_controls_cadence_and_permissions(manager: ProjectMaintenanceManager) -> None:
    state = manager.register_project(
        RegisterProjectRequest(
            project_id="proj-alpha",
            owner_id="owner-alice",
            cadence=MaintenanceCadence.WEEKLY,
            permission=MaintenancePermission.AUTO_PATCH,
        )
    )
    assert state.lifecycle_state == ProjectLifecycleState.ACTIVE
    assert state.health_score == 100.0
    assert state.next_scheduled_scan_at is not None

    # Non-owner cannot change policy
    with pytest.raises(MaintenancePermissionError):
        manager.update_policy(
            "proj-alpha",
            PolicyUpdateRequest(
                actor_id="intruder-bob",
                cadence=MaintenanceCadence.DAILY,
            ),
        )

    # Owner updates cadence, permission, and allowed checks
    updated = manager.update_policy(
        "proj-alpha",
        PolicyUpdateRequest(
            actor_id="owner-alice",
            cadence=MaintenanceCadence.MANUAL,
            permission=MaintenancePermission.AUTO_MINOR,
            allowed_check_types=[
                MaintenanceCheckType.DEPENDENCY_UPDATE,
                MaintenanceCheckType.SECURITY_ADVISORY,
            ],
            paused=True,
        ),
    )
    assert updated.cadence == MaintenanceCadence.MANUAL
    assert updated.permission == MaintenancePermission.AUTO_MINOR
    assert updated.paused is True
    assert manager.get_project("proj-alpha").next_scheduled_scan_at is None

    # Paused project blocks maintenance scans
    with pytest.raises(MaintenancePolicyError, match="paused"):
        manager.run_maintenance_scan(
            ProjectMaintenanceScanRequest(project_id="proj-alpha", actor_id="owner-alice")
        )


def test_lifecycle_transitions_and_archived_guard(manager: ProjectMaintenanceManager) -> None:
    manager.register_project(
        RegisterProjectRequest(project_id="proj-life", owner_id="owner-alice")
    )

    # Non-owner blocked
    with pytest.raises(MaintenancePermissionError):
        manager.transition_lifecycle(
            "proj-life",
            LifecycleTransitionRequest(
                actor_id="other-user",
                target_state=ProjectLifecycleState.DEPRECATED,
            ),
        )

    dep = manager.transition_lifecycle(
        "proj-life",
        LifecycleTransitionRequest(
            actor_id="owner-alice",
            target_state=ProjectLifecycleState.DEPRECATED,
            reason="Superseded by v2",
        ),
    )
    assert dep.lifecycle_state == ProjectLifecycleState.DEPRECATED

    archived = manager.transition_lifecycle(
        "proj-life",
        LifecycleTransitionRequest(
            actor_id="owner-alice",
            target_state=ProjectLifecycleState.ARCHIVED,
            reason="End of life",
        ),
    )
    assert archived.lifecycle_state == ProjectLifecycleState.ARCHIVED

    # Terminal ARCHIVED state cannot transition back
    with pytest.raises(InvalidLifecycleTransitionError):
        manager.transition_lifecycle(
            "proj-life",
            LifecycleTransitionRequest(
                actor_id="owner-alice",
                target_state=ProjectLifecycleState.ACTIVE,
            ),
        )

    # Archived project cannot run maintenance scans
    with pytest.raises(MaintenancePolicyError, match="ARCHIVED"):
        manager.run_maintenance_scan(
            ProjectMaintenanceScanRequest(project_id="proj-life", actor_id="owner-alice")
        )


# ---------------------------------------------------------------------------
# All 6 maintenance checks (deps, advisories, docs, tests, deprecations, backups)
# ---------------------------------------------------------------------------


def test_all_six_maintenance_checks_and_deduplication(
    manager: ProjectMaintenanceManager,
) -> None:
    manager.register_project(
        RegisterProjectRequest(
            project_id="proj-full",
            owner_id="owner-alice",
            permission=MaintenancePermission.AUTO_PATCH,
            backup_max_age_hours=24,
            doc_drift_max_lag_days=14,
        )
    )

    now = datetime.now(UTC)
    scan_req = ProjectMaintenanceScanRequest(
        project_id="proj-full",
        actor_id="scheduler-bot",
        dependencies=[
            DependencySpec(name="fastapi", current_version="0.115.0", latest_version="0.115.2"),
            DependencySpec(name="pydantic", current_version="1.10.12", latest_version="2.9.0"),
            DependencySpec(name="uvicorn", current_version="0.32.0", latest_version="0.32.0"),
        ],
        advisories=[
            SecurityAdvisoryInput(
                advisory_id="GHSA-1234",
                package_name="cryptography",
                affected_version="41.0.0",
                fixed_version="41.0.7",
                severity=SeverityLevel.CRITICAL,
                cve="CVE-2026-0001",
                summary="Critical TLS certificate validation flaw.",
            )
        ],
        doc_checks=[
            DocDriftInput(
                doc_path="docs/api.md",
                referenced_symbol="create_legacy_token",
                code_exists=False,
            ),
            DocDriftInput(
                doc_path="docs/readme.md",
                referenced_symbol="health_check",
                code_exists=True,
                last_doc_commit_age_days=5,
                last_code_commit_age_days=2,
            ),
        ],
        test_snapshots=[
            TestSuiteSnapshot(
                suite_name="unit",
                previous_passed=120,
                current_passed=117,
                previous_total=120,
                current_total=120,
                failed_tests=["test_auth_a", "test_auth_b", "test_auth_c"],
                coverage_delta=-1.5,
            )
        ],
        api_deprecations=[
            ApiDeprecationInput(
                api_name="v1.billing.charge",
                deprecated_in="2.1.0",
                removal_version="3.0.0",
                sunset_date=now + timedelta(days=15),
                call_sites=["app/billing.py:42", "app/checkout.py:19"],
                replacement="v2.billing.create_payment_intent",
            )
        ],
        backup_snapshots=[
            BackupRestoreSnapshot(
                backup_id="bkp-001",
                created_at=now - timedelta(hours=48),
                checksum="",
                restore_tested=True,
                restore_passed=False,
            )
        ],
    )

    report = manager.run_maintenance_scan(scan_req)
    assert set(report.checks_executed) == set(MaintenanceCheckType)
    # 2 dep updates (uvicorn up-to-date ignored) + 1 advisory + 1 doc drift + 1 test reg + 1 api dep + 1 backup = 7
    assert len(report.findings) == 7
    assert len(report.tasks_created) == 7
    assert len(report.alerts_created) >= 5
    # Critical finding degrades lifecycle state
    assert report.lifecycle_state == ProjectLifecycleState.DEGRADED
    assert report.health_score < 100.0

    # Re-running the same scan deduplicates already-open tasks
    second_report = manager.run_maintenance_scan(scan_req)
    assert len(second_report.tasks_created) == 0


def test_backup_presence_check_flags_missing_backups(
    manager: ProjectMaintenanceManager,
) -> None:
    manager.register_project(
        RegisterProjectRequest(project_id="proj-nobkp", owner_id="owner-alice")
    )
    report = manager.run_maintenance_scan(
        ProjectMaintenanceScanRequest(
            project_id="proj-nobkp",
            actor_id="scheduler-bot",
            check_backup_presence=True,
        )
    )
    assert len(report.findings) == 1
    assert report.findings[0].check_type == MaintenanceCheckType.BACKUP_RESTORE
    assert report.findings[0].severity == SeverityLevel.CRITICAL


# ---------------------------------------------------------------------------
# Breaking-change approval & isolated environment testing gates
# ---------------------------------------------------------------------------


def test_breaking_change_requires_approval_and_isolated_testing(
    manager: ProjectMaintenanceManager,
) -> None:
    manager.register_project(
        RegisterProjectRequest(
            project_id="proj-gates",
            owner_id="owner-alice",
            permission=MaintenancePermission.FULL_MANAGED,
        )
    )
    report = manager.run_maintenance_scan(
        ProjectMaintenanceScanRequest(
            project_id="proj-gates",
            actor_id="bot",
            dependencies=[
                DependencySpec(
                    name="sqlalchemy",
                    current_version="1.4.50",
                    latest_version="2.0.35",
                )
            ],
        )
    )
    task = report.tasks_created[0]
    assert task.breaking_change is True
    assert task.requires_approval is True
    assert task.status == MaintenanceTaskStatus.PENDING_APPROVAL

    # Cannot apply without owner approval
    with pytest.raises(ApprovalRequiredError):
        manager.apply_task(
            "proj-gates",
            task.task_id,
            ApplyTaskRequest(actor_id="bot"),
        )

    # Non-owner cannot approve
    with pytest.raises(MaintenancePermissionError):
        manager.approve_task(
            "proj-gates",
            task.task_id,
            TaskApprovalRequest(actor_id="not-owner", approved=True),
        )

    # Owner approves
    approved_task = manager.approve_task(
        "proj-gates",
        task.task_id,
        TaskApprovalRequest(
            actor_id="owner-alice",
            approved=True,
            note="Reviewed SQLAlchemy 2.0 migration checklist.",
        ),
    )
    assert approved_task.status == MaintenanceTaskStatus.APPROVED
    assert approved_task.approved_by == "owner-alice"

    # Still cannot apply without passing isolated environment test
    with pytest.raises(IsolatedTestRequiredError):
        manager.apply_task(
            "proj-gates",
            task.task_id,
            ApplyTaskRequest(actor_id="owner-alice"),
        )

    # Non-isolated test run is rejected
    with pytest.raises(IsolatedTestRequiredError):
        manager.run_isolated_test(
            "proj-gates",
            task.task_id,
            IsolatedTestRunRequest(
                actor_id="ci-runner",
                environment_id="prod-host",
                isolated=False,
                passed=True,
            ),
        )

    # Failed isolated test blocks apply and generates alert
    failed_res = manager.run_isolated_test(
        "proj-gates",
        task.task_id,
        IsolatedTestRunRequest(
            actor_id="ci-runner",
            environment_id="iso-env-1",
            isolated=True,
            passed=False,
            tests_run=50,
            tests_failed=2,
            summary="2 ORM compatibility tests failed",
        ),
    )
    assert failed_res.passed is False
    assert failed_res.environment_state == "FAILED"
    assert manager.get_task("proj-gates", task.task_id).status == MaintenanceTaskStatus.TEST_FAILED

    with pytest.raises(IsolatedTestRequiredError):
        manager.apply_task(
            "proj-gates",
            task.task_id,
            ApplyTaskRequest(actor_id="owner-alice"),
        )

    # Passing isolated test validates full EnvironmentState lifecycle path and unlocks apply
    passed_res = manager.run_isolated_test(
        "proj-gates",
        task.task_id,
        IsolatedTestRunRequest(
            actor_id="ci-runner",
            environment_id="iso-env-2",
            isolated=True,
            passed=True,
            tests_run=50,
            tests_failed=0,
            summary="All 50 tests passed in isolated sandbox.",
        ),
    )
    assert passed_res.passed is True
    assert passed_res.environment_state == "READY"
    assert passed_res.lifecycle_path[0] == "REQUESTED"
    assert "TESTING" in passed_res.lifecycle_path
    assert passed_res.lifecycle_path[-1] == "READY"

    applied = manager.apply_task(
        "proj-gates",
        task.task_id,
        ApplyTaskRequest(actor_id="owner-alice", note="Merged after isolated green run."),
    )
    assert applied.status == MaintenanceTaskStatus.APPLIED
    # Linked alerts are auto-resolved
    alerts = manager.list_alerts("proj-gates")
    assert all(a.status == AlertStatus.RESOLVED for a in alerts)


def test_read_only_policy_blocks_applying_even_patch_tasks(
    manager: ProjectMaintenanceManager,
) -> None:
    manager.register_project(
        RegisterProjectRequest(
            project_id="proj-ro",
            owner_id="owner-alice",
            permission=MaintenancePermission.READ_ONLY,
        )
    )
    report = manager.run_maintenance_scan(
        ProjectMaintenanceScanRequest(
            project_id="proj-ro",
            actor_id="bot",
            dependencies=[
                DependencySpec(name="httpx", current_version="0.27.0", latest_version="0.27.2")
            ],
        )
    )
    task = report.tasks_created[0]
    manager.approve_task(
        "proj-ro", task.task_id, TaskApprovalRequest(actor_id="owner-alice", approved=True)
    )
    manager.run_isolated_test(
        "proj-ro",
        task.task_id,
        IsolatedTestRunRequest(actor_id="ci", environment_id="iso-1", passed=True),
    )
    with pytest.raises(MaintenancePermissionError):
        manager.apply_task("proj-ro", task.task_id, ApplyTaskRequest(actor_id="owner-alice"))


# ---------------------------------------------------------------------------
# Tamper-evident audit history
# ---------------------------------------------------------------------------


def test_audit_history_is_complete_and_tamper_evident(
    manager: ProjectMaintenanceManager,
) -> None:
    manager.register_project(
        RegisterProjectRequest(project_id="proj-audit", owner_id="owner-alice")
    )
    manager.update_policy(
        "proj-audit",
        PolicyUpdateRequest(actor_id="owner-alice", cadence=MaintenanceCadence.DAILY),
    )
    report = manager.run_maintenance_scan(
        ProjectMaintenanceScanRequest(
            project_id="proj-audit",
            actor_id="bot",
            advisories=[
                SecurityAdvisoryInput(
                    advisory_id="GHSA-9999",
                    package_name="urllib3",
                    affected_version="2.0.0",
                    fixed_version="2.0.7",
                    severity=SeverityLevel.CRITICAL,
                    summary="Critical redirect leak",
                )
            ],
        )
    )
    alert_id = report.alerts_created[0].alert_id
    manager.acknowledge_alert(
        "proj-audit", alert_id, AlertAcknowledgeRequest(actor_id="owner-alice")
    )

    history = manager.get_audit_history("proj-audit")
    actions = [entry.action for entry in history]
    assert actions == [
        "project.registered",
        "policy.updated",
        "scan.completed",
        "alert.acknowledged",
    ]
    assert manager.verify_audit_chain("proj-audit") is True

    # Tampering with an internal entry invalidates the hash chain
    manager._projects["proj-audit"].audit_log[1].action = "policy.tampered"
    assert manager.verify_audit_chain("proj-audit") is False


# ---------------------------------------------------------------------------
# FastAPI Control Plane API route tests
# ---------------------------------------------------------------------------


def test_control_plane_maintenance_api_end_to_end(api_client: TestClient) -> None:
    # L3 capabilities endpoint
    cap_resp = api_client.get("/api/v1/maintenance/capabilities/l3")
    assert cap_resp.status_code == 200
    assert "instructor-api-subsystem" in cap_resp.json()

    # Register project
    reg_resp = api_client.post(
        "/api/v1/maintenance/projects",
        json={
            "project_id": "api-proj-1",
            "owner_id": "owner-carol",
            "cadence": "weekly",
            "permission": "auto_patch",
        },
    )
    assert reg_resp.status_code == 201
    assert reg_resp.json()["lifecycle_state"] == "ACTIVE"

    # Non-owner policy update -> 403
    bad_pol = api_client.patch(
        "/api/v1/maintenance/projects/api-proj-1/policy",
        json={"actor_id": "rogue", "cadence": "daily"},
    )
    assert bad_pol.status_code == 403

    # Owner policy update -> 200
    ok_pol = api_client.patch(
        "/api/v1/maintenance/projects/api-proj-1/policy",
        json={"actor_id": "owner-carol", "cadence": "daily", "permission": "full_managed"},
    )
    assert ok_pol.status_code == 200
    assert ok_pol.json()["cadence"] == "daily"

    # Run scan with breaking dependency update
    scan_resp = api_client.post(
        "/api/v1/maintenance/projects/api-proj-1/scan",
        json={
            "project_id": "api-proj-1",
            "actor_id": "scheduler",
            "dependencies": [
                {
                    "name": "requests",
                    "current_version": "2.31.0",
                    "latest_version": "3.0.0",
                }
            ],
        },
    )
    assert scan_resp.status_code == 200
    scan_body = scan_resp.json()
    assert len(scan_body["tasks_created"]) == 1
    task_id = scan_body["tasks_created"][0]["task_id"]

    # Apply before approval -> 403
    early_apply = api_client.post(
        f"/api/v1/maintenance/projects/api-proj-1/tasks/{task_id}/apply",
        json={"actor_id": "owner-carol"},
    )
    assert early_apply.status_code == 403

    # Owner approves -> 200
    approve_resp = api_client.post(
        f"/api/v1/maintenance/projects/api-proj-1/tasks/{task_id}/approve",
        json={"actor_id": "owner-carol", "approved": True, "note": "Approved major upgrade"},
    )
    assert approve_resp.status_code == 200
    assert approve_resp.json()["status"] == "approved"

    # Isolated test -> 200
    iso_resp = api_client.post(
        f"/api/v1/maintenance/projects/api-proj-1/tasks/{task_id}/isolated-test",
        json={
            "actor_id": "ci-sandbox",
            "environment_id": "sandbox-api-1",
            "isolated": True,
            "passed": True,
            "tests_run": 18,
            "tests_failed": 0,
        },
    )
    assert iso_resp.status_code == 200
    assert iso_resp.json()["passed"] is True

    # Apply -> 200
    apply_resp = api_client.post(
        f"/api/v1/maintenance/projects/api-proj-1/tasks/{task_id}/apply",
        json={"actor_id": "owner-carol", "note": "Applied cleanly"},
    )
    assert apply_resp.status_code == 200
    assert apply_resp.json()["status"] == "applied"

    # Audit trail -> 200 and chain_valid=True
    audit_resp = api_client.get("/api/v1/maintenance/projects/api-proj-1/audit")
    assert audit_resp.status_code == 200
    audit_body = audit_resp.json()
    assert audit_body["chain_valid"] is True
    assert audit_body["count"] >= 6
