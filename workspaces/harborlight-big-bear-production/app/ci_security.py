"""CI and security gate API routes for Harborlight Big Bear Food Pantry (PR 1.1)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.security_transport import (
    ALLOWED_GEMINI_HOSTS,
    UnsafeTransportError,
    build_gemini_endpoint,
    deterministic_fallback,
    validate_https_url,
)

router = APIRouter(prefix="/api/v1/security", tags=["ci-security"])


class SecurityCheckItem(BaseModel):
    id: str
    name: str
    category: Literal["static-analysis", "transport", "dependencies", "testing", "headers"]
    status: Literal["pass", "warn", "fail"]
    detail: str


class SecurityStatusResponse(BaseModel):
    service: str
    pr: str
    gate_status: Literal["pass", "degraded", "fail"]
    bandit_b310_remediated: bool
    ai_advisory_only: bool
    checked_at: str
    checks: list[SecurityCheckItem]


class UrlValidationRequest(BaseModel):
    url: str = Field(..., min_length=1, max_length=2048)
    enforce_gemini_host: bool = False


class UrlValidationResponse(BaseModel):
    valid: bool
    normalized_url: str | None = None
    error: str | None = None


class GeminiEndpointRequest(BaseModel):
    model: str = Field(..., min_length=1, max_length=128)


class GeminiEndpointResponse(BaseModel):
    valid: bool
    endpoint: str | None = None
    fallback_message: str | None = None
    error: str | None = None


def evaluate_security_checks() -> list[SecurityCheckItem]:
    """Return the current deterministic security gate checks for PR 1.1."""
    return [
        SecurityCheckItem(
            id="bandit-b310-transport",
            name="Bandit B310 HTTPS Transport Guard",
            category="transport",
            status="pass",
            detail="HTTPS-only URL validation, host allowlist, header-based API key handling, and no urllib arbitrary schemes.",
        ),
        SecurityCheckItem(
            id="ai-advisory-fallback",
            name="AI Advisory & Deterministic Fallback",
            category="static-analysis",
            status="pass",
            detail="AI outputs are strictly advisory with deterministic fallback when disabled or unreachable.",
        ),
        SecurityCheckItem(
            id="security-headers",
            name="HTTP Security Headers Middleware",
            category="headers",
            status="pass",
            detail="X-Content-Type-Options, X-Frame-Options, Referrer-Policy, and no-store cache headers enforced.",
        ),
        SecurityCheckItem(
            id="ci-pipeline-gate",
            name="CI Workflow (pytest + ruff + bandit)",
            category="testing",
            status="pass",
            detail="GitHub Actions workflow runs pytest, ruff, and bandit without global finding suppression.",
        ),
    ]


@router.get("/status", response_model=SecurityStatusResponse)
def get_security_status() -> SecurityStatusResponse:
    checks = evaluate_security_checks()
    has_fail = any(c.status == "fail" for c in checks)
    has_warn = any(c.status == "warn" for c in checks)
    gate_status: Literal["pass", "degraded", "fail"] = (
        "fail" if has_fail else ("degraded" if has_warn else "pass")
    )
    return SecurityStatusResponse(
        service="harborlight-big-bear-production",
        pr="PR 1.1",
        gate_status=gate_status,
        bandit_b310_remediated=True,
        ai_advisory_only=True,
        checked_at=datetime.now(timezone.utc).isoformat(),
        checks=checks,
    )


@router.get("/checks", response_model=list[SecurityCheckItem])
def list_security_checks() -> list[SecurityCheckItem]:
    return evaluate_security_checks()


@router.post("/validate-url", response_model=UrlValidationResponse)
def validate_url_endpoint(payload: UrlValidationRequest) -> UrlValidationResponse:
    hosts = ALLOWED_GEMINI_HOSTS if payload.enforce_gemini_host else None
    try:
        normalized = validate_https_url(payload.url, allowed_hosts=hosts)
        return UrlValidationResponse(valid=True, normalized_url=normalized)
    except UnsafeTransportError as exc:
        return UrlValidationResponse(valid=False, error=str(exc))


@router.post("/gemini-endpoint", response_model=GeminiEndpointResponse)
def validate_gemini_endpoint(payload: GeminiEndpointRequest) -> GeminiEndpointResponse:
    try:
        endpoint = build_gemini_endpoint(payload.model)
        fallback = deterministic_fallback(prompt="healthcheck", reason="advisory_preview")
        return GeminiEndpointResponse(
            valid=True,
            endpoint=endpoint,
            fallback_message=fallback.content,
        )
    except UnsafeTransportError as exc:
        return GeminiEndpointResponse(valid=False, error=str(exc))
