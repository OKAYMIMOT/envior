"""Service configuration and L3-verified ENVIOR capability registry."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import List

from pydantic import BaseModel, ConfigDict, Field


class WiredCapability(BaseModel):
    """Metadata for a reused L3-verified ENVIOR capability."""

    model_config = ConfigDict(frozen=True)

    id: str
    maturity: str = "L3"
    role: str


WIRED_CAPABILITIES: tuple[WiredCapability, ...] = (
    WiredCapability(
        id="instructor-container-blueprint",
        maturity="L3",
        role="Containerized service runtime blueprint",
    ),
    WiredCapability(
        id="instructor-data-models",
        maturity="L3",
        role="Structured Pydantic v2 domain schema patterns",
    ),
    WiredCapability(
        id="instructor-api-subsystem",
        maturity="L3",
        role="FastAPI router and typed endpoint conventions",
    ),
    WiredCapability(
        id="resend-python-container-blueprint",
        maturity="L3",
        role="Container health/readiness probe contract",
    ),
    WiredCapability(
        id="openai-swarm-data-models",
        maturity="L3",
        role="Agentic triage action and handoff models",
    ),
    WiredCapability(
        id="qdrant-client-data-models",
        maturity="L3",
        role="Evidence record and payload metadata models",
    ),
    WiredCapability(
        id="unleash-client-python-container-blueprint",
        maturity="L3",
        role="Feature-flagged runtime configuration pattern",
    ),
    WiredCapability(
        id="stripe-python-api-subsystem",
        maturity="L3",
        role="Versioned API envelope and error handling conventions",
    ),
)


class Settings(BaseModel):
    """Runtime settings for the clinical trial compliance service."""

    model_config = ConfigDict(frozen=True)

    service_name: str = Field(default="autonomous-clinical-trial-protoc")
    display_name: str = Field(
        default="Autonomous Clinical Trial Protocol Deviation Detection & Regulatory Compliance Recovery"
    )
    version: str = Field(default="0.1.0")
    api_prefix: str = Field(default="/api/v1")
    environment: str = Field(default_factory=lambda: os.getenv("ENVIOR_ENV", "development"))
    default_tenant_id: str = Field(default_factory=lambda: os.getenv("DEFAULT_TENANT_ID", "tenant-default"))
    wired_capabilities: List[WiredCapability] = Field(
        default_factory=lambda: list(WIRED_CAPABILITIES)
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached service settings."""
    return Settings()
