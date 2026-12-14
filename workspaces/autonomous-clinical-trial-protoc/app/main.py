"""FastAPI service skeleton for autonomous-clinical-trial-protoc."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import FastAPI

from app.config import Settings, get_settings
from app.models import (
    CapabilitiesWiredResponse,
    HealthResponse,
    ReadyResponse,
    VersionResponse,
)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application."""
    cfg = settings or get_settings()

    application = FastAPI(
        title=cfg.display_name,
        version=cfg.version,
    )

    @application.get("/health", response_model=HealthResponse, tags=["ops"])
    def health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            service=cfg.service_name,
            timestamp=datetime.now(timezone.utc),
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

    return application


app = create_app()
