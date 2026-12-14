"""FastAPI service skeleton for Autonomous Software Factory (PR 1.1)."""

from __future__ import annotations

from fastapi import FastAPI

from app.config import Settings, get_settings
from app.models import WiredCapability
from app.store import PersistentStore


def create_app(
    settings: Settings | None = None,
    store: PersistentStore | None = None,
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

    return app


app = create_app()
