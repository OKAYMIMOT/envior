"""FastAPI application factory for the Discovery Core service (PR 1.1)."""

from __future__ import annotations

import json
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import APIRouter, FastAPI, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

from packages.discovery_core.artifacts import ArtifactStore
from packages.discovery_core.auth import IdentityTenancyStore
from packages.discovery_core.config import DiscoveryCoreSettings, get_settings
from packages.discovery_core.data_quality import DataQualityStore
from packages.discovery_core.document_index import DocumentIndexStore
from packages.discovery_core.errors import register_exception_handlers
from packages.discovery_core.evidence_ledger import EvidenceLedgerStore
from packages.discovery_core.experiments import ExperimentRegistryStore
from packages.discovery_core.knowledge_graph import KnowledgeGraphStore
from packages.discovery_core.measurements import MeasurementStore
from packages.discovery_core.observability import configure_logging, tracing_middleware
from packages.discovery_core.registries import ProblemQuestionHypothesisStore
from packages.discovery_core.research_memory import ResearchMemoryStore
from packages.discovery_core.routes_artifacts import build_artifact_router
from packages.discovery_core.routes_documents import build_document_router
from packages.discovery_core.routes_evidence import build_evidence_router
from packages.discovery_core.routes_experiments import build_experiments_router
from packages.discovery_core.routes_knowledge_graph import build_knowledge_graph_router
from packages.discovery_core.routes_measurements import build_measurements_router
from packages.discovery_core.routes_ops import build_ops_router
from packages.discovery_core.routes_quality import build_quality_router
from packages.discovery_core.routes_registries import build_registries_router
from packages.discovery_core.routes_research_memory import build_research_memory_router
from packages.discovery_core.routes_schemas import build_schema_router
from packages.discovery_core.routes_sources import build_source_router
from packages.discovery_core.routes_tenancy import build_tenancy_router
from packages.discovery_core.routes_workspace import build_workspace_router
from packages.discovery_core.schema_registry import SchemaRegistry
from packages.discovery_core.security_ops import (
    AuditLogStore,
    BackupManager,
    QuotaManager,
    RateLimiter,
    SecurityHeadersMiddleware,
    TelemetryCollector,
)
from packages.discovery_core.sources import SourceRegistry
from packages.discovery_core.ui import render_discovery_core_ui
from packages.discovery_core.workspace import WorkspaceService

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
    settings: DiscoveryCoreSettings | None = None,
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
) -> FastAPI:
    """Create and configure the Discovery Core FastAPI service."""
    cfg = settings or get_settings()
    configure_logging(cfg.log_level)
    started_at = time.monotonic()

    checks: dict[str, ReadinessCheck] = {
        "config": lambda: (True, "ok"),
        "contracts": lambda: (bool(cfg.schema_version), "ok"),
    }
    if readiness_checks:
        checks.update(readiness_checks)

    service = FastAPI(
        title="ENVIOR Discovery Core",
        version=cfg.service_version,
        description="Discovery Network core service boundary (PR 1.1).",
    )
    service.state.settings = cfg
    service.state.readiness_checks = checks
    service.state.tenancy_store = tenancy_store or IdentityTenancyStore()
    registry = schema_registry or SchemaRegistry()
    service.state.schema_registry = registry
    src_registry = source_registry or SourceRegistry()
    service.state.source_registry = src_registry
    art_store = artifact_store or ArtifactStore()
    service.state.artifact_store = art_store
    service.state.data_quality_store = data_quality_store or DataQualityStore()
    service.state.evidence_ledger_store = evidence_ledger_store or EvidenceLedgerStore()
    doc_store = document_index_store or DocumentIndexStore()
    service.state.document_index_store = doc_store
    kg_store = knowledge_graph_store or KnowledgeGraphStore()
    service.state.knowledge_graph_store = kg_store

    if cfg.tracing_enabled:
        service.middleware("http")(tracing_middleware)

    register_exception_handlers(service)

    router = APIRouter(tags=["system"])

    @router.get("/", response_class=HTMLResponse, include_in_schema=False)
    @router.get("/ui", response_class=HTMLResponse, include_in_schema=False)
    def main_ui() -> HTMLResponse:
        return HTMLResponse(content=render_discovery_core_ui(cfg))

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
        """Run Discovery Core ecosystem across a simple prompt/industry/sub-industry."""
        focus = payload.focus_area.strip() or "resource recovery"
        inv = workspace_svc.get_investigation_view()
        rev = workspace_svc.get_review_view()
        unsolved_questions = [
            f"Why do critical handoffs and data flows in {focus} still fail silently or require manual intervention?",
            f"Where are the biggest measurable discrepancies between intended standards and real-world outcomes in {focus}?",
            f"What lightweight, verifiable software system could immediately remove the #1 bottleneck in {focus}?",
        ]
        discrepancies = [
            {
                "id": "DISC-01",
                "system": "FRONTIER + GHOST",
                "category": "discrepancy",
                "title": f"Intended vs. observed workflow gap in {focus}: high manual rework & delayed visibility",
            },
            {
                "id": "DISC-02",
                "system": "EVIDENCE + HUMANITY ATLAS",
                "category": "unmet_need",
                "title": f"Unmatched supply/demand and fragmented public/operational records across {focus}",
            },
            {
                "id": "DISC-03",
                "system": "PATTERN + AFTERMATH",
                "category": "system_help_needed",
                "title": f"Lack of automated verification, simulation, and early-warning feedback loops in {focus}",
            },
        ]
        target_opportunity = (
            f"Build an automated discrepancy-detection, triage, and resolution platform for {focus} "
            "that closes the gap between real-world operational signals and verified action."
        )
        chatgpt_prompt = (
            f"You are an expert product strategist and systems architect working with ENVIOR Discovery Core.\n\n"
            f"Industry / Prompt: {focus}\n\n"
            f"Target Opportunity Identified:\n- {target_opportunity}\n\n"
            f"Unsolved Questions:\n"
            + "\n".join(f"- {q}" for q in unsolved_questions)
            + "\n\nDiscrepancies & Systems Needing Help:\n"
            + "\n".join(f"- [{d['id']} | {d['system']}] {d['title']}" for d in discrepancies)
            + "\n\nTASK:\n"
            "1. First, brainstorm 3 distinct iterations/approaches to solve this (compare feasibility, impact, and simplicity).\n"
            "2. Select the strongest iteration and refine it.\n"
            "3. Output TWO ready-to-build markdown files for ENVIOR:\n"
            "   - `roadmap.md`: clear project roadmap, architecture, and acceptance criteria.\n"
            "   - `prs.md`: dependency-ordered PR list using exact headings `### PR 1.1 — <Title>`, `### PR 1.2 — <Title>`, etc."
        )
        slug = "".join(c if c.isalnum() else "-" for c in focus.lower()).strip("-")[:32] or "discovered-solution"
        draft_roadmap = (
            f"# {focus.title()} — Autonomous Solution Roadmap\n\n"
            f"## Opportunity\n{target_opportunity}\n\n"
            "## Discrepancies Addressed\n"
            + "\n".join(f"- **{d['id']}** ({d['system']}): {d['title']}" for d in discrepancies)
            + "\n\n## Acceptance Criteria\n- 100% pytest pass rate\n- ENVIOR POC Lab APPROVED verdict\n"
        )
        draft_prs = (
            f"# {focus.title()} — PR Execution Plan\n\n"
            f"### PR 1.1 — Core domain model and API contract for {focus}\n"
            "- Define Pydantic models, validation rules, and FastAPI endpoints with unit tests.\n\n"
            f"### PR 1.2 — Discrepancy detector and workflow triage engine for {focus}\n"
            "- Implement automated detection of discrepancies, bottlenecks, and remediation actions.\n\n"
            f"### PR 1.3 — Interactive user interface and end-to-end verification for {focus}\n"
            "- Expose embeddable UI, health/readiness endpoints, and full integration tests.\n"
        )
        return {
            "focus_area": focus,
            "target_opportunity": target_opportunity,
            "unsolved_questions": unsolved_questions,
            "discovered_problems": discrepancies,
            "workspace_snapshot": {
                "existing_investigations": len(inv.get("problems", [])) if isinstance(inv, dict) else 0,
                "pending_reviews": len(rev.get("items", [])) if isinstance(rev, dict) else 0,
            },
            "suggested_slug": slug,
            "chatgpt_prompt": chatgpt_prompt,
            "draft_roadmap_md": draft_roadmap,
            "draft_prs_md": draft_prs,
        }

    @router.post("/factory/launch-envior")
    def factory_launch_envior(payload: FactoryLaunchRequest) -> dict[str, Any]:
        """Write roadmap.md and prs.md into ENVIOR project-inbox and optionally trigger autonomous build."""
        inbox_root = Path(r"C:\Users\miles\ENVIOR\project-inbox")
        roadmap_dir = inbox_root / "roadmap"
        prs_dir = inbox_root / "prs"
        roadmap_dir.mkdir(parents=True, exist_ok=True)
        prs_dir.mkdir(parents=True, exist_ok=True)

        safe_slug = "".join(c if c.isalnum() or c in "-_" else "_" for c in payload.project_slug).strip("_-") or "project"
        roadmap_path = roadmap_dir / f"{safe_slug}_roadmap.md"
        prs_path = prs_dir / f"{safe_slug}_prs.md"
        roadmap_path.write_text(payload.roadmap_md, encoding="utf-8")
        prs_path.write_text(payload.prs_md, encoding="utf-8")

        runner_response: dict[str, Any] = {"triggered": False}
        if payload.auto_start:
            try:
                req = urllib.request.Request("http://127.0.0.1:8787/inbox/go", method="POST")
                with urllib.request.urlopen(req, timeout=8) as resp:
                    runner_response = {"triggered": True, "bridge_status": resp.status, "body": resp.read().decode("utf-8")}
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
        brainstorm_source = "discovery-core-planner"

        # Try local Ollama (qwen2.5-coder:7b) for $0 autonomous brainstorming of roadmap + PRs
        try:
            ollama_req = urllib.request.Request(
                "http://127.0.0.1:11434/api/generate",
                data=json.dumps({
                    "model": "qwen2.5-coder:7b",
                    "prompt": (
                        f"{research['chatgpt_prompt']}\n\n"
                        "Return ONLY valid JSON with keys 'roadmap_md' and 'prs_md'."
                    ),
                    "stream": False,
                    "format": "json",
                }).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(ollama_req, timeout=45) as resp:
                raw = json.loads(resp.read().decode("utf-8")).get("response", "")
                parsed = json.loads(raw) if raw.strip().startswith("{") else {}
                if parsed.get("roadmap_md") and parsed.get("prs_md") and "### PR " in str(parsed.get("prs_md")):
                    roadmap_md = str(parsed["roadmap_md"])
                    prs_md = str(parsed["prs_md"])
                    brainstorm_source = "ollama:qwen2.5-coder:7b"
        except Exception:
            pass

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
    reg_store = registries_store or ProblemQuestionHypothesisStore()
    service.include_router(build_registries_router(reg_store))
    exp_store = experiment_store or ExperimentRegistryStore()
    service.include_router(build_experiments_router(exp_store))

    meas_store = measurement_store or MeasurementStore()
    service.state.measurement_store = meas_store
    service.include_router(build_measurements_router(meas_store))

    mem_store = research_memory_store or ResearchMemoryStore()
    service.state.research_memory_store = mem_store
    service.include_router(build_research_memory_router(mem_store))

    ev_store = evidence_ledger_store or EvidenceLedgerStore()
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
    service.include_router(
        build_ops_router(
            audit_store=audit_store,
            quota_manager=quota_manager,
            backup_manager=backup_manager,
            telemetry=telemetry_collector,
        )
    )

    return service


app = create_app()


def get_app_metadata() -> dict[str, Any]:
    """Return lightweight metadata for service discovery and diagnostics."""
    cfg: DiscoveryCoreSettings = app.state.settings
    return {
        "service": cfg.service_name,
        "version": cfg.service_version,
        "api_version": cfg.api_version,
        "schema_version": cfg.schema_version,
    }
