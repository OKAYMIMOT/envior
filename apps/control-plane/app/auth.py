"""RBAC and JWT authentication dependencies for Control Plane routes."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from collections.abc import Callable

from fastapi import Header, HTTPException, status

from packages.common_models.rbac import Permission, Role, has_permission


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def sign_hs256_jwt(payload: dict[str, object], secret: str) -> str:
    """Sign an HS256 JWT token using standard library primitives."""
    header_b64 = _b64url_encode(
        json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8")
    )
    payload_b64 = _b64url_encode(
        json.dumps(payload, separators=(",", ":")).encode("utf-8")
    )
    sig = hmac.new(
        secret.encode("utf-8"),
        f"{header_b64}.{payload_b64}".encode(),
        hashlib.sha256,
    ).digest()
    return f"{header_b64}.{payload_b64}.{_b64url_encode(sig)}"


def verify_hs256_jwt(token: str, secret: str) -> dict[str, object]:
    """Verify an HS256 JWT token and return its payload."""
    parts = token.split(".")
    if len(parts) != 3:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid JWT format.")
    header_b64, payload_b64, sig_b64 = parts
    expected_sig = hmac.new(
        secret.encode("utf-8"),
        f"{header_b64}.{payload_b64}".encode(),
        hashlib.sha256,
    ).digest()
    if not hmac.compare_digest(_b64url_decode(sig_b64), expected_sig):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid JWT signature."
        )
    payload = json.loads(_b64url_decode(payload_b64))
    exp = payload.get("exp")
    if isinstance(exp, int | float) and exp < time.time():
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="JWT expired.")
    return dict(payload)


def require_permission(
    permission: Permission,
    *,
    require_auth: bool = False,
) -> Callable[[str | None, str | None], Role]:
    """Return a FastAPI dependency that enforces the given RBAC permission."""

    def _dependency(
        x_user_role: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> Role:
        auth_mode = os.getenv("ENVIOR_AUTH_MODE", "dev")
        env_name = os.getenv("ENVIOR_ENV", os.getenv("APP_ENV", "development")).lower()
        if auth_mode == "dev" and env_name in {"production", "prod", "staging"}:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="ENVIOR_AUTH_MODE='dev' is not permitted outside local development.",
            )
        if require_auth and auth_mode == "dev" and not authorization and not x_user_role:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required.",
            )
        role_value = x_user_role or Role.DEVELOPER.value
        if auth_mode == "token":
            expected_token = os.getenv("ENVIOR_API_TOKEN", "")
            if not expected_token:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="ENVIOR_API_TOKEN is not configured.",
                )
            if not authorization or not authorization.startswith("Bearer "):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Missing Bearer API token.",
                )
            provided = authorization.removeprefix("Bearer ").strip()
            if hmac.compare_digest(provided, expected_token):
                # Never allow X-User-Role header to escalate privileges in token mode.
                role_value = os.getenv("ENVIOR_API_TOKEN_ROLE", Role.PLATFORM_ADMIN.value)
            elif provided.count(".") == 2:
                claims = verify_hs256_jwt(provided, expected_token)
                role_value = str(
                    claims.get("role")
                    or os.getenv("ENVIOR_API_TOKEN_ROLE", Role.PLATFORM_ADMIN.value)
                )
            else:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid API token.",
                )
        elif auth_mode in {"jwt", "oidc"} or (
            authorization and authorization.startswith("Bearer ")
        ):
            if not authorization or not authorization.startswith("Bearer "):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Missing Bearer token.",
                )
            token = authorization.removeprefix("Bearer ").strip()
            secret = os.getenv("ENVIOR_JWT_SECRET", "")
            if not secret:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="ENVIOR_JWT_SECRET is not configured.",
                )
            claims = verify_hs256_jwt(token, secret)
            if auth_mode == "oidc":
                expected_iss = os.getenv("ENVIOR_OIDC_ISSUER", "")
                expected_aud = os.getenv("ENVIOR_OIDC_AUDIENCE", "")
                if expected_iss and claims.get("iss") != expected_iss:
                    raise HTTPException(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        detail="Invalid OIDC issuer.",
                    )
                if expected_aud and claims.get("aud") != expected_aud:
                    raise HTTPException(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        detail="Invalid OIDC audience.",
                    )
            role_value = str(claims.get("role", ""))

        try:
            role = Role(role_value)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Unknown role: {role_value}",
            ) from exc
        if not has_permission(role, permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{role.value}' lacks permission '{permission.value}'.",
            )
        return role

    return _dependency


def authorize_project_access(
    role: Role,
    permission: Permission,
    *,
    actor_id: str | None,
    project_owner_id: str | None,
    member_ids: set[str] | None = None,
) -> None:
    """Enforce cross-user and cross-project resource ownership boundaries."""
    is_member = bool(
        actor_id
        and (actor_id == project_owner_id or (member_ids is not None and actor_id in member_ids))
    )
    if not has_permission(role, permission, is_project_member=is_member):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Role '{role.value}' is not authorized for '{permission.value}' on this project."
            ),
        )
