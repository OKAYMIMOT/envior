"""FastAPI service skeleton for autonomous-supply-chain-disrupti."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import FastAPI

from app.config import Settings, get_settings
from app.models import (
    HealthResponse,
    ReadyResponse,
    VersionResponse,
    WiredCapabilitiesResponse,
    WiredCapabilityItem,
)
from app.store import TenantStore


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
    application.state.settings = cfg
    application.state.store = store or TenantStore(db_path=cfg.db_path)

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

    return application


app = create_app()
