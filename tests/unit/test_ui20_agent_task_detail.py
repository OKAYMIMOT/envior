"""Unit, API, RBAC, and Stitch UI tests for UI-20 Agent/Task Detail & Intervention Queue."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from app.agent_observatory_routes import reset_agent_observatory_service
from app.agent_task_detail_routes import reset_agent_task_detail_service
from fastapi.testclient import TestClient

from app.main import app
from packages.common_models.agent_task_detail import (
    InterventionCategory,
    InterventionImpact,
    InterventionOption,
    InterventionStatus,
    ValidationResultRecord,
    ValidationStatus,
)
from packages.common_models.rbac import Permission, Role
from packages.foundry_ui.agent_observatory import (
    REDACTED_PLACEHOLDER,
    AgentAssignment,
    AgentDecision,
    BudgetConsumption,
    EvidenceArtifact,
    ToolCallRecord,
    ToolCallStatus,
)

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

ADMIN_HEADERS = {"X-User-Role": Role.PLATFORM_ADMIN.value}
INFRA_HEADERS = {"X-User-Role": Role.INFRA_ENGINEER.value}
DEV_HEADERS = {"X-User-Role": Role.DEVELOPER.value}


@pytest.fixture(autouse=True)
def _reset_services() -> None:
    reset_agent_observatory_service()
    reset_agent_task_detail_service()


@pytest.fixture()
def client() -> TestClient:
    return TestClient(app)


def _seed_two_linked_assignments(client: TestClient) -> None:
    obs = reset_agent_observatory_service()
    reset_agent_task_detail_service()

    obs.record_assignment(
        AgentAssignment(
            assignment_id="asgn-build-1",
            agent_id="agent-builder-01",
            role="PR Builder",
            task_title="Implement UI-20 routes",
            workflow_id="wf-release-20",
            current_task="Wire Control Plane API",
            dependencies=["asgn-plan-0"],
            model_used="gemini-hydrogen-low",
            budget=BudgetConsumption(
                elapsed_seconds=42.5,
                time_budget_seconds=300.0,
                input_tokens=1800,
                output_tokens=950,
                cost_usd=0.0125,
                cost_budget_usd=1.0,
            ),
        )
    )
    obs.record_assignment(
        AgentAssignment(
            assignment_id="asgn-verify-2",
            agent_id="agent-verifier-01",
            role="Verifier",
            task_title="Verify UI-20 contract",
            workflow_id="wf-release-20",
            dependencies=["asgn-build-1"],
            model_used="gemini-hydrogen-low",
        )
    )
    obs.record_tool_call(
        "asgn-build-1",
        ToolCallRecord(
            call_id="tc-1",
            tool_name="pytest_runner",
            arguments_summary="pytest tests/unit/test_ui20_agent_task_detail.py",
            status=ToolCallStatus.SUCCESS,
            output_summary="12 passed",
            duration_ms=820,
            model_used="gemini-hydrogen-low",
            why_invoked="Verify UI-20 API and RBAC invariants",
        ),
    )
    obs.record_decision(
        "asgn-build-1",
        AgentDecision(
            decision_id="dec-1",
            summary="Reuse AgentObservatoryService telemetry store",
            rationale="Avoid duplicating assignment state and redaction pipelines",
            evidence_refs=["packages/foundry_ui/agent_observatory.py"],
        ),
    )
    obs.record_evidence(
        "asgn-build-1",
        EvidenceArtifact(
            artifact_id="ev-1",
            label="Pytest JUnit report",
            artifact_type="test_report",
            uri="artifacts/ui20-pytest.xml",
            summary="All UI-20 unit tests green",
            verified=True,
        ),
    )


def test_l3_capabilities_reused(client: TestClient) -> None:
    resp = client.get("/api/v1/ux/agent-detail/capabilities/l3", headers=INFRA_HEADERS)
    assert resp.status_code == 200
    data = resp.json()
    assert EXPECTED_L3_CAPABILITIES.issubset(set(data.keys()))
    for cap in EXPECTED_L3_CAPABILITIES:
        assert data[cap]["maturity"] == "L3"


def test_agent_task_detail_full_section_9_2_view_and_redaction(client: TestClient) -> None:
    _seed_two_linked_assignments(client)

    meta_resp = client.put(
        "/api/v1/ux/agent-detail/assignments/asgn-build-1/metadata",
        headers=ADMIN_HEADERS,
        json={
            "agent_version": "2.4.1",
            "task_objective": "Deliver UI-20 using api_key=sk-secretvalue1234567890abcdef",
            "accepted_inputs": {
                "pr_code": "UI-20",
                "api_key": "super-secret-value",
                "branch": "feat/ui-20",
            },
            "parent_workflow_id": "wf-release-20",
        },
    )
    assert meta_resp.status_code == 200
    meta_data = meta_resp.json()
    assert meta_data["redaction_applied"] is True
    assert REDACTED_PLACEHOLDER in meta_data["task_objective"]
    assert "sk-secretvalue" not in meta_data["task_objective"]
    assert meta_data["accepted_inputs"]["api_key"] == REDACTED_PLACEHOLDER
    assert meta_data["accepted_inputs"]["pr_code"] == "UI-20"

    val_resp = client.post(
        "/api/v1/ux/agent-detail/assignments/asgn-build-1/validations",
        headers=ADMIN_HEADERS,
        json={
            "check_id": "val-pytest",
            "check_name": "Unit & API test suite",
            "status": ValidationStatus.PASSED.value,
            "summary": "All RBAC and redaction checks passed",
            "evidence_ref": "artifacts/ui20-pytest.xml",
        },
    )
    assert val_resp.status_code == 200

    detail_resp = client.get(
        "/api/v1/ux/agent-detail/assignments/asgn-build-1",
        headers=INFRA_HEADERS,
    )
    assert detail_resp.status_code == 200
    detail = detail_resp.json()

    assert detail["agent_id"] == "agent-builder-01"
    assert detail["role"] == "PR Builder"
    assert detail["agent_version"] == "2.4.1"
    assert detail["parent_workflow_id"] == "wf-release-20"
    assert detail["dependencies"] == ["asgn-plan-0"]
    assert detail["dependent_tasks"] == ["asgn-verify-2"]
    assert detail["model_used"] == "gemini-hydrogen-low"
    assert detail["budget"]["total_tokens"] == 2750
    assert detail["budget"]["cost_usd"] == pytest.approx(0.0125)
    assert detail["duration_seconds"] == pytest.approx(42.5)
    assert len(detail["validation_results"]) == 1
    assert detail["validation_results"][0]["status"] == "passed"
    assert detail["private_chain_of_thought_exposed"] is False
    assert detail["simulated_telemetry"] is False

    kinds = {item["kind"] for item in detail["action_evidence_trail"]}
    assert {"decision", "tool_call", "evidence", "validation"}.issubset(kinds)


def test_agent_task_detail_404_for_unknown_assignment(client: TestClient) -> None:
    resp = client.get(
        "/api/v1/ux/agent-detail/assignments/does-not-exist",
        headers=INFRA_HEADERS,
    )
    assert resp.status_code == 404


def test_intervention_queue_all_eight_categories_and_filtering(client: TestClient) -> None:
    _seed_two_linked_assignments(client)

    for idx, category in enumerate(InterventionCategory):
        resp = client.post(
            "/api/v1/ux/agent-detail/interventions",
            headers=ADMIN_HEADERS,
            json={
                "intervention_id": f"int-{idx}-{category.value}",
                "category": category.value,
                "title": f"Review {category.value}",
                "reason": f"Human decision required for {category.value}",
                "impact": (
                    InterventionImpact.CRITICAL.value
                    if category == InterventionCategory.DESTRUCTIVE_OR_EXTERNAL_ACTION
                    else InterventionImpact.MEDIUM.value
                ),
                "evidence": [f"ev-{idx}"],
                "consequences": "Blocks downstream deployment if rejected",
                "requester": "agent-builder-01",
                "assignment_id": "asgn-build-1",
                "workflow_id": "wf-release-20",
            },
        )
        assert resp.status_code == 201

    queue_resp = client.get("/api/v1/ux/agent-detail/interventions", headers=INFRA_HEADERS)
    assert queue_resp.status_code == 200
    summary = queue_resp.json()
    assert summary["total_items"] == 8
    assert summary["pending_count"] == 8
    assert summary["critical_pending_count"] == 1
    assert summary["server_side_rbac_enforced"] is True
    assert len(summary["by_category"]) == 8
    # Critical pending item is sorted first
    assert summary["items"][0]["impact"] == "critical"

    filtered = client.get(
        "/api/v1/ux/agent-detail/interventions",
        params={"category": InterventionCategory.RISK_WAIVER.value},
        headers=INFRA_HEADERS,
    )
    assert filtered.status_code == 200
    assert len(filtered.json()["items"]) == 1
    assert filtered.json()["items"][0]["category"] == InterventionCategory.RISK_WAIVER.value


def test_intervention_server_side_rbac_enforcement_and_audit_trail(client: TestClient) -> None:
    _seed_two_linked_assignments(client)

    create_resp = client.post(
        "/api/v1/ux/agent-detail/interventions",
        headers=ADMIN_HEADERS,
        json={
            "intervention_id": "int-destructive-1",
            "category": InterventionCategory.DESTRUCTIVE_OR_EXTERNAL_ACTION.value,
            "title": "Drop deprecated staging schema",
            "reason": "Migration cleanup with Bearer tok_secret_abcdef1234567890",
            "impact": InterventionImpact.CRITICAL.value,
            "impact_summary": "Irreversible table removal in staging",
            "evidence": ["migrations/0042_drop_legacy.sql"],
            "options": [
                {
                    "option_id": "opt-approve-backup",
                    "label": "Approve after snapshot",
                    "description": "Take snapshot then drop schema",
                    "consequences": "Schema removed; snapshot retained 30d",
                    "is_recommended": True,
                },
                {
                    "option_id": "opt-reject",
                    "label": "Reject",
                    "description": "Keep legacy schema",
                    "consequences": "Migration stays paused",
                    "is_recommended": False,
                },
            ],
            "consequences": "Cannot roll back without snapshot",
            "requester": "agent-builder-01",
            "assignment_id": "asgn-build-1",
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["required_permission"] == Permission.PLATFORM_ADMINISTER.value
    assert created["redaction_applied"] is True
    assert "tok_secret_abcdef1234567890" not in created["reason"]

    # Unauthorized infra_engineer attempt on PLATFORM_ADMINISTER item -> 403 + audit entry
    denied_resp = client.post(
        "/api/v1/ux/agent-detail/interventions/int-destructive-1/resolve",
        headers=INFRA_HEADERS,
        json={
            "decision": InterventionStatus.APPROVED.value,
            "actor": "infra-alice",
            "chosen_option_id": "opt-approve-backup",
            "note": "Attempting bypass",
        },
    )
    assert denied_resp.status_code == 403

    # Developer without platform scope is also blocked with 403
    dev_denied = client.post(
        "/api/v1/ux/agent-detail/interventions/int-destructive-1/resolve",
        headers=DEV_HEADERS,
        json={
            "decision": InterventionStatus.APPROVED.value,
            "actor": "dev-charlie",
            "chosen_option_id": "opt-approve-backup",
        },
    )
    assert dev_denied.status_code == 403

    # Verify unauthorized attempt was logged and item remains PENDING
    inspect_resp = client.get(
        "/api/v1/ux/agent-detail/interventions/int-destructive-1",
        headers=INFRA_HEADERS,
    )
    assert inspect_resp.status_code == 200
    inspected = inspect_resp.json()
    assert inspected["status"] == InterventionStatus.PENDING.value
    assert any(
        entry["action"] == "unauthorized_attempt" and entry["authorized"] is False
        for entry in inspected["audit_trail"]
    )

    # Invalid option by authorized admin -> 409 Conflict
    bad_opt_resp = client.post(
        "/api/v1/ux/agent-detail/interventions/int-destructive-1/resolve",
        headers=ADMIN_HEADERS,
        json={
            "decision": InterventionStatus.APPROVED.value,
            "actor": "admin-bob",
            "chosen_option_id": "nonexistent-option",
        },
    )
    assert bad_opt_resp.status_code == 409

    # Authorized PLATFORM_ADMIN resolution -> 200 OK
    ok_resp = client.post(
        "/api/v1/ux/agent-detail/interventions/int-destructive-1/resolve",
        headers=ADMIN_HEADERS,
        json={
            "decision": InterventionStatus.APPROVED.value,
            "actor": "admin-bob",
            "chosen_option_id": "opt-approve-backup",
            "note": "Snapshot verified",
        },
    )
    assert ok_resp.status_code == 200
    resolved = ok_resp.json()
    assert resolved["status"] == InterventionStatus.APPROVED.value
    assert resolved["chosen_option_id"] == "opt-approve-backup"
    assert resolved["resolved_by"] == "admin-bob"
    assert resolved["resolved_by_role"] == Role.PLATFORM_ADMIN.value
    assert len(resolved["audit_trail"]) == 3  # enqueued, unauthorized_attempt, resolved

    # Re-resolving terminal intervention -> 409 Conflict
    dup_resp = client.post(
        "/api/v1/ux/agent-detail/interventions/int-destructive-1/resolve",
        headers=ADMIN_HEADERS,
        json={
            "decision": InterventionStatus.REJECTED.value,
            "actor": "admin-bob",
        },
    )
    assert dup_resp.status_code == 409


def test_intervention_expiry_blocks_resolution(client: TestClient) -> None:
    past = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    create_resp = client.post(
        "/api/v1/ux/agent-detail/interventions",
        headers=ADMIN_HEADERS,
        json={
            "intervention_id": "int-expired-1",
            "category": InterventionCategory.DEPLOYMENT_APPROVAL.value,
            "title": "Approve canary rollout",
            "reason": "Window closed",
            "expires_at": past,
        },
    )
    assert create_resp.status_code == 201
    assert create_resp.json()["status"] == InterventionStatus.EXPIRED.value

    resolve_resp = client.post(
        "/api/v1/ux/agent-detail/interventions/int-expired-1/resolve",
        headers=ADMIN_HEADERS,
        json={
            "decision": InterventionStatus.APPROVED.value,
            "actor": "admin-bob",
        },
    )
    assert resolve_resp.status_code == 409


def test_ui_route_renders_stitch_tokens_and_escapes_untrusted_html(client: TestClient) -> None:
    obs = reset_agent_observatory_service()
    svc = reset_agent_task_detail_service()
    obs.record_assignment(
        AgentAssignment(
            assignment_id="asgn-xss-1",
            agent_id="agent-1",
            role="Builder",
            task_title='<script>alert("xss")</script>',
            workflow_id="wf-1",
        )
    )
    svc.record_validation_result(
        "asgn-xss-1",
        ValidationResultRecord(
            check_id="chk-1",
            check_name="HTML Escape Check",
            status=ValidationStatus.PASSED,
            summary="Clean output",
        ),
    )
    svc.enqueue_intervention(
        intervention_id="int-xss-1",
        category=InterventionCategory.REQUIREMENT_AMBIGUITY,
        title="Clarify <b>scope</b>",
        reason="User supplied <img src=x onerror=alert(1)>",
        options=[
            InterventionOption(
                option_id="opt-1",
                label="Confirm scope",
                is_recommended=True,
            )
        ],
        assignment_id="asgn-xss-1",
    )

    resp = client.get(
        "/api/v1/ux/agent-detail/ui",
        params={"assignment_id": "asgn-xss-1"},
    )
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    body = resp.text
    assert "--bg-canvas: #0b0c0e" in body
    assert "--accent: #315c4b" in body
    assert "Server-Side RBAC Enforced" in body
    assert "private chain-of-thought is never exposed" in body
    assert '<script>alert("xss")</script>' not in body
    assert "&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;" in body
    assert "<img src=x onerror=alert(1)>" not in body
