"""Unit and FastAPI integration tests for PR IA-22 — Intelligence Observatory UI Integration."""

from __future__ import annotations

import importlib.util
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.common_models.intelligence_observatory import (
    L3_VERIFIED_CAPABILITIES,
    ApprovalDecisionInput,
    ObservatoryViewId,
    ViewDataState,
    WorkControlAction,
)
from packages.foundry_ui.agent_observatory import (
    AgentAssignment,
    AgentObservatoryService,
    AssignmentStatus,
    HumanApprovalRequest,
)
from packages.foundry_ui.intelligence_observatory import (
    IntelligenceObservatoryService,
    ProviderResult,
    render_intelligence_observatory_html,
)

ADMIN_HEADERS = {"X-User-Role": "platform_admin"}


def _load_routes_module() -> Any:
    import types

    control_plane_dir = Path(__file__).resolve().parents[1] / "apps" / "control-plane"
    if str(control_plane_dir) not in sys.path:
        sys.path.insert(0, str(control_plane_dir))
    app_pkg_dir = control_plane_dir / "app"
    if "app" not in sys.modules or str(app_pkg_dir) not in getattr(
        sys.modules["app"], "__path__", []
    ):
        app_pkg = types.ModuleType("app")
        app_pkg.__path__ = [str(app_pkg_dir)]
        sys.modules["app"] = app_pkg
    spec = importlib.util.spec_from_file_location(
        "app.intelligence_observatory_routes",
        app_pkg_dir / "intelligence_observatory_routes.py",
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _seed_observatory() -> tuple[AgentObservatoryService, IntelligenceObservatoryService]:
    base = AgentObservatoryService()
    base.record_assignment(
        AgentAssignment(
            assignment_id="task-ia22-1",
            agent_id="agent-builder-1",
            role="PR Builder",
            task_title="Integrate Intelligence Observatory",
            workflow_id="wf-ia22",
            model_used="qwen2.5-coder:14b",
            status=AssignmentStatus.ACTIVE,
            supports_pause=True,
            supports_cancel=True,
        )
    )
    base.record_assignment(
        AgentAssignment(
            assignment_id="task-ia22-2",
            agent_id="agent-verifier-1",
            role="Verifier",
            task_title="Verify Observatory UI",
            workflow_id="wf-ia22",
            model_used="gemini-hydrogen-low",
            status=AssignmentStatus.ACTIVE,
            supports_pause=False,
            supports_cancel=True,
        )
    )
    base.request_approval(
        "task-ia22-1",
        HumanApprovalRequest(
            request_id="appr-ia22-1",
            assignment_id="task-ia22-1",
            title="Promote observatory UI changes",
            action_summary="Promote observatory UI changes",
            requested_by="agent-builder-1",
        ),
    )
    base.request_approval(
        "task-ia22-2",
        HumanApprovalRequest(
            request_id="appr-ia22-2",
            assignment_id="task-ia22-2",
            title="Run destructive cleanup",
            action_summary="Run destructive cleanup",
            requested_by="agent-verifier-1",
        ),
    )

    now = datetime.now(UTC)
    providers = {
        ObservatoryViewId.MODEL_REGISTRY: lambda: ProviderResult(
            items=[{"model_id": "qwen2.5-coder:14b", "status": "verified"}],
            summary={"total_models": 1},
            fetched_at=now,
        ),
        ObservatoryViewId.MODEL_PERFORMANCE: lambda: ProviderResult(
            items=[],
            summary={"total_benchmark_runs": 0},
            fetched_at=now,
        ),
        ObservatoryViewId.HARDWARE_MONITOR: lambda: ProviderResult(
            items=[{"gpu": "RTX-4090", "vram_used_gb": 11.2}],
            summary={"hardware_instrumented": True},
            fetched_at=now - timedelta(seconds=600),
        ),
        ObservatoryViewId.MODEL_ROUTING: lambda: ProviderResult(
            items=[],
            summary={},
            fetched_at=now,
            loading=True,
        ),
        ObservatoryViewId.MEMORY_EXPLORER: lambda: (_ for _ in ()).throw(
            RuntimeError("Qdrant connection refused")
        ),
    }
    svc = IntelligenceObservatoryService(
        agent_observatory=base,
        providers=providers,
        stale_after_seconds=300,
    )
    return base, svc


def test_all_12_views_and_five_truthfulness_states() -> None:
    _, svc = _seed_observatory()
    snapshot = svc.get_snapshot()

    assert snapshot.mock_telemetry_present is False
    assert len(snapshot.views) == 12
    for view_id in ObservatoryViewId:
        assert view_id.value in snapshot.views

    assert snapshot.views["model_registry"].meta.state == ViewDataState.VERIFIED
    assert snapshot.views["model_registry"].meta.is_live is True

    assert snapshot.views["model_performance"].meta.state == ViewDataState.EMPTY
    assert snapshot.views["hardware_monitor"].meta.state == ViewDataState.STALE
    assert snapshot.views["hardware_monitor"].meta.is_live is False

    assert snapshot.views["model_routing"].meta.state == ViewDataState.LOADING
    assert snapshot.views["model_routing"].meta.is_live is False

    assert snapshot.views["memory_explorer"].meta.state == ViewDataState.ERROR
    assert snapshot.views["memory_explorer"].meta.is_live is False
    assert "Qdrant connection refused" in (
        snapshot.views["memory_explorer"].meta.error_message or ""
    )

    assert list(L3_VERIFIED_CAPABILITIES) == snapshot.l3_capabilities


def test_inspect_assignments_pause_cancel_and_approvals_service() -> None:
    _, svc = _seed_observatory()

    assignments = svc.list_task_assignments()
    assert len(assignments) == 2
    by_id = {a.task_id: a for a in assignments}
    assert by_id["task-ia22-1"].model_id == "qwen2.5-coder:14b"
    assert by_id["task-ia22-1"].can_pause is True
    assert by_id["task-ia22-2"].can_pause is False

    paused = svc.control_task("task-ia22-1", WorkControlAction.PAUSE, reason="Inspecting")
    assert paused.status == "paused"
    assert paused.previous_status == "blocked"

    cancelled = svc.control_task("task-ia22-2", WorkControlAction.CANCEL, reason="Superseded")
    assert cancelled.status == "cancelled"

    approved = svc.decide_approval("appr-ia22-1", ApprovalDecisionInput.APPROVE, actor_id="lead")
    assert approved.status == "approved"

    rejected = svc.decide_approval("appr-ia22-2", ApprovalDecisionInput.REJECT, actor_id="lead")
    assert rejected.status == "rejected"


def test_fastapi_routes_and_stitch_ui_rendering() -> None:
    routes_mod = _load_routes_module()
    test_app = FastAPI()
    test_app.include_router(routes_mod.router)
    _, svc = _seed_observatory()
    routes_mod.reset_intelligence_observatory_service(svc)
    client = TestClient(test_app)

    snap_resp = client.get(
        "/api/v1/ux/intelligence-observatory/snapshot?view=hardware_monitor",
        headers=ADMIN_HEADERS,
    )
    assert snap_resp.status_code == 200
    snap_data = snap_resp.json()
    assert snap_data["active_view"] == "hardware_monitor"
    assert snap_data["mock_telemetry_present"] is False
    assert len(snap_data["views"]) == 12

    view_resp = client.get(
        "/api/v1/ux/intelligence-observatory/views/memory_explorer",
        headers=ADMIN_HEADERS,
    )
    assert view_resp.status_code == 200
    assert view_resp.json()["meta"]["state"] == "error"

    assign_resp = client.get(
        "/api/v1/ux/intelligence-observatory/assignments",
        headers=ADMIN_HEADERS,
    )
    assert assign_resp.status_code == 200
    assert len(assign_resp.json()) == 2

    pause_resp = client.post(
        "/api/v1/ux/intelligence-observatory/tasks/task-ia22-1/control",
        json={"action": "pause", "reason": "Manual review", "actor_id": "tester"},
        headers=ADMIN_HEADERS,
    )
    assert pause_resp.status_code == 200
    assert pause_resp.json()["status"] == "paused"

    bad_pause = client.post(
        "/api/v1/ux/intelligence-observatory/tasks/unknown-task/control",
        json={"action": "cancel", "actor_id": "tester"},
        headers=ADMIN_HEADERS,
    )
    assert bad_pause.status_code == 409

    approve_resp = client.post(
        "/api/v1/ux/intelligence-observatory/approvals/appr-ia22-1/decide",
        json={"decision": "approve", "actor_id": "tester", "note": "LGTM"},
        headers=ADMIN_HEADERS,
    )
    assert approve_resp.status_code == 200
    assert approve_resp.json()["status"] == "approved"

    ui_resp = client.get(
        "/api/v1/ux/intelligence-observatory/ui?view=model_registry",
        headers=ADMIN_HEADERS,
    )
    assert ui_resp.status_code == 200
    html = ui_resp.text
    assert "ENVIOR · Intelligence Observatory" in html
    assert "Model Registry" in html
    assert "Runtime Health" in html
    assert "qwen2.5-coder:14b" in html
    assert "instructor-container-blueprint" in html
    assert "--bg-canvas: #0b0c0e" in html


@pytest.mark.parametrize("view_id", list(ObservatoryViewId))
def test_render_html_supports_every_view_tab(view_id: ObservatoryViewId) -> None:
    _, svc = _seed_observatory()
    html = render_intelligence_observatory_html(svc.get_snapshot(active_view=view_id))
    assert f'data-view="{view_id.value}"' in html
