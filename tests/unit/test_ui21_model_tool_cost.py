"""UI-21 — Model, Tool & Cost Inspection unit, API, security, RBAC, and DESIGN.md tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from app.model_tool_cost_routes import (
    reset_model_tool_cost_service,
)
from app.model_tool_cost_routes import (
    router as model_tool_cost_router,
)
from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.common_models.cost_performance_telemetry import (
    BudgetOverrunAction,
    BudgetPolicy,
)
from packages.common_models.model_tool_cost import (
    L3_VERIFIED_CAPABILITIES,
    AlertSeverity,
    RoutingInvocationRecord,
    RoutingReasonCategory,
)
from packages.common_models.rbac import Role
from packages.foundry_ui.model_tool_cost import (
    ModelPolicyViolationError,
    ModelSelectionPermissionError,
    ModelToolCostInspectionService,
    render_model_tool_cost_html,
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


def _make_client(headers: dict[str, str] | None = None) -> TestClient:
    reset_model_tool_cost_service()
    app = FastAPI()
    app.include_router(model_tool_cost_router)
    return TestClient(app, headers=headers or {"X-User-Role": "platform_admin"})


def test_l3_verified_capabilities_manifest_complete() -> None:
    assert set(L3_VERIFIED_CAPABILITIES.keys()) == EXPECTED_L3_CAPABILITIES
    for meta in L3_VERIFIED_CAPABILITIES.values():
        assert meta["maturity"] == "L3"
        assert meta["role"]


def test_empty_state_truthful_zero_fabricated_telemetry() -> None:
    svc = ModelToolCostInspectionService()
    state = svc.get_inspection_state(role=Role.READ_ONLY_VIEWER)

    assert state.fabricated_telemetry is False
    assert state.summary.total_invocations == 0
    assert state.summary.total_cost_usd == 0.0
    assert state.summary.registered_models >= 2
    assert state.model_usage == []
    assert state.tool_usage == []
    assert state.redaction_status.redaction_active is True
    assert state.redaction_status.secrets_exposed is False
    assert state.permission_status.can_inspect is True
    assert state.permission_status.can_select_model is False
    assert state.permission_status.can_update_budgets is False


def test_secret_redaction_and_zero_credential_exposure(monkeypatch: pytest.MonkeyPatch) -> None:
    secret_val = "sk-supersecretkey1234567890abcd"
    gh_token = "ghp_0123456789abcdef0123456789abcdef"
    monkeypatch.setenv("GEMINI_API_KEY", secret_val)

    svc = ModelToolCostInspectionService()
    rec = svc.record_invocation(
        RoutingInvocationRecord(
            invocation_id="inv-secret-1",
            project_id="proj-sec",
            provider="google",
            model_id="gemini-hydrogen-low",
            reason_summary=f"Calling API with key {secret_val}",
            error_summary=f"Auth failed for token {gh_token}",
            fallback_from_model="gemini-neon-low",
            fallback_reason="Bearer supersecrettoken123456 rejected",
            latency_ms=120.5,
            input_tokens=500,
            output_tokens=200,
            cost_usd=0.0002,
        )
    )

    assert rec.redaction_applied is True
    assert secret_val not in rec.reason_summary
    assert gh_token not in (rec.error_summary or "")
    assert "supersecrettoken123456" not in (rec.fallback_reason or "")
    assert "[REDACTED]" in rec.reason_summary

    state = svc.get_inspection_state(role=Role.PLATFORM_ADMIN, project_id="proj-sec")
    assert state.redaction_status.secrets_exposed is False
    assert state.redaction_status.redacted_events_count == 1
    assert (
        state.redaction_status.provider_credential_status["google_gemini"]
        == "configured (redacted)"
    )
    serialized = state.model_dump_json()
    assert secret_val not in serialized
    assert gh_token not in serialized


def test_model_tool_fallback_retry_and_budget_alert_aggregation() -> None:
    svc = ModelToolCostInspectionService()
    svc.upsert_budget_policy(
        BudgetPolicy(
            scope="project",
            scope_id="proj-alpha",
            max_spend_usd=0.10,
            overrun_action=BudgetOverrunAction.THROTTLE,
        ),
        role=Role.PLATFORM_ADMIN,
        warning_threshold_pct=80.0,
    )

    svc.record_invocation(
        RoutingInvocationRecord(
            invocation_id="inv-1",
            project_id="proj-alpha",
            workflow_id="wf-1",
            task_id="task-1",
            provider="google",
            model_id="gemini-neon-low",
            tool_name="blueprint_planner",
            reason_category=RoutingReasonCategory.PLANNING,
            latency_ms=100.0,
            input_tokens=1000,
            output_tokens=500,
            cost_usd=0.04,
            cache_hit=False,
            retries=0,
        )
    )
    svc.record_invocation(
        RoutingInvocationRecord(
            invocation_id="inv-2",
            project_id="proj-alpha",
            workflow_id="wf-1",
            task_id="task-2",
            provider="google",
            model_id="gemini-hydrogen-low",
            tool_name="pytest_runner",
            reason_category=RoutingReasonCategory.FALLBACK_RECOVERY,
            latency_ms=250.0,
            input_tokens=2000,
            output_tokens=1000,
            cost_usd=0.05,
            cache_hit=True,
            failed=True,
            retries=2,
            fallback_from_model="gemini-neon-low",
            fallback_reason="Timeout on primary planning tier",
        )
    )

    state = svc.get_inspection_state(role=Role.PLATFORM_ADMIN, project_id="proj-alpha")
    assert state.summary.total_invocations == 2
    assert state.summary.total_tokens == 4500
    assert state.summary.total_cost_usd == pytest.approx(0.09, abs=1e-6)
    assert state.summary.total_cache_hits == 1
    assert state.summary.cache_hit_rate == pytest.approx(0.5, abs=1e-4)
    assert state.summary.total_failures == 1
    assert state.summary.total_retries == 2
    assert state.summary.total_fallbacks == 1
    assert len(state.fallbacks) == 1
    assert state.fallbacks[0].from_model == "gemini-neon-low"
    assert state.fallbacks[0].to_model == "gemini-hydrogen-low"
    assert len(state.tool_usage) == 2
    assert len(state.budget_alerts) == 1
    assert state.budget_alerts[0].severity == AlertSeverity.WARNING
    assert state.budget_alerts[0].alert_active is True
    assert state.summary.active_budget_alerts == 1

    # Exceed budget -> CRITICAL
    svc.record_invocation(
        RoutingInvocationRecord(
            invocation_id="inv-3",
            project_id="proj-alpha",
            provider="google",
            model_id="gemini-hydrogen-low",
            latency_ms=80.0,
            cost_usd=0.02,
        )
    )
    state_over = svc.get_inspection_state(role=Role.PLATFORM_ADMIN, project_id="proj-alpha")
    assert state_over.budget_alerts[0].severity == AlertSeverity.CRITICAL
    assert state_over.budget_alerts[0].overrun_action == "throttle"


def test_model_selection_enforces_rbac_and_model_policy() -> None:
    svc = ModelToolCostInspectionService()

    # Unauthorized role rejected
    with pytest.raises(ModelSelectionPermissionError):
        svc.select_model(
            project_id="proj-1",
            reason_category=RoutingReasonCategory.PLANNING,
            provider="google",
            model_id="gemini-neon-low",
            role=Role.READ_ONLY_VIEWER,
        )

    # Disallowed remote model rejected by ENVIOR model policy
    with pytest.raises(ModelPolicyViolationError):
        svc.select_model(
            project_id="proj-1",
            reason_category=RoutingReasonCategory.CODING_REPAIR,
            provider="openai",
            model_id="gpt-4o",
            role=Role.PLATFORM_ADMIN,
        )

    # Approved remote model succeeds
    sel = svc.select_model(
        project_id="proj-1",
        reason_category=RoutingReasonCategory.PLANNING,
        provider="google",
        model_id="gemini-neon-low",
        role=Role.PROJECT_ADMIN,
        updated_by="architect-1",
    )
    assert sel.model_id == "gemini-neon-low"
    assert sel.provider == "google"

    # Unavailable model rejected
    svc.registry.set_availability("google", "gemini-neon-low", False)
    with pytest.raises(ModelPolicyViolationError):
        svc.select_model(
            project_id="proj-1",
            reason_category=RoutingReasonCategory.PLANNING,
            provider="google",
            model_id="gemini-neon-low",
            role=Role.PLATFORM_ADMIN,
        )


def test_api_routes_and_stitch_html_escaping() -> None:
    client = _make_client()

    # Capabilities endpoint
    cap_resp = client.get("/api/v1/ux/model-tool-cost/capabilities/l3")
    assert cap_resp.status_code == 200
    assert set(cap_resp.json().keys()) == EXPECTED_L3_CAPABILITIES

    # Record invocation with XSS payload + secret
    inv_resp = client.post(
        "/api/v1/ux/model-tool-cost/invocations",
        json={
            "invocation_id": "inv-api-1",
            "project_id": "proj-ui",
            "provider": "google",
            "model_id": "gemini-hydrogen-low",
            "tool_name": "<script>alert(1)</script>",
            "reason_summary": "api_key=my_secret_value_999",
            "latency_ms": 42.0,
            "input_tokens": 100,
            "output_tokens": 50,
            "cost_usd": 0.001,
        },
    )
    assert inv_resp.status_code == 201
    assert inv_resp.json()["redaction_applied"] is True
    assert "my_secret_value_999" not in inv_resp.json()["reason_summary"]

    # Budget upsert
    bud_resp = client.put(
        "/api/v1/ux/model-tool-cost/budgets",
        json={
            "scope": "project",
            "scope_id": "proj-ui",
            "max_spend_usd": 0.001,
            "overrun_action": "require_approval",
            "warning_threshold_pct": 80.0,
        },
    )
    assert bud_resp.status_code == 200

    # Policy violation returns 422
    bad_sel = client.put(
        "/api/v1/ux/model-tool-cost/selection",
        json={
            "project_id": "proj-ui",
            "reason_category": "coding_repair",
            "provider": "anthropic",
            "model_id": "claude-3-opus",
        },
    )
    assert bad_sel.status_code == 422

    # Valid selection returns 200
    good_sel = client.put(
        "/api/v1/ux/model-tool-cost/selection",
        json={
            "project_id": "proj-ui",
            "reason_category": "coding_repair",
            "provider": "google",
            "model_id": "gemini-hydrogen-low",
        },
    )
    assert good_sel.status_code == 200
    assert good_sel.json()["model_id"] == "gemini-hydrogen-low"

    # Inspection JSON
    insp_resp = client.get("/api/v1/ux/model-tool-cost/inspection?project_id=proj-ui")
    assert insp_resp.status_code == 200
    body = insp_resp.json()
    assert body["fabricated_telemetry"] is False
    assert body["summary"]["total_invocations"] == 1
    assert body["summary"]["active_budget_alerts"] == 1
    assert len(body["active_selections"]) == 1

    # Stitch HTML UI escapes untrusted script tags
    ui_resp = client.get("/api/v1/ux/model-tool-cost/ui?project_id=proj-ui")
    assert ui_resp.status_code == 200
    html_out = ui_resp.text
    assert "ENVIOR Observatory · Model, Tool &amp; Cost Inspection (UI-21)" in html_out
    assert "<script>alert(1)</script>" not in html_out
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_out
    assert "Redaction Active · 0 Secrets Exposed" in html_out
    assert "my_secret_value_999" not in html_out


def test_render_html_direct_and_design_md_documented() -> None:
    svc = ModelToolCostInspectionService()
    html_out = render_model_tool_cost_html(svc.get_inspection_state(role=Role.DEVELOPER))
    assert "Not measured yet" in html_out
    assert "gemini-neon-low" in html_out
    assert "gemini-hydrogen-low" in html_out

    design_md = (REPO_ROOT / "DESIGN.md").read_text(encoding="utf-8")
    assert "UI-21" in design_md
    assert "/api/v1/ux/model-tool-cost/ui" in design_md
    assert "Zero Secret Exposure" in design_md


def test_api_rbac_blocks_non_admin_reader_from_modifying_selection_or_budgets() -> None:
    app = FastAPI()
    app.include_router(model_tool_cost_router)
    reset_model_tool_cost_service()
    reader = TestClient(
        app,
        headers={"X-User-Role": "infra_engineer"},
    )
    assert reader.get("/api/v1/ux/model-tool-cost/inspection").status_code == 200
    assert reader.get("/api/v1/ux/model-tool-cost/ui").status_code == 200
    assert (
        reader.put(
            "/api/v1/ux/model-tool-cost/selection",
            json={
                "project_id": "proj-1",
                "reason_category": "planning",
                "provider": "google",
                "model_id": "gemini-neon-low",
            },
        ).status_code
        == 403
    )
    assert (
        reader.put(
            "/api/v1/ux/model-tool-cost/budgets",
            json={
                "scope": "project",
                "scope_id": "proj-1",
                "max_spend_usd": 1.0,
            },
        ).status_code
        == 403
    )
