"""Session bootstrap, status, and auto-refresh routes for Control Plane authentication."""

from __future__ import annotations

import hmac
import os
import time

from fastapi import APIRouter, Header, HTTPException, status
from pydantic import BaseModel

from app.auth import sign_hs256_jwt, verify_hs256_jwt
from packages.common_models.rbac import Role

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

SESSION_TTL_SECONDS = int(os.getenv("ENVIOR_SESSION_TTL_SECONDS", str(12 * 3600)))


class SessionRequest(BaseModel):
    token: str


class SessionResponse(BaseModel):
    access_token: str
    expires_at: int
    role: str
    auth_mode: str


class AuthStatusResponse(BaseModel):
    auth_mode: str
    authenticated: bool
    role: str | None = None
    expires_at: int | None = None


def _resolve_auth_mode() -> str:
    return os.getenv("ENVIOR_AUTH_MODE", "dev")


def _issue_session_token(secret: str, role: str) -> tuple[str, int]:
    now = int(time.time())
    exp = now + SESSION_TTL_SECONDS
    token = sign_hs256_jwt(
        {"sub": "envior-dashboard", "role": role, "iat": now, "exp": exp}, secret
    )
    return token, exp


@router.get("/status", response_model=AuthStatusResponse)
def get_auth_status(authorization: str | None = Header(default=None)) -> AuthStatusResponse:
    """Report current authentication mode and whether the caller's Bearer token is valid."""
    auth_mode = _resolve_auth_mode()
    if auth_mode == "dev":
        return AuthStatusResponse(
            auth_mode="dev",
            authenticated=True,
            role=Role.DEVELOPER.value,
            expires_at=None,
        )

    if not authorization or not authorization.startswith("Bearer "):
        return AuthStatusResponse(auth_mode=auth_mode, authenticated=False)

    provided = authorization.removeprefix("Bearer ").strip()
    if auth_mode == "token":
        expected = os.getenv("ENVIOR_API_TOKEN", "")
        if not expected:
            return AuthStatusResponse(auth_mode=auth_mode, authenticated=False)
        role_value = os.getenv("ENVIOR_API_TOKEN_ROLE", Role.PLATFORM_ADMIN.value)
        if hmac.compare_digest(provided, expected):
            return AuthStatusResponse(auth_mode=auth_mode, authenticated=True, role=role_value)
        if provided.count(".") == 2:
            try:
                claims = verify_hs256_jwt(provided, expected)
                exp = claims.get("exp")
                return AuthStatusResponse(
                    auth_mode=auth_mode,
                    authenticated=True,
                    role=str(claims.get("role") or role_value),
                    expires_at=int(exp) if isinstance(exp, int | float) else None,
                )
            except HTTPException:
                return AuthStatusResponse(auth_mode=auth_mode, authenticated=False)
        return AuthStatusResponse(auth_mode=auth_mode, authenticated=False)

    if auth_mode in {"jwt", "oidc"}:
        secret = os.getenv("ENVIOR_JWT_SECRET", "")
        if not secret:
            return AuthStatusResponse(auth_mode=auth_mode, authenticated=False)
        try:
            claims = verify_hs256_jwt(provided, secret)
            exp = claims.get("exp")
            return AuthStatusResponse(
                auth_mode=auth_mode,
                authenticated=True,
                role=str(claims.get("role") or Role.DEVELOPER.value),
                expires_at=int(exp) if isinstance(exp, int | float) else None,
            )
        except HTTPException:
            return AuthStatusResponse(auth_mode=auth_mode, authenticated=False)

    return AuthStatusResponse(auth_mode=auth_mode, authenticated=False)


@router.post("/session", response_model=SessionResponse)
def create_auth_session(payload: SessionRequest) -> SessionResponse:
    """Exchange a valid API Bearer token for an auto-refreshing session JWT."""
    auth_mode = _resolve_auth_mode()
    provided = payload.token.strip()
    if auth_mode == "dev":
        role = Role.PLATFORM_ADMIN.value
        return SessionResponse(
            access_token=provided or "dev-session",
            expires_at=int(time.time()) + SESSION_TTL_SECONDS,
            role=role,
            auth_mode="dev",
        )

    if auth_mode == "token":
        expected = os.getenv("ENVIOR_API_TOKEN", "")
        if not expected:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="ENVIOR_API_TOKEN is not configured.",
            )
        role = os.getenv("ENVIOR_API_TOKEN_ROLE", Role.PLATFORM_ADMIN.value)
        if hmac.compare_digest(provided, expected):
            access_token, exp = _issue_session_token(expected, role)
            return SessionResponse(
                access_token=access_token,
                expires_at=exp,
                role=role,
                auth_mode=auth_mode,
            )
        if provided.count(".") == 2:
            claims = verify_hs256_jwt(provided, expected)
            resolved_role = str(claims.get("role") or role)
            access_token, exp = _issue_session_token(expected, resolved_role)
            return SessionResponse(
                access_token=access_token,
                expires_at=exp,
                role=resolved_role,
                auth_mode=auth_mode,
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API token.",
        )

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=f"Session exchange is not enabled for auth mode '{auth_mode}'.",
    )


@router.post("/refresh", response_model=SessionResponse)
def refresh_auth_session(authorization: str | None = Header(default=None)) -> SessionResponse:
    """Refresh an active Bearer token or session JWT before it expires."""
    auth_mode = _resolve_auth_mode()
    if auth_mode == "dev":
        return SessionResponse(
            access_token="dev-session",
            expires_at=int(time.time()) + SESSION_TTL_SECONDS,
            role=Role.PLATFORM_ADMIN.value,
            auth_mode="dev",
        )

    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Bearer token.",
        )

    provided = authorization.removeprefix("Bearer ").strip()
    if auth_mode == "token":
        expected = os.getenv("ENVIOR_API_TOKEN", "")
        if not expected:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="ENVIOR_API_TOKEN is not configured.",
            )
        role = os.getenv("ENVIOR_API_TOKEN_ROLE", Role.PLATFORM_ADMIN.value)
        if hmac.compare_digest(provided, expected):
            access_token, exp = _issue_session_token(expected, role)
            return SessionResponse(
                access_token=access_token,
                expires_at=exp,
                role=role,
                auth_mode=auth_mode,
            )
        if provided.count(".") == 2:
            claims = verify_hs256_jwt(provided, expected)
            resolved_role = str(claims.get("role") or role)
            access_token, exp = _issue_session_token(expected, resolved_role)
            return SessionResponse(
                access_token=access_token,
                expires_at=exp,
                role=resolved_role,
                auth_mode=auth_mode,
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired API token.",
        )

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=f"Session refresh is not enabled for auth mode '{auth_mode}'.",
    )
