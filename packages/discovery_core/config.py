"""Configuration for the Discovery Core service."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from packages.discovery_contracts.api_contracts import API_VERSION
from packages.discovery_contracts.models import SCHEMA_VERSION


class DiscoveryCoreSettings(BaseSettings):
    """Environment-driven settings for Discovery Core."""

    model_config = SettingsConfigDict(
        env_prefix="DISCOVERY_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    service_name: str = "discovery-core"
    service_version: str = "0.1.0"
    api_version: str = API_VERSION
    schema_version: str = SCHEMA_VERSION
    environment: str = Field(default="local", pattern="^(local|dev|staging|prod|test)$")
    host: str = "127.0.0.1"
    port: int = Field(default=8090, ge=1, le=65535)
    log_level: str = Field(default="INFO", pattern="^(DEBUG|INFO|WARNING|ERROR|CRITICAL)$")
    tracing_enabled: bool = True
    envior_control_plane_url: str = "https://enviorlab.app"


@lru_cache(maxsize=1)
def get_settings() -> DiscoveryCoreSettings:
    """Return cached Discovery Core settings."""
    return DiscoveryCoreSettings()
