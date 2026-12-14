"""Autonomous Software Factory service package."""

from app.config import Settings, get_settings
from app.connectors import ConnectorRegistry, ingest_signals
from app.engine import DiscrepancyEngine
from app.main import app, create_app
from app.security import (
    REDACTED,
    PathTraversalError,
    SlidingWindowRateLimiter,
    build_security_report,
    create_store_backup,
    redact_payload,
    redact_secrets,
    restore_store_backup,
    validate_safe_path,
)
from app.store import GENESIS_HASH, PersistentStore, compute_content_hash
from app.ui import FRAME_ANCESTORS_CSP, create_ui_router, render_workbench_html

__all__ = [
    "ConnectorRegistry",
    "DiscrepancyEngine",
    "FRAME_ANCESTORS_CSP",
    "GENESIS_HASH",
    "PathTraversalError",
    "PersistentStore",
    "REDACTED",
    "Settings",
    "SlidingWindowRateLimiter",
    "app",
    "build_security_report",
    "compute_content_hash",
    "create_app",
    "create_store_backup",
    "create_ui_router",
    "get_settings",
    "ingest_signals",
    "redact_payload",
    "redact_secrets",
    "render_workbench_html",
    "restore_store_backup",
    "validate_safe_path",
]
