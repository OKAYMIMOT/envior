"""FastAPI service skeleton for autonomous-supply-chain-disrupti."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from app.config import Settings, get_settings
from app.connectors import build_default_registry
from app.engine import DiscrepancyEngine
from app.models import (
    ConnectorInfo,
    ConnectorListResponse,
    Discrepancy,
    DiscrepancyStatus,
    HealthResponse,
    ReadyResponse,
    SeverityLevel,
    Signal,
    SignalIngestRequest,
    SignalIngestResponse,
    SignalListResponse,
    TriageAction,
    TriageActionType,
    VersionResponse,
    WiredCapabilitiesResponse,
    WiredCapabilityItem,
)
from app.security import (
    SlidingWindowRateLimiter,
    attach_security_middleware,
    build_ops_router,
)
from app.store import TenantStore
from app.ui import build_ui_router


class AnalyzeDiscrepanciesRequest(BaseModel):
    tenant_id: str = Field(..., min_length=1, max_length=128)
    signals: list[Signal] | None = None
    signal_ids: list[str] | None = None
    vendor_id: str | None = None
    auto_triage: bool = False
    persist: bool = True
    actor: str = Field(default="discrepancy-engine", min_length=1, max_length=128)


class AnalyzeDiscrepanciesResponse(BaseModel):
    tenant_id: str
    signals_analyzed: int
    discrepancies_detected: int
    discrepancies: list[Discrepancy]
    triage_actions: list[TriageAction]


class DiscrepancyListResponse(BaseModel):
    tenant_id: str
    count: int
    discrepancies: list[Discrepancy]


class TriageDiscrepancyRequest(BaseModel):
    tenant_id: str = Field(..., min_length=1, max_length=128)
    action_type: TriageActionType
    actor: str = Field(default="operator", min_length=1, max_length=128)
    rationale: str = Field(..., min_length=1, max_length=2000)
    parameters: dict[str, Any] = Field(default_factory=dict)


def create_app(
    settings: Settings | None = None,
    store: TenantStore | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application."""
    cfg = settings or get_settings()

    application = FastAPI(
        title=cfg.service_title,
        version=cfg.version,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def add_private_network_header(request: Request, call_next: Any) -> Response:
        response: Response = await call_next(request)
        response.headers.setdefault("Access-Control-Allow-Private-Network", "true")
        return response

    tenant_store = store or TenantStore(db_path=cfg.db_path)
    connector_registry = build_default_registry()
    engine = DiscrepancyEngine(store=tenant_store)
    rate_limiter = SlidingWindowRateLimiter(
        max_requests=cfg.rate_limit_requests,
        window_seconds=cfg.rate_limit_window_seconds,
    )
    attach_security_middleware(application, rate_limiter)

    application.state.settings = cfg
    application.state.store = tenant_store
    application.state.connector_registry = connector_registry
    application.state.engine = engine
    application.state.rate_limiter = rate_limiter

    application.include_router(build_ui_router())
    application.include_router(build_ops_router(tenant_store, cfg, rate_limiter))

    @application.get("/health", response_model=HealthResponse, tags=["system"])
    def health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            service=cfg.service_name,
            timestamp=datetime.now(UTC),
        )

    @application.get("/ready", response_model=ReadyResponse, tags=["system"])
    def ready() -> ReadyResponse:
        return ReadyResponse(
            status="ready",
            service=cfg.service_name,
            checks={
                "config": "ok",
                "models": "ok",
                "capabilities": "ok" if cfg.wired_capabilities else "degraded",
            },
        )

    @application.get("/version", response_model=VersionResponse, tags=["system"])
    def version() -> VersionResponse:
        return VersionResponse(
            service=cfg.service_name,
            title=cfg.service_title,
            version=cfg.version,
            environment=cfg.environment,
        )

    @application.get(
        "/api/v1/capabilities/wired",
        response_model=WiredCapabilitiesResponse,
        tags=["capabilities"],
    )
    def wired_capabilities() -> WiredCapabilitiesResponse:
        items = [WiredCapabilityItem(id=cap_id) for cap_id in cfg.wired_capabilities]
        return WiredCapabilitiesResponse(
            service=cfg.service_name,
            count=len(items),
            capabilities=items,
        )

    @application.get(
        "/api/v1/connectors",
        response_model=ConnectorListResponse,
        tags=["ingestion"],
    )
    def list_connectors() -> ConnectorListResponse:
        items = [ConnectorInfo(**item) for item in connector_registry.list_connectors()]
        return ConnectorListResponse(count=len(items), connectors=items)

    @application.post(
        "/api/v1/signals/ingest",
        response_model=SignalIngestResponse,
        status_code=201,
        tags=["ingestion"],
    )
    def ingest_signals(request: SignalIngestRequest) -> SignalIngestResponse:
        if not request.records and not request.use_synthetic_fallback:
            raise HTTPException(
                status_code=422,
                detail="records must be non-empty unless use_synthetic_fallback is true",
            )
        try:
            signals, used_fallback = connector_registry.ingest_records(
                tenant_id=request.tenant_id,
                source=request.source,
                records=request.records,
                store=tenant_store,
                actor=request.actor,
                use_synthetic_fallback=request.use_synthetic_fallback,
                fallback_limit=request.fallback_limit,
            )
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        return SignalIngestResponse(
            tenant_id=request.tenant_id,
            source=request.source,
            ingested_count=len(signals),
            used_fallback=used_fallback,
            signals=signals,
        )

    @application.get(
        "/api/v1/signals",
        response_model=SignalListResponse,
        tags=["ingestion"],
    )
    def list_signals(
        tenant_id: str = Query(..., min_length=1, max_length=128),
        limit: int = Query(default=100, ge=1, le=1000),
        offset: int = Query(default=0, ge=0),
    ) -> SignalListResponse:
        items = tenant_store.list_signals(tenant_id, limit=limit, offset=offset)
        return SignalListResponse(
            tenant_id=tenant_id,
            count=len(items),
            signals=items,
        )

    @application.post(
        "/api/v1/discrepancies/analyze",
        response_model=AnalyzeDiscrepanciesResponse,
        tags=["discrepancies"],
    )
    def analyze_discrepancies(
        request: AnalyzeDiscrepanciesRequest,
    ) -> AnalyzeDiscrepanciesResponse:
        if request.signals is not None:
            target_signals = list(request.signals)
        else:
            stored = tenant_store.list_signals(request.tenant_id, limit=10_000, offset=0)
            target_signals = [Signal.model_validate(rec["payload"]) for rec in stored]

        if request.signal_ids is not None:
            allowed_ids = set(request.signal_ids)
            target_signals = [s for s in target_signals if s.id in allowed_ids]
        if request.vendor_id is not None:
            target_signals = [s for s in target_signals if s.vendor_id == request.vendor_id]

        try:
            discrepancies, triage_actions = engine.analyze_signals(
                tenant_id=request.tenant_id,
                signals=target_signals,
                persist=request.persist,
                auto_triage=request.auto_triage,
                actor=request.actor,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        return AnalyzeDiscrepanciesResponse(
            tenant_id=request.tenant_id,
            signals_analyzed=len(target_signals),
            discrepancies_detected=len(discrepancies),
            discrepancies=discrepancies,
            triage_actions=triage_actions,
        )

    @application.get(
        "/api/v1/discrepancies",
        response_model=DiscrepancyListResponse,
        tags=["discrepancies"],
    )
    def list_discrepancies(
        tenant_id: str = Query(..., min_length=1, max_length=128),
        severity: SeverityLevel | None = Query(default=None),
        status: DiscrepancyStatus | None = Query(default=None),
        vendor_id: str | None = Query(default=None),
        category: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=1000),
        offset: int = Query(default=0, ge=0),
    ) -> DiscrepancyListResponse:
        items = engine.list_discrepancies(
            tenant_id=tenant_id,
            severity=severity,
            status=status,
            vendor_id=vendor_id,
            category=category,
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
        response_model=TriageAction,
        tags=["discrepancies"],
    )
    def triage_discrepancy(
        discrepancy_id: str,
        request: TriageDiscrepancyRequest,
    ) -> TriageAction:
        rec = tenant_store.get_discrepancy(request.tenant_id, discrepancy_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Discrepancy not found")
        disc = Discrepancy.model_validate(rec["payload"])
        return engine.execute_triage(
            tenant_id=request.tenant_id,
            discrepancy=disc,
            action_type=request.action_type,
            actor=request.actor,
            rationale=request.rationale,
            parameters=request.parameters,
            persist=True,
        )

    return application


app = create_app()
