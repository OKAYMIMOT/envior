# ruff: noqa: E501
"""FastAPI Control Plane entrypoint."""

from __future__ import annotations

import os
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import (
    BackgroundTasks,
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy import Engine, inspect, select, text
from sqlalchemy.orm import Session

from app.adapter_synthesis_routes import router as adapter_synthesis_router
from app.agent_contracts_routes import router as agent_contracts_router
from app.agent_evaluation_routes import router as agent_evaluation_router
from app.agent_lifecycle_routes import router as agent_lifecycle_router
from app.agent_observatory_routes import router as agent_observatory_router
from app.agent_specialist_binding_routes import (
    router as agent_specialist_binding_router,
)
from app.agent_task_detail_routes import router as agent_task_detail_router
from app.ai_safety_reliability_routes import router as ai_safety_reliability_router
from app.architecture_routes import router as architecture_router
from app.architecture_sandbox_routes import router as architecture_sandbox_router
from app.auth import require_permission
from app.auth_routes import router as auth_router
from app.autonomy_approval_routes import router as autonomy_approval_router
from app.browser_verification_routes import router as browser_verification_router
from app.builder_routes import router as builder_router
from app.capability_explorer_routes import router as capability_explorer_router
from app.capability_routes import router as capability_router
from app.catalog_memory_bridge_routes import router as catalog_memory_bridge_router
from app.catalog_routes import router as catalog_router
from app.claim_graph_routes import router as claim_graph_router
from app.command_routes import router as command_router
from app.context_assembly_engine_routes import router as context_assembly_engine_router
from app.context_pack_routes import router as context_pack_router
from app.continuous_research_routes import router as continuous_research_router
from app.cost_performance_telemetry_routes import (
    router as cost_performance_telemetry_router,
)
from app.counterfactual_simulator_routes import (
    router as counterfactual_simulator_router,
)
from app.data_architecture_routes import router as data_architecture_router
from app.database_changes_routes import router as database_changes_router
from app.db import Base, SessionLocal, engine, get_db
from app.dependency_scheduler_routes import router as dependency_scheduler_router
from app.deployment_provider_routes import router as deployment_provider_router
from app.digital_twin_routes import router as digital_twin_router
from app.discovery_integration_routes import router as discovery_integration_router
from app.discovery_routes import router as discovery_router
from app.discovery_workbench_routes import router as discovery_workbench_router
from app.donation_inventory_rules_routes import (
    router as donation_inventory_rules_router,
)
from app.durable_state import router as durable_state_router
from app.durable_state import save_subsystem_snapshot
from app.e2e_acceptance_routes import router as e2e_acceptance_router
from app.engineering_benchmark_routes import router as engineering_benchmark_router
from app.engineering_memory_ui_routes import router as engineering_memory_ui_router
from app.evidence_over_optimism_routes import (
    router as evidence_over_optimism_router,
)
from app.evidence_routing_learning_routes import (
    router as evidence_routing_learning_router,
)
from app.evolution_control_plane_routes import (
    router as evolution_control_plane_router,
)
from app.execution_isolation_routes import router as execution_isolation_router
from app.factory_routes import router as factory_router
from app.fault_injection_routes import router as fault_injection_router
from app.fde_routes import router as fde_router
from app.foundry_home_routes import router as foundry_home_router
from app.foundry_routes import router as foundry_router
from app.galaxy_explorer_routes import router as galaxy_explorer_router
from app.hardware_scheduler_routes import router as hardware_scheduler_router
from app.home_portfolio_workspace_routes import (
    router as home_portfolio_workspace_router,
)
from app.independent_evaluation_routes import (
    router as independent_evaluation_router,
)
from app.integration_design_routes import router as integration_design_router
from app.intelligence_environment_routes import (
    router as intelligence_environment_router,
)
from app.intelligence_observatory_routes import router as intelligence_observatory_router
from app.intelligence_routes import router as intelligence_router
from app.intelligence_ux_routes import router as intelligence_ux_router
from app.jobs_routes import router as jobs_router
from app.knowledge_graph_routes import router as knowledge_graph_router
from app.lab_routes import router as lab_router
from app.learning_flywheel_routes import (
    router as learning_flywheel_router,
)
from app.local_model_benchmark_routes import router as local_model_benchmark_router
from app.memory_routes import ensure_identity_memory_seeded
from app.memory_routes import router as memory_router
from app.migration_completion_routes import router as migration_completion_router
from app.model_observatory_routes import router as model_observatory_router
from app.model_session_manager_routes import router as model_session_manager_router
from app.model_tool_cost_routes import router as model_tool_cost_router
from app.models import (
    AuditEvent,
    Environment,
    Project,
    ProjectTemplate,
    ProvisioningJob,
    SecurityFinding,
    SimulationRun,
    TestRun,
    ValidationReport,
)
from app.modular_monolith_routes import router as modular_monolith_router
from app.movingon_donation_routes import router as movingon_donation_router
from app.observatory_routes import router as observatory_router
from app.operational_slo_dr_routes import router as operational_slo_dr_router
from app.opportunity_validation_routes import router as opportunity_validation_router
from app.pattern_library_routes import router as pattern_library_router
from app.performance_verification_routes import router as performance_verification_router
from app.platform_architecture_routes import router as platform_architecture_router
from app.plugin_contracts_routes import router as plugin_contracts_router
from app.portfolio_capability_transfer_routes import (
    router as portfolio_capability_transfer_router,
)
from app.preserve_before_replacing_routes import (
    router as preserve_before_replacing_router,
)
from app.preview_proxy_routes import router as preview_proxy_router
from app.product_pattern_intelligence_routes import (
    router as product_pattern_intelligence_router,
)
from app.production_certification_routes import (
    router as production_certification_router,
)
from app.project_brief_studio_routes import (
    router as project_brief_studio_router,
)
from app.project_history_routes import router as project_history_router
from app.project_inbox_routes import router as project_inbox_router
from app.project_maintenance_routes import router as project_maintenance_router
from app.qwen_local_runtime_routes import router as qwen_local_runtime_router
from app.qwen_model_registry_routes import router as qwen_model_registry_router
from app.release_dossier_routes import router as release_dossier_router
from app.repo_truth_routes import router as repo_truth_router
from app.repository_explorer_routes import (
    router as repository_explorer_router,
)
from app.requirements_traceability_routes import (
    router as requirements_traceability_router,
)
from app.research_quality_routes import router as research_quality_router
from app.resource_network_routes import router as resource_network_router
from app.runtime_isolation_routes import router as runtime_isolation_router
from app.schemas import (
    AuditEventRead,
    EnvironmentCreate,
    EnvironmentRead,
    EnvironmentStateUpdate,
    JobDispatchRequest,
    JobDispatchResponse,
    ProjectCreate,
    ProjectRead,
    TemplateCreate,
    TemplateRead,
)
from app.security_correctness_routes import router as security_correctness_router
from app.security_reliability_ops_routes import (
    router as security_reliability_ops_router,
)
from app.self_dev_workspace_routes import (
    router as self_dev_workspace_router,
)
from app.self_improvement_proposal_routes import (
    router as self_improvement_proposal_router,
)
from app.self_improvement_release_gate_routes import (
    router as self_improvement_release_gate_router,
)
from app.self_improvement_signal_routes import (
    router as self_improvement_signal_router,
)
from app.specialist_tool_security_routes import (
    router as specialist_tool_security_router,
)
from app.stabilization_governance_routes import (
    router as stabilization_governance_router,
)
from app.subagent_coordination_routes import router as subagent_coordination_router
from app.subagent_delegation_routes import router as subagent_delegation_router
from app.supply_chain_intelligence_routes import (
    router as supply_chain_intelligence_router,
)
from app.task_context_engineering_routes import router as task_context_engineering_router
from app.tenant_governance_routes import router as tenant_governance_router
from app.tenant_ownership_routes import router as tenant_ownership_router
from app.tool_broker_routes import router as tool_broker_router
from app.ui_hardening_routes import router as ui_hardening_router
from app.unified_observability_routes import router as unified_observability_router
from app.ux_accessibility_benchmark_routes import (
    router as ux_accessibility_benchmark_router,
)
from app.ux_blueprint_routes import router as ux_blueprint_router
from app.ux_design_tokens_routes import router as ux_design_tokens_router
from app.ux_ia_routes import router as ux_ia_router
from app.ux_modes_routes import router as ux_modes_router
from app.ux_preview_routes import router as ux_preview_router
from app.verification_center_routes import router as verification_center_router
from app.workflow_durability_routes import router as workflow_durability_router
from app.workshop_routes import router as workshop_router
from app.workspace_shell_routes import router as workspace_shell_router
from packages.common_models import (
    EnvironmentState,
    InvalidStateTransitionError,
    validate_transition,
)
from packages.common_models.rbac import Permission, Role
from workers.reporting.runner import ReportingRunner, ReportJobRequest
from workers.simulation.runner import SimulationJobRequest, SimulationRunner
from workers.testing.runner import TestingRunner, TestJobRequest

DbSession = Annotated[Session, Depends(get_db)]
ProjectCreateRole = Annotated[Role, Depends(require_permission(Permission.PROJECT_CREATE))]
EnvCreateRole = Annotated[Role, Depends(require_permission(Permission.ENV_CREATE))]
EnvDeployRole = Annotated[Role, Depends(require_permission(Permission.ENV_DEPLOY))]

app = FastAPI(
    title="Universal POC Lab Control Plane",
    version="0.1.0",
    description="Central control plane for isolated POC environments.",
    docs_url=None,
)

_DOCS_CUSTOM_CSS = """
<style>
  html, body { background: #ffffff !important; color: #161412 !important; margin: 0; font-family: Inter, system-ui, sans-serif; }
  .poc-topbar {
    height: 54px; background: #faf8f5; border-bottom: 1px solid #e6e1db;
    display: flex; align-items: center; justify-content: space-between; padding: 0 24px;
    position: sticky; top: 0; z-index: 100;
  }
  .poc-brand { display: flex; align-items: center; gap: 10px; font-weight: 700; font-size: 14px; color: #161412; }
  .poc-logo {
    width: 26px; height: 26px; border-radius: 6px;
    background: #161412;
    border: 1px solid #2e2925;
    display: inline-flex; align-items: center; justify-content: center; color: #ffffff; font-weight: 800;
  }
  .poc-pill {
    background: rgba(107, 76, 53, 0.10); color: #6b4c35; padding: 3px 10px;
    border: 1px solid rgba(107, 76, 53, 0.22);
    border-radius: 999px; font-size: 12px; font-weight: 600;
  }
  .poc-link {
    background: #6b4c35; color: #ffffff !important; text-decoration: none;
    padding: 6px 12px; border-radius: 7px; font-size: 12.5px; font-weight: 600;
  }
  .swagger-ui { background: #ffffff !important; color: #161412 !important; max-width: 1200px; margin: 0 auto; padding-bottom: 48px; }
  .swagger-ui .topbar { display: none !important; }
  .swagger-ui .info .title, .swagger-ui .info p, .swagger-ui .info li, .swagger-ui .opblock-tag,
  .swagger-ui .opblock .opblock-summary-path, .swagger-ui .opblock .opblock-summary-description,
  .swagger-ui label, .swagger-ui .parameter__name, .swagger-ui .parameter__type,
  .swagger-ui table thead tr th, .swagger-ui table tbody tr td, .swagger-ui .response-col_status,
  .swagger-ui .model-title, .swagger-ui .model { color: #161412 !important; }
  .swagger-ui .scheme-container, .swagger-ui .opblock-section-header, .swagger-ui .models {
    background: #faf8f5 !important; border: 1px solid #e6e1db !important; border-radius: 10px; box-shadow: none !important;
  }
  .swagger-ui .opblock { background: #ffffff !important; border: 1px solid #e6e1db !important; border-radius: 8px; }
  .swagger-ui input, .swagger-ui textarea, .swagger-ui select {
    background: #ffffff !important; color: #161412 !important; border: 1px solid #d8d2ca !important; border-radius: 6px;
  }
  .swagger-ui .btn { background: #faf8f5 !important; color: #161412 !important; border-color: #d8d2ca !important; border-radius: 6px; }
  .swagger-ui .btn.execute { background: #6b4c35 !important; border-color: #6b4c35 !important; color: #ffffff !important; font-weight: 700; }
  .swagger-ui .btn.execute:hover { background: #563c29 !important; border-color: #563c29 !important; }
  .swagger-ui section.models { background: #faf8f5 !important; border: 1px solid #e6e1db !important; border-radius: 10px !important; }
  .swagger-ui section.models.is-open h4 { border-bottom: 1px solid #e6e1db !important; }
  .swagger-ui section.models .model-container { background: #ffffff !important; border: 1px solid #e6e1db !important; border-radius: 8px !important; margin: 0 16px 10px !important; }
  .swagger-ui section.models .model-box { background: transparent !important; }
  .swagger-ui button:not(.execute):not(.authorize):not(.cancel):not(.try-out__btn) {
    background-color: transparent !important; color: #161412 !important; box-shadow: none !important;
  }
  .swagger-ui section.models button, .swagger-ui .model-box-control, .swagger-ui .models-control, .swagger-ui .model-toggle, .swagger-ui .expand-operation {
    background: transparent !important; background-color: transparent !important; color: #161412 !important; border: none !important; box-shadow: none !important;
  }
  .swagger-ui .model-box-control span, .swagger-ui .model-title__text, .swagger-ui section.models h4 span, .swagger-ui .model-title { color: #161412 !important; }
  .swagger-ui .prop-type { color: #6b4c35 !important; }
  .swagger-ui .prop-format, .swagger-ui .model .property.primitive, .swagger-ui .renderedMarkdown p { color: #6b645c !important; }
  .swagger-ui svg { fill: #6b645c !important; }
</style>
<div class="poc-topbar">
  <div class="poc-brand">
    <span class="poc-logo">E</span>
    <span>ENVIOR · Control Plane API</span>
    <span id="poc-cp-status" class="poc-pill">Platform online</span>
  </div>
</div>
<script>
  setInterval(async () => {
    const el = document.getElementById("poc-cp-status");
    if (!el) return;
    try {
      const r = await fetch("/health");
      el.textContent = r.ok ? "Platform online" : "Degraded";
      el.style.color = r.ok ? "#6b4c35" : "#9b2c2c";
      el.style.background = r.ok ? "rgba(107, 76, 53, 0.10)" : "rgba(155, 44, 44, 0.10)";
    } catch {
      el.textContent = "Offline";
      el.style.color = "#9b2c2c";
      el.style.background = "rgba(155, 44, 44, 0.10)";
    }
  }, 5000);
</script>
"""


@app.get("/", include_in_schema=False)
def root_redirect() -> RedirectResponse:
    """Redirect root to the dark-themed Control Plane API Docs."""
    return RedirectResponse(url="/docs")


@app.get("/overview", include_in_schema=False)
def overview_dashboard_ui() -> HTMLResponse:
    """Serve the Envior Software Foundry Overview HTML dashboard."""
    html = """<!doctype html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <link rel="icon" type="image/svg+xml" href="/favicon.svg" />
  <link rel="alternate icon" href="/favicon.ico" />
  <title>Envior — Software Foundry Overview</title>
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body { background: #11100f; color: #f7f5f2; font-family: Inter, system-ui, sans-serif; min-height: 100vh; }
    header {
      height: 58px; background: #161412; border-bottom: 1px solid #2e2925;
      display: flex; align-items: center; justify-content: space-between; padding: 0 24px;
      position: sticky; top: 0; z-index: 10;
    }
    .brand { display: flex; align-items: center; gap: 10px; font-weight: 700; font-size: 15px; }
    .logo {
      width: 28px; height: 28px; border-radius: 7px;
      background: linear-gradient(135deg, #2a2420, #b07d56); border: 1px solid #8c6d46;
      display: inline-flex; align-items: center; justify-content: center; font-weight: 800;
    }
    .pill {
      background: rgba(176,125,86,0.16); color: #c6956e; border: 1px solid rgba(176,125,86,0.3);
      padding: 4px 10px; border-radius: 999px; font-size: 12px; font-weight: 600;
    }
    .actions { display: flex; gap: 10px; align-items: center; }
    .btn {
      background: #282320; color: #f7f5f2; border: 1px solid #443d37;
      padding: 6px 12px; border-radius: 7px; font-size: 12.5px; font-weight: 600;
      text-decoration: none; cursor: pointer;
    }
    .btn.primary { background: #b07d56; color: #11100f; border-color: #b07d56; }
    main { max-width: 1180px; margin: 0 auto; padding: 28px 24px 48px; }
    h1 { font-size: 22px; margin-bottom: 6px; }
    .sub { color: #b8b0a7; font-size: 13.5px; margin-bottom: 24px; }
    .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 14px; margin-bottom: 24px; }
    .card {
      background: #1b1917; border: 1px solid #2e2925; border-radius: 10px; padding: 16px;
    }
    .card h3 { font-size: 12px; text-transform: uppercase; letter-spacing: 0.06em; color: #b8b0a7; margin-bottom: 8px; }
    .metric { font-size: 26px; font-weight: 700; color: #f7f5f2; }
    .meta { font-size: 12px; color: #857d75; margin-top: 4px; }
    .sections { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 14px; }
    pre {
      background: #11100f; border: 1px solid #2e2925; border-radius: 8px; padding: 12px;
      color: #c6956e; font-size: 12px; overflow-x: auto; margin-top: 8px; max-height: 180px;
    }
  </style>
</head>
<body>
  <header>
    <div class="brand">
      <span class="logo">E</span>
      <span>ENVIOR · Software Foundry Overview</span>
      <span id="status-pill" class="pill">Connecting…</span>
    </div>
    <div class="actions">
      <a class="btn" href="/api/v1/telemetry/dashboard" target="_blank">Raw JSON</a>
      <a class="btn primary" href="/docs">Control Plane API</a>
    </div>
  </header>
  <main>
    <h1>Software Intelligence Foundry</h1>
    <p class="sub" id="updated-at">Live truthful telemetry from /api/v1/telemetry/dashboard (zero fabricated data).</p>
    <div class="grid" id="kpi-grid"></div>
    <div class="sections" id="section-grid"></div>
  </main>
  <script>
    async function load() {
      const pill = document.getElementById("status-pill");
      try {
        const [h, t] = await Promise.all([
          fetch("/health").then(r => r.json()),
          fetch("/api/v1/telemetry/dashboard").then(r => r.json()),
        ]);
        pill.textContent = h.status === "ok" ? "Platform online" : "Degraded";
        document.getElementById("updated-at").textContent =
          "Truthful live telemetry · generated " + t.generated_at + " · fabricated_data=" + t.fabricated_data;
        const ov = t.sections.overview;
        const kpis = [
          ["System Status", ov.status, "Live control plane"],
          ["Repositories", ov.repository_count, "Immutable snapshots"],
          ["Capabilities", ov.capability_count, "Canonical catalog"],
          ["Compositions", ov.composition_count, "Verified builds"],
          ["Active Runs", ov.active_agent_runs, "Agent / Foundry jobs"],
          ["Auth Mode", t.sections.settings.auth_mode || "dev", "Sandbox container=" + t.sections.settings.sandbox_require_container],
        ];
        const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
        document.getElementById("kpi-grid").innerHTML = kpis.map(([k,v,m]) =>
          `<div class="card"><h3>${esc(k)}</h3><div class="metric">${esc(v)}</div><div class="meta">${esc(m)}</div></div>`
        ).join("");
        document.getElementById("section-grid").innerHTML = Object.entries(t.sections).map(([name, val]) =>
          `<div class="card"><h3>${esc(name.replace("_"," "))}</h3><pre>${esc(JSON.stringify(val, null, 2))}</pre></div>`
        ).join("");
      } catch (e) {
        pill.textContent = "Offline";
      }
    }
    load();
    setInterval(load, 10000);
  </script>
</body>
</html>"""
    return HTMLResponse(content=html)


@app.get("/favicon.svg", include_in_schema=False)
def favicon_svg() -> Response:
    """Serve the Envior SVG brand favicon."""
    from pathlib import Path

    svg_path = Path(__file__).resolve().parent / "static" / "favicon.svg"
    return Response(content=svg_path.read_bytes(), media_type="image/svg+xml")


@app.get("/favicon.ico", include_in_schema=False)
def favicon_ico() -> Response:
    """Serve the Envior ICO brand favicon."""
    from pathlib import Path

    ico_path = Path(__file__).resolve().parent / "static" / "envior.ico"
    return Response(content=ico_path.read_bytes(), media_type="image/x-icon")


@app.get("/docs", include_in_schema=False)
def custom_swagger_ui() -> HTMLResponse:
    """Serve Swagger UI styled to match the Envior dark theme."""
    base = get_swagger_ui_html(
        openapi_url=app.openapi_url or "/openapi.json",
        title="Envior — Control Plane API",
        swagger_favicon_url="/favicon.svg",
    )
    html = base.body.decode("utf-8").replace("<body>", f"<body>{_DOCS_CUSTOM_CSS}", 1)
    return HTMLResponse(content=html)


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    Base.metadata.create_all(bind=engine)
    _ensure_columns()
    db = SessionLocal()
    try:
        ensure_identity_memory_seeded(db)
        save_subsystem_snapshot(
            "control_plane_runtime",
            {
                "version": "3.0.0",
                "identity_seeded": True,
                "unified_brain_enabled": True,
            },
            db=db,
        )
    finally:
        db.close()
    yield


def _ensure_columns(eng: Engine | None = None) -> None:
    """Add columns introduced after a table was first created (no Alembic baseline for lab tables)."""
    eng = eng or engine
    insp = inspect(eng)
    table_names = set(insp.get_table_names())
    if "validation_reports" in table_names:
        cols = {c["name"] for c in insp.get_columns("validation_reports")}
        if "artifact_keys" not in cols:
            with eng.begin() as conn:
                conn.execute(
                    text(
                        "ALTER TABLE validation_reports ADD COLUMN artifact_keys TEXT DEFAULT '[]'"
                    )
                )
    if "engineering_memory" in table_names:
        mem_cols = {c["name"] for c in insp.get_columns("engineering_memory")}
        ts_type = "TIMESTAMP WITH TIME ZONE" if eng.dialect.name == "postgresql" else "DATETIME"
        required_mem_columns: list[tuple[str, str]] = [
            ("memory_type", "VARCHAR(64) NOT NULL DEFAULT 'engineering_lesson'"),
            ("source", "VARCHAR(64) NOT NULL DEFAULT 'agent'"),
            ("scope", "VARCHAR(32) NOT NULL DEFAULT 'shared'"),
            ("outcome_links_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("expires_at", ts_type),
            ("revalidated_at", ts_type),
        ]
        missing = [(name, ddl) for name, ddl in required_mem_columns if name not in mem_cols]
        if missing:
            with eng.begin() as conn:
                for name, ddl in missing:
                    conn.execute(text(f"ALTER TABLE engineering_memory ADD COLUMN {name} {ddl}"))


app.router.lifespan_context = _lifespan


app.include_router(lab_router)
app.include_router(builder_router)
app.include_router(capability_router)
app.include_router(catalog_router)
app.include_router(fde_router)
app.include_router(foundry_router)
app.include_router(intelligence_router)
app.include_router(command_router)
app.include_router(jobs_router)
app.include_router(memory_router)
app.include_router(discovery_router)
app.include_router(discovery_integration_router)
app.include_router(claim_graph_router)
app.include_router(knowledge_graph_router)
app.include_router(architecture_router)
app.include_router(catalog_memory_bridge_router)
app.include_router(adapter_synthesis_router)
app.include_router(data_architecture_router)
app.include_router(pattern_library_router)
app.include_router(factory_router)
app.include_router(browser_verification_router)
app.include_router(performance_verification_router)
app.include_router(fault_injection_router)
app.include_router(release_dossier_router)
app.include_router(research_quality_router)
app.include_router(opportunity_validation_router)
app.include_router(ux_ia_router)
app.include_router(ux_design_tokens_router)
app.include_router(ux_blueprint_router)
app.include_router(galaxy_explorer_router)
app.include_router(ux_modes_router)
app.include_router(ux_preview_router)
app.include_router(requirements_traceability_router)
app.include_router(workspace_shell_router)
app.include_router(workshop_router)
app.include_router(repository_explorer_router)
app.include_router(home_portfolio_workspace_router)
app.include_router(project_brief_studio_router)
app.include_router(project_history_router)
app.include_router(foundry_home_router)
app.include_router(agent_observatory_router)
app.include_router(architecture_sandbox_router)
app.include_router(ux_accessibility_benchmark_router)
app.include_router(verification_center_router)
app.include_router(engineering_benchmark_router)
app.include_router(agent_contracts_router)
app.include_router(agent_lifecycle_router)
app.include_router(subagent_coordination_router)
app.include_router(subagent_delegation_router)
app.include_router(context_pack_router)
app.include_router(self_improvement_signal_router)
app.include_router(self_improvement_release_gate_router)
app.include_router(self_dev_workspace_router)
app.include_router(self_improvement_proposal_router)
app.include_router(learning_flywheel_router)
app.include_router(dependency_scheduler_router)
app.include_router(cost_performance_telemetry_router)
app.include_router(workflow_durability_router)
app.include_router(runtime_isolation_router)
app.include_router(tenant_governance_router)
app.include_router(project_maintenance_router)
app.include_router(deployment_provider_router)
app.include_router(operational_slo_dr_router)
app.include_router(plugin_contracts_router)
app.include_router(supply_chain_intelligence_router)
app.include_router(counterfactual_simulator_router)
app.include_router(digital_twin_router)
app.include_router(product_pattern_intelligence_router)
app.include_router(portfolio_capability_transfer_router)
app.include_router(continuous_research_router)
app.include_router(intelligence_environment_router)
app.include_router(capability_explorer_router)
app.include_router(engineering_memory_ui_router)
app.include_router(agent_task_detail_router)
app.include_router(discovery_workbench_router)
app.include_router(observatory_router)
app.include_router(intelligence_observatory_router)
app.include_router(unified_observability_router)
app.include_router(ui_hardening_router)
app.include_router(model_tool_cost_router)
app.include_router(evolution_control_plane_router)
app.include_router(migration_completion_router)
app.include_router(qwen_local_runtime_router)
app.include_router(qwen_model_registry_router)
app.include_router(hardware_scheduler_router)
app.include_router(autonomy_approval_router)
app.include_router(execution_isolation_router)
app.include_router(local_model_benchmark_router)
app.include_router(agent_evaluation_router)
app.include_router(model_observatory_router)
app.include_router(movingon_donation_router)
app.include_router(modular_monolith_router)
app.include_router(preserve_before_replacing_router)
app.include_router(resource_network_router)
app.include_router(model_session_manager_router)
app.include_router(context_assembly_engine_router)
app.include_router(task_context_engineering_router)
app.include_router(tool_broker_router)
app.include_router(agent_specialist_binding_router)
app.include_router(independent_evaluation_router)
app.include_router(evidence_over_optimism_router)
app.include_router(donation_inventory_rules_router)
app.include_router(evidence_routing_learning_router)
app.include_router(specialist_tool_security_router)
app.include_router(database_changes_router)
app.include_router(security_correctness_router)
app.include_router(tenant_ownership_router)
app.include_router(security_reliability_ops_router)
app.include_router(e2e_acceptance_router)
app.include_router(platform_architecture_router)
app.include_router(stabilization_governance_router)
app.include_router(intelligence_ux_router)
app.include_router(repo_truth_router)
app.include_router(production_certification_router)
app.include_router(integration_design_router)
app.include_router(ai_safety_reliability_router)
app.include_router(project_inbox_router)
app.include_router(preview_proxy_router)
app.include_router(durable_state_router)
app.include_router(auth_router)
_CORS_ORIGINS = [
    o.strip()
    for o in os.environ.get(
        "ENVIOR_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
    ).split(",")
    if o.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


_MAX_REQUEST_BYTES = 5 * 1024 * 1024
_IDEMPOTENCY_PROJECTS: dict[str, str] = {}
_RATE_LIMIT_BUCKETS: dict[str, list[float]] = {}


def _check_rate_limit(client_key: str) -> bool:
    """Return True if request is within configured per-minute rate limit."""
    limit_raw = os.getenv("ENVIOR_RATE_LIMIT_PER_MINUTE", "0").strip()
    if not limit_raw.isdigit() or int(limit_raw) <= 0:
        return True
    limit = int(limit_raw)
    now = time.monotonic()
    window_start = now - 60.0
    bucket = [ts for ts in _RATE_LIMIT_BUCKETS.get(client_key, []) if ts >= window_start]
    if len(bucket) >= limit:
        _RATE_LIMIT_BUCKETS[client_key] = bucket
        return False
    bucket.append(now)
    _RATE_LIMIT_BUCKETS[client_key] = bucket
    return True


@app.middleware("http")
async def _security_headers(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    max_bytes_raw = os.getenv("ENVIOR_MAX_REQUEST_BYTES", str(_MAX_REQUEST_BYTES)).strip()
    max_bytes = int(max_bytes_raw) if max_bytes_raw.isdigit() else _MAX_REQUEST_BYTES
    content_length = request.headers.get("content-length")
    if content_length and content_length.isdigit() and int(content_length) > max_bytes:
        return JSONResponse(
            status_code=413,
            content={"detail": "Request body too large.", "error_code": "PAYLOAD_TOO_LARGE"},
        )
    client_key = request.client.host if request.client else "unknown"
    if not _check_rate_limit(client_key):
        return JSONResponse(
            status_code=429,
            content={"detail": "Rate limit exceeded.", "error_code": "RATE_LIMIT_EXCEEDED"},
        )
    response = await call_next(request)
    response.headers.setdefault(
        "Strict-Transport-Security", "max-age=63072000; includeSubDomains; preload"
    )
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    if request.url.path.startswith("/api/v1/preview/"):
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["Content-Security-Policy"] = "frame-ancestors 'self'"
    else:
        response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
    return response


@app.get("/health", tags=["system"])
def health() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok"}


@app.get("/api/v1/telemetry/dashboard", tags=["telemetry"])
def get_dashboard_telemetry() -> dict[str, object]:
    """Return truthful 10-section developer dashboard telemetry."""
    from workers.reporting.telemetry_dashboard import build_dashboard_telemetry

    return build_dashboard_telemetry(
        settings={
            "auth_mode": os.getenv("ENVIOR_AUTH_MODE", "dev"),
            "sandbox_require_container": os.getenv("ENVIOR_SANDBOX_REQUIRE_CONTAINER", "0") == "1",
        }
    )


@app.post("/api/v1/projects", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreate,
    db: DbSession,
    _role: ProjectCreateRole,
    x_idempotency_key: str | None = Header(default=None),
) -> Project:
    """Register a new project (supports X-Idempotency-Key)."""
    if x_idempotency_key and x_idempotency_key in _IDEMPOTENCY_PROJECTS:
        cached = db.get(Project, _IDEMPOTENCY_PROJECTS[x_idempotency_key])
        if cached is not None:
            return cached
    existing = db.scalar(select(Project).where(Project.slug == payload.slug))
    if existing is not None:
        raise HTTPException(status_code=409, detail="Project slug already exists.")
    project = Project(**payload.model_dump())
    db.add(project)
    db.flush()
    db.add(
        AuditEvent(
            actor="system",
            action="project.created",
            resource_type="project",
            resource_id=project.id,
        )
    )
    db.commit()
    db.refresh(project)
    if x_idempotency_key:
        _IDEMPOTENCY_PROJECTS[x_idempotency_key] = project.id
    return project


@app.get("/api/v1/projects", response_model=list[ProjectRead])
def list_projects(
    db: DbSession,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    owner_team: str | None = Query(default=None),
) -> list[Project]:
    """List registered projects with pagination and optional team filter."""
    stmt = select(Project).order_by(Project.created_at.desc())
    if owner_team:
        stmt = stmt.where(Project.owner_team == owner_team)
    return list(db.scalars(stmt.offset(offset).limit(limit)))


@app.get("/api/v1/projects/{project_id}", response_model=ProjectRead)
def get_project(project_id: str, db: DbSession) -> Project:
    """Fetch a single project by ID."""
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    return project


@app.patch("/api/v1/projects/{project_id}", response_model=ProjectRead)
def update_project(
    project_id: str,
    payload: dict[str, str | None],
    db: DbSession,
    _role: ProjectCreateRole,
) -> Project:
    """Update a project's name, slug, owner_team, or description."""
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    for field in ("name", "slug", "owner_team", "description"):
        if field in payload and payload[field] is not None:
            setattr(project, field, payload[field])
    db.add(
        AuditEvent(
            actor="system",
            action="project.updated",
            resource_type="project",
            resource_id=project.id,
        )
    )
    db.commit()
    db.refresh(project)
    return project


@app.delete("/api/v1/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    project_id: str,
    db: DbSession,
    _role: ProjectCreateRole,
) -> None:
    """Delete a project and its dependent workspace records from the registry."""
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    env_ids = list(db.scalars(select(Environment.id).where(Environment.project_id == project_id)))
    if env_ids:
        for job in list(
            db.scalars(select(ProvisioningJob).where(ProvisioningJob.environment_id.in_(env_ids)))
        ):
            db.delete(job)
    for model in (TestRun, SimulationRun, SecurityFinding, ValidationReport):
        for row in list(db.scalars(select(model).where(model.project_id == project_id))):
            db.delete(row)
    db.flush()
    for env in list(db.scalars(select(Environment).where(Environment.project_id == project_id))):
        db.delete(env)
    db.flush()
    db.delete(project)
    db.add(
        AuditEvent(
            actor="system",
            action="project.deleted",
            resource_type="project",
            resource_id=project_id,
        )
    )
    db.commit()


@app.post(
    "/api/v1/environments",
    response_model=EnvironmentRead,
    status_code=status.HTTP_201_CREATED,
)
def create_environment(
    payload: EnvironmentCreate, db: DbSession, _role: EnvCreateRole
) -> Environment:
    """Request a new isolated environment."""
    project = db.get(Project, payload.project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    env = Environment(**payload.model_dump(), state="REQUESTED")
    db.add(env)
    db.flush()
    db.add(
        AuditEvent(
            actor="system",
            action="environment.requested",
            resource_type="environment",
            resource_id=env.id,
        )
    )
    db.commit()
    db.refresh(env)
    return env


@app.get("/api/v1/environments", response_model=list[EnvironmentRead])
def list_environments(
    db: DbSession,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    project_id: str | None = Query(default=None),
    state: str | None = Query(default=None),
) -> list[Environment]:
    """List environments with pagination and optional filters."""
    stmt = select(Environment).order_by(Environment.created_at.desc())
    if project_id:
        stmt = stmt.where(Environment.project_id == project_id)
    if state:
        stmt = stmt.where(Environment.state == state)
    return list(db.scalars(stmt.offset(offset).limit(limit)))


@app.get("/api/v1/environments/{environment_id}", response_model=EnvironmentRead)
def get_environment(environment_id: str, db: DbSession) -> Environment:
    """Fetch a single environment by ID."""
    env = db.get(Environment, environment_id)
    if env is None:
        raise HTTPException(status_code=404, detail="Environment not found.")
    return env


@app.patch("/api/v1/environments/{environment_id}/state", response_model=EnvironmentRead)
def update_environment_state(
    environment_id: str,
    payload: EnvironmentStateUpdate,
    db: DbSession,
    _role: EnvDeployRole,
) -> Environment:
    """Transition an environment to a new lifecycle state."""
    env = db.get(Environment, environment_id)
    if env is None:
        raise HTTPException(status_code=404, detail="Environment not found.")
    try:
        current = EnvironmentState(env.state)
        target = EnvironmentState(payload.state)
        validate_transition(current, target)
    except (ValueError, InvalidStateTransitionError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    env.state = target.value
    db.add(
        AuditEvent(
            actor="system",
            action=f"environment.state.{target.value.lower()}",
            resource_type="environment",
            resource_id=env.id,
        )
    )
    db.commit()
    db.refresh(env)
    return env


@app.get("/api/v1/audit-events", response_model=list[AuditEventRead])
def list_audit_events(db: DbSession) -> list[AuditEvent]:
    """List recent audit events."""
    return list(db.scalars(select(AuditEvent).order_by(AuditEvent.created_at.desc())))


def _execute_worker_job(environment_id: str, job_type: str, target: str) -> None:
    """Run a worker job in the background."""
    if job_type == "testing":
        TestingRunner().run(TestJobRequest(environment_id=environment_id, suite=target))
    elif job_type == "simulation":
        SimulationRunner().run(SimulationJobRequest(environment_id=environment_id, scenario=target))
    elif job_type == "reporting":
        ReportingRunner().run(ReportJobRequest(environment_id=environment_id))


@app.post(
    "/api/v1/environments/{environment_id}/jobs",
    response_model=JobDispatchResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def dispatch_environment_job(
    environment_id: str,
    payload: JobDispatchRequest,
    background_tasks: BackgroundTasks,
    db: DbSession,
    _role: EnvDeployRole,
) -> JobDispatchResponse:
    """Queue a testing, simulation, or reporting worker job for an environment."""
    if payload.job_type not in {"testing", "simulation", "reporting"}:
        raise HTTPException(status_code=400, detail="Invalid job_type.")
    env = db.get(Environment, environment_id)
    if env is None:
        raise HTTPException(status_code=404, detail="Environment not found.")
    background_tasks.add_task(_execute_worker_job, environment_id, payload.job_type, payload.target)
    db.add(
        AuditEvent(
            actor="system",
            action=f"job.queued.{payload.job_type}",
            resource_type="environment",
            resource_id=env.id,
        )
    )
    db.commit()
    return JobDispatchResponse(
        environment_id=environment_id,
        job_type=payload.job_type,
        status="QUEUED",
    )


@app.post("/api/v1/templates", response_model=TemplateRead, status_code=status.HTTP_201_CREATED)
def create_template(
    payload: TemplateCreate, db: DbSession, _role: ProjectCreateRole
) -> ProjectTemplate:
    """Register a new project template."""
    existing = db.scalar(select(ProjectTemplate).where(ProjectTemplate.slug == payload.slug))
    if existing is not None:
        raise HTTPException(status_code=409, detail="Template slug already exists.")
    template = ProjectTemplate(
        slug=payload.slug,
        name=payload.name,
        version=payload.version,
        description=payload.description,
    )
    db.add(template)
    db.commit()
    db.refresh(template)
    return template


_DEFAULT_TEMPLATES = (
    (
        "fastapi-react-fullstack",
        "FastAPI + React Full-Stack App",
        "1.0.0",
        "Production-ready FastAPI control plane + Vite React TypeScript dashboard with RBAC, health checks, and CI.",
    ),
    (
        "multi-tenant-saas-api",
        "Multi-Tenant SaaS API",
        "1.0.0",
        "Tenant-isolated REST API with OIDC/JWT auth, audit trail, rate limiting, and Postgres/SQLite migrations.",
    ),
    (
        "nextjs-enterprise-app",
        "Next.js Enterprise Web App",
        "1.0.0",
        "App Router Next.js starter with design tokens, server actions, telemetry, and automated E2E gates.",
    ),
    (
        "python-worker-pipeline",
        "Autonomous Python Worker Pipeline",
        "1.0.0",
        "Background job runner with retry policies, structured logging, SBOM generation, and health probes.",
    ),
)


@app.get("/api/v1/templates", response_model=list[TemplateRead])
def list_templates(db: DbSession) -> list[ProjectTemplate]:
    """List all registered project templates, seeding starter templates if empty."""
    rows = list(db.scalars(select(ProjectTemplate).order_by(ProjectTemplate.created_at.desc())))
    if not rows:
        for slug, name, version, description in _DEFAULT_TEMPLATES:
            db.add(
                ProjectTemplate(
                    slug=slug,
                    name=name,
                    version=version,
                    description=description,
                )
            )
        db.commit()
        rows = list(db.scalars(select(ProjectTemplate).order_by(ProjectTemplate.created_at.desc())))
    return rows
