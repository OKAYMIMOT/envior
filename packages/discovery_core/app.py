"""FastAPI application factory for the Discovery Core service (PR 1.1)."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, FastAPI, status
from fastapi.responses import JSONResponse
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
