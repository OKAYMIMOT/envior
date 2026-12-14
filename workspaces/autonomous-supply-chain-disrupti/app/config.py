"""Service configuration and wired ENVIOR L3 capability registry."""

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
    """Runtime settings for the supply chain disruption recovery service."""

    service_name: str = Field(
        default_factory=lambda: os.getenv("ENVIOR_SERVICE_NAME", "autonomous-supply-chain-disrupti")
    )
    service_title: str = Field(
        default="Autonomous Supply Chain Disruption Detection & Multi-Tier Vendor Recovery"
    )
    version: str = Field(default_factory=lambda: os.getenv("ENVIOR_SERVICE_VERSION", "0.1.0"))
    environment: str = Field(default_factory=lambda: os.getenv("ENVIOR_ENV", "local"))
    host: str = Field(default_factory=lambda: os.getenv("ENVIOR_HOST", "0.0.0.0"))
    port: int = Field(default_factory=lambda: int(os.getenv("ENVIOR_PORT", "8091")))
    db_path: str = Field(default_factory=lambda: os.getenv("ENVIOR_DB_PATH", ":memory:"))
    wired_capabilities: list[str] = Field(default_factory=lambda: list(WIRED_L3_CAPABILITIES))


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached service settings."""
    return Settings()
