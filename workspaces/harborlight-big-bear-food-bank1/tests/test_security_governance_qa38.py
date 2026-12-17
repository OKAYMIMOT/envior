"""Unit, API, and UI tests for PR QA-38 — Production Security and Privacy Governance."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.security_models import (
    FindingSeverity,
    FindingStatus,
    IndependentReviewCreate,
    SecurityControlDomain,
    SecurityFindingCreate,
    SecurityFindingResolve,
    SecurityScanCreate,
)
from app.security_service import SecurityGovernanceService, SecurityPermissionError


def test_security_release_readiness_blocks_until_scans_review_and_findings_resolved() -> None:
    svc = SecurityGovernanceService()

    # Initially blocked because required scans and independent review are missing
    initial = svc.evaluate_release_readiness(role="admin")
    assert initial.release_ready is False
    assert initial.release_blocked is True
    assert initial.audit_chain_valid is True

    # Log a high-severity finding
    finding = svc.create_finding(
        SecurityFindingCreate(
            domain=SecurityControlDomain.AUTHENTICATION,
            severity=FindingSeverity.HIGH,
            title="Enforce strict token expiration",
            description="Production tokens must expire within 60 minutes.",
            component="auth",
        ),
        actor="qa-analyst",
        role="staff",
    )
    assert finding.status == FindingStatus.OPEN

    mid = svc.evaluate_release_readiness(role="admin")
    assert mid.open_high_findings == 1
    assert mid.release_blocked is True

    # Staff cannot resolve findings
    try:
        svc.resolve_finding(
            finding.finding_id,
            SecurityFindingResolve(resolution_notes="Attempted by staff"),
            actor="qa-analyst",
            role="staff",
        )
        assert False, "Expected SecurityPermissionError"
    except SecurityPermissionError:
        pass

    # Admin resolves finding, records passing scans, and records independent review
    resolved = svc.resolve_finding(
        finding.finding_id,
        SecurityFindingResolve(resolution_notes="Enforced 60m TTL in production config."),
        actor="sec-lead",
        role="security_officer",
    )
    assert resolved.status == FindingStatus.RESOLVED

    svc.record_scan(
        SecurityScanCreate(
            scan_type="dependency_scan",
            tool_name="pip-audit",
            critical_count=0,
            high_count=0,
            medium_count=1,
            low_count=2,
        ),
        actor="sec-lead",
        role="security_officer",
    )
    svc.record_scan(
        SecurityScanCreate(
            scan_type="static_analysis",
            tool_name="bandit",
            critical_count=0,
            high_count=0,
            medium_count=0,
            low_count=1,
        ),
        actor="sec-lead",
        role="security_officer",
    )
    svc.record_independent_review(
        IndependentReviewCreate(
            reviewer_name="A. Rivera",
            reviewer_organization="Mountain Nonprofit Security Partners",
            scope="Full production security and privacy review",
            status="approved",
            summary="No critical or high findings remain; privacy controls verified.",
        ),
        actor="sec-lead",
        role="admin",
    )

    ready = svc.evaluate_release_readiness(role="admin")
    assert ready.release_ready is True
    assert ready.release_blocked is False
    assert ready.blocking_reasons == []
    assert ready.audit_chain_valid is True


def test_sensitive_data_redaction_and_audit_tamper_detection() -> None:
    svc = SecurityGovernanceService()
    sample = (
        "Client Jane Doe SSN 123-45-6789 email jane.doe@example.org "
        "phone (909) 555-0199 token Bearer abcdef1234567890"
    )
    result = svc.redact_sensitive_data(sample, actor="staff-1", role="staff")
    assert "123-45-6789" not in result.redacted_text
    assert "jane.doe@example.org" not in result.redacted_text
    assert "(909) 555-0199" not in result.redacted_text
    assert "abcdef1234567890" not in result.redacted_text
    assert result.total_redactions == 4
    assert svc.verify_audit_integrity() is True

    # Simulate tampering with an audit log entry
    svc._audit_log[-1].action = "tampered_action"
    assert svc.verify_audit_integrity() is False


def test_security_api_and_ui_endpoints() -> None:
    client = TestClient(app)

    # UI routes
    for path in ("/security", "/ui/security"):
        res = client.get(path)
        assert res.status_code == 200
        assert "Security &amp; Privacy Governance" in res.text

    # Volunteer is denied access to security readiness
    denied = client.get("/api/v1/security/readiness", headers={"X-Role": "volunteer"})
    assert denied.status_code == 403

    # Retention policies readable by readonly
    policies = client.get("/api/v1/security/retention-policies", headers={"X-Role": "readonly"})
    assert policies.status_code == 200
    assert len(policies.json()) >= 5

    # Redaction API
    redact_res = client.post(
        "/api/v1/security/redact",
        headers={"X-Role": "staff", "X-Actor": "intake-1"},
        json={"text": "Contact test@example.com or 909-555-1212"},
    )
    assert redact_res.status_code == 200
    assert redact_res.json()["total_redactions"] == 2

    # Deletion request workflow
    del_res = client.post(
        "/api/v1/security/deletion-requests",
        headers={"X-Role": "case_manager", "X-Actor": "cm-1"},
        json={
            "subject_type": "household",
            "subject_id": "HH-9001",
            "reason": "Client requested anonymization after moving out of service area",
            "deletion_mode": "anonymize",
        },
    )
    assert del_res.status_code == 201
    req_id = del_res.json()["request_id"]

    # Case manager cannot approve deletion
    forbid_approve = client.post(
        f"/api/v1/security/deletion-requests/{req_id}/approve",
        headers={"X-Role": "case_manager", "X-Actor": "cm-1"},
    )
    assert forbid_approve.status_code == 403

    # Admin approves deletion
    approved = client.post(
        f"/api/v1/security/deletion-requests/{req_id}/approve",
        headers={"X-Role": "admin", "X-Actor": "director"},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved_and_executed"

    # Audit log endpoint confirms chain integrity
    audit_res = client.get("/api/v1/security/audit", headers={"X-Role": "admin"})
    assert audit_res.status_code == 200
    assert audit_res.json()["chain_valid"] is True
    assert audit_res.json()["count"] >= 1


def test_required_security_governance_docs_exist() -> None:
    docs_dir = Path(__file__).resolve().parent.parent / "docs" / "security"
    expected_files = [
        "PRODUCTION_SECURITY_REVIEW.md",
        "PRIVACY_REVIEW.md",
        "DATA_FLOW_MAP.md",
        "ACCESS_CONTROL_MATRIX.md",
        "DATA_RETENTION_POLICY.md",
        "INCIDENT_RESPONSE_PLAN.md",
    ]
    for filename in expected_files:
        path = docs_dir / filename
        assert path.exists(), f"Missing required QA-38 document: {path}"
        assert path.read_text(encoding="utf-8").strip()
