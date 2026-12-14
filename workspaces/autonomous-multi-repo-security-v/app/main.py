"""FastAPI service skeleton for autonomous-multi-repo-security-v."""

from __future__ import annotations

import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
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
from app.security import (
    BackupRequest,
    BackupResponse,
    PathTraversalError,
    RestoreRequest,
    RestoreResponse,
    SecurityReportResponse,
    SlidingWindowRateLimiter,
    build_security_report,
    safe_resolve_path,
    sha256_file,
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
    rate_limiter: SlidingWindowRateLimiter | None = None,
    backup_dir: str | Path | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application."""
    cfg = settings or get_settings()
    tenant_store = store or TenantStore(":memory:")
    registry = connector_registry or ConnectorRegistry()
    engine = DiscrepancyEngine(tenant_store)
    limiter = rate_limiter or SlidingWindowRateLimiter(max_requests=120, window_seconds=60.0)
    resolved_backup_dir = (
        Path(backup_dir)
        if backup_dir is not None
        else Path(tempfile.gettempdir()) / f"{cfg.service_slug}-backups"
    )
    resolved_backup_dir.mkdir(parents=True, exist_ok=True)

    application = FastAPI(
        title=cfg.service_name,
        version=cfg.version,
        docs_url="/docs",
        openapi_url="/openapi.json",
    )
    application.state.store = tenant_store
    application.state.connector_registry = registry
    application.state.engine = engine
    application.state.rate_limiter = limiter
    application.state.backup_dir = resolved_backup_dir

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
        rate_result = None
        if request.url.path.startswith("/api/"):
            client_key = (
                request.headers.get("x-tenant-id")
                or (request.client.host if request.client else "anonymous")
            )
            rate_result = limiter.allow(client_key)
            if not rate_result.allowed:
                return JSONResponse(
                    status_code=429,
                    content={
                        "detail": "Rate limit exceeded. Retry after cooldown.",
                        "retry_after_seconds": rate_result.reset_after,
                    },
                    headers={
                        "Retry-After": str(max(1, int(rate_result.reset_after))),
                        "X-RateLimit-Limit": str(rate_result.limit),
                        "X-RateLimit-Remaining": "0",
                        "Access-Control-Allow-Private-Network": "true",
                    },
                )

        response: Response = await call_next(request)
        response.headers.setdefault("Access-Control-Allow-Private-Network", "true")
        if rate_result is not None:
            response.headers["X-RateLimit-Limit"] = str(rate_result.limit)
            response.headers["X-RateLimit-Remaining"] = str(rate_result.remaining)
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
                "security": "ok",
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

    @application.post(
        "/api/v1/ops/backup",
        response_model=BackupResponse,
        tags=["ops"],
    )
    def create_backup(req: BackupRequest) -> BackupResponse:
        try:
            target = safe_resolve_path(resolved_backup_dir, req.filename)
        except PathTraversalError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        tenant_store.backup_to(target)
        digest = sha256_file(target)
        size_bytes = target.stat().st_size
        tenant_store.append_audit(
            tenant_id=req.tenant_id,
            actor=req.actor,
            action="ops.backup",
            entity_type="backup",
            entity_id=target.name,
            details={"filename": req.filename, "size_bytes": size_bytes, "sha256": digest},
        )
        return BackupResponse(
            status="ok",
            filename=req.filename,
            size_bytes=size_bytes,
            sha256=digest,
            created_at=datetime.now(UTC),
        )

    @application.post(
        "/api/v1/ops/restore",
        response_model=RestoreResponse,
        tags=["ops"],
    )
    def restore_backup(req: RestoreRequest) -> RestoreResponse:
        try:
            source = safe_resolve_path(resolved_backup_dir, req.filename)
        except PathTraversalError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if not source.is_file():
            raise HTTPException(
                status_code=404,
                detail=f"Backup file '{req.filename}' not found",
            )

        tenant_store.restore_from(source)
        tenant_store.append_audit(
            tenant_id=req.tenant_id,
            actor=req.actor,
            action="ops.restore",
            entity_type="backup",
            entity_id=source.name,
            details={"filename": req.filename},
        )
        return RestoreResponse(
            status="ok",
            filename=req.filename,
            restored_at=datetime.now(UTC),
        )

    @application.get(
        "/api/v1/ops/security-report",
        response_model=SecurityReportResponse,
        tags=["ops"],
    )
    def security_report(
        request: Request,
        tenant_id: str = Query(default="default", min_length=1, max_length=128),
    ) -> SecurityReportResponse:
        chain_valid, chain_errors = tenant_store.verify_audit_chain(tenant_id)
        entries = tenant_store.list_audit_records(tenant_id, limit=10_000)
        return build_security_report(
            service=cfg.service_slug,
            version=cfg.version,
            rate_limiter=limiter,
            backup_dir=resolved_backup_dir,
            audit_valid=chain_valid,
            audit_errors=chain_errors,
            audit_entries=len(entries),
            tenant_id=tenant_id,
            wired_capabilities=list(cfg.wired_capabilities),
            request_headers=dict(request.headers),
        )

    return application


app = create_app()
