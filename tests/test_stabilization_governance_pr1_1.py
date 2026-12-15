"""Unit and live Control Plane API tests for PR 1.1 — Phase 1 Stabilization & Evidence Governance."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
CONTROL_PLANE_DIR = ROOT / "apps" / "control-plane"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_ROUTES_PATH = CONTROL_PLANE_DIR / "app" / "stabilization_governance_routes.py"
_SPEC = importlib.util.spec_from_file_location("stabilization_governance_routes", _ROUTES_PATH)
assert _SPEC and _SPEC.loader
_ROUTES_MOD = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_ROUTES_MOD)

reset_stabilization_governance_service = _ROUTES_MOD.reset_stabilization_governance_service
stabilization_router = _ROUTES_MOD.router

_test_app = FastAPI()
_test_app.include_router(stabilization_router)
from workers.intelligence.stabilization_governance import (  # noqa: E402
    REQUIRED_CI_SUITES,
    CapabilityTruthRecord,
    CheckStatus,
    CICheckRecord,
    DefectRecord,
    DefectSeverity,
    DefectStatus,
    PilotSandboxStatus,
    SchemaGovernanceRecord,
    StabilizationGovernanceService,
    TruthStatus,
)


def test_silent_skip_on_required_suite_is_flagged_as_violation() -> None:
    svc = StabilizationGovernanceService(seed_defaults=False)
    rec = svc.record_ci_check(
        CICheckRecord(
            suite="postgresql",
            status=CheckStatus.SKIPPED,
            required=True,
            skip_reason=None,
        )
    )
    assert rec.is_silent_skip_violation is True
    gate = svc.evaluate_phase1_exit()
    assert gate.ci_green is False
    assert gate.silent_skip_violations == 1
    assert gate.ready is False


def test_truth_status_rejects_unbacked_verified_or_production_ready_claims() -> None:
    with pytest.raises(ValueError, match="without at least one concrete evidence reference"):
        CapabilityTruthRecord(
            capability_id="cap.auth",
            name="Tenant Auth",
            status=TruthStatus.PRODUCTION_READY,
            evidence_refs=[],
        )

    valid = CapabilityTruthRecord(
        capability_id="cap.auth",
        name="Tenant Auth",
        status=TruthStatus.VERIFIED,
        evidence_refs=["ci://run/12345"],
    )
    assert valid.status == TruthStatus.VERIFIED


def test_schema_governance_detects_runtime_ddl_and_missing_rls() -> None:
    svc = StabilizationGovernanceService(seed_defaults=False)
    bad_ddl = SchemaGovernanceRecord(
        table_name="donations",
        migration_version="0002_donations",
        tenant_owned=True,
        rls_enforced=True,
        has_runtime_ddl=True,
    )
    bad_rls = SchemaGovernanceRecord(
        table_name="inventory_lots",
        migration_version="0003_inventory",
        tenant_owned=True,
        rls_enforced=False,
        has_runtime_ddl=False,
    )
    assert bad_ddl.is_compliant is False
    assert bad_rls.is_compliant is False
    svc.upsert_schema_audit(bad_ddl)
    svc.upsert_schema_audit(bad_rls)
    gate = svc.evaluate_phase1_exit()
    assert gate.schema_violations == 2
    assert gate.ready is False


def test_phase1_exit_gate_turns_ready_only_when_all_criteria_pass() -> None:
    svc = StabilizationGovernanceService(seed_defaults=False)
    for suite in REQUIRED_CI_SUITES:
        svc.record_ci_check(
            CICheckRecord(
                suite=suite,
                status=CheckStatus.PASS,
                required=True,
                command=f"run-{suite}",
                evidence_ref=f"ci://{suite}",
            )
        )
    svc.upsert_schema_audit(
        SchemaGovernanceRecord(
            table_name="organizations",
            migration_version="0001_init",
            tenant_owned=True,
            rls_enforced=True,
            has_runtime_ddl=False,
            rollback_verified=True,
        )
    )
    svc.update_sandbox_status(
        PilotSandboxStatus(
            fictional_data_labeled=True,
            sqlite_seed_verified=True,
            postgres_seed_verified=True,
            idempotent_reset_verified=True,
            tenant_scoped=True,
        )
    )
    gate = svc.evaluate_phase1_exit()
    assert gate.ci_green is True
    assert gate.ready is True
    assert gate.blockers == []

    # Opening a critical defect immediately blocks Phase 1 exit
    svc.upsert_defect(
        DefectRecord(
            defect_id="DEF-001",
            title="Cross-tenant export leak",
            module="reporting",
            severity=DefectSeverity.CRITICAL,
            status=DefectStatus.OPEN,
        )
    )
    blocked_gate = svc.evaluate_phase1_exit()
    assert blocked_gate.ready is False
    assert blocked_gate.open_critical_defects == 1


def test_live_control_plane_stabilization_routes() -> None:
    reset_stabilization_governance_service(seed_defaults=True)
    client = TestClient(_test_app)

    # Verify live wiring in Control Plane main.py and Dashboard App.tsx
    main_py = (CONTROL_PLANE_DIR / "app" / "main.py").read_text(encoding="utf-8")
    assert "stabilization_governance_router" in main_py
    app_tsx = (ROOT / "apps" / "dashboard" / "src" / "App.tsx").read_text(encoding="utf-8")
    assert "StabilizationCenterView" in app_tsx

    snap_resp = client.get("/api/v1/stabilization/snapshot")
    assert snap_resp.status_code == 200
    snap = snap_resp.json()
    assert snap["pr"] == "PR 1.1"
    assert "exit_gate" in snap
    assert len(snap["ci_checks"]) >= 3

    # Record a silent skip via API and verify it is flagged
    ci_resp = client.post(
        "/api/v1/stabilization/ci-checks",
        json={
            "suite": "browser",
            "status": "skipped",
            "required": True,
            "command": "playwright test",
        },
    )
    assert ci_resp.status_code == 200
    assert ci_resp.json()["silent_skip_violation"] is True

    # Reject unbacked verified capability claim
    cap_fail = client.post(
        "/api/v1/stabilization/capabilities",
        json={
            "capability_id": "cap.unverified",
            "name": "Unverified Feature",
            "status": "verified",
            "evidence_refs": [],
        },
    )
    assert cap_fail.status_code == 422

    # Record a defect and verify exit gate reflects it
    defect_resp = client.post(
        "/api/v1/stabilization/defects",
        json={
            "defect_id": "DEF-101",
            "title": "Runtime DDL in request handler",
            "module": "intake",
            "severity": "critical",
            "status": "open",
        },
    )
    assert defect_resp.status_code == 200

    gate_resp = client.get("/api/v1/stabilization/exit-gate")
    assert gate_resp.status_code == 200
    gate = gate_resp.json()
    assert gate["ready"] is False
    assert gate["open_critical_defects"] == 1
    assert gate["silent_skip_violations"] == 1
