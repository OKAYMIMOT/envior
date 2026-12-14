"""FastAPI application factory for the DscvrySrch service (PR 1.1)."""

from __future__ import annotations

import json
import os
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import APIRouter, FastAPI, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

from packages.dscvrysrch.artifacts import ArtifactStore
from packages.dscvrysrch.auth import IdentityTenancyStore
from packages.dscvrysrch.auth_guard import (
    DiscoveryTokenRegistry,
    build_auth_guard_middleware,
)
from packages.dscvrysrch.config import DscvrySrchSettings, get_settings
from packages.dscvrysrch.data_quality import DataQualityStore
from packages.dscvrysrch.document_index import DocumentIndexStore
from packages.dscvrysrch.errors import register_exception_handlers
from packages.dscvrysrch.evidence_ledger import EvidenceLedgerStore
from packages.dscvrysrch.experiments import ExperimentRegistryStore
from packages.dscvrysrch.factory_research import run_deep_factory_research
from packages.dscvrysrch.knowledge_graph import KnowledgeGraphStore
from packages.dscvrysrch.measurements import MeasurementStore
from packages.dscvrysrch.observability import configure_logging, tracing_middleware
from packages.dscvrysrch.persistence import DiscoveryStatePersistence
from packages.dscvrysrch.registries import ProblemQuestionHypothesisStore
from packages.dscvrysrch.research_memory import ResearchMemoryStore
from packages.dscvrysrch.routes_artifacts import build_artifact_router
from packages.dscvrysrch.routes_documents import build_document_router
from packages.dscvrysrch.routes_evidence import build_evidence_router
from packages.dscvrysrch.routes_experiments import build_experiments_router
from packages.dscvrysrch.routes_knowledge_graph import build_knowledge_graph_router
from packages.dscvrysrch.routes_measurements import build_measurements_router
from packages.dscvrysrch.routes_ops import build_ops_router
from packages.dscvrysrch.routes_quality import build_quality_router
from packages.dscvrysrch.routes_registries import build_registries_router
from packages.dscvrysrch.routes_research_memory import build_research_memory_router
from packages.dscvrysrch.routes_schemas import build_schema_router
from packages.dscvrysrch.routes_sources import build_source_router
from packages.dscvrysrch.routes_tenancy import build_tenancy_router
from packages.dscvrysrch.routes_workspace import build_workspace_router
from packages.dscvrysrch.schema_registry import SchemaRegistry
from packages.dscvrysrch.security_ops import (
    AuditLogStore,
    BackupManager,
    QuotaManager,
    RateLimiter,
    SecurityHeadersMiddleware,
    TelemetryCollector,
)
from packages.dscvrysrch.sources import SourceRegistry
from packages.dscvrysrch.ui import render_dscvrysrch_ui
from packages.dscvrysrch.workspace import WorkspaceService

ReadinessCheck = Callable[[], tuple[bool, str]]


class HealthResponse(BaseModel):
    status: str
    service: str
    version: str
    schema_version: str
    environment: str
    uptime_seconds: float


class ReadinessResponse(BaseModel):
    status: str
    service: str
    checks: dict[str, str]


class VersionResponse(BaseModel):
    service: str
    version: str
    api_version: str
    schema_version: str
    environment: str
    envior_control_plane_url: str


class FactoryResearchRequest(BaseModel):
    focus_area: str = "resource recovery, workflow efficiency, and ecosystem bottlenecks"


class FactoryLaunchRequest(BaseModel):
    project_slug: str = "discovered-solution"
    roadmap_md: str
    prs_md: str
    auto_start: bool = True


def create_app(
    settings: DscvrySrchSettings | None = None,
    readiness_checks: dict[str, ReadinessCheck] | None = None,
    tenancy_store: IdentityTenancyStore | None = None,
    schema_registry: SchemaRegistry | None = None,
    source_registry: SourceRegistry | None = None,
    artifact_store: ArtifactStore | None = None,
    data_quality_store: DataQualityStore | None = None,
    evidence_ledger_store: EvidenceLedgerStore | None = None,
    document_index_store: DocumentIndexStore | None = None,
    knowledge_graph_store: KnowledgeGraphStore | None = None,
    registries_store: ProblemQuestionHypothesisStore | None = None,
    experiment_store: ExperimentRegistryStore | None = None,
    measurement_store: MeasurementStore | None = None,
    research_memory_store: ResearchMemoryStore | None = None,
    state_db_path: str | Path | None = None,
    require_auth: bool | None = None,
    token_registry: DiscoveryTokenRegistry | None = None,
) -> FastAPI:
    """Create and configure the DscvrySrch FastAPI service."""
    cfg = settings or get_settings()
    configure_logging(cfg.log_level)
    started_at = time.monotonic()

    resolved_db = state_db_path or os.environ.get("ENVIOR_DISCOVERY_STATE_DB_PATH")
    persistence = (
        DiscoveryStatePersistence(resolved_db)
        if resolved_db and str(resolved_db).strip() not in {"", ":memory:"}
        else None
    )

    def _resolve_store(attr: str, explicit: Any, factory: Callable[[], Any]) -> Any:
        if explicit is not None:
            return explicit
        instance = factory()
        if persistence is not None:
            persistence.restore_into(attr, instance)
        return instance

    checks: dict[str, ReadinessCheck] = {
        "config": lambda: (True, "ok"),
        "contracts": lambda: (bool(cfg.schema_version), "ok"),
    }
    if readiness_checks:
        checks.update(readiness_checks)

    service = FastAPI(
        title="ENVIOR DscvrySrch",
        version=cfg.service_version,
        description="Discovery Network core service boundary (PR 1.1).",
    )
    service.state.settings = cfg
    service.state.readiness_checks = checks
    service.state.persistence = persistence
    service.state.tenancy_store = _resolve_store(
        "tenancy_store", tenancy_store, IdentityTenancyStore
    )
    registry = _resolve_store("schema_registry", schema_registry, SchemaRegistry)
    service.state.schema_registry = registry
    src_registry = _resolve_store("source_registry", source_registry, SourceRegistry)
    service.state.source_registry = src_registry
    art_store = _resolve_store("artifact_store", artifact_store, ArtifactStore)
    service.state.artifact_store = art_store
    service.state.data_quality_store = _resolve_store(
        "data_quality_store", data_quality_store, DataQualityStore
    )
    ev_store = _resolve_store("evidence_ledger_store", evidence_ledger_store, EvidenceLedgerStore)
    service.state.evidence_ledger_store = ev_store
    doc_store = _resolve_store("document_index_store", document_index_store, DocumentIndexStore)
    service.state.document_index_store = doc_store
    kg_store = _resolve_store("knowledge_graph_store", knowledge_graph_store, KnowledgeGraphStore)
    service.state.knowledge_graph_store = kg_store

    if cfg.tracing_enabled:
        service.middleware("http")(tracing_middleware)

    register_exception_handlers(service)

    router = APIRouter(tags=["system"])

    @router.get("/", response_class=HTMLResponse, include_in_schema=False)
    @router.get("/ui", response_class=HTMLResponse, include_in_schema=False)
    def main_ui() -> HTMLResponse:
        return HTMLResponse(content=render_dscvrysrch_ui(cfg))

    @router.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            service=cfg.service_name,
            version=cfg.service_version,
            schema_version=cfg.schema_version,
            environment=cfg.environment,
            uptime_seconds=round(time.monotonic() - started_at, 3),
        )

    @router.get("/ready", response_model=ReadinessResponse)
    def ready() -> JSONResponse:
        results: dict[str, str] = {}
        all_ready = True
        for name, check_fn in checks.items():
            try:
                ok, detail = check_fn()
            except Exception as exc:  # pragma: no cover - defensive guard
                ok, detail = False, f"error: {exc}"
            results[name] = detail
            if not ok:
                all_ready = False

        payload = ReadinessResponse(
            status="ready" if all_ready else "not_ready",
            service=cfg.service_name,
            checks=results,
        )
        return JSONResponse(
            status_code=status.HTTP_200_OK if all_ready else status.HTTP_503_SERVICE_UNAVAILABLE,
            content=payload.model_dump(mode="json"),
        )

    @router.get("/version", response_model=VersionResponse)
    def version() -> VersionResponse:
        return VersionResponse(
            service=cfg.service_name,
            version=cfg.service_version,
            api_version=cfg.api_version,
            schema_version=cfg.schema_version,
            environment=cfg.environment,
            envior_control_plane_url=cfg.envior_control_plane_url,
        )

    @router.get("/capabilities/wired")
    def wired_capabilities() -> dict[str, Any]:
        return {
            "service": cfg.service_name,
            "version": cfg.service_version,
            "capabilities": [
                "tenancy",
                "schema_registry",
                "sources",
                "artifacts",
                "data_quality",
                "evidence_ledger",
                "document_index",
                "knowledge_graph",
                "problem_question_hypothesis_registries",
                "experiments",
                "measurements",
                "research_memory",
                "workspace_views",
                "ops_security_telemetry",
            ],
        }

    @router.post("/factory/research")
    def factory_research(payload: FactoryResearchRequest) -> dict[str, Any]:
        """Run live multi-source DscvrySrch research (GitHub, arXiv, HN, ENVIOR L3 Catalog)."""
        inv = workspace_svc.get_investigation_view()
        rev = workspace_svc.get_review_view()
        return run_deep_factory_research(
            focus_area=payload.focus_area,
            existing_investigations=len(inv.get("problems", [])) if isinstance(inv, dict) else 0,
            pending_reviews=len(rev.get("items", [])) if isinstance(rev, dict) else 0,
        )

    def _resolve_project_inbox_dir() -> Path:
        """Resolve the authoritative project-inbox directory consistently."""
        override = os.environ.get("ENVIOR_PROJECT_INBOX_DIR")
        if override and override.strip():
            return Path(override).expanduser().resolve()
        return Path(__file__).resolve().parents[2] / "project-inbox"

    @router.post("/factory/launch-envior")
    def factory_launch_envior(payload: FactoryLaunchRequest) -> dict[str, Any]:
        """Write roadmap.md and prs.md into ENVIOR project-inbox and optionally trigger autonomous build."""
        inbox_root = _resolve_project_inbox_dir()
        roadmap_dir = inbox_root / "roadmap"
        prs_dir = inbox_root / "prs"
        roadmap_dir.mkdir(parents=True, exist_ok=True)
        prs_dir.mkdir(parents=True, exist_ok=True)

        safe_slug = (
            "".join(c if c.isalnum() or c in "-_" else "_" for c in payload.project_slug).strip(
                "_-"
            )
            or "project"
        )
        roadmap_path = roadmap_dir / f"{safe_slug}_roadmap.md"
        prs_path = prs_dir / f"{safe_slug}_prs.md"
        roadmap_path.write_text(payload.roadmap_md, encoding="utf-8")
        prs_path.write_text(payload.prs_md, encoding="utf-8")

        runner_response: dict[str, Any] = {"triggered": False}
        if payload.auto_start:
            try:
                req = urllib.request.Request("http://127.0.0.1:8787/inbox/go", method="POST")
                with urllib.request.urlopen(req, timeout=8) as resp:
                    runner_response = {
                        "triggered": True,
                        "bridge_status": resp.status,
                        "body": resp.read().decode("utf-8"),
                    }
            except Exception as exc:
                runner_response = {"triggered": False, "error": str(exc)}

        return {
            "status": "queued",
            "roadmap_file": str(roadmap_path),
            "prs_file": str(prs_path),
            "runner": runner_response,
        }

    @router.post("/factory/autonomous")
    def factory_autonomous(payload: FactoryResearchRequest) -> dict[str, Any]:
        """End-to-end autonomous pipeline: Discover -> Brainstorm 3 iterations -> Draft roadmap.md & prs.md -> Launch ENVIOR."""
        research = factory_research(payload)
        roadmap_md = str(research["draft_roadmap_md"])
        prs_md = str(research["draft_prs_md"])
        brainstorm_source = "dscvrysrch-planner"

        # Use local Ollama Orchestrator (qwen2.5:14b, fallback to qwen2.5-coder:7b) for $0 autonomous brainstorming
        orchestrator_model = os.environ.get("ENVIOR_ORCHESTRATOR_MODEL", "qwen2.5:14b")
        for candidate_model in (orchestrator_model, "qwen2.5-coder:7b"):
            try:
                ollama_req = urllib.request.Request(
                    "http://127.0.0.1:11434/api/generate",
                    data=json.dumps(
                        {
                            "model": candidate_model,
                            "prompt": (
                                f"{research['chatgpt_prompt']}\n\n"
                                "Return ONLY valid JSON with keys 'roadmap_md' and 'prs_md'. "
                                "Make both documents maximally detailed, exhaustive, and implementation-ready with zero placeholders."
                            ),
                            "stream": False,
                            "format": "json",
                            "options": {"num_predict": 8192, "temperature": 0.25},
                        }
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(ollama_req, timeout=120) as resp:
                    raw = json.loads(resp.read().decode("utf-8")).get("response", "")
                    parsed = json.loads(raw) if raw.strip().startswith("{") else {}
                    if (
                        parsed.get("roadmap_md")
                        and parsed.get("prs_md")
                        and "### PR " in str(parsed.get("prs_md"))
                    ):
                        roadmap_md = str(parsed["roadmap_md"])
                        prs_md = str(parsed["prs_md"])
                        brainstorm_source = f"ollama:{candidate_model}"
                        break
            except Exception:
                continue

        launch = factory_launch_envior(
            FactoryLaunchRequest(
                project_slug=str(research["suggested_slug"]),
                roadmap_md=roadmap_md,
                prs_md=prs_md,
                auto_start=True,
            )
        )
        return {
            **research,
            "brainstorm_source": brainstorm_source,
            "draft_roadmap_md": roadmap_md,
            "draft_prs_md": prs_md,
            "launch": launch,
        }

    service.include_router(router)
    service.include_router(router, prefix=f"/api/{cfg.api_version}")
    tenancy_router = build_tenancy_router()
    service.include_router(tenancy_router, prefix=f"/api/{cfg.api_version}")
    service.include_router(build_schema_router(registry))
    service.include_router(build_source_router(src_registry))
    service.include_router(build_artifact_router(art_store))
    service.include_router(build_quality_router())
    service.include_router(build_evidence_router())
    service.include_router(build_document_router(doc_store))
    service.include_router(build_knowledge_graph_router(kg_store))
    reg_store = _resolve_store("registries_store", registries_store, ProblemQuestionHypothesisStore)
    service.state.registries_store = reg_store
    service.include_router(build_registries_router(reg_store))
    exp_store = _resolve_store("experiment_store", experiment_store, ExperimentRegistryStore)
    service.state.experiment_store = exp_store
    service.include_router(build_experiments_router(exp_store))

    meas_store = _resolve_store("measurement_store", measurement_store, MeasurementStore)
    service.state.measurement_store = meas_store
    service.include_router(build_measurements_router(meas_store))

    mem_store = _resolve_store("research_memory_store", research_memory_store, ResearchMemoryStore)
    service.state.research_memory_store = mem_store
    service.include_router(build_research_memory_router(mem_store))

    workspace_svc = WorkspaceService(
        source_registry=src_registry,
        evidence_ledger_store=ev_store,
        registries_store=reg_store,
        experiment_store=exp_store,
    )
    service.state.workspace_service = workspace_svc
    service.include_router(build_workspace_router(workspace_svc), prefix=f"/api/{cfg.api_version}")

    audit_store = AuditLogStore()
    quota_manager = QuotaManager()
    backup_manager = BackupManager()
    telemetry_collector = TelemetryCollector()
    rate_limiter = RateLimiter()
    service.state.audit_store = audit_store
    service.state.quota_manager = quota_manager
    service.state.backup_manager = backup_manager
    service.state.telemetry_collector = telemetry_collector
    service.state.rate_limiter = rate_limiter
    service.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    service.add_middleware(SecurityHeadersMiddleware)
    auth_enabled = (
        require_auth
        if require_auth is not None
        else os.environ.get("ENVIOR_DISCOVERY_REQUIRE_AUTH", "0") == "1"
    )
    tok_registry = token_registry or DiscoveryTokenRegistry()
    service.state.token_registry = tok_registry
    if auth_enabled:
        service.middleware("http")(
            build_auth_guard_middleware(
                token_registry=tok_registry,
                audit_store=audit_store,
                rate_limiter=rate_limiter,
            )
        )
    if persistence is not None:

        @service.middleware("http")
        async def _persist_on_mutation(request: Any, call_next: Any) -> Any:
            response = await call_next(request)
            if request.method in {"POST", "PUT", "PATCH", "DELETE"} and response.status_code < 500:
                try:
                    persistence.save_all(service.state)
                except Exception:
                    return JSONResponse(
                        status_code=500,
                        content={"detail": "Persistence failure; mutation not durably committed"},
                    )
            return response

    service.include_router(
        build_ops_router(
            audit_store=audit_store,
            quota_manager=quota_manager,
            backup_manager=backup_manager,
            telemetry=telemetry_collector,
        )
    )

    @service.get(f"/api/{cfg.api_version}/discovery/loop/status")
    def discovery_loop_status() -> dict[str, Any]:
        """Return the latest status of the continuous discovery Q&A loop."""
        status_path = _resolve_project_inbox_dir() / "discovery_loop_status.json"
        if status_path.exists():
            try:
                data: dict[str, Any] = json.loads(status_path.read_text(encoding="utf-8"))
                return data
            except (OSError, json.JSONDecodeError):
                pass
        return {
            "running": False,
            "started_at": None,
            "last_run_at": None,
            "iterations": 0,
            "questions_found": 0,
            "answers_verified": 0,
            "prs_generated": 0,
            "last_error": None,
        }

    return service


app = create_app()


def get_app_metadata() -> dict[str, Any]:
    """Return lightweight metadata for service discovery and diagnostics."""
    cfg: DscvrySrchSettings = app.state.settings
    return {
        "service": cfg.service_name,
        "version": cfg.service_version,
        "api_version": cfg.api_version,
        "schema_version": cfg.schema_version,
    }
