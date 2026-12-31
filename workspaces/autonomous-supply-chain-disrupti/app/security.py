"""Security hardening & operational controls for autonomous-supply-chain-disrupti.

Implements PR 4.1:
- Thread-safe sliding-window rate limiter with FastAPI middleware.
- Bearer-token and secret redaction for strings and structured mappings.
- Path traversal guard for backup/restore operations.
- Backup/restore endpoints and GET /api/v1/ops/security-report.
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

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.config import Settings
from app.store import TenantStore

REDACTED_VALUE = "[REDACTED]"

_BEARER_PATTERN = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]+=*")
_SECRET_TOKEN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("bearer_token", _BEARER_PATTERN),
    ("openai_or_stripe_key", re.compile(r"\b(?:sk|rk|pk)_(?:live|test|proj)?_[A-Za-z0-9_\-]{8,}\b|\bsk-[A-Za-z0-9\-_]{16,}\b")),
    ("github_pat", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{16,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}\b")),
)

_SENSITIVE_KEY_TOKENS: frozenset[str] = frozenset(
    {
        "authorization",
        "api_key",
        "apikey",
        "access_token",
        "refresh_token",
        "secret",
        "client_secret",
        "password",
        "passwd",
        "private_key",
        "bearer",
        "token",
    }
)

_RATE_LIMIT_EXEMPT_PATHS: frozenset[str] = frozenset({"/health", "/ready", "/version"})


class PathTraversalError(ValueError):
    """Raised when a user-supplied path escapes its allowed root directory."""


@dataclass(frozen=True)
class RateLimitDecision:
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
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}
        self._total_requests = 0
        self._blocked_requests = 0

    def check(self, key: str) -> RateLimitDecision:
        """Record a request for `key` if allowed, or reject when window is saturated."""
        now = self._clock()
        cutoff = now - self.window_seconds
        with self._lock:
            self._total_requests += 1
            bucket = self._buckets.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= self.max_requests:
                self._blocked_requests += 1
                oldest = bucket[0]
                reset_after = max(0.0, (oldest + self.window_seconds) - now)
                return RateLimitDecision(
                    allowed=False,
                    limit=self.max_requests,
                    remaining=0,
                    reset_after_seconds=reset_after,
                )

            bucket.append(now)
            remaining = self.max_requests - len(bucket)
            reset_after = max(0.0, (bucket[0] + self.window_seconds) - now)
            return RateLimitDecision(
                allowed=True,
                limit=self.max_requests,
                remaining=remaining,
                reset_after_seconds=reset_after,
            )

    def stats(self) -> dict[str, Any]:
        """Return thread-safe telemetry for the security report."""
        with self._lock:
            return {
                "enabled": True,
                "limit": self.max_requests,
                "window_seconds": self.window_seconds,
                "active_keys": len(self._buckets),
                "total_requests": self._total_requests,
                "blocked_requests": self._blocked_requests,
            }


def redact_secrets(text: str) -> str:
    """Redact Bearer tokens and common secret/API-key formats from a string."""
    if not isinstance(text, str) or not text:
        return text
    redacted = _BEARER_PATTERN.sub(f"Bearer {REDACTED_VALUE}", text)
    for name, pattern in _SECRET_TOKEN_PATTERNS:
        if name == "bearer_token":
            continue
        redacted = pattern.sub(REDACTED_VALUE, redacted)
    return redacted


def _is_sensitive_key(key: str) -> bool:
    normalized = key.strip().lower().replace("-", "_")
    return normalized in _SENSITIVE_KEY_TOKENS or any(
        tok in normalized for tok in ("secret", "password", "token", "api_key", "private_key")
    )


def redact_mapping(data: Any) -> Any:
    """Recursively redact sensitive keys and secret patterns in dicts/lists/strings."""
    if isinstance(data, dict):
        result: dict[str, Any] = {}
        for k, v in data.items():
            key_str = str(k)
            if _is_sensitive_key(key_str):
                if isinstance(v, str) and v.lower().startswith("bearer "):
                    result[key_str] = f"Bearer {REDACTED_VALUE}"
                else:
                    result[key_str] = REDACTED_VALUE
            else:
                result[key_str] = redact_mapping(v)
        return result
    if isinstance(data, list):
        return [redact_mapping(item) for item in data]
    if isinstance(data, tuple):
        return tuple(redact_mapping(item) for item in data)
    if isinstance(data, str):
        return redact_secrets(data)
    return data


def safe_resolve_path(base_dir: str | Path, user_path: str | Path) -> Path:
    """Resolve `user_path` strictly inside `base_dir`, blocking traversal escapes."""
    raw = str(user_path)
    if not raw or not raw.strip():
        raise PathTraversalError("Path must be non-empty")
    if "\x00" in raw:
        raise PathTraversalError("Null byte in path is forbidden")

    # Reject explicit absolute paths or Windows drive-letter paths before joining.
    normalized = raw.replace("\\", "/")
    candidate_raw = Path(normalized)
    if candidate_raw.is_absolute() or (len(raw) >= 2 and raw[1] == ":"):
        raise PathTraversalError(f"Absolute paths are forbidden: {raw}")

    base = Path(base_dir).resolve()
    resolved = (base / normalized).resolve()
    if not resolved.is_relative_to(base):
        raise PathTraversalError(f"Path '{raw}' escapes allowed root '{base}'")
    return resolved


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


class BackupRequest(BaseModel):
    filename: str | None = Field(default=None, max_length=255)


class BackupResponse(BaseModel):
    status: str = "ok"
    filename: str
    size_bytes: int
    sha256: str
    created_at: datetime


class RestoreRequest(BaseModel):
    filename: str = Field(..., min_length=1, max_length=255)


class RestoreResponse(BaseModel):
    status: str = "restored"
    filename: str
    sha256: str
    restored_at: datetime


class SecurityReportResponse(BaseModel):
    service: str
    version: str
    environment: str
    generated_at: datetime
    rate_limiter: dict[str, Any]
    secret_redaction: dict[str, Any]
    path_traversal_guard: dict[str, Any]
    audit_chain_verified: bool | None = None
    audit_chain_errors: list[str] = Field(default_factory=list)
    security_headers: dict[str, str]
    wired_capabilities_count: int


def _client_key_from_request(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def attach_security_middleware(
    application: FastAPI,
    rate_limiter: SlidingWindowRateLimiter,
) -> None:
    """Attach sliding-window rate limiting and baseline security headers middleware."""

    @application.middleware("http")
    async def security_and_rate_limit_middleware(
        request: Request, call_next: Any
    ) -> Response:
        if request.url.path in _RATE_LIMIT_EXEMPT_PATHS:
            response: Response = await call_next(request)
            response.headers.setdefault("X-Content-Type-Options", "nosniff")
            return response

        decision = rate_limiter.check(_client_key_from_request(request))
        if not decision.allowed:
            retry_after = max(1, math.ceil(decision.reset_after_seconds))
            return JSONResponse(
                status_code=429,
                content={"detail": "Rate limit exceeded. Please retry later."},
                headers={
                    "Retry-After": str(retry_after),
                    "X-RateLimit-Limit": str(decision.limit),
                    "X-RateLimit-Remaining": "0",
                    "X-Content-Type-Options": "nosniff",
                },
            )

        response = await call_next(request)
        response.headers.setdefault("X-RateLimit-Limit", str(decision.limit))
        response.headers.setdefault("X-RateLimit-Remaining", str(decision.remaining))
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        return response


def build_ops_router(
    store: TenantStore,
    settings: Settings,
    rate_limiter: SlidingWindowRateLimiter,
) -> APIRouter:
    """Build /api/v1/ops router for backup/restore and security reporting."""
    router = APIRouter(prefix="/api/v1/ops", tags=["ops"])

    @router.post("/backup", response_model=BackupResponse, status_code=201)
    def create_backup(request: BackupRequest | None = None) -> BackupResponse:
        req = request or BackupRequest()
        filename = req.filename or f"backup-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.sqlite"
        try:
            target = safe_resolve_path(settings.backup_dir, filename)
        except PathTraversalError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        written = store.backup_to(target)
        return BackupResponse(
            filename=filename,
            size_bytes=written.stat().st_size,
            sha256=_file_sha256(written),
            created_at=datetime.now(UTC),
        )

    @router.post("/restore", response_model=RestoreResponse)
    def restore_backup(request: RestoreRequest) -> RestoreResponse:
        try:
            source = safe_resolve_path(settings.backup_dir, request.filename)
        except PathTraversalError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if not source.is_file():
            raise HTTPException(status_code=404, detail="Backup file not found")

        digest = _file_sha256(source)
        store.restore_from(source)
        return RestoreResponse(
            filename=request.filename,
            sha256=digest,
            restored_at=datetime.now(UTC),
        )

    @router.get("/security-report", response_model=SecurityReportResponse)
    def security_report(
        tenant_id: str | None = Query(default=None, min_length=1, max_length=128),
    ) -> SecurityReportResponse:
        audit_verified: bool | None = None
        audit_errors: list[str] = []
        if tenant_id is not None:
            audit_verified, audit_errors = store.verify_audit_chain(tenant_id)

        return SecurityReportResponse(
            service=settings.service_name,
            version=settings.version,
            environment=settings.environment,
            generated_at=datetime.now(UTC),
            rate_limiter=rate_limiter.stats(),
            secret_redaction={
                "enabled": True,
                "patterns_active": [name for name, _ in _SECRET_TOKEN_PATTERNS],
                "sensitive_keys_count": len(_SENSITIVE_KEY_TOKENS),
            },
            path_traversal_guard={
                "enabled": True,
                "backup_root": str(Path(settings.backup_dir).resolve()),
            },
            audit_chain_verified=audit_verified,
            audit_chain_errors=audit_errors,
            security_headers={
                "X-Content-Type-Options": "nosniff",
                "Access-Control-Allow-Private-Network": "true",
                "Content-Security-Policy": "frame-ancestors * (UI routes)",
            },
            wired_capabilities_count=len(settings.wired_capabilities),
        )

    return router
