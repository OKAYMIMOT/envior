"""Service configuration and L3-verified ENVIOR capability registry."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import List

from pydantic import BaseModel, Field


WIRED_L3_CAPABILITIES: List[str] = [
    "instructor-container-blueprint",
    "instructor-data-models",
    "instructor-api-subsystem",
    "resend-python-container-blueprint",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
    "unleash-client-python-container-blueprint",
    "stripe-python-api-subsystem",
]


class Settings(BaseModel):
    """Runtime configuration for autonomous-multi-repo-security-v."""

    service_name: str = Field(
        default="Autonomous Multi-Repo Security Vulnerability Triage & Compliance Remediation",
        description="Human-readable service name.",
    )
    service_slug: str = Field(
        default="autonomous-multi-repo-security-v",
        description="Canonical workspace/service slug.",
    )
    version: str = Field(default="0.1.0", description="Semantic service version.")
    environment: str = Field(
        default_factory=lambda: os.getenv("ENVIOR_ENV", "local"),
        description="Deployment environment.",
    )
    host: str = Field(
        default_factory=lambda: os.getenv("HOST", "127.0.0.1"),
        description="Bind host.",
    )
    port: int = Field(
        default_factory=lambda: int(os.getenv("PORT", "8000")),
        ge=1,
        le=65535,
        description="Bind port.",
    )
    log_level: str = Field(
        default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"),
        description="Application log level.",
    )
    wired_capabilities: List[str] = Field(
        default_factory=lambda: list(WIRED_L3_CAPABILITIES),
        description="L3-verified ENVIOR capabilities reused by this service.",
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached service settings."""
    return Settings()
