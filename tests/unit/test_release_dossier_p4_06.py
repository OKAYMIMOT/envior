"""Unit and API tests for P4-06 — Release Decision and Evidence Dossier."""

from __future__ import annotations

import hashlib
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from packages.common_models.evidence_compiler import (
    CompiledCriterion,
    EvidenceType,
    QualityGate,
    VerificationPlan,
)
from packages.common_models.release_dossier import (
    ApprovalDecision,
    BuildProvenance,
    DeploymentRollbackProof,
    HumanApprovalRecord,
    KnownLimitation,
    ReleaseDecisionStatus,
    ReleaseDossierInput,
    ReleaseGateRecord,
    ReleasePolicy,
    ReleaseWaiver,
    RequirementEvidenceStatus,
    RequirementInput,
    RiskEntry,
    RiskSeverity,
    RiskStatus,
    WaiverScopeType,
)
from workers.testing.evidence_contract_verifier import (
    EvidenceContractReport,
    GateArtifact,
    GateCheckResult,
    GateStatus,
    VerifierProvenance,
)
from workers.testing.release_dossier import (
    L3_VERIFIED_CAPABILITIES,
    build_release_dossier,
    gate_records_from_contract_report,
    regenerate_dossier,
    requirements_from_verification_plan,
    verify_dossier_regeneration,
)

CONTROL_PLANE_DIR = Path(__file__).resolve().parents[2] / "apps" / "control-plane"
if str(CONTROL_PLANE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE_DIR))

from app.release_dossier_routes import (  # noqa: E402
    reset_release_dossier_registry,
)
from app.release_dossier_routes import (  # noqa: E402
    router as release_dossier_router,
)

_EVAL_TIME = datetime(2026, 12, 14, 12, 0, 0, tzinfo=UTC)
_DIGEST_A = hashlib.sha256(b"artifact-a").hexdigest()
_DIGEST_B = hashlib.sha256(b"artifact-b").hexdigest()
_DIGEST_BUILD = hashlib.sha256(b"build-tarball").hexdigest()


def _make_artifact(name: str, digest: str = _DIGEST_A) -> GateArtifact:
    return GateArtifact(
        name=name,
        path=f"artifacts/{name}.json",
        media_type="application/json",
        sha256=digest,
        size_bytes=512,
    )


def _make_provenance() -> BuildProvenance:
    return BuildProvenance(
        build_id="build-2026-12-14-001",
        commit_sha="3e8171ba9c8ff9a3",
        branch="main",
        built_at=_EVAL_TIME - timedelta(minutes=15),
        builder_identity="envior-foundry-ci",
        source_repo="https://github.com/envior/sample-service",
        artifact_digest_sha256=_DIGEST_BUILD,
        dependencies_digest_sha256=_DIGEST_B,
        environment={"python": "3.12", "os": "linux"},
        reused_l3_capabilities=sorted(L3_VERIFIED_CAPABILITIES.keys()),
    )


def _make_proof(*, complete: bool = True) -> DeploymentRollbackProof:
    return DeploymentRollbackProof(
        environment="staging",
        deployment_id="dep-2026-12-14-01",
        deployed_at=_EVAL_TIME - timedelta(minutes=10),
        health_verified=True,
        smoke_test_passed=True,
        rollback_tested=complete,
        rollback_verified=complete,
        rollback_target_version="v1.0.0",
        rollback_duration_seconds=18.5 if complete else None,
        artifact_hashes=[_DIGEST_A],
        notes="Staging deploy and rollback verified.",
    )


def _make_base_input(
    *,
    gates: list[ReleaseGateRecord] | None = None,
    requirements: list[RequirementInput] | None = None,
    risks: list[RiskEntry] | None = None,
    waivers: list[ReleaseWaiver] | None = None,
    proof: DeploymentRollbackProof | None = None,
    include_proof: bool = True,
    limitations: list[KnownLimitation] | None = None,
    approvals: list[HumanApprovalRecord] | None = None,
    policy: ReleasePolicy | None = None,
) -> ReleaseDossierInput:
    default_gates = [
        ReleaseGateRecord(
            gate_id="unit_tests",
            status=GateStatus.PASSED,
            mandatory=True,
            evidence_summary="42/42 unit tests passed",
            artifacts=[_make_artifact("unit-tests")],
            artifact_hash=_DIGEST_A,
        ),
        ReleaseGateRecord(
            gate_id="security_vulnerability",
            status=GateStatus.PASSED,
            mandatory=True,
            evidence_summary="0 high/critical vulnerabilities",
            artifacts=[_make_artifact("security-scan", _DIGEST_B)],
            artifact_hash=_DIGEST_B,
        ),
        ReleaseGateRecord(
            gate_id="deployment_rollback",
            status=GateStatus.PASSED,
            mandatory=True,
            evidence_summary="Deployment and rollback verified in staging",
            artifacts=[_make_artifact("deploy-proof")],
            artifact_hash=_DIGEST_A,
        ),
    ]
    default_reqs = [
        RequirementInput(
            requirement_id="REQ-001",
            title="Authenticated order creation",
            priority="must",
            mandatory=True,
            acceptance_criteria=["POST /orders returns 201 and persists record"],
            required_gates=["unit_tests", "security_vulnerability"],
            test_ids=["test_create_order_201"],
        ),
    ]
    return ReleaseDossierInput(
        project_slug="atlas-orders",
        release_version="1.1.0",
        evaluated_at=_EVAL_TIME,
        requirements=default_reqs if requirements is None else requirements,
        gates=default_gates if gates is None else gates,
        risks=risks or [],
        waivers=waivers or [],
        provenance=_make_provenance(),
        deployment_rollback_proof=(
            proof if proof is not None else (_make_proof() if include_proof else None)
        ),
        known_limitations=limitations
        or [
            KnownLimitation(
                limitation_id="LIM-01",
                summary="CSV export limited to 10,000 rows per request",
                impact="Large exports require pagination",
                workaround="Use date-range filter",
                affected_requirements=["REQ-001"],
                tracking_ref="ENV-412",
            )
        ],
        human_approvals=approvals or [],
        policy=policy
        or ReleasePolicy(
            mandatory_gates=["unit_tests", "security_vulnerability", "deployment_rollback"],
            require_deployment_rollback_proof=True,
        ),
    )


def test_ready_release_dossier_and_user_summary() -> None:
    dossier = build_release_dossier(_make_base_input())

    assert dossier.decision == ReleaseDecisionStatus.READY
    assert dossier.is_ready is True
    assert dossier.blocking_reasons == []
    assert dossier.missing_mandatory_gates == []
    assert dossier.failed_mandatory_gates == []
    assert len(dossier.requirement_matrix) == 1
    assert dossier.requirement_matrix[0].status == RequirementEvidenceStatus.VERIFIED
    assert _DIGEST_A in dossier.requirement_matrix[0].artifact_hashes
    assert _DIGEST_B in dossier.requirement_matrix[0].artifact_hashes

    # User-facing summary explains what works, what does not, and what remains uncertain
    assert "READY" in dossier.user_summary.headline
    assert any("unit_tests" in line for line in dossier.user_summary.what_works)
    assert dossier.user_summary.what_does_not_work == []
    assert any("LIM-01" in line for line in dossier.user_summary.what_remains_uncertain)
    assert "## What Works" in dossier.user_summary.markdown_report
    assert "## What Does Not Work" in dossier.user_summary.markdown_report
    assert "## What Remains Uncertain" in dossier.user_summary.markdown_report
    assert "## Requirement-to-Evidence Matrix" in dossier.user_summary.markdown_report


def test_missing_mandatory_gate_always_blocks_release() -> None:
    # Omit deployment_rollback from gates even though it is mandatory in policy
    partial_gates = [
        ReleaseGateRecord(
            gate_id="unit_tests",
            status=GateStatus.PASSED,
            mandatory=True,
            evidence_summary="All unit tests passed",
            artifacts=[_make_artifact("unit")],
        ),
        ReleaseGateRecord(
            gate_id="security_vulnerability",
            status=GateStatus.NOT_RUN,
            mandatory=True,
            evidence_summary="Scanner was not executed",
        ),
    ]
    dossier = build_release_dossier(_make_base_input(gates=partial_gates))

    assert dossier.decision == ReleaseDecisionStatus.BLOCKED
    assert dossier.is_ready is False
    assert "security_vulnerability" in dossier.missing_mandatory_gates
    assert "deployment_rollback" in dossier.missing_mandatory_gates
    assert len(dossier.blocking_reasons) >= 2
    assert dossier.requirement_matrix[0].status == RequirementEvidenceStatus.MISSING_EVIDENCE


def test_empty_gates_cannot_be_marked_ready() -> None:
    dossier = build_release_dossier(
        _make_base_input(
            gates=[],
            requirements=[],
            policy=ReleasePolicy(mandatory_gates=[], require_deployment_rollback_proof=False),
        )
    )
    assert dossier.decision == ReleaseDecisionStatus.BLOCKED
    assert dossier.is_ready is False
    assert len(dossier.missing_mandatory_gates) == 18


def test_waiver_validation_enforces_explicit_scope_and_time_bounds() -> None:
    # Wildcard target is rejected
    with pytest.raises(ValidationError, match="wildcards are forbidden"):
        ReleaseWaiver(
            waiver_id="W-WILD",
            scope_type=WaiverScopeType.GATE,
            target_id="*",
            scope_description="Attempt to waive all gates globally",
            justification="Too broad and should be rejected",
            approved_by="release-lead",
            issued_at=_EVAL_TIME - timedelta(hours=1),
            expires_at=_EVAL_TIME + timedelta(days=7),
            mitigation_plan="None provided",
        )

    # expires_at <= issued_at is rejected
    with pytest.raises(ValidationError, match="strictly after issued_at"):
        ReleaseWaiver(
            waiver_id="W-BAD-TIME",
            scope_type=WaiverScopeType.GATE,
            target_id="performance_resource_limits",
            scope_description="Scoped waiver for latency gate",
            justification="Temporary latency spike during load migration",
            approved_by="release-lead",
            issued_at=_EVAL_TIME,
            expires_at=_EVAL_TIME,
            mitigation_plan="Fix query index in next sprint",
        )

    # Duration exceeding 90 days is rejected
    with pytest.raises(ValidationError, match="cannot exceed 90 days"):
        ReleaseWaiver(
            waiver_id="W-TOO-LONG",
            scope_type=WaiverScopeType.GATE,
            target_id="performance_resource_limits",
            scope_description="Scoped waiver for latency gate",
            justification="Temporary latency spike during load migration",
            approved_by="release-lead",
            issued_at=_EVAL_TIME,
            expires_at=_EVAL_TIME + timedelta(days=120),
            mitigation_plan="Fix query index in next sprint",
        )


def test_expired_waiver_does_not_unblock_failed_gate() -> None:
    gates = [
        ReleaseGateRecord(
            gate_id="unit_tests",
            status=GateStatus.PASSED,
            mandatory=True,
            evidence_summary="Passed",
        ),
        ReleaseGateRecord(
            gate_id="performance_resource_limits",
            status=GateStatus.FAILED,
            mandatory=True,
            waivable=True,
            evidence_summary="p95 latency 420ms > 300ms",
        ),
    ]
    expired_waiver = ReleaseWaiver(
        waiver_id="W-EXP-01",
        scope_type=WaiverScopeType.GATE,
        target_id="performance_resource_limits",
        scope_description="Allow temporary 450ms p95 in staging release 1.1.0",
        justification="Index backfill completes in 48 hours",
        approved_by="eng-director",
        issued_at=_EVAL_TIME - timedelta(days=10),
        expires_at=_EVAL_TIME - timedelta(hours=1),
        mitigation_plan="Monitor p95 alerts and run backfill job",
    )
    dossier = build_release_dossier(
        _make_base_input(
            gates=gates,
            requirements=[],
            waivers=[expired_waiver],
            policy=ReleasePolicy(
                mandatory_gates=["unit_tests", "performance_resource_limits"],
                require_deployment_rollback_proof=True,
            ),
        )
    )
    assert dossier.decision == ReleaseDecisionStatus.BLOCKED
    assert dossier.is_ready is False
    assert "performance_resource_limits" in dossier.failed_mandatory_gates
    assert dossier.waiver_evaluations[0].active is False
    assert "expired" in dossier.waiver_evaluations[0].reason.lower()


def test_active_waiver_requires_human_approval_then_ready_with_waivers() -> None:
    gates = [
        ReleaseGateRecord(
            gate_id="unit_tests",
            status=GateStatus.PASSED,
            mandatory=True,
            evidence_summary="Passed",
        ),
        ReleaseGateRecord(
            gate_id="performance_resource_limits",
            status=GateStatus.FAILED,
            mandatory=True,
            waivable=True,
            evidence_summary="p95 latency 380ms > 300ms",
        ),
    ]
    active_waiver = ReleaseWaiver(
        waiver_id="W-ACT-01",
        scope_type=WaiverScopeType.GATE,
        target_id="performance_resource_limits",
        scope_description="Allow 380ms p95 for release 1.1.0 only",
        justification="Cache warm-up optimization scheduled in PR P4-07",
        approved_by="vp-eng",
        issued_at=_EVAL_TIME - timedelta(hours=2),
        expires_at=_EVAL_TIME + timedelta(days=7),
        mitigation_plan="Track p95 dashboard and rollback if >500ms",
    )
    policy = ReleasePolicy(
        mandatory_gates=["unit_tests", "performance_resource_limits"],
        require_deployment_rollback_proof=True,
        require_human_approval_for_waivers=True,
    )

    # Without approval -> PENDING_APPROVAL
    pending_dossier = build_release_dossier(
        _make_base_input(gates=gates, requirements=[], waivers=[active_waiver], policy=policy)
    )
    assert pending_dossier.decision == ReleaseDecisionStatus.PENDING_APPROVAL
    assert pending_dossier.is_ready is False
    assert pending_dossier.human_approval_required is True
    assert "performance_resource_limits" in pending_dossier.waived_gates

    # With approved human sign-off -> READY_WITH_WAIVERS
    approved_dossier = build_release_dossier(
        _make_base_input(
            gates=gates,
            requirements=[],
            waivers=[active_waiver],
            approvals=[
                HumanApprovalRecord(
                    approval_id="APP-REL-1",
                    role="release-manager",
                    required_reason="Active waiver W-ACT-01 requires human sign-off",
                    decision=ApprovalDecision.APPROVED,
                    approver="alice@envior.dev",
                    decided_at=_EVAL_TIME,
                    comment="Approved for 7-day window",
                )
            ],
            policy=policy,
        )
    )
    assert approved_dossier.decision == ReleaseDecisionStatus.READY_WITH_WAIVERS
    assert approved_dossier.is_ready is True

    # With rejected human sign-off -> BLOCKED
    rejected_dossier = build_release_dossier(
        _make_base_input(
            gates=gates,
            requirements=[],
            waivers=[active_waiver],
            approvals=[
                HumanApprovalRecord(
                    approval_id="APP-REL-1",
                    role="release-manager",
                    required_reason="Active waiver W-ACT-01 requires human sign-off",
                    decision=ApprovalDecision.REJECTED,
                    approver="bob@envior.dev",
                    decided_at=_EVAL_TIME,
                    comment="Latency regression is unacceptable",
                )
            ],
            policy=policy,
        )
    )
    assert rejected_dossier.decision == ReleaseDecisionStatus.BLOCKED
    assert rejected_dossier.is_ready is False
    assert "APP-REL-1" in rejected_dossier.rejected_approvals


def test_incomplete_deployment_rollback_proof_blocks_release() -> None:
    dossier = build_release_dossier(_make_base_input(proof=_make_proof(complete=False)))
    assert dossier.decision == ReleaseDecisionStatus.BLOCKED
    assert dossier.is_ready is False
    assert any("rollback_tested" in r for r in dossier.blocking_reasons)


def test_open_critical_risk_blocks_and_high_risk_requires_approval() -> None:
    critical_risk = RiskEntry(
        risk_id="RISK-CRIT-1",
        title="Unpatched SSRF vector in webhook worker",
        severity=RiskSeverity.CRITICAL,
        description="Outbound URL validation bypass possible",
        mitigation="Apply allowlist before production deploy",
        owner="sec-team",
        status=RiskStatus.OPEN,
    )
    blocked = build_release_dossier(_make_base_input(risks=[critical_risk]))
    assert blocked.decision == ReleaseDecisionStatus.BLOCKED
    assert any("RISK-CRIT-1" in r for r in blocked.blocking_reasons)

    high_risk = RiskEntry(
        risk_id="RISK-HIGH-1",
        title="Elevated memory usage under 5x burst",
        severity=RiskSeverity.HIGH,
        description="Peak RSS reaches 85% of container limit",
        mitigation="Horizontal autoscaler configured at 70%",
        owner="sre-team",
        status=RiskStatus.OPEN,
    )
    pending = build_release_dossier(_make_base_input(risks=[high_risk]))
    assert pending.decision == ReleaseDecisionStatus.PENDING_APPROVAL
    assert pending.human_approval_required is True


def test_independent_regeneration_is_deterministic() -> None:
    dossier = build_release_dossier(_make_base_input())
    regenerated = regenerate_dossier(dossier.canonical_input)
    check = verify_dossier_regeneration(dossier)

    assert regenerated.dossier_id == dossier.dossier_id
    assert regenerated.content_sha256 == dossier.content_sha256
    assert regenerated.decision == dossier.decision
    assert check.reproducible is True
    assert check.decision_matches is True
    assert check.differences == []


def test_adapters_from_p4_01_and_p1_04_and_l3_capabilities() -> None:
    gate_result = GateCheckResult(
        gate_id="unit_tests",
        status=GateStatus.PASSED,
        expected_result="All unit tests pass",
        actual_result="10/10 passed",
        artifacts=[_make_artifact("pytest")],
        artifact_hash=_DIGEST_A,
        evidence_summary="10/10 unit tests passed",
    )
    report = EvidenceContractReport(
        project_slug="demo",
        approved=True,
        gate_results={"unit_tests": gate_result},
        passed_gates=["unit_tests"],
        failed_gates=[],
        not_run_gates=[],
        acceptance_results=[],
        unmet_acceptance_criteria=[],
        provenance=VerifierProvenance(
            tool_name="envior-independent-verifier",
            tool_version="2.0.0-p4-01",
            commit="abc1234",
            timestamp=_EVAL_TIME.isoformat(),
            environment={"python": "3.12"},
            artifact_hash=_DIGEST_A,
        ),
        verdict_reason="Passed",
    )
    records = gate_records_from_contract_report(report, mandatory_gates=["unit_tests"])
    assert len(records) == 1
    assert records[0].gate_id == "unit_tests"
    assert records[0].mandatory is True

    plan = VerificationPlan(
        contract_id="c-1",
        contract_version="1.0",
        criteria=[
            CompiledCriterion(
                criterion_id="CRIT-1",
                requirement_id="REQ-100",
                observable_statement="Verify GET /health returns 200 JSON",
                evidence_types=[EvidenceType.UNIT],
                test_ids=["test_health_200"],
                quality_gates=[QualityGate.GATE_UNIT_TESTS],
            )
        ],
        requirement_index={"REQ-100": ["CRIT-1"]},
        implementation_ready=True,
    )
    reqs = requirements_from_verification_plan(plan)
    assert len(reqs) == 1
    assert reqs[0].requirement_id == "REQ-100"
    assert reqs[0].test_ids == ["test_health_200"]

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
    assert expected_l3.issubset(set(L3_VERIFIED_CAPABILITIES.keys()))


def test_control_plane_api_routes_end_to_end() -> None:
    reset_release_dossier_registry()
    app = FastAPI()
    app.include_router(release_dossier_router)
    client = TestClient(app)

    # L3 capabilities endpoint
    cap_resp = client.get("/api/v1/testing/release-dossier/capabilities/l3")
    assert cap_resp.status_code == 200
    assert "instructor-api-subsystem" in cap_resp.json()

    # Evaluate a dossier that requires human approval
    dossier_in = _make_base_input(
        approvals=[
            HumanApprovalRecord(
                approval_id="APP-1",
                role="release-lead",
                required_reason="Production release sign-off",
                decision=ApprovalDecision.PENDING,
            )
        ]
    )
    eval_resp = client.post(
        "/api/v1/testing/release-dossier/evaluate",
        json=dossier_in.model_dump(mode="json"),
    )
    assert eval_resp.status_code == 201
    created = eval_resp.json()
    dossier_id = created["dossier_id"]
    assert created["decision"] == "pending_approval"
    assert created["is_ready"] is False

    # List & get dossier + summary
    list_resp = client.get("/api/v1/testing/release-dossier/dossiers")
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 1

    get_resp = client.get(f"/api/v1/testing/release-dossier/dossiers/{dossier_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["dossier_id"] == dossier_id

    summary_resp = client.get(f"/api/v1/testing/release-dossier/dossiers/{dossier_id}/summary")
    assert summary_resp.status_code == 200
    assert "what_works" in summary_resp.json()
    assert "what_does_not_work" in summary_resp.json()
    assert "what_remains_uncertain" in summary_resp.json()

    # Independent regeneration endpoint
    regen_resp = client.post(f"/api/v1/testing/release-dossier/dossiers/{dossier_id}/regenerate")
    assert regen_resp.status_code == 200
    assert regen_resp.json()["reproducible"] is True

    # Regenerate directly from canonical snapshot
    snap_resp = client.post(
        "/api/v1/testing/release-dossier/regenerate-from-snapshot",
        json=created["canonical_input"],
    )
    assert snap_resp.status_code == 200
    assert snap_resp.json()["content_sha256"] == created["content_sha256"]

    # Record human approval -> transitions to READY
    approve_resp = client.post(
        f"/api/v1/testing/release-dossier/dossiers/{dossier_id}/approvals",
        json={
            "approval_id": "APP-1",
            "decision": "approved",
            "approver": "miles@envior.dev",
            "comment": "All checks verified",
        },
    )
    assert approve_resp.status_code == 200
    assert approve_resp.json()["decision"] == "ready"
    assert approve_resp.json()["is_ready"] is True

    # 404 on unknown dossier
    missing_resp = client.get("/api/v1/testing/release-dossier/dossiers/does-not-exist")
    assert missing_resp.status_code == 404
