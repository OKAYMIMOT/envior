"""Discovery Core service skeleton (PR 1.1)."""

from packages.discovery_core.app import app, create_app
from packages.discovery_core.config import DiscoveryCoreSettings, get_settings
from packages.discovery_core.errors import DiscoveryServiceError
from packages.discovery_core.observability import get_trace_id

__all__ = [
    "DiscoveryCoreSettings",
    "DiscoveryServiceError",
    "app",
    "create_app",
    "get_settings",
    "get_trace_id",
]
