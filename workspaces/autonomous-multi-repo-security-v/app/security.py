"""Security hardening, rate limiting, secret redaction, path traversal guard & ops report.

Implements PR 4.1 for autonomous-multi-repo-security-v:
- Thread-safe sliding-window rate limiter.
- Bearer-token and credential secret redaction for strings and nested mappings.
- Strict path traversal guard for backup/restore file operations.
- Ops security posture report builder.
"""

from __future__ import annotations

import hashlib
import re
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

REDACTED = "[REDACTED]"

SENSITIVE_KEY_NAMES = frozenset(
    {
        "authorization",
        "proxy-authorization",
        "x-api-key",
        "api_key",
        "apikey",
        "token",
        "access_token",
        "refresh_token",
        "secret",
        "client_secret",
        "password",
        "passwd",
        "private_key",
    }
)

_SECRET_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "bearer_token",
        re.compile(r"(?i)\b(Bearer)\s+[A-Za-z0-9\-._~+/]+=*"),
        rf"\1 {REDACTED}",
    ),
    (
        "jwt",
        re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
        REDACTED,
    ),
    (
        "github_token",
        re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
        REDACTED,
    ),
    (
        "stripe_key",
        re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}\b"),
        REDACTED,
    ),
    (
        "aws_access_key",
        re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
        REDACTED,
    ),
    (
        "slack_token",
        re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
        REDACTED,
    ),
    (
        "kv_secret",
        re.compile(
            r"(?i)\b(api[_-]?key|token|secret|password|passwd|access[_-]?token)\s*([=:])\s*([^\s,;\"']+)"
        ),
        rf"\1\2{REDACTED}",
    ),
]


class PathTraversalError(ValueError):
    """Raised when a user-supplied path attempts to escape its allowed root directory."""


@dataclass(frozen=True)
class RateLimitResult:
    """Decision returned by the sliding-window rate limiter."""

    allowed: bool
    limit: int
    remaining: int
    reset_after: float


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter."""

    def __init__(
        self,
        max_requests: int = 120,
        window_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_requests < 1:
            raise ValueError("max_requests must be >= 1")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be > 0")
        self.max_requests = max_requests
        self.window_seconds = float(window_seconds)
        self._clock = clock
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}
        self._total_allowed = 0
        self._total_blocked = 0

    def allow(self, key: str) -> RateLimitResult:
        """Evaluate and record a request for `key` within the sliding window."""
        bucket_key = key.strip() or "anonymous"
        now = self._clock()
        cutoff = now - self.window_seconds

        with self._lock:
            bucket = self._buckets.setdefault(bucket_key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= self.max_requests:
                self._total_blocked += 1
                reset_after = max(0.0, self.window_seconds - (now - bucket[0]))
                return RateLimitResult(
                    allowed=False,
                    limit=self.max_requests,
                    remaining=0,
                    reset_after=round(reset_after, 3),
                )

            bucket.append(now)
            self._total_allowed += 1
            remaining = max(0, self.max_requests - len(bucket))
            reset_after = self.window_seconds if len(bucket) == 1 else max(
                0.0, self.window_seconds - (now - bucket[0])
            )
            return RateLimitResult(
                allowed=True,
                limit=self.max_requests,
                remaining=remaining,
                reset_after=round(reset_after, 3),
            )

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
        """Return live telemetry for security posture reporting."""
        with self._lock:
            return {
                "max_requests": self.max_requests,
                "window_seconds": self.window_seconds,
                "active_keys": len(self._buckets),
                "total_allowed": self._total_allowed,
                "total_blocked": self._total_blocked,
            }


def redact_secrets(text: str) -> str:
    """Redact Bearer tokens, API keys, JWTs, and credential pairs from a string."""
    if not text:
        return text
    redacted = text
    for _, pattern, replacement in _SECRET_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


def redact_mapping(value: Any) -> Any:
    """Recursively redact sensitive keys and secret-bearing strings in nested structures."""
    if isinstance(value, str):
        return redact_secrets(value)
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            if key_str.lower() in SENSITIVE_KEY_NAMES:
                if isinstance(v, str) and v.lower().startswith("bearer "):
                    result[key_str] = f"Bearer {REDACTED}"
                else:
                    result[key_str] = REDACTED
            else:
                result[key_str] = redact_mapping(v)
        return result
    if isinstance(value, list):
        return [redact_mapping(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_mapping(item) for item in value)
    return value


def safe_resolve_path(base_dir: str | Path, user_path: str) -> Path:
    """Resolve `user_path` strictly inside `base_dir`, blocking traversal attempts."""
    if not isinstance(user_path, str) or not user_path.strip():
        raise PathTraversalError("Path must be a non-empty string")
    if "\x00" in user_path:
        raise PathTraversalError("Null byte detected in path")

    normalized_input = user_path.strip()
    if normalized_input.startswith(("/", "\\")) or ":" in normalized_input:
        raise PathTraversalError(f"Absolute or drive-qualified path is forbidden: {user_path!r}")

    parts = re.split(r"[\\/]+", normalized_input)
    if any(part == ".." for part in parts):
        raise PathTraversalError(f"Parent directory traversal is forbidden: {user_path!r}")

    root = Path(base_dir).resolve()
    candidate = (root / normalized_input).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise PathTraversalError(
            f"Resolved path escapes allowed root directory: {user_path!r}"
        ) from exc
    return candidate


def sha256_file(path: Path) -> str:
    """Compute SHA-256 hex digest of a file on disk."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


class BackupRequest(BaseModel):
    """Request payload for creating a verified SQLite backup."""

    filename: str = Field(default="backup.sqlite3", min_length=1, max_length=255)
    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    actor: str = Field(default="ops-backup", min_length=1, max_length=128)


class BackupResponse(BaseModel):
    """Response payload returned after creating a backup."""

    status: str
    filename: str
    size_bytes: int
    sha256: str
    created_at: datetime


class RestoreRequest(BaseModel):
    """Request payload for restoring the SQLite store from a backup file."""

    filename: str = Field(default="backup.sqlite3", min_length=1, max_length=255)
    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    actor: str = Field(default="ops-restore", min_length=1, max_length=128)


class RestoreResponse(BaseModel):
    """Response payload returned after restoring from a backup."""

    status: str
    filename: str
    restored_at: datetime


class SecurityReportResponse(BaseModel):
    """Live security hardening & operational posture report."""

    service: str
    version: str
    generated_at: datetime
    status: str
    controls: dict[str, Any]
    wired_capabilities: list[str]
    redacted_headers: dict[str, Any]


def build_security_report(
    *,
    service: str,
    version: str,
    rate_limiter: SlidingWindowRateLimiter,
    backup_dir: Path,
    audit_valid: bool,
    audit_errors: list[str],
    audit_entries: int,
    tenant_id: str,
    wired_capabilities: list[str],
    request_headers: dict[str, str] | None = None,
) -> SecurityReportResponse:
    """Assemble the live security report payload with redacted header telemetry."""
    return SecurityReportResponse(
        service=service,
        version=version,
        generated_at=datetime.now(UTC),
        status="hardened" if audit_valid else "degraded",
        controls={
            "rate_limiting": {"enabled": True, **rate_limiter.stats()},
            "secret_redaction": {
                "enabled": True,
                "patterns": [name for name, _, _ in _SECRET_PATTERNS],
            },
            "path_traversal_guard": {
                "enabled": True,
                "backup_root": backup_dir.name,
            },
            "audit_ledger": {
                "enabled": True,
                "tenant_id": tenant_id,
                "chain_valid": audit_valid,
                "errors": audit_errors,
                "entries": audit_entries,
            },
            "headers": {
                "cors": True,
                "private_network_access": True,
                "frame_ancestors_csp": True,
            },
        },
        wired_capabilities=list(wired_capabilities),
        redacted_headers=redact_mapping(dict(request_headers or {})),
    )
