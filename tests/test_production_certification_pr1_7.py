"""Unit and live-API tests for PR 1.7 — Phase 7 Production Certification."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

CONTROL_PLANE_DIR = Path(__file__).resolve().parents[1] / "apps" / "control-plane"
if str(CONTROL_PLANE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE_DIR))

from app.main import app  # noqa: E402
from packages.production_certification.engine import (  # noqa: E402
    REQUIRED_SIGNOFF_ROLES,
    ProductionCertificationEngine,
)


def test_engine_full_certification_lifecycle() -> None:
    """Engine enforces all 5 Phase 7 gates before granting AUTHORIZED status."""
    engine = ProductionCertificationEngine()

    initial = engine.get_certification_summary()
    assert initial["authorization_status"] == "PENDING"
    assert initial["gates"]["pr35_full_system_integration"] is False
    assert initial["gates"]["pr36_performance_scale"] is False
    assert initial["gates"]["pr37_security_privacy"] is False  # SEC-03 critical open
    assert initial["gates"]["pr38_deployment_recovery"] is False  # DEP-04 & DEP-05 unverified
    assert initial["gates"]["pr39_operational_acceptance"] is False

    # PR 35: Full-system integration + rollback drills
    int_run = engine.run_integration_suite(org_id="org-pilot-01", include_failure_scenarios=True)
    assert int_run["all_passed"] is True
    assert int_run["total_stages"] == 19
    assert int_run["rollback_scenarios_verified"] == 3

    # PR 36: Performance & scale validation
    perf_run = engine.run_performance_validation()
    assert perf_run["all_passed"] is True
    assert perf_run["passed_metrics"] == 8
    assert perf_run["bottlenecks"] == []

    # PR 37: Remediate open critical finding
    remediated = engine.remediate_finding(
        finding_id="SEC-03",
        remediation_notes="Rotated handoff tokens and verified off-host audit chain.",
        retest_passed=True,
        verified_by="independent-auditor",
    )
    assert remediated["status"] == "remediated"
    assert remediated["retest_passed"] is True

    # PR 38: Verify remaining deployment & recovery controls
    engine.verify_deployment_control(
        "DEP-04", "Restored encrypted backup in disposable env.", "sre-lead"
    )
    engine.verify_deployment_control(
        "DEP-05", "Rollback drill & alert escalation verified.", "sre-lead"
    )

    ready = engine.get_certification_summary()
    assert ready["authorization_status"] == "READY_FOR_SIGNOFF"
    assert ready["gates"]["pr35_full_system_integration"] is True
    assert ready["gates"]["pr36_performance_scale"] is True
    assert ready["gates"]["pr37_security_privacy"] is True
    assert ready["gates"]["pr38_deployment_recovery"] is True
    assert ready["gates"]["pr39_operational_acceptance"] is False

    # PR 39: Record all required accountable human sign-offs
    for role in REQUIRED_SIGNOFF_ROLES:
        engine.record_signoff(
            role=role,
            approver="Elena Vance",
            notes=f"Approved {role} with Phase 7 evidence.",
            authorized_data_classes=["nonprofit_inventory_ops"],
            authorized_workflows=["donation_intake", "inventory_allocation"],
        )

    final_summary = engine.get_certification_summary()
    assert final_summary["authorization_status"] == "AUTHORIZED"
    assert all(final_summary["gates"].values())
    assert final_summary["signoffs"]["missing_roles"] == []
    assert "nonprofit_inventory_ops" in final_summary["signoffs"]["authorized_data_classes"]


def test_engine_performance_bottleneck_detection() -> None:
    """Tighter custom targets surface bottlenecks and remediation guidance."""
    engine = ProductionCertificationEngine()
    perf = engine.run_performance_validation(custom_targets={"api_p95_latency_ms": 50.0})
    assert perf["all_passed"] is False
    assert len(perf["bottlenecks"]) == 1
    assert "Control-plane API p95 latency" in perf["bottlenecks"][0]


def test_live_control_plane_routes_pr1_7() -> None:
    """Verify /api/v1/production-certification/* routes are mounted in apps/control-plane/app/main.py."""
    client = TestClient(app)

    resp = client.get("/api/v1/production-certification/summary")
    assert resp.status_code == 200
    body = resp.json()
    assert "authorization_status" in body
    assert "gates" in body

    int_resp = client.post(
        "/api/v1/production-certification/integration/run",
        json={"org_id": "org-live-test", "include_failure_scenarios": True},
    )
    assert int_resp.status_code == 200
    assert int_resp.json()["all_passed"] is True

    perf_resp = client.post(
        "/api/v1/production-certification/performance/run",
        json={},
    )
    assert perf_resp.status_code == 200
    assert perf_resp.json()["all_passed"] is True

    sec_resp = client.get("/api/v1/production-certification/security")
    assert sec_resp.status_code == 200
    assert sec_resp.json()["total_findings"] >= 4

    rem_resp = client.post(
        "/api/v1/production-certification/security/SEC-03/remediate",
        json={
            "remediation_notes": "Tokens rotated and off-host audit chain verified.",
            "retest_passed": True,
            "verified_by": "qa-sec",
        },
    )
    assert rem_resp.status_code == 200
    assert rem_resp.json()["status"] == "remediated"

    dep_resp = client.get("/api/v1/production-certification/deployment")
    assert dep_resp.status_code == 200
    assert dep_resp.json()["total_controls"] >= 5

    ver_resp = client.post(
        "/api/v1/production-certification/deployment/DEP-04/verify",
        json={"evidence": "Backup restored and checksum verified.", "verified_by": "ops"},
    )
    assert ver_resp.status_code == 200
    assert ver_resp.json()["verified"] is True

    sign_resp = client.post(
        "/api/v1/production-certification/signoffs",
        json={
            "role": "pilot_org_approval",
            "approver": "Pilot Director",
            "notes": "Pilot org ready.",
        },
    )
    assert sign_resp.status_code == 200
    assert sign_resp.json()["role"] == "pilot_org_approval"

    bad_sign = client.post(
        "/api/v1/production-certification/signoffs",
        json={"role": "invalid_role", "approver": "Someone"},
    )
    assert bad_sign.status_code == 400
