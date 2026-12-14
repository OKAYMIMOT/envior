"""FastAPI service skeleton for autonomous-clinical-trial-protoc."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from app.config import Settings, get_settings
from app.connectors import ConnectorRegistry
from app.engine import DiscrepancyEngine
from app.models import (
    CapabilitiesWiredResponse,
    Discrepancy,
    DiscrepancyStatus,
    HealthResponse,
    ReadyResponse,
    SeverityLevel,
    Signal,
    TriageAction,
    VersionResponse,
)
from app.store import TenantStore


class SignalIngestRequest(BaseModel):
    tenant_id: str = Field(default="tenant-default", min_length=1, max_length=128)
    connector: str = Field(default="edc", min_length=1, max_length=64)
    records: list[dict[str, Any]] = Field(default_factory=list)
    use_synthetic_fallback: bool = Field(default=True)
    trial_id: str | None = Field(default=None)


class SignalIngestResponse(BaseModel):
    tenant_id: str
    connector: str
    ingested_count: int
    used_synthetic_fallback: bool
    signals: list[Signal]


class SignalListResponse(BaseModel):
    tenant_id: str
    count: int
    signals: list[Signal]


class ConnectorsListResponse(BaseModel):
    count: int
    connectors: list[dict[str, str]]


class AnalyzeDiscrepanciesRequest(BaseModel):
    tenant_id: str = Field(default="tenant-default", min_length=1, max_length=128)
    signals: list[Signal] = Field(default_factory=list)
    auto_triage: bool = Field(default=True)
    persist: bool = Field(default=True)


class AnalyzeDiscrepanciesResponse(BaseModel):
    tenant_id: str
    signals_analyzed: int
    discrepancies_detected: int
    discrepancies: list[Discrepancy]
    triage_actions: list[TriageAction]
    summary: dict[str, Any]


class DiscrepancyListResponse(BaseModel):
    tenant_id: str
    count: int
    items: list[Discrepancy]


def create_app(
    settings: Settings | None = None,
    store: TenantStore | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application."""
    cfg = settings or get_settings()
    tenant_store = store or TenantStore(":memory:")
    connectors = ConnectorRegistry()
    engine = DiscrepancyEngine(store=tenant_store)

    application = FastAPI(
        title=cfg.display_name,
        version=cfg.version,
    )
    application.state.store = tenant_store
    application.state.connectors = connectors
    application.state.engine = engine

    @application.get("/health", response_model=HealthResponse, tags=["ops"])
    def health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            service=cfg.service_name,
            timestamp=datetime.now(UTC),
        )

    @application.get("/ready", response_model=ReadyResponse, tags=["ops"])
    def ready() -> ReadyResponse:
        return ReadyResponse(
            ready=True,
            service=cfg.service_name,
            checks={
                "config": "ok",
                "domain_models": "ok",
                "capabilities": "wired",
                "connectors": "ok",
                "discrepancy_engine": "ok",
            },
        )

    @application.get("/version", response_model=VersionResponse, tags=["ops"])
    def version() -> VersionResponse:
        return VersionResponse(
            service=cfg.service_name,
            version=cfg.version,
            environment=cfg.environment,
        )

    @application.get(
        f"{cfg.api_prefix}/capabilities/wired",
        response_model=CapabilitiesWiredResponse,
        tags=["capabilities"],
    )
    def capabilities_wired() -> CapabilitiesWiredResponse:
        caps = [cap.model_dump() for cap in cfg.wired_capabilities]
        return CapabilitiesWiredResponse(
            service=cfg.service_name,
            count=len(caps),
            capabilities=caps,
        )

    @application.get(
        f"{cfg.api_prefix}/connectors",
        response_model=ConnectorsListResponse,
        tags=["signals"],
    )
    def list_connectors() -> ConnectorsListResponse:
        items = connectors.list_connectors()
        return ConnectorsListResponse(count=len(items), connectors=items)

    @application.post(
        f"{cfg.api_prefix}/signals/ingest",
        response_model=SignalIngestResponse,
        tags=["signals"],
    )
    def ingest_signals(request: SignalIngestRequest) -> SignalIngestResponse:
        try:
            normalized, used_fallback = connectors.ingest_with_fallback(
                connector_id=request.connector,
                records=request.records,
                tenant_id=request.tenant_id,
                use_synthetic_fallback=request.use_synthetic_fallback,
                trial_id=request.trial_id,
            )
        except KeyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        persisted: list[Signal] = []
        for sig in normalized:
            saved = tenant_store.save_signal(request.tenant_id, sig, actor="signal-ingestion")
            sig_with_hash = sig.model_copy(update={"content_hash": saved["content_hash"]})
            persisted.append(sig_with_hash)

        return SignalIngestResponse(
            tenant_id=request.tenant_id,
            connector=request.connector,
            ingested_count=len(persisted),
            used_synthetic_fallback=used_fallback,
            signals=persisted,
        )

    @application.get(
        f"{cfg.api_prefix}/signals",
        response_model=SignalListResponse,
        tags=["signals"],
    )
    def list_signals(
        tenant_id: str = Query(default=cfg.default_tenant_id, min_length=1),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ) -> SignalListResponse:
        stored = tenant_store.list_signals(tenant_id, limit=limit, offset=offset)
        items = [
            Signal.model_validate(rec["payload"]).model_copy(
                update={"content_hash": rec["content_hash"]}
            )
            for rec in stored
        ]
        return SignalListResponse(tenant_id=tenant_id, count=len(items), signals=items)

    @application.post(
        f"{cfg.api_prefix}/discrepancies/analyze",
        response_model=AnalyzeDiscrepanciesResponse,
        tags=["discrepancies"],
    )
    def analyze_discrepancies(
        request: AnalyzeDiscrepanciesRequest,
    ) -> AnalyzeDiscrepanciesResponse:
        signals_to_analyze = request.signals
        if not signals_to_analyze:
            stored = tenant_store.list_signals(request.tenant_id, limit=500)
            signals_to_analyze = [Signal.model_validate(rec["payload"]) for rec in stored]

        result = engine.analyze_signals(
            tenant_id=request.tenant_id,
            signals=signals_to_analyze,
            auto_triage=request.auto_triage,
            persist=request.persist,
        )
        return AnalyzeDiscrepanciesResponse(
            tenant_id=result.tenant_id,
            signals_analyzed=result.signals_analyzed,
            discrepancies_detected=len(result.discrepancies),
            discrepancies=result.discrepancies,
            triage_actions=result.triage_actions,
            summary=result.summary(),
        )

    @application.get(
        f"{cfg.api_prefix}/discrepancies",
        response_model=DiscrepancyListResponse,
        tags=["discrepancies"],
    )
    def list_discrepancies(
        tenant_id: str = Query(default=cfg.default_tenant_id, min_length=1),
        severity: SeverityLevel | None = Query(default=None),
        category: str | None = Query(default=None),
        status: DiscrepancyStatus | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ) -> DiscrepancyListResponse:
        stored = tenant_store.list_discrepancies(tenant_id, limit=limit, offset=offset)
        items = [Discrepancy.model_validate(rec["payload"]) for rec in stored]
        if severity is not None:
            items = [d for d in items if d.severity == severity]
        if category is not None:
            items = [d for d in items if d.category == category]
        if status is not None:
            items = [d for d in items if d.status == status]
        return DiscrepancyListResponse(
            tenant_id=tenant_id,
            count=len(items),
            items=items,
        )

    return application


app = create_app()
