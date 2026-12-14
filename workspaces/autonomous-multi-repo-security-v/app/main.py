"""FastAPI service skeleton for autonomous-multi-repo-security-v."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import FastAPI

from app.config import Settings, get_settings
from app.models import (
    HealthResponse,
    ReadyResponse,
    VersionResponse,
    WiredCapabilitiesResponse,
)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application."""
    cfg = settings or get_settings()

    application = FastAPI(
        title=cfg.service_name,
        version=cfg.version,
        docs_url="/docs",
        openapi_url="/openapi.json",
    )

    @application.get("/health", response_model=HealthResponse, tags=["system"])
    def health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            service=cfg.service_slug,
            timestamp=datetime.now(timezone.utc),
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

    return application


app = create_app()
