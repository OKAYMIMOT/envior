"""Fail-closed identity, RBAC, tenant isolation, and rate-limit guard for DscvrySrch (PR 1).

Enforces:
- Server-side bearer token authentication (never trusts caller-supplied X-Tenant-Id).
- Cross-tenant spoofing rejection (403 Forbidden).
- Role-based least privilege (viewer=read-only, researcher=discovery CRUD, operator/admin=factory).
- Request body size limits (413) and rate limits (429).
- Audit logging for every denied or mutating request.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse

from packages.dscvrysrch.security_ops import AuditLogStore, RateLimiter

PUBLIC_PATHS: frozenset[str] = frozenset(
    {
        "/",
        "/ui",
        "/health",
        "/ready",
        "/version",
        "/openapi.json",
        "/docs",
        "/redoc",
    }
)

MUTATING_METHODS: frozenset[str] = frozenset({"POST", "PUT", "PATCH", "DELETE"})
FACTORY_PREFIXES: tuple[str, ...] = ("/api/v1/factory", "/factory", "/api/v1/autonomous")
FACTORY_ALLOWED_ROLES: frozenset[str] = frozenset({"admin", "operator", "platform_admin"})
WRITE_ALLOWED_ROLES: frozenset[str] = frozenset(
    {"admin", "operator", "platform_admin", "researcher", "analyst", "engineer"}
)


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    """Server-verified principal bound to a single tenant and role."""

    user_id: str
    tenant_id: str
    role: str


class DiscoveryTokenRegistry:
    """Server-side registry mapping bearer tokens to verified principals."""

    def __init__(self, tokens: dict[str, AuthenticatedPrincipal] | None = None) -> None:
        self._tokens: dict[str, AuthenticatedPrincipal] = dict(tokens or {})

    def register(self, token: str, principal: AuthenticatedPrincipal) -> None:
        self._tokens[token] = principal

    def resolve(self, token: str) -> AuthenticatedPrincipal | None:
        return self._tokens.get(token)


def _extract_bearer(request: Request) -> str | None:
    auth = request.headers.get("Authorization", "")
    if not auth:
        return None
    parts = auth.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    return parts[1].strip() or None


def build_auth_guard_middleware(
    *,
    token_registry: DiscoveryTokenRegistry,
    audit_store: AuditLogStore,
    rate_limiter: RateLimiter,
    max_body_bytes: int = 2 * 1024 * 1024,
) -> Any:
    """Return an HTTP middleware enforcing fail-closed authz, tenant isolation, and limits."""

    async def _auth_guard(request: Request, call_next: Any) -> Any:
        path = request.url.path
        if path in PUBLIC_PATHS or path.startswith("/api/v1/tenancy"):
            return await call_next(request)

        # 1. Request size limit
        content_len = request.headers.get("content-length")
        if content_len and content_len.isdigit() and int(content_len) > max_body_bytes:
            audit_store.record(
                actor="anonymous",
                tenant_id="unknown",
                action=f"{request.method} {path}",
                resource=path,
                status="denied",
                details={"reason": "payload_too_large"},
            )
            return JSONResponse(status_code=413, content={"detail": "Request payload too large"})

        # 2. Authenticate via server-side bearer token (fail closed)
        token = _extract_bearer(request)
        principal = token_registry.resolve(token) if token else None
        if principal is None:
            audit_store.record(
                actor="anonymous",
                tenant_id="unknown",
                action=f"{request.method} {path}",
                resource=path,
                status="denied",
                details={"reason": "unauthenticated"},
            )
            return JSONResponse(status_code=401, content={"detail": "Authentication required"})

        # 3. Rate limit per verified principal
        rl = rate_limiter.check(f"{principal.tenant_id}:{principal.user_id}")
        if not rl.allowed:
            audit_store.record(
                actor=principal.user_id,
                tenant_id=principal.tenant_id,
                action=f"{request.method} {path}",
                resource=path,
                status="denied",
                details={"reason": "rate_limited"},
            )
            return JSONResponse(status_code=429, content={"detail": "Rate limit exceeded"})

        # 4. Reject caller-controlled tenant spoofing
        claimed_tenant = request.headers.get("X-Tenant-Id") or request.query_params.get("tenant_id")
        if claimed_tenant and claimed_tenant != principal.tenant_id:
            audit_store.record(
                actor=principal.user_id,
                tenant_id=principal.tenant_id,
                action=f"{request.method} {path}",
                resource=path,
                status="denied",
                details={
                    "reason": "cross_tenant_denied",
                    "token_tenant": principal.tenant_id,
                    "claimed_tenant": claimed_tenant,
                },
            )
            return JSONResponse(
                status_code=403,
                content={"detail": "Cross-tenant access denied"},
            )

        # 5. Role-based least privilege
        role = principal.role.lower()
        if any(path.startswith(prefix) for prefix in FACTORY_PREFIXES):
            if role not in FACTORY_ALLOWED_ROLES:
                audit_store.record(
                    actor=principal.user_id,
                    tenant_id=principal.tenant_id,
                    action=f"{request.method} {path}",
                    resource=path,
                    status="denied",
                    details={"reason": "factory_role_required", "role": role},
                )
                return JSONResponse(
                    status_code=403,
                    content={"detail": "Operator or admin role required for factory execution"},
                )
        elif request.method in MUTATING_METHODS and role not in WRITE_ALLOWED_ROLES:
            audit_store.record(
                actor=principal.user_id,
                tenant_id=principal.tenant_id,
                action=f"{request.method} {path}",
                resource=path,
                status="denied",
                details={"reason": "write_role_required", "role": role},
            )
            return JSONResponse(
                status_code=403,
                content={"detail": "Insufficient role permissions for mutation"},
            )

        request.state.principal = principal
        response = await call_next(request)
        if request.method in MUTATING_METHODS:
            audit_store.record(
                actor=principal.user_id,
                tenant_id=principal.tenant_id,
                action=f"{request.method} {path}",
                resource=path,
                status="allowed" if response.status_code < 400 else "error",
                details={"status_code": response.status_code},
            )
        return response

    return _auth_guard
