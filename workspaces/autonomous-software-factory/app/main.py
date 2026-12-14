"""FastAPI service skeleton for Autonomous Software Factory."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.config import Settings, get_settings
from app.connectors import ConnectorRegistry, ingest_signals
from app.engine import DiscrepancyEngine
from app.models import DiscrepancyStatus, Severity, Signal, WiredCapability
from app.security import (
    PathTraversalError,
    SlidingWindowRateLimiter,
    build_security_report,
    create_store_backup,
    restore_store_backup,
)
from app.store import PersistentStore
from app.ui import create_ui_router


class AnalyzeDiscrepanciesRequest(BaseModel):
    """Request payload for POST /api/v1/discrepancies/analyze."""

    model_config = ConfigDict(extra="forbid")

    tenant_id: str = Field(default="default", min_length=1)
    signals: list[Signal] | None = Field(default=None)
    auto_triage: bool = Field(default=True)
    actor: str = Field(default="discrepancy-engine", min_length=1)


class ManualTriageRequest(BaseModel):
    """Request payload for POST /api/v1/discrepancies/{discrepancy_id}/triage."""

    model_config = ConfigDict(extra="forbid")

    tenant_id: str = Field(default="default", min_length=1)
    action_type: str = Field(min_length=1)
    actor: str = Field(default="operator", min_length=1)
    notes: str = Field(default="")
    resolve: bool = Field(default=False)


class SignalIngestRequest(BaseModel):
    """Request payload for POST /api/v1/signals/ingest."""

    model_config = ConfigDict(extra="forbid")

    tenant_id: str = Field(default="default", min_length=1)
    source: str = Field(default="webhook", min_length=1)
    records: list[dict[str, Any]] = Field(default_factory=list)
    use_synthetic_fallback: bool = Field(default=False)
    actor: str = Field(default="api_ingest", min_length=1)


class BackupRequest(BaseModel):
    """Request payload for POST /api/v1/ops/backup."""

    model_config = ConfigDict(extra="forbid")

    filename: str | None = Field(default=None)


class RestoreRequest(BaseModel):
    """Request payload for POST /api/v1/ops/restore."""

    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1)
    expected_sha256: str | None = Field(default=None)


_RATE_LIMIT_EXEMPT_PATHS = frozenset({"/health", "/ready", "/version"})


def create_app(
    settings: Settings | None = None,
    store: PersistentStore | None = None,
    connectors: ConnectorRegistry | None = None,
    rate_limiter: SlidingWindowRateLimiter | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application."""
    cfg = settings or get_settings()
    app = FastAPI(
        title="Autonomous Software Factory",
        version=cfg.version,
        description=(
            "Autonomous discrepancy-detection, evidence-verification, "
            "and workflow-remediation platform."
        ),
    )
    app.state.settings = cfg
    app.state.store = store if store is not None else PersistentStore(cfg.db_path)
    app.state.connectors = connectors if connectors is not None else ConnectorRegistry()
    app.state.engine = DiscrepancyEngine(app.state.store)
    app.state.rate_limiter = (
        rate_limiter
        if rate_limiter is not None
        else SlidingWindowRateLimiter(
            max_requests=cfg.rate_limit_max_requests,
            window_seconds=cfg.rate_limit_window_seconds,
        )
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
        allow_private_network=True,
        expose_headers=["*"],
    )

    @app.middleware("http")
    async def security_and_rate_limit_middleware(request: Request, call_next: Any) -> Any:
        if request.url.path not in _RATE_LIMIT_EXEMPT_PATHS:
            forwarded_for = request.headers.get("x-forwarded-for")
            client_key = (
                forwarded_for.split(",")[0].strip()
                if forwarded_for
                else (request.client.host if request.client else "unknown")
            )
            allowed, remaining, retry_after = app.state.rate_limiter.allow(client_key)
            if not allowed:
                return JSONResponse(
                    status_code=429,
                    content={
                        "detail": "Rate limit exceeded. Retry later.",
                        "retry_after_seconds": retry_after,
                    },
                    headers={
                        "Retry-After": str(max(1, int(retry_after + 0.999))),
                        "X-RateLimit-Limit": str(app.state.rate_limiter.max_requests),
                        "X-RateLimit-Remaining": "0",
                        "Access-Control-Allow-Private-Network": "true",
                    },
                )
            response = await call_next(request)
            response.headers["X-RateLimit-Limit"] = str(app.state.rate_limiter.max_requests)
            response.headers["X-RateLimit-Remaining"] = str(remaining)
        else:
            response = await call_next(request)
        response.headers["Access-Control-Allow-Private-Network"] = "true"
        return response

    app.include_router(create_ui_router(cfg))

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": cfg.service_name}

    @app.get("/ready")
    def ready() -> dict[str, object]:
        return {
            "ready": True,
            "service": cfg.service_name,
            "checks": {
                "config": "ok",
                "models": "ok",
                "capabilities": "ok",
            },
        }

    @app.get("/version")
    def version() -> dict[str, str]:
        return {
            "service": cfg.service_name,
            "version": cfg.version,
            "environment": cfg.environment,
        }

    @app.get("/api/v1/capabilities/wired")
    def wired_capabilities() -> dict[str, object]:
        items = [WiredCapability(name=name).model_dump() for name in cfg.wired_capabilities]
        return {
            "service": cfg.service_name,
            "count": len(items),
            "capabilities": items,
        }

    @app.get("/api/v1/connectors")
    def list_connectors() -> dict[str, object]:
        names = app.state.connectors.list_names()
        return {"count": len(names), "connectors": names}

    @app.post("/api/v1/signals/ingest")
    def ingest_signal_batch(req: SignalIngestRequest) -> dict[str, object]:
        used_fallback = False
        if req.records:
            normalized = [
                app.state.connectors.normalize(req.source, rec, tenant_id=req.tenant_id)
                for rec in req.records
            ]
        elif req.use_synthetic_fallback:
            used_fallback = True
            normalized = app.state.connectors.synthetic_signals(
                req.source, tenant_id=req.tenant_id
            )
        else:
            raise HTTPException(
                status_code=400,
                detail="No records provided and synthetic fallback is disabled.",
            )

        persisted = ingest_signals(app.state.store, normalized, actor=req.actor)
        return {
            "tenant_id": req.tenant_id,
            "source": req.source,
            "ingested": len(persisted),
            "used_synthetic_fallback": used_fallback,
            "signals": [sig.model_dump(mode="json") for sig in persisted],
        }

    @app.get("/api/v1/signals")
    def list_signals(
        tenant_id: str = Query(default="default", min_length=1),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> dict[str, object]:
        records = app.state.store.list_records(tenant_id, "signal", limit=limit)
        return {
            "tenant_id": tenant_id,
            "count": len(records),
            "signals": records,
        }

    @app.post("/api/v1/discrepancies/analyze")
    def analyze_discrepancies(req: AnalyzeDiscrepanciesRequest) -> dict[str, object]:
        try:
            return app.state.engine.analyze_signals(
                tenant_id=req.tenant_id,
                signals=req.signals,
                auto_triage=req.auto_triage,
                actor=req.actor,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/v1/discrepancies")
    def list_discrepancies(
        tenant_id: str = Query(default="default", min_length=1),
        severity: Severity | None = None,
        category: str | None = None,
        status: DiscrepancyStatus | None = None,
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, object]:
        items = app.state.engine.list_discrepancies(
            tenant_id=tenant_id,
            severity=severity,
            category=category,
            status=status,
            limit=limit,
            offset=offset,
        )
        return {
            "tenant_id": tenant_id,
            "count": len(items),
            "discrepancies": items,
        }

    @app.post("/api/v1/discrepancies/{discrepancy_id}/triage")
    def triage_discrepancy(
        discrepancy_id: str,
        req: ManualTriageRequest,
    ) -> dict[str, object]:
        result = app.state.engine.triage_discrepancy(
            tenant_id=req.tenant_id,
            discrepancy_id=discrepancy_id,
            action_type=req.action_type,
            actor=req.actor,
            notes=req.notes,
            resolve=req.resolve,
        )
        if result is None:
            raise HTTPException(status_code=404, detail="Discrepancy not found")
        return result

    @app.get("/api/v1/ops/security-report")
    def security_report() -> dict[str, Any]:
        return build_security_report(cfg, app.state.rate_limiter)

    @app.post("/api/v1/ops/backup")
    def backup_store(req: BackupRequest | None = None) -> dict[str, Any]:
        filename = req.filename if req is not None else None
        try:
            return create_store_backup(app.state.store, cfg.backup_dir, filename=filename)
        except PathTraversalError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/v1/ops/restore")
    def restore_store(req: RestoreRequest) -> dict[str, Any]:
        try:
            return restore_store_backup(
                app.state.store,
                cfg.backup_dir,
                filename=req.filename,
                expected_sha256=req.expected_sha256,
            )
        except PathTraversalError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return app


app = create_app()
