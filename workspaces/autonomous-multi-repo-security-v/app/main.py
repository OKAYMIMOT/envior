"""FastAPI service skeleton for autonomous-multi-repo-security-v."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from app.config import Settings, get_settings
from app.connectors import ConnectorRegistry
from app.engine import (
    AnalyzeRequest,
    AnalyzeResponse,
    DiscrepancyEngine,
    DiscrepancyListResponse,
)
from app.models import (
    HealthResponse,
    ReadyResponse,
    SeverityLevel,
    TriageAction,
    TriageStatus,
    VersionResponse,
    WiredCapabilitiesResponse,
)
from app.store import TenantStore
from app.ui import FRAME_ANCESTORS_CSP, build_ui_router


class SignalIngestRequest(BaseModel):
    """Request payload for live or synthetic fallback signal ingestion."""

    tenant_id: str = Field(..., min_length=1, max_length=128)
    source: str = Field(default="github_security", min_length=1, max_length=64)
    records: list[dict[str, Any]] = Field(default_factory=list)
    use_synthetic_fallback: bool = Field(default=True)
    actor: str = Field(default="api-ingest", min_length=1, max_length=128)


class SignalIngestResponse(BaseModel):
    """Response payload returned after normalizing and persisting ingested signals."""

    tenant_id: str
    source: str
    used_synthetic_fallback: bool
    ingested_count: int
    signals: list[dict[str, Any]]


class TriageActionRequest(BaseModel):
    """Request payload for applying a one-click triage action to a discrepancy."""

    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    action_type: str = Field(default="acknowledge", min_length=1, max_length=64)
    status: TriageStatus = Field(default=TriageStatus.TRIAGED)
    actor: str = Field(default="workbench-operator", min_length=1, max_length=128)
    rationale: str = Field(default="", max_length=2048)


class TriageActionResponse(BaseModel):
    """Response payload returned after applying a triage action."""

    tenant_id: str
    discrepancy_id: str
    status: TriageStatus
    action: TriageAction


def create_app(
    settings: Settings | None = None,
    store: TenantStore | None = None,
    connector_registry: ConnectorRegistry | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application."""
    cfg = settings or get_settings()
    tenant_store = store or TenantStore(":memory:")
    registry = connector_registry or ConnectorRegistry()
    engine = DiscrepancyEngine(tenant_store)

    application = FastAPI(
        title=cfg.service_name,
        version=cfg.version,
        docs_url="/docs",
        openapi_url="/openapi.json",
    )
    application.state.store = tenant_store
    application.state.connector_registry = registry
    application.state.engine = engine

    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
        allow_private_network=True,
    )

    @application.middleware("http")
    async def embed_and_pna_headers(request: Request, call_next: Any) -> Response:
        response: Response = await call_next(request)
        response.headers.setdefault("Access-Control-Allow-Private-Network", "true")
        if request.url.path in {"/", "/ui"}:
            response.headers["Content-Security-Policy"] = FRAME_ANCESTORS_CSP
        return response

    application.include_router(build_ui_router(cfg))

    @application.get("/health", response_model=HealthResponse, tags=["system"])
    def health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            service=cfg.service_slug,
            timestamp=datetime.now(UTC),
        )

    @application.get("/ready", response_model=ReadyResponse, tags=["system"])
    def ready() -> ReadyResponse:
        return ReadyResponse(
            ready=True,
            service=cfg.service_slug,
            checks={
                "config": "ok",
                "models": "ok",
                "capabilities": "wired",
                "store": "ok",
                "connectors": "ok",
            },
        )

    @application.get("/version", response_model=VersionResponse, tags=["system"])
    def version() -> VersionResponse:
        return VersionResponse(
            service=cfg.service_slug,
            version=cfg.version,
            environment=cfg.environment,
        )

    @application.get(
        "/api/v1/capabilities/wired",
        response_model=WiredCapabilitiesResponse,
        tags=["capabilities"],
    )
    def wired_capabilities() -> WiredCapabilitiesResponse:
        caps = list(cfg.wired_capabilities)
        return WiredCapabilitiesResponse(
            service=cfg.service_slug,
            maturity="L3",
            count=len(caps),
            capabilities=caps,
        )

    @application.get("/api/v1/connectors", tags=["ingestion"])
    def list_connectors() -> dict[str, Any]:
        sources = registry.list_sources()
        return {"count": len(sources), "connectors": sources}

    @application.post(
        "/api/v1/signals/ingest",
        response_model=SignalIngestResponse,
        tags=["ingestion"],
    )
    def ingest_signals(req: SignalIngestRequest) -> SignalIngestResponse:
        stored, used_fallback = registry.ingest_batch(
            store=tenant_store,
            tenant_id=req.tenant_id,
            source=req.source,
            records=req.records,
            use_synthetic_fallback=req.use_synthetic_fallback,
            actor=req.actor,
        )
        return SignalIngestResponse(
            tenant_id=req.tenant_id,
            source=req.source,
            used_synthetic_fallback=used_fallback,
            ingested_count=len(stored),
            signals=stored,
        )

    @application.get("/api/v1/signals", tags=["ingestion"])
    def list_signals(
        tenant_id: str = Query(..., min_length=1, max_length=128),
        limit: int = Query(default=100, ge=1, le=1000),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        items = tenant_store.list_signals(tenant_id=tenant_id, limit=limit, offset=offset)
        return {"tenant_id": tenant_id, "count": len(items), "signals": items}

    @application.post(
        "/api/v1/discrepancies/analyze",
        response_model=AnalyzeResponse,
        tags=["discrepancies"],
    )
    def analyze_discrepancies(request: AnalyzeRequest) -> AnalyzeResponse:
        return engine.analyze(
            tenant_id=request.tenant_id,
            signals=request.signals,
            auto_triage=request.auto_triage,
            actor=request.actor,
        )

    @application.get(
        "/api/v1/discrepancies",
        response_model=DiscrepancyListResponse,
        tags=["discrepancies"],
    )
    def list_discrepancies(
        tenant_id: str = Query(default="default", min_length=1, max_length=128),
        severity: SeverityLevel | None = Query(default=None),
        category: str | None = Query(default=None),
        status: TriageStatus | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ) -> DiscrepancyListResponse:
        items = engine.list_discrepancies(
            tenant_id=tenant_id,
            severity=severity,
            category=category,
            status=status,
            limit=limit,
            offset=offset,
        )
        return DiscrepancyListResponse(
            tenant_id=tenant_id,
            count=len(items),
            discrepancies=items,
        )

    @application.post(
        "/api/v1/discrepancies/{discrepancy_id}/triage",
        response_model=TriageActionResponse,
        tags=["discrepancies"],
    )
    def triage_discrepancy(
        discrepancy_id: str,
        request: TriageActionRequest,
    ) -> TriageActionResponse:
        updated = tenant_store.update_record(
            tenant_id=request.tenant_id,
            collection="discrepancies",
            record_id=discrepancy_id,
            patch={"status": request.status.value},
            actor=request.actor,
        )
        if updated is None:
            raise HTTPException(
                status_code=404,
                detail=f"Discrepancy '{discrepancy_id}' not found for tenant '{request.tenant_id}'",
            )
        action = TriageAction(
            tenant_id=request.tenant_id,
            discrepancy_id=discrepancy_id,
            action_type=request.action_type,
            actor=request.actor,
            rationale=request.rationale,
            status=request.status,
        )
        tenant_store.save_triage_action(
            tenant_id=request.tenant_id,
            triage_action=action,
            actor=request.actor,
        )
        return TriageActionResponse(
            tenant_id=request.tenant_id,
            discrepancy_id=discrepancy_id,
            status=request.status,
            action=action,
        )

    return application


app = create_app()
