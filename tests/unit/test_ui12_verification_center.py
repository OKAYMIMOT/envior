"""UI-12 — Verification Center Unit & API Tests.

Verifies Master Spec Section 7.6 guarantees:
- Canonical 6-state status model: PASS, FAIL, NOT_RUN, BLOCKED, WAIVED, STALE.
- Never collapses NOT_RUN, BLOCKED, WAIVED, or STALE into PASS.
- Every gate carries its own independent evidence contract; a passing basic_health_check
  never implies auth, persistence, accessibility, security, performance, or browser passed.
- Automatic STALE detection when evidence commit SHA differs from active build commit SHA.
- Server-enforced waiver recording (rejects waiving non-waivable critical security gates).
- Project-scoped API (/api/v1/projects/{project_id}/verification-center) & HTML UI routes.
- Reuse of all 8 L3-verified ENVIOR capabilities.
"""

from __future__ import annotations

import hashlib
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.common_models.release_dossier import (
    ReleaseGateRecord,
    ReleaseWaiver,
    RequirementInput,
    RiskEntry,
    RiskSeverity,
    RiskStatus,
    WaiverScopeType,
)
from packages.common_models.verification_center import (
    BuildEnvironmentIdentity,
    CanonicalVerificationStatus,
    GateArtifact,
    InvalidateEvidenceRequest,
    ReproducibilityInfo,
    VerificationCenterInput,
    WaiverCreateRequest,
)
from packages.foundry_ui.verification_center import (
    BASELINE_INDEPENDENT_GATES,
    DEFAULT_GATE_EVIDENCE_CONTRACTS,
    L3_VERIFIED_CAPABILITIES,
    build_project_baseline_snapshot,
    build_verification_center_snapshot,
    render_verification_center_html,
)
from workers.testing.evidence_contract_verifier import GateStatus

CONTROL_PLANE_DIR = Path(__file__).resolve().parents[2] / "apps" / "control-plane"
if str(CONTROL_PLANE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE_DIR))

from app.verification_center_routes import (  # noqa: E402
    reset_verification_center_registry,
)
from app.verification_center_routes import (  # noqa: E402
    router as verification_center_router,
)

REQUIRED_L3_CAPABILITIES = {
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


def _make_artifact(name: str, media_type: str = "application/json") -> GateArtifact:
    return GateArtifact(
        name=name,
        path=f"artifacts/{name}",
        media_type=media_type,
        sha256=_sha256(name),
        size_bytes=256,
    )


def _make_gate(
    gate_id: str,
    status: GateStatus,
    *,
    mandatory: bool = True,
    waivable: bool = False,
    summary: str = "Independent verifier check completed.",
) -> ReleaseGateRecord:
    art = _make_artifact(f"{gate_id}-report.json")
    return ReleaseGateRecord(
        gate_id=gate_id,
        status=status,
        mandatory=mandatory,
        waivable=waivable,
        evidence_summary=summary,
        artifacts=[art],
        artifact_hash=art.sha256,
        tool_name="envior-verifier",
        tool_version="2.0.0",
        timestamp="2026-12-14T16:00:00Z",
    )


def _build_test_client() -> TestClient:
    reset_verification_center_registry()
    app = FastAPI()
    app.include_router(verification_center_router)
    return TestClient(app)


def test_reuses_all_eight_l3_verified_capabilities() -> None:
    assert REQUIRED_L3_CAPABILITIES.issubset(set(L3_VERIFIED_CAPABILITIES.keys()))
    for cap in REQUIRED_L3_CAPABILITIES:
        assert L3_VERIFIED_CAPABILITIES[cap]["maturity"] == "L3"


def test_six_canonical_states_never_collapse_into_pass() -> None:
    now = datetime(2026, 12, 14, 16, 0, 0, tzinfo=UTC)
    env = BuildEnvironmentIdentity(
        commit_sha="aaa111122223333",
        build_id="build-42",
        environment_name="staging-sandbox",
        branch="feat/ui-12",
    )
    waiver = ReleaseWaiver(
        waiver_id="wav-perf-01",
        scope_type=WaiverScopeType.GATE,
        target_id="performance_slo",
        scope_description="Temporary staging waiver for performance_slo gate",
        approved_by="staff-engineer",
        justification="Load generator maintenance window; manual benchmark verified.",
        mitigation_plan="Re-run after maintenance window.",
        issued_at=now - timedelta(hours=1),
        expires_at=now + timedelta(days=7),
    )

    payload = VerificationCenterInput(
        project_slug="envior-ui12",
        release_version="1.2.0",
        evaluated_at=now,
        environment_identity=env,
        gate_records=[
            _make_gate("unit_tests", GateStatus.PASSED),
            _make_gate("security_vulnerability", GateStatus.FAILED, mandatory=True, waivable=False),
            _make_gate("performance_slo", GateStatus.FAILED, mandatory=False, waivable=True),
            _make_gate("browser_e2e", GateStatus.PASSED, mandatory=True, waivable=False),
        ],
        gate_commit_shas={
            "unit_tests": "aaa111122223333",
            "security_vulnerability": "aaa111122223333",
            "performance_slo": "aaa111122223333",
            "browser_e2e": "old000011112222",  # mismatched -> STALE
        },
        blocked_gates={
            "persistence_migrations": "PostgreSQL test container quota exhausted",
        },
        requirements=[
            RequirementInput(
                requirement_id="REQ-1",
                title="Core unit suite passes",
                required_gates=["unit_tests"],
            ),
            RequirementInput(
                requirement_id="REQ-2",
                title="Database migrations verified",
                required_gates=["persistence_migrations"],
            ),
            RequirementInput(
                requirement_id="REQ-3",
                title="Browser E2E fresh on current commit",
                required_gates=["browser_e2e"],
            ),
            RequirementInput(
                requirement_id="REQ-4",
                title="Accessibility audit executed",
                required_gates=["accessibility_wcag"],
            ),
        ],
        waivers=[waiver],
        risks=[
            RiskEntry(
                risk_id="risk-01",
                title="Unverified WCAG contrast on modal",
                description="Modal contrast not audited yet.",
                severity=RiskSeverity.MEDIUM,
                status=RiskStatus.OPEN,
                owner="qa-lead",
                mitigation="Run axe-core accessibility gate.",
            )
        ],
    )

    snap = build_verification_center_snapshot(payload)
    by_gate = {g.gate_id: g for g in snap.gates}

    assert by_gate["unit_tests"].canonical_status == CanonicalVerificationStatus.PASS
    assert by_gate["security_vulnerability"].canonical_status == CanonicalVerificationStatus.FAIL
    assert by_gate["accessibility_wcag"].canonical_status == CanonicalVerificationStatus.NOT_RUN
    assert by_gate["persistence_migrations"].canonical_status == CanonicalVerificationStatus.BLOCKED
    assert by_gate["performance_slo"].canonical_status == CanonicalVerificationStatus.WAIVED
    assert by_gate["browser_e2e"].canonical_status == CanonicalVerificationStatus.STALE

    assert snap.gate_counts.passed == 1
    assert snap.gate_counts.failed == 1
    assert snap.gate_counts.not_run == 1
    assert snap.gate_counts.blocked == 1
    assert snap.gate_counts.waived == 1
    assert snap.gate_counts.stale == 1
    assert snap.gate_counts.total == 6

    # Critical failure suppresses aggregate score and blocks readiness
    assert snap.readiness.is_ready is False
    assert snap.readiness.aggregate_score_suppressed is True
    assert snap.readiness.pass_rate_pct is None
    assert "accessibility_wcag" in snap.not_run_checks
    assert "persistence_migrations" in snap.blocked_checks
    assert "browser_e2e" in snap.stale_checks
    assert len(snap.waiver_records) == 1
    assert len(snap.unresolved_risks) == 1


def test_passing_health_check_never_implies_other_gates_passed() -> None:
    payload = VerificationCenterInput(
        project_slug="health-only-app",
        gate_records=[_make_gate("basic_health_check", GateStatus.PASSED)],
        gate_contracts={
            gid: DEFAULT_GATE_EVIDENCE_CONTRACTS[gid] for gid in BASELINE_INDEPENDENT_GATES
        },
    )
    snap = build_verification_center_snapshot(payload)
    by_gate = {g.gate_id: g for g in snap.gates}

    assert by_gate["basic_health_check"].canonical_status == CanonicalVerificationStatus.PASS
    for independent_gate in (
        "auth_authorization",
        "persistence_migrations",
        "accessibility_wcag",
        "security_vulnerability",
        "performance_slo",
        "browser_e2e",
    ):
        assert by_gate[independent_gate].canonical_status == CanonicalVerificationStatus.NOT_RUN
        assert (
            independent_gate in by_gate["basic_health_check"].evidence_contract.independent_of_gates
        )
    assert snap.readiness.is_ready is False


def test_project_baseline_is_honest_not_run() -> None:
    baseline = build_project_baseline_snapshot("fresh-project")
    assert baseline.project_slug == "fresh-project"
    assert baseline.gate_counts.passed == 0
    assert baseline.gate_counts.not_run == len(BASELINE_INDEPENDENT_GATES)
    assert baseline.readiness.is_ready is False
    assert baseline.is_simulated is False


def test_api_project_verification_waivers_and_invalidation() -> None:
    client = _build_test_client()

    # 1. Project with no sessions yet returns honest NOT_RUN baseline
    res_base = client.get("/api/v1/projects/atlasdesk/verification-center")
    assert res_base.status_code == 200
    base_data = res_base.json()
    assert base_data["gate_counts"]["passed"] == 0
    assert base_data["gate_counts"]["not_run"] == len(BASELINE_INDEPENDENT_GATES)
    assert base_data["readiness"]["is_ready"] is False

    # 2. Create a real verification session with build identity & reproducibility
    create_payload = VerificationCenterInput(
        project_slug="atlasdesk",
        release_version="2.1.0",
        environment_identity=BuildEnvironmentIdentity(
            commit_sha="c0ffee11223344",
            build_id="bld-900",
            environment_name="poc-lab",
        ),
        gate_records=[
            _make_gate("unit_tests", GateStatus.PASSED, mandatory=True, waivable=False),
            _make_gate("performance_slo", GateStatus.FAILED, mandatory=False, waivable=True),
        ],
        gate_reproducibility={
            "unit_tests": ReproducibilityInfo(
                command="pytest tests/unit -q",
                tool_name="pytest",
                tool_version="9.2.0",
                agent_actor="verifier-worker-01",
            )
        },
    ).model_dump(mode="json")

    res_create = client.post("/api/v1/verification-center/sessions", json=create_payload)
    assert res_create.status_code == 201
    created = res_create.json()
    sid = created["session_id"]

    # Project route now returns the live session
    res_proj = client.get("/api/v1/projects/atlasdesk/verification-center")
    assert res_proj.status_code == 200
    assert res_proj.json()["session_id"] == sid

    # 3. Server rejects waiving a mandatory non-waivable gate
    bad_waiver = WaiverCreateRequest(
        target_id="unit_tests",
        scope_type="gate",
        approved_by="user-a",
        reason="Trying to bypass mandatory unit tests",
    ).model_dump(mode="json")
    res_reject = client.post(f"/api/v1/verification-center/sessions/{sid}/waivers", json=bad_waiver)
    assert res_reject.status_code == 422

    # 4. Waiving a waivable non-mandatory gate succeeds
    good_waiver = WaiverCreateRequest(
        target_id="performance_slo",
        scope_type="gate",
        approved_by="release-lead",
        reason="Latency spike isolated to warm-up cache; accepted for staging.",
        review_condition="Re-measure before GA",
    ).model_dump(mode="json")
    res_waive = client.post(f"/api/v1/verification-center/sessions/{sid}/waivers", json=good_waiver)
    assert res_waive.status_code == 200
    waived_snap = res_waive.json()
    assert waived_snap["gate_counts"]["waived"] == 1
    assert len(waived_snap["waiver_records"]) == 1

    # 5. Invalidating evidence for a new commit marks prior passing gates STALE
    inv_req = InvalidateEvidenceRequest(
        new_commit_sha="deadbeef998877",
        new_build_id="bld-901",
    ).model_dump(mode="json")
    res_inv = client.post(f"/api/v1/verification-center/sessions/{sid}/invalidate", json=inv_req)
    assert res_inv.status_code == 200
    stale_snap = res_inv.json()
    assert stale_snap["gate_counts"]["stale"] >= 1
    assert stale_snap["readiness"]["is_ready"] is False
    assert "unit_tests" in stale_snap["stale_checks"]

    # 6. Canonical UI-12 project HTML route renders cleanly
    res_ui = client.get("/ui/projects/atlasdesk/verification")
    assert res_ui.status_code == 200
    assert "ENVIOR Verification Center" in res_ui.text
    assert "atlasdesk" in res_ui.text


def test_render_html_includes_six_canonical_state_counters() -> None:
    snap = build_project_baseline_snapshot("stitch-preview")
    html_doc = render_verification_center_html(snap)
    assert "PASS" in html_doc
    assert "FAIL" in html_doc
    assert "NOT_RUN" in html_doc
    assert "BLOCKED" in html_doc
    assert "WAIVED" in html_doc
    assert "STALE" in html_doc
    assert "--bg-canvas: #0b0c0e" in html_doc
