"""Security utilities: RBAC, sliding-window rate limiter, secret redaction, and safe path resolution."""

from __future__ import annotations

import re
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Callable

from fastapi import Header, HTTPException, status

ROLE_HIERARCHY: dict[str, int] = {
    "viewer": 1,
    "operator": 2,
    "admin": 3,
}

_SECRET_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"\b(sk-[A-Za-z0-9]{12,})\b"), "[REDACTED]"),
    (re.compile(r"\b(ghp_[A-Za-z0-9]{12,})\b"), "[REDACTED]"),
    (
        re.compile(
            r"((?:api_key|apikey|secret|password|token)\s*[=:]\s*)([^\s,;\"']+)",
            re.IGNORECASE,
        ),
        r"\1[REDACTED]",
    ),
]


def redact_secrets(text: str) -> str:
    """Redact bearer tokens, API keys, and credentials from log/output text."""
    result = text
    for pattern, replacement in _SECRET_PATTERNS:
        result = pattern.sub(replacement, result)
    return result


def safe_resolve_path(base: Path, target: str) -> Path:
    """Resolve `target` within `base`, raising HTTP 400 on path traversal."""
    base_resolved = base.resolve()
    candidate = (base_resolved / target).resolve()
    if not candidate.is_relative_to(base_resolved):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Path traversal blocked",
        )
    return candidate


class SlidingWindowLimiter:
    """In-memory sliding-window rate limiter."""

    def __init__(self, max_requests: int = 60, window_sec: int = 60) -> None:
        self.max_requests = max_requests
        self.window_sec = window_sec
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str, now: float | None = None) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds) for the given rate-limit key."""
        current = time.monotonic() if now is None else now
        cutoff = current - self.window_sec
        bucket = self._hits[key]
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= self.max_requests:
            retry_after = max(1, int(self.window_sec - (current - bucket[0])) + 1)
            return False, retry_after
        bucket.append(current)
        return True, 0

    def reset(self) -> None:
        """Clear all recorded request timestamps."""
        self._hits.clear()


rate_limiter = SlidingWindowLimiter(max_requests=60, window_sec=60)


def require_role(min_role: str) -> Callable[..., str]:
    """FastAPI dependency enforcing minimum RBAC role via X-Role header."""
    if min_role not in ROLE_HIERARCHY:
        raise ValueError(f"Unknown role: {min_role}")

    def _dependency(
        x_role: str | None = Header(default=None, alias="X-Role"),
        x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
    ) -> str:
        role = (x_role or "operator").strip().lower()
        if role not in ROLE_HIERARCHY:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Invalid role: {role}",
            )
        if ROLE_HIERARCHY[role] < ROLE_HIERARCHY[min_role]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{role}' lacks required '{min_role}' permission",
            )
        _ = x_tenant_id
        return role

    return _dependency
