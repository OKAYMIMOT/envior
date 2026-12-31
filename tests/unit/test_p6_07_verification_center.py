"""Unit and Control Plane API tests for P6-07 — Verification Center."""

from __future__ import annotations

import hashlib
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from packages.common_models.release_dossier import (
    BuildProvenance,
    DeploymentRollbackProof,
    ReleaseDecisionStatus,
    ReleaseDossierInput,
    ReleaseGateRecord,
    ReleasePolicy,
    ReleaseWaiver,
    RequirementInput,
    RiskEntry,
    RiskSeverity,
    RiskStatus,
    WaiverScopeType,
)
from packages.common_models.verification_center import (
    DefectSeverity,
    EvidenceArtifactKind,
    QualityHeadlineState,
    ReleaseReadinessExplanation,
    VerificationCenterInput,
    VerificationDefectInput,
    VerificationGateState,
)
from packages.foundry_ui.verification_center import (
    build_verification_center_snapshot,
    classify_evidence_kind,
)
from workers.testing.evidence_contract_verifier import (
    BuilderClaim,
    GateArtifact,
    GateCheckResult,
    GateStatus,
)
from workers.testing.release_dossier import build_release_dossier

CONTROL_PLANE_DIR = Path(__file__).resolve().parents[2] / "apps" / "control-plane"
if str(CONTROL_PLANE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE_DIR))

from app.verification_center_routes import reset_verification_center_registry  # noqa: E402

from app.main import app  # noqa: E402

EXPECTED_L3_CAPABILITIES = {
    "instructor-container-blueprint",
    "instructor-data-models",
    "instructor-api-subsystem",
    "resend-python-container-blueprint",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
    "unleash-client-python-container-blueprint",
    "stripe-python-api-subsystem",
}


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _make_sample_input(*, include_critical_failure: bool = True) -> VerificationCenterInput:
    now = datetime(2026, 12, 14, 12, 0, 0, tzinfo=UTC)

    screenshot_art = GateArtifact(
        name="checkout-desktop.png",
        path="artifacts/screenshots/checkout-desktop.png",
        media_type="image/png",
        sha256=_sha256("png-bytes"),
        size_bytes=24512,
    )
    trace_art = GateArtifact(
        name="playwright-trace.zip",
        path="artifacts/traces/playwright-trace.zip",
        media_type="application/vnd.playwright.trace+zip",
        sha256=_sha256("trace-bytes"),
        size_bytes=81920,
    )
    log_art = GateArtifact(
        name="pytest-unit.log",
        path="artifacts/logs/pytest-unit.log",
        media_type="text/plain",
        sha256=_sha256("log-bytes"),
        size_bytes=4096,
    )
    report_art = GateArtifact(
        name="security-sarif-report.json",
        path="artifacts/reports/security-sarif-report.json",
        media_type="application/json",
        sha256=_sha256("sarif-bytes"),
        size_bytes=12000,
    )

    gate_records = [
        ReleaseGateRecord(
            gate_id="unit_tests",
            status=GateStatus.PASSED,
            mandatory=True,
            waivable=False,
            evidence_summary="42/42 unit tests passed in isolated sandbox.",
            artifacts=[log_art],
            artifact_hash=log_art.sha256,
            tool_name="envior-independent-verifier",
            tool_version="2.0.0-p4-01",
            timestamp=now.isoformat(),
        ),
        ReleaseGateRecord(
            gate_id="e2e_user_journeys",
            status=GateStatus.PASSED,
            mandatory=True,
            waivable=False,
            evidence_summary="Checkout flow verified in headless Chromium.",
            artifacts=[screenshot_art, trace_art],
            artifact_hash=trace_art.sha256,
            tool_name="envior-browser-verifier",
            tool_version="1.0.0-p4-02",
            timestamp=now.isoformat(),
        ),
        ReleaseGateRecord(
            gate_id="security_vulnerability",
            status=GateStatus.FAILED if include_critical_failure else GateStatus.PASSED,
            mandatory=True,
            waivable=False,
            evidence_summary=(
                "1 critical SQL injection finding in /api/v1/orders."
                if include_critical_failure
                else "0 critical or high findings."
            ),
            artifacts=[report_art],
            artifact_hash=report_art.sha256,
            tool_name="envior-security-verifier",
            tool_version="1.0.0-p4-03",
            timestamp=now.isoformat(),
        ),
        ReleaseGateRecord(
            gate_id="performance_resource_limits",
            status=GateStatus.FAILED,
            mandatory=False,
            waivable=True,
            evidence_summary="P99 latency 480ms exceeded soft budget 400ms.",
            artifacts=[],
            artifact_hash="",
            tool_name="envior-perf-verifier",
            tool_version="1.0.0-p4-04",
            timestamp=now.isoformat(),
        ),
        ReleaseGateRecord(
            gate_id="accessibility",
            status=GateStatus.NOT_RUN,
            mandatory=False,
            waivable=False,
            evidence_summary="Accessibility audit not yet executed.",
            artifacts=[],
            artifact_hash="",
            tool_name="envior-independent-verifier",
            tool_version="2.0.0-p4-01",
            timestamp=now.isoformat(),
        ),
    ]

    waiver = ReleaseWaiver(
        waiver_id="WVR-PERF-001",
        scope_type=WaiverScopeType.GATE,
        target_id="performance_resource_limits",
        scope_description="Temporary waiver for non-mandatory P99 soft budget during beta.",
        justification="Caching layer scheduled for next sprint; no functional impact.",
        approved_by="release-lead@envior.dev",
        issued_at=now - timedelta(hours=1),
        expires_at=now + timedelta(days=14),
        mitigation_plan="Enable Redis query cache in PR-412.",
    )

    requirements = [
        RequirementInput(
            requirement_id="REQ-001",
            title="Checkout completes reliably",
            priority="must",
            mandatory=True,
            acceptance_criteria=["Order persisted", "Receipt rendered"],
            required_gates=["unit_tests", "e2e_user_journeys"],
        ),
        RequirementInput(
            requirement_id="REQ-002",
            title="Zero critical security vulnerabilities",
            priority="must",
            mandatory=True,
            acceptance_criteria=["SAST and dependency scan clean"],
            required_gates=["security_vulnerability"],
        ),
        RequirementInput(
            requirement_id="REQ-003",
            title="Beta latency soft target",
            priority="should",
            mandatory=False,
            required_gates=["performance_resource_limits"],
        ),
        RequirementInput(
            requirement_id="REQ-004",
            title="WCAG AA audit",
            priority="should",
            mandatory=False,
            required_gates=["accessibility"],
        ),
    ]

    defects = (
        [
            VerificationDefectInput(
                defect_id="DEF-SEC-01",
                title="Unsanitized query parameter in order search",
                severity=DefectSeverity.CRITICAL,
                gate_id="security_vulnerability",
                requirement_ids=["REQ-002"],
                description="Parameter 'q' interpolated directly into raw SQL statement.",
                remediation_summary="Use SQLAlchemy parameterized bind variables.",
                remediation_link="https://enviorlab.app/remediation/DEF-SEC-01",
                blocking=True,
            )
        ]
        if include_critical_failure
        else []
    )

    builder_claims = [
        BuilderClaim(
            gate_id="security_vulnerability",
            claimed_passed=True,
            claim_summary="Builder claims security scan passed.",
        ),
        BuilderClaim(
            gate_id="accessibility",
            claimed_passed=True,
            claim_summary="Builder claims accessibility passed.",
        ),
    ]

    return VerificationCenterInput(
        project_slug="atlas-commerce",
        release_version="1.4.0",
        evaluated_at=now,
        requirements=requirements,
        gate_records=gate_records,
        waivers=[waiver],
        defects=defects,
        builder_claims=builder_claims,
        artifact_previews={
            "pytest-unit.log": "42 passed in 1.24s",
            "security-sarif-report.json": '{"critical": 1, "rule": "SQLI-001"}',
        },
    )


def test_classify_evidence_kinds() -> None:
    assert (
        classify_evidence_kind(
            GateArtifact(name="screen.png", media_type="image/png", sha256=_sha256("a"))
        )
        == EvidenceArtifactKind.SCREENSHOT
    )
    assert (
        classify_evidence_kind(
            GateArtifact(
                name="pw-trace.zip",
                media_type="application/vnd.playwright.trace+zip",
                sha256=_sha256("b"),
            )
        )
        == EvidenceArtifactKind.TRACE
    )
    assert (
        classify_evidence_kind(
            GateArtifact(name="runner.log", media_type="text/plain", sha256=_sha256("c"))
        )
        == EvidenceArtifactKind.LOG
    )
    assert (
        classify_evidence_kind(
            GateArtifact(name="sarif.json", media_type="application/json", sha256=_sha256("d"))
        )
        == EvidenceArtifactKind.REPORT
    )


def test_matrix_states_builder_claims_ignored_and_critical_failure_suppresses_score() -> None:
    snap = build_verification_center_snapshot(_make_sample_input(include_critical_failure=True))

    # All 4 states present in the requirement-to-gate matrix
    row_states = {r.requirement_id: r.overall_state for r in snap.requirement_matrix}
    assert row_states == {
        "REQ-001": VerificationGateState.PASSED,
        "REQ-002": VerificationGateState.FAILED,
        "REQ-003": VerificationGateState.WAIVED,
        "REQ-004": VerificationGateState.NOT_RUN,
    }
    assert snap.gate_counts.passed == 2
    assert snap.gate_counts.failed == 1
    assert snap.gate_counts.waived == 1
    assert snap.gate_counts.not_run == 1

    # Untrusted builder claims are ignored and never override independent verifier records
    assert snap.backed_by_independent_verifier is True
    assert snap.untrusted_builder_claims_ignored == 2

    # Critical failure suppresses aggregate score so no percentage hides a blocker
    assert snap.readiness.critical_failures_present is True
    assert snap.readiness.is_ready is False
    assert snap.readiness.decision == ReleaseDecisionStatus.BLOCKED
    assert snap.readiness.headline_state == QualityHeadlineState.CRITICAL_FAILURE
    assert snap.readiness.aggregate_score_suppressed is True
    assert snap.readiness.pass_rate_pct is None
    assert "suppressed" in snap.readiness.headline.lower()

    # Evidence items cover all 4 required categories
    assert snap.evidence_by_kind["screenshot"] == 1
    assert snap.evidence_by_kind["trace"] == 1
    assert snap.evidence_by_kind["log"] == 1
    assert snap.evidence_by_kind["report"] == 1

    # Defects have severity and remediation links
    assert len(snap.defects) >= 1
    crit = snap.defects[0]
    assert crit.defect_id == "DEF-SEC-01"
    assert crit.severity == DefectSeverity.CRITICAL
    assert crit.remediation_link == "https://enviorlab.app/remediation/DEF-SEC-01"
    assert len(crit.artifact_ids) == 1

    # All 8 L3-verified ENVIOR capabilities are explicitly reused
    assert set(snap.reused_l3_capabilities.keys()) == EXPECTED_L3_CAPABILITIES


def test_readiness_model_rejects_unmasked_score_when_critical_failure_present() -> None:
    with pytest.raises(ValidationError):
        ReleaseReadinessExplanation(
            decision=ReleaseDecisionStatus.BLOCKED,
            headline_state=QualityHeadlineState.CRITICAL_FAILURE,
            is_ready=False,
            headline="Critical failure",
            critical_failures_present=True,
            critical_failure_count=1,
            aggregate_score_suppressed=False,
            pass_rate_pct=90.0,
        )


def test_ready_with_waivers_when_no_critical_failures() -> None:
    snap = build_verification_center_snapshot(_make_sample_input(include_critical_failure=False))
    assert snap.readiness.critical_failures_present is False
    assert snap.readiness.is_ready is True
    assert snap.readiness.decision == ReleaseDecisionStatus.READY_WITH_WAIVERS
    assert snap.readiness.headline_state == QualityHeadlineState.READY_WITH_WAIVERS
    assert snap.readiness.aggregate_score_suppressed is False
    assert snap.readiness.pass_rate_pct is not None


def test_integration_with_p4_06_release_decision_dossier() -> None:
    now = datetime(2026, 12, 14, 14, 0, 0, tzinfo=UTC)
    art = GateArtifact(
        name="unit-report.json",
        path="reports/unit-report.json",
        media_type="application/json",
        sha256=_sha256("dossier-unit"),
        size_bytes=512,
    )
    dossier_input = ReleaseDossierInput(
        project_slug="vaultflow",
        release_version="2.0.0",
        evaluated_at=now,
        requirements=[
            RequirementInput(
                requirement_id="REQ-VF-1",
                title="Ledger writes are atomic",
                required_gates=["unit_tests"],
            )
        ],
        gates=[
            ReleaseGateRecord(
                gate_id="unit_tests",
                status=GateStatus.PASSED,
                mandatory=True,
                evidence_summary="All atomic ledger tests passed.",
                artifacts=[art],
                artifact_hash=art.sha256,
                tool_name="envior-independent-verifier",
                tool_version="2.0.0-p4-01",
                timestamp=now.isoformat(),
            )
        ],
        risks=[
            RiskEntry(
                risk_id="RISK-1",
                title="Key rotation manual step",
                severity=RiskSeverity.HIGH,
                description="Key rotation requires operator trigger.",
                mitigation="Automate via cron job.",
                owner="secops",
                status=RiskStatus.OPEN,
                affected_gates=["unit_tests"],
                affected_requirements=["REQ-VF-1"],
            )
        ],
        provenance=BuildProvenance(
            build_id="bld-001",
            commit_sha="abcdef1234567",
            branch="main",
            built_at=now,
            builder_identity="envior-ci",
            source_repo="https://github.com/envior/vaultflow",
            artifact_digest_sha256=_sha256("vaultflow-image"),
            reused_l3_capabilities=sorted(EXPECTED_L3_CAPABILITIES),
        ),
        deployment_rollback_proof=DeploymentRollbackProof(
            environment="staging",
            deployment_id="dep-1",
            deployed_at=now,
            health_verified=True,
            smoke_test_passed=True,
            rollback_tested=True,
            rollback_verified=True,
            rollback_target_version="1.9.0",
        ),
        policy=ReleasePolicy(
            mandatory_gates=["unit_tests"],
            require_deployment_rollback_proof=True,
            require_human_approval_for_high_risk=False,
        ),
    )
    dossier = build_release_dossier(dossier_input)

    snap = build_verification_center_snapshot(
        VerificationCenterInput(
            project_slug="vaultflow",
            release_version="2.0.0",
            evaluated_at=now,
            dossier=dossier,
        )
    )
    assert snap.source_dossier_id == dossier.dossier_id
    assert len(snap.requirement_matrix) == 1
    assert snap.requirement_matrix[0].overall_state == VerificationGateState.PASSED
    assert any(
        d.defect_id == "def-risk-RISK-1" and d.severity == DefectSeverity.HIGH for d in snap.defects
    )


def test_verification_center_api_and_ui_routes() -> None:
    reset_verification_center_registry()
    client = TestClient(app)

    # 1. Verify L3 capabilities endpoint
    cap_resp = client.get("/api/v1/verification-center/capabilities/l3")
    assert cap_resp.status_code == 200
    assert set(cap_resp.json().keys()) == EXPECTED_L3_CAPABILITIES

    # 2. Create session via API
    payload = _make_sample_input(include_critical_failure=True).model_dump(mode="json")
    create_resp = client.post("/api/v1/verification-center/sessions", json=payload)
    assert create_resp.status_code == 201
    created = create_resp.json()
    session_id = created["session_id"]

    # 3. List sessions
    list_resp = client.get("/api/v1/verification-center/sessions")
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 1
    assert list_resp.json()[0]["aggregate_score_suppressed"] is True

    # 4. Requirement-to-gate matrix endpoint
    matrix_resp = client.get(f"/api/v1/verification-center/sessions/{session_id}/matrix")
    assert matrix_resp.status_code == 200
    assert matrix_resp.json()["backed_by_independent_verifier"] is True
    assert len(matrix_resp.json()["rows"]) == 4

    # 5. Evidence viewer list + filter + open specific evidence artifact
    ev_all = client.get(f"/api/v1/verification-center/sessions/{session_id}/evidence")
    assert ev_all.status_code == 200
    assert ev_all.json()["count"] == 4

    ev_screenshots = client.get(
        f"/api/v1/verification-center/sessions/{session_id}/evidence?kind=screenshot"
    )
    assert ev_screenshots.status_code == 200
    assert ev_screenshots.json()["count"] == 1
    screenshot_id = ev_screenshots.json()["items"][0]["artifact_id"]

    opened = client.get(
        f"/api/v1/verification-center/sessions/{session_id}/evidence/{screenshot_id}"
    )
    assert opened.status_code == 200
    opened_body = opened.json()
    assert opened_body["artifact"]["kind"] == "screenshot"
    assert opened_body["gate"]["gate_id"] == "e2e_user_journeys"
    assert "REQ-001" in opened_body["linked_requirements"]

    # 6. Defects endpoint filtered by critical severity
    defects_resp = client.get(
        f"/api/v1/verification-center/sessions/{session_id}/defects?severity=critical"
    )
    assert defects_resp.status_code == 200
    assert defects_resp.json()["count"] == 1
    assert defects_resp.json()["defects"][0]["remediation_link"].startswith("https://")

    # 7. Release readiness explanation endpoint
    readiness_resp = client.get(f"/api/v1/verification-center/sessions/{session_id}/readiness")
    assert readiness_resp.status_code == 200
    assert readiness_resp.json()["critical_failures_present"] is True
    assert readiness_resp.json()["pass_rate_pct"] is None

    # 8. Server-rendered HTML UI route
    ui_resp = client.get(f"/ui/verification-center?session_id={session_id}")
    assert ui_resp.status_code == 200
    assert "ENVIOR Verification Center" in ui_resp.text
    assert "Requirement-to-Gate Matrix" in ui_resp.text
    assert "Evidence Viewer" in ui_resp.text
    assert session_id in ui_resp.text


def test_gate_check_result_from_p4_01_auto_generates_critical_defect() -> None:
    now = datetime(2026, 12, 14, 15, 0, 0, tzinfo=UTC)
    art = GateArtifact(
        name="auth-trace.log",
        path="logs/auth-trace.log",
        media_type="text/plain",
        sha256=_sha256("auth-fail-log"),
        size_bytes=256,
    )
    gate_result = GateCheckResult(
        gate_id="auth_authorization",
        status=GateStatus.FAILED,
        expected_result="403 Forbidden for unauthenticated admin call",
        actual_result="200 OK returned without token",
        artifacts=[art],
        artifact_hash=art.sha256,
        evidence_summary="Admin route lacked auth dependency.",
    )
    snap = build_verification_center_snapshot(
        VerificationCenterInput(
            project_slug="ops-portal",
            release_version="0.9.0",
            evaluated_at=now,
            gate_results=[gate_result],
        )
    )
    assert snap.readiness.critical_failures_present is True
    assert snap.readiness.pass_rate_pct is None
    assert len(snap.defects) == 1
    assert snap.defects[0].severity == DefectSeverity.CRITICAL
    assert snap.defects[0].gate_id == "auth_authorization"
    assert snap.defects[0].remediation_link.endswith("/gates/auth_authorization")
    assert len(snap.defects[0].artifact_ids) == 1
