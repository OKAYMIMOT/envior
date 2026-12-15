"""Unit and FastAPI API tests for UI-07 — Project Brief Studio."""

from __future__ import annotations

from pathlib import Path

import pytest
from app.project_brief_studio_routes import reset_brief_studio_engine
from fastapi.testclient import TestClient

from app.main import app as control_plane_app
from packages.common_models.project_brief_studio import (
    AssumptionStatus,
    BriefActionKind,
    BriefInputs,
    BriefRequirementCategory,
    BriefRequirementStatus,
    CreateBriefRequest,
    CreateRequirementRequest,
    DiagnosticKind,
    ReviewAssumptionRequest,
    UpdateBriefRequest,
    UpdateRequirementRequest,
)
from packages.foundry_ui.project_brief_studio import (
    L3_VERIFIED_CAPABILITIES,
    BriefValidationError,
    ProjectBriefStudioEngine,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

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
def _reset_engine() -> None:
    reset_brief_studio_engine()


def test_l3_verified_capabilities_reused() -> None:
    assert EXPECTED_L3_CAPABILITIES.issubset(set(L3_VERIFIED_CAPABILITIES.keys()))
    for cap_id in EXPECTED_L3_CAPABILITIES:
        assert L3_VERIFIED_CAPABILITIES[cap_id]["maturity"] == "L3"


def test_progressive_brief_creation_auto_save_and_version_history() -> None:
    engine = ProjectBriefStudioEngine()
    brief = engine.create_brief(
        CreateBriefRequest(
            title="Incident Triage Copilot",
            inputs=BriefInputs(problem_and_outcome="Reduce P1 incident triage time by 50%."),
        )
    )
    assert brief.version == 1
    assert len(brief.versions) == 1
    assert brief.save_status == "saved"
    assert "Incident Triage Copilot" in brief.project_summary

    updated = engine.update_brief(
        brief.id,
        UpdateBriefRequest(
            inputs=BriefInputs(
                problem_and_outcome="Reduce P1 incident triage time by 50%.",
                intended_users="On-call SREs",
                success_criteria=["Median triage under 4 minutes"],
            ),
            change_summary="Added intended users and success criteria",
        ),
    )
    assert updated.version == 2
    assert len(updated.versions) == 2
    assert updated.versions[-1].change_summary == "Added intended users and success criteria"
    assert "On-call SREs" in updated.project_summary

    # User-edited summary is preserved on subsequent input auto-saves
    edited = engine.update_brief(
        brief.id,
        UpdateBriefRequest(
            project_summary="Custom executive summary approved by SRE lead.",
            change_summary="Manual summary edit",
        ),
    )
    assert edited.summary_user_edited is True
    assert edited.project_summary == "Custom executive summary approved by SRE lead."

    after_input_edit = engine.update_brief(
        brief.id,
        UpdateBriefRequest(
            inputs=BriefInputs(
                problem_and_outcome="Updated problem text",
                intended_users="SREs & Platform",
            ),
        ),
    )
    assert after_input_edit.project_summary == "Custom executive summary approved by SRE lead."


def test_freeform_extraction_creates_proposed_requirements_and_inferred_assumptions() -> None:
    engine = ProjectBriefStudioEngine()
    brief = engine.create_brief(
        CreateBriefRequest(
            title="Vault Audit Portal",
            inputs=BriefInputs(problem_and_outcome="Provide tamper-evident audit exports."),
        )
    )
    extracted = engine.extract_from_freeform(
        brief.id,
        "Must authenticate enterprise users via SSO and RBAC.\n"
        "Should integrate with Slack webhooks for alerts.\n"
        "Must store audit logs in Postgres for 7 years.",
    )
    assert len(extracted.requirements) == 3
    assert all(r.status == BriefRequirementStatus.PROPOSED for r in extracted.requirements)
    categories = {r.category for r in extracted.requirements}
    assert BriefRequirementCategory.SECURITY in categories
    assert BriefRequirementCategory.INTEGRATION in categories
    assert BriefRequirementCategory.DATA in categories

    assert len(extracted.assumptions) >= 2
    assert all(a.status == AssumptionStatus.INFERRED for a in extracted.assumptions)

    # Review assumptions: accept first, edit second
    first_id = extracted.assumptions[0].id
    second_id = extracted.assumptions[1].id
    engine.review_assumption(
        brief.id, first_id, ReviewAssumptionRequest(action=AssumptionStatus.ACCEPTED)
    )
    reviewed = engine.review_assumption(
        brief.id,
        second_id,
        ReviewAssumptionRequest(
            action=AssumptionStatus.EDITED,
            edited_statement="Deploy in single-region AWS ECS with $200/mo ceiling.",
        ),
    )
    a0 = next(a for a in reviewed.assumptions if a.id == first_id)
    a1 = next(a for a in reviewed.assumptions if a.id == second_id)
    assert a0.status == AssumptionStatus.ACCEPTED
    assert a1.status == AssumptionStatus.EDITED
    assert "AWS ECS" in a1.statement


def test_diagnostics_detect_contradictions_ambiguities_and_missing_constraints() -> None:
    engine = ProjectBriefStudioEngine()
    brief = engine.create_brief(
        CreateBriefRequest(
            title="Clinical Intake App",
            inputs=BriefInputs(
                problem_and_outcome="Build a fast, seamless patient intake workflow.",
                required_features=["Offline sync", "HIPAA audit trail"],
                explicit_exclusions=["Offline sync"],
            ),
        )
    )
    kinds = {d.kind for d in brief.diagnostics}
    assert DiagnosticKind.CONTRADICTION in kinds
    assert DiagnosticKind.MISSING_CONSTRAINT in kinds
    assert DiagnosticKind.AMBIGUITY in kinds

    # Blocking contradiction must block Create Blueprint and Start Build
    bp_gate = next(
        a for a in brief.action_readiness if a.action == BriefActionKind.CREATE_BLUEPRINT
    )
    assert bp_gate.ready is False
    assert bp_gate.blocking_diagnostics


def test_requirement_cannot_be_marked_verified_without_evidence() -> None:
    engine = ProjectBriefStudioEngine()
    brief = engine.create_brief(
        CreateBriefRequest(
            title="Evidence Gate Check",
            inputs=BriefInputs(problem_and_outcome="Verify strict evidence rule."),
        )
    )
    req = engine.add_requirement(
        brief.id,
        CreateRequirementRequest(
            description="API must enforce rate limiting.",
            acceptance_criteria=["429 returned after 100 req/min"],
            status=BriefRequirementStatus.IMPLEMENTED,
        ),
    )

    with pytest.raises(BriefValidationError, match="linked verification evidence"):
        engine.update_requirement(
            brief.id,
            req.id,
            UpdateRequirementRequest(status=BriefRequirementStatus.VERIFIED),
        )

    verified = engine.update_requirement(
        brief.id,
        req.id,
        UpdateRequirementRequest(
            status=BriefRequirementStatus.VERIFIED,
            evidence_links=["tests/unit/test_rate_limit.py::test_429"],
        ),
    )
    assert verified.status == BriefRequirementStatus.VERIFIED
    assert len(verified.change_history) >= 2


def test_prerequisite_gated_actions_unlock_progressively() -> None:
    engine = ProjectBriefStudioEngine()
    brief = engine.create_brief(CreateBriefRequest(title="Empty Draft"))

    # Without problem_and_outcome, Research is blocked
    with pytest.raises(BriefValidationError, match="prerequisites not met"):
        engine.trigger_action(brief.id, BriefActionKind.RESEARCH)

    # Add problem -> Research unlocks, Blueprint still blocked
    engine.update_brief(
        brief.id,
        UpdateBriefRequest(
            inputs=BriefInputs(problem_and_outcome="Automate release readiness checks.")
        ),
    )
    res = engine.trigger_action(brief.id, BriefActionKind.RESEARCH)
    assert res["status"] == "accepted"

    with pytest.raises(BriefValidationError, match="Accept at least one"):
        engine.trigger_action(brief.id, BriefActionKind.CREATE_BLUEPRINT)

    # Accept requirement with acceptance criteria + success criteria -> Blueprint & Build unlock
    engine.add_requirement(
        brief.id,
        CreateRequirementRequest(
            description="Generate signed release dossier.",
            acceptance_criteria=["Dossier JSON includes SHA-256 evidence digest"],
            status=BriefRequirementStatus.ACCEPTED,
        ),
    )
    bp_res = engine.trigger_action(brief.id, BriefActionKind.CREATE_BLUEPRINT)
    assert bp_res["action"] == "create_blueprint"

    # Start Build still needs success_criteria
    with pytest.raises(BriefValidationError, match="success criterion"):
        engine.trigger_action(brief.id, BriefActionKind.START_BUILD)

    engine.update_brief(
        brief.id,
        UpdateBriefRequest(
            inputs=BriefInputs(
                problem_and_outcome="Automate release readiness checks.",
                success_criteria=["100% of release gates backed by reproducible tests"],
            )
        ),
    )
    build_res = engine.trigger_action(brief.id, BriefActionKind.START_BUILD)
    assert build_res["action"] == "start_build"


def test_fastapi_brief_studio_routes_end_to_end() -> None:
    client = TestClient(control_plane_app)

    caps_resp = client.get("/api/v1/ux/brief-studio/capabilities/l3")
    assert caps_resp.status_code == 200
    assert EXPECTED_L3_CAPABILITIES.issubset(set(caps_resp.json().keys()))

    create_resp = client.post(
        "/api/v1/ux/brief-studio/briefs",
        json={
            "title": "API Test Brief",
            "project_id": "proj-ui07",
            "inputs": {
                "problem_and_outcome": "Deliver a unified customer support triage workbench.",
                "success_criteria": ["First-response SLA under 2 minutes"],
            },
        },
    )
    assert create_resp.status_code == 201
    brief = create_resp.json()
    brief_id = brief["id"]

    # Extract proposed requirements
    ext_resp = client.post(
        f"/api/v1/ux/brief-studio/briefs/{brief_id}/extract",
        json={"freeform_text": "Must support RBAC login. Should export ticket metrics to CSV."},
    )
    assert ext_resp.status_code == 200
    ext_body = ext_resp.json()
    assert len(ext_body["requirements"]) == 2

    # Review all inferred assumptions
    for asm in ext_body["assumptions"]:
        r = client.post(
            f"/api/v1/ux/brief-studio/briefs/{brief_id}/assumptions/{asm['id']}",
            json={"action": "accepted"},
        )
        assert r.status_code == 200

    # Accept first requirement with acceptance criteria
    req_id = ext_body["requirements"][0]["id"]
    # Attempt to mark verified without evidence -> 422
    bad_ver = client.patch(
        f"/api/v1/ux/brief-studio/briefs/{brief_id}/requirements/{req_id}",
        json={"status": "verified"},
    )
    assert bad_ver.status_code == 422

    ok_acc = client.patch(
        f"/api/v1/ux/brief-studio/briefs/{brief_id}/requirements/{req_id}",
        json={
            "status": "accepted",
            "acceptance_criteria": ["RBAC roles enforced on every API route"],
        },
    )
    assert ok_acc.status_code == 200

    # Versions endpoint
    vers_resp = client.get(f"/api/v1/ux/brief-studio/briefs/{brief_id}/versions")
    assert vers_resp.status_code == 200
    assert vers_resp.json()["count"] >= 1

    # Trigger Start Build now that prerequisites pass
    build_resp = client.post(
        f"/api/v1/ux/brief-studio/briefs/{brief_id}/actions/start_build"
    )
    assert build_resp.status_code == 200
    assert build_resp.json()["status"] == "accepted"


def test_design_md_documents_ui07_for_stitch_canvas() -> None:
    design_md = (REPO_ROOT / "DESIGN.md").read_text(encoding="utf-8")
    assert "Project Brief Studio (`UI-07`)" in design_md
    assert "/api/v1/ux/brief-studio" in design_md
    assert "Google Stitch Canvas" in design_md
