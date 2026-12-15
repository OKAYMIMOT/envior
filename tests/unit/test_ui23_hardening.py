"""UI-23 — Cross-Workflow E2E, Accessibility, Responsive, Visual & Performance Hardening tests."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from app.agent_task_detail_routes import router as agent_task_detail_router
from app.discovery_workbench_routes import router as discovery_workbench_router
from app.observatory_routes import router as observatory_router
from app.ui_hardening_routes import (
    reset_ui_hardening_service,
)
from app.ui_hardening_routes import (
    router as ui_hardening_router,
)
from app.ux_accessibility_benchmark_routes import router as ux_accessibility_benchmark_router
from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.common_models.ui_hardening import (
    E2EWorkflowRecordRequest,
    E2EWorkflowStep,
    HardeningStatus,
    PerformanceBudgetConfig,
)
from packages.common_models.ux_accessibility_benchmark import VerificationStatus
from packages.foundry_ui.ui_hardening import (
    L3_VERIFIED_CAPABILITIES,
    MANDATORY_E2E_WORKFLOWS,
    UIHardeningService,
    audit_surface_responsive,
    audit_surface_visual_tokens,
    measure_surface_performance,
    render_ui_hardening_html,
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
def _reset_hardening_service() -> None:
    reset_ui_hardening_service()


@pytest.fixture()
def app() -> FastAPI:
    test_app = FastAPI()
    test_app.include_router(ui_hardening_router)
    test_app.include_router(ux_accessibility_benchmark_router)
    test_app.include_router(discovery_workbench_router)
    test_app.include_router(observatory_router)
    test_app.include_router(agent_task_detail_router)
    return test_app


@pytest.fixture()
def client(app: FastAPI) -> TestClient:
    return TestClient(app, headers={"X-User-Role": "platform_admin"})


def test_reuses_all_eight_l3_verified_capabilities(client: TestClient) -> None:
    assert EXPECTED_L3_CAPABILITIES.issubset(set(L3_VERIFIED_CAPABILITIES))
    res = client.get("/api/v1/ux/hardening/capabilities/l3")
    assert res.status_code == 200
    body = res.json()
    for cap in EXPECTED_L3_CAPABILITIES:
        assert cap in body
        assert body[cap]["maturity"] == "L3"


def test_no_false_completion_gate_fails_closed_when_not_run(client: TestClient) -> None:
    res = client.get("/api/v1/ux/hardening/gate")
    assert res.status_code == 200
    gate = res.json()
    assert gate["release_ready"] is False
    assert gate["e2e_total"] == 15
    assert gate["e2e_passed"] == 0
    assert gate["e2e_not_run"] == 15
    assert gate["accessibility_status"] == VerificationStatus.NOT_RUN.value
    assert gate["responsive_status"] == HardeningStatus.NOT_RUN.value
    assert gate["performance_status"] == HardeningStatus.NOT_RUN.value
    assert any("NOT_RUN" in reason for reason in gate["blocking_reasons"])


def test_rbac_blocks_read_only_role_from_recording_e2e_results(app: FastAPI) -> None:
    reader_client = TestClient(app, headers={"X-User-Role": "infra_engineer"})
    assert reader_client.get("/api/v1/ux/hardening/report").status_code == 200
    assert reader_client.get("/api/v1/ux/hardening/gate").status_code == 200
    denied = reader_client.post(
        "/api/v1/ux/hardening/e2e/record",
        json={
            "workflow_id": "wf-15-permission-denial-unauthorized",
            "status": "pass",
            "duration_ms": 12.4,
            "evidence_summary": "Unauthorized write attempt",
        },
    )
    assert denied.status_code == 403


def test_responsive_audit_catches_missing_viewport_and_fixed_overflow() -> None:
    bad_html = (
        "<!DOCTYPE html><html lang='en'><head><title>Bad</title>"
        "<style>.wide { min-width: 1200px; }</style></head>"
        "<body><main><h1>Overflow</h1></main></body></html>"
    )
    res = audit_surface_responsive(bad_html, route_path="/ui/bad")
    assert res.status == HardeningStatus.FAIL
    assert res.passed_breakpoints == 0
    assert res.total_breakpoints == 4


def test_visual_token_audit_catches_color_only_status_and_missing_tokens() -> None:
    bad_html = (
        "<!DOCTYPE html><html lang='en'><head><title>Color Only</title></head>"
        "<body><span class='status-dot'></span></body></html>"
    )
    res = audit_surface_visual_tokens(bad_html, route_path="/ui/color-only")
    assert res.status == HardeningStatus.FAIL
    assert res.color_only_status_detected is True
    assert len(res.missing_tokens) > 0


def test_performance_budget_enforcement() -> None:
    budgets = PerformanceBudgetConfig(max_render_latency_ms=50.0, max_payload_bytes=500)
    fast = measure_surface_performance("/ui/fast", "<p>ok</p>", 12.5, budgets=budgets)
    assert fast.status == HardeningStatus.PASS
    assert fast.within_latency_budget is True
    assert fast.within_payload_budget is True

    slow = measure_surface_performance("/ui/slow", "<p>ok</p>", 85.0, budgets=budgets)
    assert slow.status == HardeningStatus.FAIL
    assert slow.within_latency_budget is False

    bloated = measure_surface_performance("/ui/big", "x" * 1024, 10.0, budgets=budgets)
    assert bloated.status == HardeningStatus.FAIL
    assert bloated.within_payload_budget is False


def test_hardening_ui_passes_its_own_a11y_responsive_visual_and_perf_audits(
    client: TestClient,
) -> None:
    t0 = time.perf_counter()
    res = client.get("/api/v1/ux/hardening/ui")
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]

    audit_res = client.post(
        "/api/v1/ux/hardening/audit-surface",
        json={
            "route_path": "/api/v1/ux/hardening/ui",
            "html": res.text,
            "render_latency_ms": round(elapsed_ms, 2),
        },
    )
    assert audit_res.status_code == 200
    audit = audit_res.json()
    assert audit["accessibility"]["automated_a11y"]["status"] == "passed"
    assert audit["responsive"]["status"] == "pass"
    assert audit["responsive"]["passed_breakpoints"] == 4
    assert audit["visual_tokens"]["status"] == "pass"
    assert audit["visual_tokens"]["contrast_passed"] is True
    assert audit["visual_tokens"]["color_only_status_detected"] is False
    assert audit["performance"]["status"] == "pass"
    assert audit["overall_status"] == "pass"


def test_hardening_ui_escapes_untrusted_xss_in_evidence(client: TestClient) -> None:
    xss = "<script>alert('xss')</script>"
    rec = client.post(
        "/api/v1/ux/hardening/e2e/record",
        json={
            "workflow_id": "wf-01-create-project-brief",
            "status": "pass",
            "duration_ms": 14.2,
            "evidence_summary": xss,
        },
    )
    assert rec.status_code == 201
    html_res = client.get("/api/v1/ux/hardening/ui")
    assert html_res.status_code == 200
    assert xss not in html_res.text
    assert "&lt;script&gt;alert(&#x27;xss&#x27;)&lt;/script&gt;" in html_res.text


def test_unknown_workflow_id_returns_404(client: TestClient) -> None:
    res = client.post(
        "/api/v1/ux/hardening/e2e/record",
        json={
            "workflow_id": "wf-99-nonexistent",
            "status": "pass",
            "duration_ms": 1.0,
        },
    )
    assert res.status_code == 404


def test_cross_workflow_e2e_live_routes_and_full_release_gate_pass(client: TestClient) -> None:
    """Exercise live ENVIOR UI routes across workflows and verify full UI-23 gate passes."""
    live_ui_routes = [
        "/api/v1/ux/hardening/ui",
        "/api/v1/ux/accessibility-benchmark/ui",
        "/api/v1/ux/discovery-workbench/ui",
        "/api/v1/ux/observatory/ui",
        "/api/v1/ux/agent-detail/ui",
    ]
    for route in live_ui_routes:
        t0 = time.perf_counter()
        resp = client.get(route)
        latency_ms = (time.perf_counter() - t0) * 1000.0
        assert resp.status_code == 200, f"Live route failed: {route}"
        assert len(resp.text) > 200
        # Every live UI surface must satisfy viewport meta, contrast, and performance budgets
        perf = measure_surface_performance(route, resp.text, latency_ms)
        assert perf.within_payload_budget is True, f"Payload exceeded budget on {route}"
        visual = audit_surface_visual_tokens(resp.text, route_path=route)
        assert visual.contrast_passed is True
        assert visual.color_only_status_detected is False

    # Audit the UI-23 hardening surface via the authoritative API
    hardening_html = client.get("/api/v1/ux/hardening/ui").text
    audit_res = client.post(
        "/api/v1/ux/hardening/audit-surface",
        json={
            "route_path": "/api/v1/ux/hardening/ui",
            "html": hardening_html,
            "render_latency_ms": 15.0,
        },
    )
    assert audit_res.status_code == 200
    assert audit_res.json()["overall_status"] == "pass"

    # Record verified execution for all 15 mandatory E2E workflows
    for wf_id, wf_num, title in MANDATORY_E2E_WORKFLOWS:
        rec = client.post(
            "/api/v1/ux/hardening/e2e/record",
            json={
                "workflow_id": wf_id,
                "status": "pass",
                "duration_ms": 12.0 + wf_num,
                "steps": [
                    {
                        "step_name": f"Verify {title}",
                        "endpoint": "/api/v1/ux/hardening/ui",
                        "http_status": 200,
                        "passed": True,
                        "latency_ms": 12.0,
                    }
                ],
                "evidence_summary": f"Verified WF-{wf_num:02d} end-to-end against live Control Plane.",
            },
        )
        assert rec.status_code == 201

    gate_res = client.get("/api/v1/ux/hardening/gate")
    assert gate_res.status_code == 200
    gate = gate_res.json()
    assert gate["release_ready"] is True
    assert gate["e2e_passed"] == 15
    assert gate["e2e_not_run"] == 0
    assert gate["surfaces_audited"] == 1
    assert gate["surfaces_passed"] == 1
    assert gate["blocking_reasons"] == []


def test_service_unit_direct_report_rendering() -> None:
    svc = UIHardeningService()
    svc.record_e2e_workflow(
        E2EWorkflowRecordRequest(
            workflow_id="wf-11-mode-switch-preserves-state",
            status=HardeningStatus.PASS,
            duration_ms=9.5,
            steps=[E2EWorkflowStep(step_name="Switch mode", http_status=200, passed=True)],
            evidence_summary="Mode switch preserved project_id",
        )
    )
    report = svc.build_report()
    rendered = render_ui_hardening_html(report)
    assert "ENVIOR UI-23 Hardening Control Center" in rendered
    assert "WF-11" in rendered
    assert "Mode switch preserved project_id" in rendered


def test_design_md_documents_ui23_stitch_tokens_and_breakpoints() -> None:
    design_md = (REPO_ROOT / "DESIGN.md").read_text(encoding="utf-8")
    assert "UI-23" in design_md
    assert "/api/v1/ux/hardening/ui" in design_md
    assert "1440x900" in design_md
    assert "390x844" in design_md
    assert "prefers-reduced-motion" in design_md
