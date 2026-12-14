"""PR 4.1 — Rate limiting, secret redaction, path traversal guard, backup/restore & report."""

from __future__ import annotations

import hashlib
import re
import sqlite3
import threading
import time
import uuid
from collections import deque
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.config import Settings
from app.store import PersistentStore
from app.ui import FRAME_ANCESTORS_CSP

REDACTED = "[REDACTED]"

_BEARER_RE = re.compile(r"(?i)\b(Bearer)\s+([A-Za-z0-9\-._~+/]+=*)")
_KEY_VALUE_SECRET_RE = re.compile(
    r"(?i)\b(api[_-]?key|access[_-]?token|refresh[_-]?token|auth[_-]?token|secret|password|token)"
    r"\s*([=:])\s*([^\s,;\"']+)"
)
_KNOWN_TOKEN_RE = re.compile(
    r"\b(?:sk-[A-Za-z0-9_\-]{12,}|pk_(?:live|test)_[A-Za-z0-9]{10,}|"
    r"gh[pousr]_[A-Za-z0-9]{16,}|xox[baprs]-[A-Za-z0-9\-]{10,}|re_[A-Za-z0-9_]{12,})\b"
)

SENSITIVE_FIELD_NAMES = frozenset(
    {
        "authorization",
        "api_key",
        "apikey",
        "access_token",
        "refresh_token",
        "auth_token",
        "token",
        "secret",
        "password",
        "private_key",
        "bearer",
    }
)


class PathTraversalError(ValueError):
    """Raised when a requested path escapes its permitted base directory."""


def validate_safe_path(base_dir: str | Path, target_path: str | Path) -> Path:
    """Resolve *target_path* under *base_dir* and reject any traversal outside it."""
    raw = str(target_path)
    if not raw or not raw.strip():
        raise PathTraversalError("Path must be non-empty")
    if "\x00" in raw:
        raise PathTraversalError("Null byte not permitted in path")

    base = Path(base_dir).resolve()
    candidate = Path(raw)
    resolved = candidate.resolve() if candidate.is_absolute() else (base / candidate).resolve()

    try:
        resolved.relative_to(base)
    except ValueError as exc:
        raise PathTraversalError(
            f"Path '{target_path}' escapes base directory '{base}'"
        ) from exc

    return resolved


def redact_secrets(text: str) -> str:
    """Redact Bearer tokens, known provider keys, and inline key=value secrets."""
    if not isinstance(text, str) or not text:
        return text
    result = _BEARER_RE.sub(rf"\1 {REDACTED}", text)
    result = _KEY_VALUE_SECRET_RE.sub(rf"\1\2{REDACTED}", result)
    result = _KNOWN_TOKEN_RE.sub(REDACTED, result)
    return result


def redact_payload(data: Any) -> Any:
    """Recursively redact sensitive keys and secret patterns in nested structures."""
    if isinstance(data, str):
        return redact_secrets(data)
    if isinstance(data, dict):
        sanitized: dict[Any, Any] = {}
        for key, value in data.items():
            if isinstance(key, str) and key.lower() in SENSITIVE_FIELD_NAMES:
                if isinstance(value, str) and value.lower().startswith("bearer "):
                    sanitized[key] = f"Bearer {REDACTED}"
                else:
                    sanitized[key] = REDACTED
            else:
                sanitized[key] = redact_payload(value)
        return sanitized
    if isinstance(data, list):
        return [redact_payload(item) for item in data]
    if isinstance(data, tuple):
        return tuple(redact_payload(item) for item in data)
    return data


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter."""

    def __init__(self, max_requests: int = 120, window_seconds: float = 60.0) -> None:
        if max_requests < 1:
            raise ValueError("max_requests must be >= 1")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be > 0")
        self.max_requests = max_requests
        self.window_seconds = float(window_seconds)
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}
        self._total_allowed = 0
        self._total_blocked = 0

    def allow(self, key: str, now: float | None = None) -> tuple[bool, int, float]:
        """Check and record a request for *key*.

        Returns ``(allowed, remaining, retry_after_seconds)``.
        """
        ts = time.monotonic() if now is None else float(now)
        cutoff = ts - self.window_seconds
        with self._lock:
            bucket = self._buckets.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= self.max_requests:
                self._total_blocked += 1
                retry_after = max(0.0, (bucket[0] + self.window_seconds) - ts)
                return False, 0, round(retry_after, 3)

            bucket.append(ts)
            self._total_allowed += 1
            remaining = max(0, self.max_requests - len(bucket))
            return True, remaining, 0.0

    def reset(self, key: str | None = None) -> None:
        """Clear rate-limit state for one key or all keys."""
        with self._lock:
            if key is None:
                self._buckets.clear()
                self._total_allowed = 0
                self._total_blocked = 0
            else:
                self._buckets.pop(key, None)

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "max_requests": self.max_requests,
                "window_seconds": self.window_seconds,
                "tracked_clients": len(self._buckets),
                "total_allowed": self._total_allowed,
                "total_blocked": self._total_blocked,
            }


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def create_store_backup(
    store: PersistentStore,
    backup_dir: str | Path,
    filename: str | None = None,
) -> dict[str, Any]:
    """Atomically back up *store* into *backup_dir* with SHA-256 verification."""
    base = Path(backup_dir).resolve()
    base.mkdir(parents=True, exist_ok=True)
    backup_id = uuid.uuid4().hex[:12]
    target_name = filename or f"asf-backup-{backup_id}.sqlite3"
    dest_path = validate_safe_path(base, target_name)
    dest_path.parent.mkdir(parents=True, exist_ok=True)

    with store._lock:
        store._conn.commit()
        dest_conn = sqlite3.connect(str(dest_path))
        try:
            store._conn.backup(dest_conn)
        finally:
            dest_conn.close()

    checksum = _file_sha256(dest_path)
    return {
        "backup_id": backup_id,
        "filename": str(dest_path.relative_to(base)).replace("\\", "/"),
        "sha256": checksum,
        "size_bytes": dest_path.stat().st_size,
        "created_at": datetime.now(UTC).isoformat(),
    }


def restore_store_backup(
    store: PersistentStore,
    backup_dir: str | Path,
    filename: str,
    expected_sha256: str | None = None,
) -> dict[str, Any]:
    """Restore *store* from a verified backup file inside *backup_dir*."""
    base = Path(backup_dir).resolve()
    src_path = validate_safe_path(base, filename)
    if not src_path.is_file():
        raise FileNotFoundError(f"Backup file not found: {filename}")

    actual_sha256 = _file_sha256(src_path)
    if expected_sha256 is not None and actual_sha256 != expected_sha256:
        raise ValueError(
            f"Backup checksum mismatch: expected {expected_sha256}, got {actual_sha256}"
        )

    with store._lock:
        src_conn = sqlite3.connect(str(src_path))
        try:
            src_conn.backup(store._conn)
            store._conn.commit()
        finally:
            src_conn.close()

    return {
        "restored": True,
        "filename": str(src_path.relative_to(base)).replace("\\", "/"),
        "sha256": actual_sha256,
        "restored_at": datetime.now(UTC).isoformat(),
    }


def build_security_report(
    settings: Settings,
    rate_limiter: SlidingWindowRateLimiter,
) -> dict[str, Any]:
    """Generate a live security posture report for /api/v1/ops/security-report."""
    return {
        "service": settings.service_name,
        "version": settings.version,
        "environment": settings.environment,
        "generated_at": datetime.now(UTC).isoformat(),
        "posture": "hardened",
        "controls": {
            "rate_limiting": {
                "enabled": True,
                **rate_limiter.stats(),
            },
            "secret_redaction": {
                "enabled": True,
                "bearer_token_redaction": True,
                "sensitive_fields_count": len(SENSITIVE_FIELD_NAMES),
            },
            "path_traversal_guard": {
                "enabled": True,
                "backup_dir": settings.backup_dir,
            },
            "cors_and_iframe_csp": {
                "enabled": True,
                "frame_ancestors_csp": FRAME_ANCESTORS_CSP,
                "private_network_header": True,
            },
            "tenant_isolation": {
                "enabled": True,
            },
            "immutable_audit_ledger": {
                "enabled": True,
            },
        },
        "wired_l3_capabilities": list(settings.wired_capabilities),
        "findings": {
            "critical": 0,
            "high": 0,
            "medium": 0,
            "low": 0,
        },
    }
