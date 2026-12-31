"""Unit & FastAPI Control Plane API tests for UI-08 — Requirements & Traceability."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from app.requirements_traceability_routes import reset_requirements_traceability_service
from fastapi.testclient import TestClient

from app.main import app as control_plane_app
from packages.common_models.project_contract import AcceptanceStatus, RequirementPriority
from packages.common_models.requirements_traceability import (
    AcceptanceCriterionItem,
    ImpactSeverity,
    RequirementCategory,
    RequirementCreateRequest,
    RequirementLifecycleStatus,
    RequirementUpdateRequest,
    TraceabilityLinks,
)
from packages.common_models.ux_design_tokens import StatusKind
from packages.foundry_ui.requirements_traceability import (
    L3_VERIFIED_CAPABILITIES,
    RequirementsTraceabilityService,
    VerificationEvidenceRequiredError,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
VIEW_TSX = (
    REPO_ROOT / "apps" / "dashboard" / "src" / "components" / "RequirementsTraceabilityView.tsx"
)
DESIGN_MD = REPO_ROOT / "DESIGN.md"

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


@pytest.fixture(autouse=True)
def _reset_service() -> None:
    reset_requirements_traceability_service()


def test_l3_verified_capabilities_reused() -> None:
    assert set(L3_VERIFIED_CAPABILITIES.keys()) == EXPECTED_L3_CAPABILITIES
    for cap in L3_VERIFIED_CAPABILITIES.values():
        assert cap["maturity"] == "L3"
        assert cap["role"]


def test_cannot_mark_verified_without_passing_criteria_and_evidence() -> None:
    svc = RequirementsTraceabilityService()

    # Reject direct creation as VERIFIED without evidence or criteria
    with pytest.raises(VerificationEvidenceRequiredError):
        svc.create_requirement(
            "proj-1",
            RequirementCreateRequest(
                id="REQ-001",
                title="Audit trail immutability",
                status=RequirementLifecycleStatus.VERIFIED,
            ),
        )

    # Create as IMPLEMENTED -> must surface as UNVERIFIED, never VERIFIED
    req = svc.create_requirement(
        "proj-1",
        RequirementCreateRequest(
            id="REQ-001",
            title="Audit trail immutability",
            category=RequirementCategory.SECURITY,
            status=RequirementLifecycleStatus.IMPLEMENTED,
            acceptance_criteria=[
                AcceptanceCriterionItem(
                    id="AC-1",
                    description="Hash chain detects tampering",
                    status=AcceptanceStatus.NOT_RUN,
                )
            ],
        ),
    )
    assert req.status == RequirementLifecycleStatus.IMPLEMENTED
    assert req.ui_status == StatusKind.UNVERIFIED

    # Reject transition to VERIFIED when criterion is NOT_RUN and evidence is missing
    with pytest.raises(VerificationEvidenceRequiredError):
        svc.update_requirement(
            "proj-1",
            "REQ-001",
            RequirementUpdateRequest(status=RequirementLifecycleStatus.VERIFIED),
        )

    # Pass acceptance criterion + link evidence -> VERIFIED succeeds
    verified = svc.update_requirement(
        "proj-1",
        "REQ-001",
        RequirementUpdateRequest(
            status=RequirementLifecycleStatus.VERIFIED,
            acceptance_criteria=[
                AcceptanceCriterionItem(
                    id="AC-1",
                    description="Hash chain detects tampering",
                    status=AcceptanceStatus.PASSED,
                    evidence_ids=["ev-hash-001"],
                )
            ],
            change_summary="Attached passing tamper-detection evidence",
        ),
    )
    assert verified.status == RequirementLifecycleStatus.VERIFIED
    assert verified.ui_status == StatusKind.VERIFIED
    assert verified.revision == 2
    assert len(verified.change_history) == 2

    # If acceptance criterion later fails, requirement automatically demotes from VERIFIED
    demoted = svc.update_requirement(
        "proj-1",
        "REQ-001",
        RequirementUpdateRequest(
            acceptance_criteria=[
                AcceptanceCriterionItem(
                    id="AC-1",
                    description="Hash chain detects tampering",
                    status=AcceptanceStatus.FAILED,
                    evidence_ids=["ev-hash-001"],
                )
            ],
            change_summary="Regression detected in nightly run",
        ),
    )
    assert demoted.status == RequirementLifecycleStatus.IMPLEMENTED
    assert demoted.ui_status == StatusKind.FAILED
    assert demoted.revision == 3


def test_search_filter_and_traceability_matrix_gaps() -> None:
    svc = RequirementsTraceabilityService()
    svc.create_requirement(
        "proj-2",
        RequirementCreateRequest(
            id="REQ-AUTH",
            title="Enforce RBAC on control plane mutations",
            category=RequirementCategory.SECURITY,
            priority=RequirementPriority.MUST,
            owner="agent-sec",
            status=RequirementLifecycleStatus.VERIFIED,
            tags=["rbac", "auth"],
            acceptance_criteria=[
                AcceptanceCriterionItem(
                    id="AC-AUTH-1",
                    description="Unauthorized mutation returns 403",
                    status=AcceptanceStatus.PASSED,
                    evidence_ids=["ev-auth-403"],
                )
            ],
            links=TraceabilityLinks(
                blueprint_node_ids=["bp-api-gw"],
                design_decision_ids=["adr-004"],
                code_change_refs=["apps/control-plane/app/auth.py"],
                test_refs=["tests/unit/test_auth.py"],
                evidence_ids=["ev-auth-403"],
            ),
        ),
    )
    svc.create_requirement(
        "proj-2",
        RequirementCreateRequest(
            id="REQ-BILLING",
            title="Stripe webhook idempotency",
            category=RequirementCategory.INTEGRATION,
            priority=RequirementPriority.SHOULD,
            owner="agent-pay",
            status=RequirementLifecycleStatus.BLOCKED,
            blocked_reason="Waiting for webhook signing secret",
            tags=["stripe"],
        ),
    )

    all_res = svc.list_requirements("proj-2")
    assert all_res.summary.total == 2
    assert all_res.summary.verified_count == 1
    assert all_res.summary.unverified_count == 1
    assert all_res.summary.blocked_count == 1
    assert all_res.summary.fully_traced_count == 1
    assert all_res.summary.traceability_coverage_pct == 50.0

    # Filter unverified_only + blocked_only + query
    blocked_res = svc.list_requirements("proj-2", blocked_only=True)
    assert [r.id for r in blocked_res.requirements] == ["REQ-BILLING"]
    assert blocked_res.traceability_matrix[0].fully_traced is False
    assert set(blocked_res.traceability_matrix[0].traceability_gaps) == {
        "missing_design_or_blueprint",
        "missing_code_refs",
        "missing_test_refs",
        "missing_evidence",
    }

    search_res = svc.list_requirements("proj-2", query="rbac")
    assert [r.id for r in search_res.requirements] == ["REQ-AUTH"]
    assert search_res.traceability_matrix[0].fully_traced is True


def test_deterministic_change_impact_analysis_transitive_dependencies() -> None:
    svc = RequirementsTraceabilityService()
    svc.create_requirement(
        "proj-3",
        RequirementCreateRequest(
            id="REQ-BASE",
            title="Token signing key rotation",
            category=RequirementCategory.SECURITY,
            priority=RequirementPriority.MUST,
            status=RequirementLifecycleStatus.VERIFIED,
            acceptance_criteria=[
                AcceptanceCriterionItem(
                    id="AC-BASE",
                    description="Key rotation works with zero downtime",
                    status=AcceptanceStatus.PASSED,
                    evidence_ids=["ev-base-1"],
                )
            ],
            links=TraceabilityLinks(
                blueprint_node_ids=["bp-auth"],
                code_change_refs=["auth/keys.py"],
                test_refs=["tests/test_keys.py"],
                evidence_ids=["ev-base-1"],
            ),
        ),
    )
    svc.create_requirement(
        "proj-3",
        RequirementCreateRequest(
            id="REQ-MID",
            title="Session refresh flow",
            dependency_ids=["REQ-BASE"],
            links=TraceabilityLinks(
                blueprint_node_ids=["bp-session"],
                code_change_refs=["auth/session.py"],
                test_refs=["tests/test_session.py"],
                evidence_ids=["ev-mid-1"],
            ),
        ),
    )
    svc.create_requirement(
        "proj-3",
        RequirementCreateRequest(
            id="REQ-LEAF",
            title="Dashboard silent re-auth",
            dependency_ids=["REQ-MID"],
            links=TraceabilityLinks(
                blueprint_node_ids=["bp-ui-auth"],
                test_refs=["tests/test_ui_auth.py"],
            ),
        ),
    )

    impact = svc.analyze_change_impact(
        "proj-3",
        "REQ-BASE",
        proposed_change_summary="Switch signing algorithm to Ed25519",
    )
    assert impact.severity == ImpactSeverity.CRITICAL
    assert impact.direct_dependent_requirement_ids == ["REQ-MID"]
    assert impact.transitive_dependent_requirement_ids == ["REQ-LEAF"]
    assert set(impact.affected_blueprint_node_ids) == {"bp-auth", "bp-session", "bp-ui-auth"}
    assert set(impact.affected_code_change_refs) == {"auth/keys.py", "auth/session.py"}
    assert set(impact.affected_test_refs) == {
        "tests/test_keys.py",
        "tests/test_session.py",
        "tests/test_ui_auth.py",
    }
    assert set(impact.stale_evidence_ids) == {"ev-base-1", "ev-mid-1"}
    assert impact.requires_reverification is True
    assert len(impact.recommended_actions) >= 3


def test_control_plane_api_end_to_end() -> None:
    client = TestClient(control_plane_app)

    caps_res = client.get("/api/v1/ux/requirements/capabilities/l3")
    assert caps_res.status_code == 200
    assert set(caps_res.json().keys()) == EXPECTED_L3_CAPABILITIES

    # Create requirement
    create_res = client.post(
        "/api/v1/ux/requirements/demo-proj",
        json={
            "id": "REQ-10",
            "title": "Export traceability CSV",
            "category": "functional",
            "priority": "must",
            "owner": "qwen-w8",
            "status": "in_progress",
            "acceptance_criteria": [
                {
                    "id": "AC-10",
                    "description": "CSV includes requirement ID and evidence status",
                    "status": "passed",
                    "evidence_ids": ["ev-csv-1"],
                }
            ],
        },
    )
    assert create_res.status_code == 201
    assert create_res.json()["id"] == "REQ-10"

    # Duplicate ID returns 409
    dup_res = client.post(
        "/api/v1/ux/requirements/demo-proj",
        json={"id": "REQ-10", "title": "Duplicate"},
    )
    assert dup_res.status_code == 409

    # Attach traceability links
    link_res = client.post(
        "/api/v1/ux/requirements/demo-proj/REQ-10/links",
        json={
            "links": {
                "blueprint_node_ids": ["bp-export"],
                "design_decision_ids": ["adr-10"],
                "code_change_refs": ["packages/foundry_ui/requirements_traceability.py"],
                "test_refs": ["tests/unit/test_ui08_requirements_traceability.py"],
                "evidence_ids": ["ev-csv-1"],
            },
            "actor": "qwen-w8",
        },
    )
    assert link_res.status_code == 200

    # Promote to VERIFIED now that criteria pass and evidence is linked
    patch_res = client.patch(
        "/api/v1/ux/requirements/demo-proj/REQ-10",
        json={"status": "verified", "change_summary": "Verified with pytest evidence"},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["status"] == "verified"
    assert patch_res.json()["ui_status"] == "verified"

    # Fetch traceability matrix
    matrix_res = client.get("/api/v1/ux/requirements/demo-proj/traceability")
    assert matrix_res.status_code == 200
    assert matrix_res.json()["summary"]["traceability_coverage_pct"] == 100.0
    assert matrix_res.json()["rows"][0]["fully_traced"] is True

    # Run change-impact analysis
    impact_res = client.post(
        "/api/v1/ux/requirements/demo-proj/REQ-10/impact",
        json={"proposed_change_summary": "Add JSON export column"},
    )
    assert impact_res.status_code == 200
    assert impact_res.json()["requires_reverification"] is True

    # Delete and verify 404 on subsequent lookup
    del_res = client.delete("/api/v1/ux/requirements/demo-proj/REQ-10")
    assert del_res.status_code == 204
    missing_res = client.get("/api/v1/ux/requirements/demo-proj/REQ-10")
    assert missing_res.status_code == 404


def test_ui_component_and_design_md_contract() -> None:
    assert VIEW_TSX.exists()
    tsx = VIEW_TSX.read_text(encoding="utf-8")
    assert "StatusBadge" in tsx
    assert "StatePanel" in tsx
    assert "/api/v1/ux/requirements/" in tsx
    # Ensure component relies on canonical CSS tokens rather than hardcoded hex colors
    assert re.search(r"#[0-9a-fA-F]{6}\b", tsx) is None

    assert DESIGN_MD.exists()
    design_md = DESIGN_MD.read_text(encoding="utf-8")
    assert "UI-08" in design_md
    assert "Requirements & Traceability Workspace" in design_md
    assert "--bg-surface" in design_md
