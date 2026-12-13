"""DscvrySrch service skeleton (PR 1.1)."""

from packages.dscvrysrch.app import app, create_app
from packages.dscvrysrch.config import DscvrySrchSettings, get_settings
from packages.dscvrysrch.errors import DiscoveryServiceError
from packages.dscvrysrch.observability import get_trace_id

__all__ = [
    "DscvrySrchSettings",
    "DiscoveryServiceError",
    "app",
    "create_app",
    "get_settings",
    "get_trace_id",
]
