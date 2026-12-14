"""Security hardening, rate limiting, secret redaction, path traversal guard & ops backup/restore.

Implements PR 4.1 for autonomous-clinical-trial-protoc:
- Thread-safe sliding-window rate limiter with standard X-RateLimit-* headers.
- Bearer-token and credential secret redaction for strings and nested mappings.
- Path traversal guard restricting file operations to an explicit base directory.
- Safe SQLite backup/restore manager backed by TenantStore.
- Ops security report builder for GET /api/v1/ops/security-report.
"""

from __future__ import annotations

import hashlib
import math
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

from app.config import Settings
from app.store import TenantStore

REDACTED = "[REDACTED]"

_BEARER_PATTERN = re.compile(
    r"(?i)\b(Bearer)\s+([A-Za-z0-9\-._~+/]{6,}=*)"
)
_INLINE_SECRET_PATTERN = re.compile(
    r"(?i)\b(api[_-]?key|secret|token|password|passwd|access[_-]?token)\s*([:=])\s*([^\s,;\"']+)"
)
_PREFIXED_KEY_PATTERN = re.compile(
    r"\b(?:sk|pk|rk|ghp|gho|xoxb|xoxp)-[A-Za-z0-9_\-]{8,}\b"
)

SENSITIVE_FIELD_NAMES = frozenset(
    {
        "authorization",
        "x-api-key",
        "api_key",
        "apikey",
        "secret",
        "client_secret",
        "password",
        "passwd",
        "token",
        "access_token",
        "refresh_token",
        "bearer_token",
        "private_key",
    }
)


class PathTraversalError(ValueError):
    """Raised when a requested path attempts to escape its allowed base directory."""


@dataclass(frozen=True)
class RateLimitDecision:
    """Outcome of a single sliding-window rate limit check."""

    allowed: bool
    limit: int
    remaining: int
    reset_after_seconds: float


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter."""

    def __init__(
        self,
        max_requests: int = 120,
        window_seconds: float = 60.0,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if max_requests < 1:
            raise ValueError("max_requests must be >= 1")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be > 0")
        self.max_requests = max_requests
        self.window_seconds = float(window_seconds)
        self._clock = clock or time.monotonic
        self._lock = threading.RLock()
        self._buckets: dict[str, deque[float]] = {}
        self._total_allowed = 0
        self._total_blocked = 0

    def allow(self, key: str) -> RateLimitDecision:
        """Record a request for key if within the sliding window, else deny."""
        now = self._clock()
        cutoff = now - self.window_seconds

        with self._lock:
            bucket = self._buckets.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= self.max_requests:
                self._total_blocked += 1
                oldest = bucket[0]
                reset_after = max(0.0, (oldest + self.window_seconds) - now)
                return RateLimitDecision(
                    allowed=False,
                    limit=self.max_requests,
                    remaining=0,
                    reset_after_seconds=round(reset_after, 3),
                )

            bucket.append(now)
            self._total_allowed += 1
            remaining = max(0, self.max_requests - len(bucket))
            oldest = bucket[0]
            reset_after = max(0.0, (oldest + self.window_seconds) - now)
            return RateLimitDecision(
                allowed=True,
                limit=self.max_requests,
                remaining=remaining,
                reset_after_seconds=round(reset_after, 3),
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
        """Return live telemetry for the security report."""
        with self._lock:
            return {
                "algorithm": "sliding_window",
                "max_requests": self.max_requests,
                "window_seconds": self.window_seconds,
                "active_keys": len(self._buckets),
                "total_allowed": self._total_allowed,
                "total_blocked": self._total_blocked,
            }


def redact_secrets(text: str) -> str:
    """Redact Bearer tokens, prefixed API keys, and inline credentials from text."""
    if not text:
        return text
    redacted = _BEARER_PATTERN.sub(rf"\1 {REDACTED}", text)
    redacted = _PREFIXED_KEY_PATTERN.sub(REDACTED, redacted)
    redacted = _INLINE_SECRET_PATTERN.sub(rf"\1\2{REDACTED}", redacted)
    return redacted


def redact_mapping(value: Any) -> Any:
    """Recursively redact sensitive keys and Bearer tokens in mappings and lists."""
    if isinstance(value, str):
        return redact_secrets(value)
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for k, v in value.items():
            key_lower = str(k).strip().lower()
            if key_lower in SENSITIVE_FIELD_NAMES:
                if isinstance(v, str) and v.lower().startswith("bearer "):
                    sanitized[k] = f"Bearer {REDACTED}"
                else:
                    sanitized[k] = REDACTED
            else:
                sanitized[k] = redact_mapping(v)
        return sanitized
    if isinstance(value, list):
        return [redact_mapping(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_mapping(item) for item in value)
    return value


def resolve_safe_path(base_dir: str | Path, user_path: str | Path) -> Path:
    """Resolve user_path strictly within base_dir, raising PathTraversalError on escape."""
    raw = str(user_path)
    if not raw or not raw.strip():
        raise PathTraversalError("Path must be a non-empty relative path")
    if "\x00" in raw:
        raise PathTraversalError("Null byte detected in path")

    candidate_rel = Path(raw)
    if candidate_rel.is_absolute() or raw.startswith(("/", "\\")):
        raise PathTraversalError(f"Absolute paths are forbidden: {raw}")

    base_resolved = Path(base_dir).resolve()
    target_resolved = (base_resolved / candidate_rel).resolve()

    try:
        target_resolved.relative_to(base_resolved)
    except ValueError as exc:
        raise PathTraversalError(
            f"Path traversal attempt detected: '{raw}' escapes '{base_resolved}'"
        ) from exc

    if target_resolved == base_resolved:
        raise PathTraversalError("Target path must point to a file inside base_dir")

    return target_resolved


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


class BackupResponse(BaseModel):
    """Metadata returned after creating a SQLite backup."""

    filename: str
    size_bytes: int
    sha256: str
    created_at: datetime


class RestoreResponse(BaseModel):
    """Metadata returned after restoring a SQLite backup."""

    filename: str
    restored: bool
    sha256: str
    restored_at: datetime


class SecurityReportResponse(BaseModel):
    """Structured security posture report for GET /api/v1/ops/security-report."""

    service: str
    version: str
    environment: str
    status: str = Field(default="hardened")
    generated_at: datetime
    controls: dict[str, dict[str, Any]]
    rate_limiter: dict[str, Any]
    audit_integrity: dict[str, Any]
    wired_capabilities: list[str]
    findings: list[dict[str, Any]] = Field(default_factory=list)


class BackupManager:
    """Path-traversal-guarded backup and restore manager for TenantStore."""

    def __init__(self, store: TenantStore, backup_dir: str | Path) -> None:
        self.store = store
        self.backup_dir = Path(backup_dir).resolve()
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        self._backups_created = 0
        self._restores_completed = 0

    def create_backup(self, filename: str = "backup.db") -> BackupResponse:
        target = resolve_safe_path(self.backup_dir, filename)
        self.store.backup_to(target)
        self._backups_created += 1
        return BackupResponse(
            filename=target.relative_to(self.backup_dir).as_posix(),
            size_bytes=target.stat().st_size,
            sha256=_sha256_file(target),
            created_at=datetime.now(UTC),
        )

    def restore_backup(self, filename: str = "backup.db") -> RestoreResponse:
        source = resolve_safe_path(self.backup_dir, filename)
        self.store.restore_from(source)
        self._restores_completed += 1
        return RestoreResponse(
            filename=source.relative_to(self.backup_dir).as_posix(),
            restored=True,
            sha256=_sha256_file(source),
            restored_at=datetime.now(UTC),
        )

    def stats(self) -> dict[str, Any]:
        return {
            "enabled": True,
            "backups_created": self._backups_created,
            "restores_completed": self._restores_completed,
        }


def build_security_report(
    cfg: Settings,
    store: TenantStore,
    rate_limiter: SlidingWindowRateLimiter,
    backup_manager: BackupManager,
    tenant_id: str | None = None,
) -> SecurityReportResponse:
    """Assemble the live security posture report."""
    tid = tenant_id or cfg.default_tenant_id
    chain_ok, chain_errors = store.verify_audit_chain(tid)
    findings: list[dict[str, Any]] = []
    if not chain_ok:
        findings.append(
            {
                "severity": "HIGH",
                "control": "immutable_audit_ledger",
                "detail": "; ".join(chain_errors),
            }
        )

    return SecurityReportResponse(
        service=cfg.service_name,
        version=cfg.version,
        environment=cfg.environment,
        status="hardened" if not findings else "degraded",
        generated_at=datetime.now(UTC),
        controls={
            "rate_limiting": {
                "enabled": True,
                "algorithm": "sliding_window",
                "max_requests": rate_limiter.max_requests,
                "window_seconds": rate_limiter.window_seconds,
            },
            "secret_redaction": {
                "enabled": True,
                "patterns": ["bearer_token", "prefixed_api_key", "inline_credentials"],
            },
            "path_traversal_guard": {
                "enabled": True,
                "enforced_on": ["ops.backup", "ops.restore"],
            },
            "tenant_isolation": {
                "enabled": True,
                "scope": "tenant_id_partitioned_sqlite",
            },
            "immutable_audit_ledger": {
                "enabled": True,
                "hash_chained": True,
                "verified": chain_ok,
            },
            "backup_restore": backup_manager.stats(),
            "cors_and_csp": {
                "enabled": True,
                "private_network_access": True,
            },
        },
        rate_limiter=rate_limiter.stats(),
        audit_integrity={
            "tenant_id": tid,
            "valid": chain_ok,
            "errors": chain_errors,
        },
        wired_capabilities=[cap.id for cap in cfg.wired_capabilities],
        findings=findings,
    )


def retry_after_header(reset_after_seconds: float) -> str:
    """Format Retry-After header as a positive integer number of seconds."""
    return str(max(1, math.ceil(reset_after_seconds)))
