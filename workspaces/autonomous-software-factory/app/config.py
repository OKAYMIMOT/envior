"""Configuration for the Autonomous Software Factory service."""

from __future__ import annotations

import os
from functools import lru_cache

from pydantic import BaseModel, Field

WIRED_L3_CAPABILITIES: tuple[str, ...] = (
    "instructor-container-blueprint",
    "instructor-data-models",
    "instructor-api-subsystem",
    "resend-python-container-blueprint",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
    "unleash-client-python-container-blueprint",
    "stripe-python-api-subsystem",
)


class Settings(BaseModel):
    """Runtime service configuration loaded from environment variables."""

    service_name: str = Field(default="autonomous-software-factory")
    version: str = Field(default="0.1.0")
    environment: str = Field(default="local")
    default_tenant_id: str = Field(default="default")
    db_path: str = Field(default=":memory:")
    backup_dir: str = Field(default=".backups")
    rate_limit_max_requests: int = Field(default=120, ge=1)
    rate_limit_window_seconds: float = Field(default=60.0, gt=0.0)
    wired_capabilities: list[str] = Field(default_factory=lambda: list(WIRED_L3_CAPABILITIES))

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            service_name=os.getenv("ASF_SERVICE_NAME", "autonomous-software-factory"),
            version=os.getenv("ASF_VERSION", "0.1.0"),
            environment=os.getenv("ASF_ENVIRONMENT", "local"),
            default_tenant_id=os.getenv("ASF_DEFAULT_TENANT_ID", "default"),
            db_path=os.getenv("ASF_DB_PATH", ":memory:"),
            backup_dir=os.getenv("ASF_BACKUP_DIR", ".backups"),
            rate_limit_max_requests=int(os.getenv("ASF_RATE_LIMIT_MAX_REQUESTS", "120")),
            rate_limit_window_seconds=float(os.getenv("ASF_RATE_LIMIT_WINDOW_SECONDS", "60.0")),
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached service settings."""
    return Settings.from_env()
