"""UI-19 — Observatory: Execution & Agent Operations unit, API, security, and DESIGN.md tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from app.observatory_routes import (
    reset_observatory_engine,
)
from app.observatory_routes import (
    router as observatory_router,
)
from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.common_models.observatory import (
    InterventionCategory,
    ObservatoryExperienceMode,
    ObservatoryTab,
    WorkflowRunStatus,
    WorkflowViewMode,
)
from packages.foundry_ui.agent_observatory import (
    AgentObservatoryService,
    AssignmentStatus,
    ObservatoryControlError,
)
from packages.foundry_ui.observatory import (
    L3_VERIFIED_CAPABILITIES,
    ObservatoryEngine,
    render_observatory_html,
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
    reset_observatory_engine(AgentObservatoryService())


@pytest.fixture()
def client() -> TestClient:
    app = FastAPI()
    app.include_router(observatory_router)
    return TestClient(app, headers={"X-User-Role": "platform_admin"})


def test_rbac_blocks_read_only_role_from_resolving_interventions_or_controlling_workflows() -> None:
    app = FastAPI()
    app.include_router(observatory_router)
    reader_client = TestClient(app, headers={"X-User-Role": "infra_engineer"})
    assert reader_client.get("/api/v1/ux/observatory/workspace").status_code == 200
    assert (
        reader_client.post(
            "/api/v1/ux/observatory/workflows/wf-any/control",
            json={"action": "pause", "actor": "reader"},
        ).status_code
        == 403
    )
    assert (
        reader_client.post(
            "/api/v1/ux/observatory/interventions/int-any/resolve",
            json={"approved": True, "resolved_by": "reader"},
        ).status_code
        == 403
    )


def test_reuses_all_eight_l3_verified_capabilities(client: TestClient) -> None:
    assert EXPECTED_L3_CAPABILITIES.issubset(set(L3_VERIFIED_CAPABILITIES))
    res = client.get("/api/v1/ux/observatory/capabilities/l3")
    assert res.status_code == 200
    body = res.json()
    for cap in EXPECTED_L3_CAPABILITIES:
        assert cap in body
        assert body[cap]["maturity"] == "L3"


def test_empty_observatory_has_zero_fabricated_activity(client: TestClient) -> None:
    res = client.get("/api/v1/ux/observatory/workspace")
    assert res.status_code == 200
    data = res.json()
    assert data["telemetry_source"] == "real_workflow_telemetry"
    assert data["simulated_telemetry"] is False
    assert data["live_activity"] == []
    assert data["workflows"] == []
    assert data["interventions"] == []
    assert data["metrics"]["active_workflows"] == 0
    assert data["metrics"]["running_tasks"] == 0
    assert data["metrics"]["redaction_active"] is True
    assert data["metadata"]["private_chain_of_thought_exposed"] is False


def test_workflow_dependency_graph_layers_retry_branch_and_table_view(
    client: TestClient,
) -> None:
    reg = client.post(
        "/api/v1/ux/observatory/workflows/register",
        json={
            "workflow_id": "wf-build-19",
            "title": "Observatory Assembly Pipeline",
            "project_id": "proj-alpha",
            "current_stage": "build",
            "correlation_id": "corr-wf19-001",
        },
    )
    assert reg.status_code == 201

    t1 = client.post(
        "/api/v1/ux/observatory/tasks",
        json={
            "assignment_id": "task-plan",
            "agent_id": "agent-arch",
            "role": "Architecture Agent",
            "task_title": "Plan reusable modules",
            "workflow_id": "wf-build-19",
            "project_id": "proj-alpha",
            "stage": "plan",
            "model_used": "gemini-neon-low",
            "tools_used": ["composition_planner"],
            "status": "completed",
            "input_tokens": 500,
            "output_tokens": 250,
            "cost_usd": 0.0025,
            "elapsed_seconds": 3.5,
        },
    )
    assert t1.status_code == 201

    t2 = client.post(
        "/api/v1/ux/observatory/tasks",
        json={
            "assignment_id": "task-code",
            "agent_id": "agent-eng",
            "role": "Engineering Agent",
            "task_title": "Implement Observatory routes",
            "workflow_id": "wf-build-19",
            "project_id": "proj-alpha",
            "stage": "build",
            "dependencies": ["task-plan"],
            "model_used": "qwen2.5-coder:14b",
            "tools_used": ["edit_file", "pytest"],
            "status": "active",
            "input_tokens": 1200,
            "output_tokens": 800,
            "cost_usd": 0.0,
            "elapsed_seconds": 11.2,
        },
    )
    assert t2.status_code == 201

    # Record a retry on task-code via the reused base service
    from app.observatory_routes import get_observatory_engine

    get_observatory_engine().base_service.record_retry(
        "task-code",
        "Transient flake with Bearer sk-secret1234567890abcdef",
        failure_category="flake",
    )

    wf_res = client.get("/api/v1/ux/observatory/workflows/wf-build-19")
    assert wf_res.status_code == 200
    wf = wf_res.json()
    assert wf["correlation_id"] == "corr-wf19-001"
    assert wf["status"] == WorkflowRunStatus.RUNNING.value
    assert wf["total_tasks"] == 2
    assert wf["completed_tasks"] == 1
    assert wf["active_tasks"] == 1
    assert wf["total_tokens"] == 2750

    layers = {n["task_id"]: n["layer"] for n in wf["nodes"]}
    assert layers["task-plan"] == 0
    assert layers["task-code"] == 1

    edge_relations = {(e["source_task_id"], e["target_task_id"], e["relation"]) for e in wf["edges"]}
    assert ("task-plan", "task-code", "depends_on") in edge_relations
    assert ("task-code", "task-code", "retry_branch") in edge_relations
    assert "task-plan" in wf["active_execution_path"]
    assert "task-code" in wf["active_execution_path"]

    # Ensure retry error secret was redacted
    code_node = next(n for n in wf["nodes"] if n["task_id"] == "task-code")
    assert "sk-secret1234567890abcdef" not in (code_node["last_error"] or "")
    assert "[REDACTED]" in (code_node["last_error"] or "")

    # Verify table view renders HTML table alternative
    ui_table = client.get(
        "/api/v1/ux/observatory/ui",
        params={"project_id": "proj-alpha", "workflow_view": "table", "tab": "workflows"},
    )
    assert ui_table.status_code == 200
    assert "<table class='wf-table'>" in ui_table.text
    assert "project: proj-alpha" in ui_table.text


def test_workflow_controls_enforce_supported_flags(client: TestClient) -> None:
    # Supported pause/resume/cancel
    client.post(
        "/api/v1/ux/observatory/tasks",
        json={
            "assignment_id": "task-ctrl-1",
            "agent_id": "agent-1",
            "role": "Builder",
            "task_title": "Controllable task",
            "workflow_id": "wf-ctrl-ok",
            "supports_pause": True,
            "supports_cancel": True,
        },
    )
    paused = client.post(
        "/api/v1/ux/observatory/workflows/wf-ctrl-ok/control",
        json={"action": "pause", "actor": "miles", "reason": "Check diff"},
    )
    assert paused.status_code == 200
    assert paused.json()["status"] == WorkflowRunStatus.PAUSED.value

    resumed = client.post(
        "/api/v1/ux/observatory/workflows/wf-ctrl-ok/control",
        json={"action": "resume", "actor": "miles", "reason": "Looks good"},
    )
    assert resumed.status_code == 200
    assert resumed.json()["status"] == WorkflowRunStatus.RUNNING.value

    cancelled = client.post(
        "/api/v1/ux/observatory/workflows/wf-ctrl-ok/control",
        json={"action": "cancel", "actor": "miles", "reason": "Superseded"},
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == WorkflowRunStatus.CANCELLED.value

    # Unsupported pause must return 409 Conflict (no fake controls)
    client.post(
        "/api/v1/ux/observatory/tasks",
        json={
            "assignment_id": "task-no-pause",
            "agent_id": "agent-2",
            "role": "Verifier",
            "task_title": "Atomic verification step",
            "workflow_id": "wf-no-pause",
            "supports_pause": False,
            "supports_cancel": False,
        },
    )
    denied = client.post(
        "/api/v1/ux/observatory/workflows/wf-no-pause/control",
        json={"action": "pause", "actor": "miles", "reason": "Attempt pause"},
    )
    assert denied.status_code == 409


def test_model_routing_budget_alerts_and_secret_redaction(client: TestClient) -> None:
    client.post(
        "/api/v1/ux/observatory/routing/policies",
        json={
            "model_name": "gemini-hydrogen-low",
            "provider": "google",
            "routing_policy": "coding_only",
            "reason_category": "task_execution",
            "budget_limit_usd": 0.05,
            "cache_hits": 4,
            "fallbacks": 1,
        },
    )
    client.post(
        "/api/v1/ux/observatory/tasks",
        json={
            "assignment_id": "task-cost-1",
            "agent_id": "agent-coder",
            "role": "PR Builder",
            "task_title": "Generate tests api_key=SUPER_SECRET_KEY_99999",
            "workflow_id": "wf-cost",
            "model_used": "gemini-hydrogen-low",
            "tools_used": ["pytest", "ruff"],
            "input_tokens": 3000,
            "output_tokens": 1500,
            "cost_usd": 0.08,
        },
    )

    ws = client.get(
        "/api/v1/ux/observatory/workspace",
        params={"tab": "routing_costs", "mode": "expert"},
    )
    assert ws.status_code == 200
    body = ws.json()
    assert body["active_tab"] == ObservatoryTab.ROUTING_COSTS.value
    assert body["experience_mode"] == ObservatoryExperienceMode.EXPERT.value
    assert "SUPER_SECRET_KEY_99999" not in ws.text

    routing = body["routing_summaries"]
    assert len(routing) == 1
    assert routing[0]["model_name"] == "gemini-hydrogen-low"
    assert routing[0]["budget_alert"] is True
    assert routing[0]["cache_hits"] == 4
    assert routing[0]["fallbacks"] == 1
    assert routing[0]["redaction_active"] is True
    assert "pytest" in routing[0]["tools_attributed"]


def test_intervention_queue_lifecycle_audit_trail_and_project_scoping(
    client: TestClient,
) -> None:
    client.post(
        "/api/v1/ux/observatory/tasks",
        json={
            "assignment_id": "task-deploy-1",
            "agent_id": "agent-release",
            "role": "Release Agent",
            "task_title": "Deploy staging preview",
            "workflow_id": "wf-deploy",
            "project_id": "proj-beta",
        },
    )
    created = client.post(
        "/api/v1/ux/observatory/interventions",
        json={
            "intervention_id": "int-deploy-01",
            "assignment_id": "task-deploy-1",
            "title": "Approve staging deployment",
            "category": InterventionCategory.DEPLOYMENT_APPROVAL.value,
            "impact": "Updates public staging URL",
            "reason": "All mandatory verification gates passed",
            "evidence_refs": ["report://pytest-100-pass"],
            "options": ["approve", "reject", "defer"],
            "consequences": "Rejecting keeps previous staging build live",
            "requester": "agent-release",
        },
    )
    assert created.status_code == 201
    item = created.json()
    assert item["state"] == "pending"
    assert len(item["audit_trail"]) == 1

    # Project-scoped query preserves context and isolates proj-beta
    ws_other = client.get("/api/v1/ux/observatory/workspace", params={"project_id": "proj-other"})
    assert ws_other.status_code == 200
    assert ws_other.json()["active_project_id"] == "proj-other"
    assert ws_other.json()["interventions"] == []

    ws_beta = client.get("/api/v1/ux/observatory/workspace", params={"project_id": "proj-beta"})
    assert ws_beta.status_code == 200
    assert ws_beta.json()["metrics"]["waiting_approvals"] == 1
    assert ws_beta.json()["workflows"][0]["status"] == WorkflowRunStatus.WAITING.value

    # Resolve intervention
    resolved = client.post(
        "/api/v1/ux/observatory/interventions/int-deploy-01/resolve",
        json={
            "approved": True,
            "resolved_by": "miles",
            "resolution_note": "Verified evidence",
        },
    )
    assert resolved.status_code == 200
    res_data = resolved.json()
    assert res_data["state"] == "approved"
    assert res_data["resolved_by"] == "miles"
    assert len(res_data["audit_trail"]) == 2
    assert res_data["audit_trail"][-1]["action"] == "approved"


def test_observatory_html_escapes_untrusted_strings_and_includes_stitch_tokens() -> None:
    engine = ObservatoryEngine(AgentObservatoryService())
    engine.record_task(
        assignment_id="task-xss",
        agent_id="<script>alert(1)</script>",
        role="Tester",
        task_title="Check <b>escaping</b>",
        workflow_id="wf-xss",
        project_id="proj-xss",
        status=AssignmentStatus.ACTIVE,
    )
    state = engine.get_workspace_state(
        tab=ObservatoryTab.LIVE_ACTIVITY,
        mode=ObservatoryExperienceMode.GUIDED,
        workflow_view=WorkflowViewMode.GRAPH,
        project_id="proj-xss",
    )
    rendered = render_observatory_html(state)
    assert "<script>alert(1)</script>" not in rendered
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered
    assert "--bg-canvas: #0b0c0e" in rendered
    assert "--accent: #315c4b" in rendered
    assert "real_workflow_telemetry" in rendered


def test_engine_rejects_invalid_control_action() -> None:
    engine = ObservatoryEngine(AgentObservatoryService())
    with pytest.raises(ObservatoryControlError):
        engine.control_workflow("wf-missing", action="reboot")


def test_design_md_documents_ui19_observatory_tokens() -> None:
    design_md = (REPO_ROOT / "DESIGN.md").read_text(encoding="utf-8")
    assert "UI-19" in design_md
    assert "/api/v1/ux/observatory/ui" in design_md
    assert "#0b0c0e" in design_md
    assert "#315c4b" in design_md
    assert "JetBrains Mono" in design_md
