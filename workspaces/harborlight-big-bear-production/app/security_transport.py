"""Safe HTTPS transport and Gemini client guardrails (Bandit B310 remediation).

Enforces strict HTTPS-only URLs, allowlisted hosts, validated model identifiers,
explicit timeouts, secret redaction, response validation, and deterministic
fallback when AI is disabled or unreachable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlparse

ALLOWED_SCHEMES = frozenset({"https"})
ALLOWED_GEMINI_HOSTS = frozenset({"generativelanguage.googleapis.com"})
MODEL_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{1,63}$")
DEFAULT_TIMEOUT_SECONDS = 15.0


class UnsafeTransportError(ValueError):
    """Raised when a URL, host, or model identifier violates transport security rules."""


def validate_https_url(url: str, allowed_hosts: frozenset[str] | None = None) -> str:
    """Validate that a URL uses HTTPS, has a valid hostname, and optionally matches an allowlist."""
    if not isinstance(url, str) or not url.strip():
        raise UnsafeTransportError("URL must be a non-empty string.")

    parsed = urlparse(url.strip())
    if parsed.scheme.lower() not in ALLOWED_SCHEMES:
        raise UnsafeTransportError(
            f"Disallowed URL scheme '{parsed.scheme or 'none'}'. Only HTTPS is permitted."
        )
    if not parsed.netloc or not parsed.hostname:
        raise UnsafeTransportError("URL must include a valid hostname.")
    if parsed.username or parsed.password:
        raise UnsafeTransportError("Embedded credentials in URLs are prohibited.")

    host = parsed.hostname.lower()
    if allowed_hosts is not None and host not in allowed_hosts:
        raise UnsafeTransportError(f"Host '{host}' is not in the allowed host list.")

    return parsed.geturl()


def validate_model_name(model: str) -> str:
    """Validate and URL-encode a Gemini model identifier."""
    if not isinstance(model, str) or not MODEL_NAME_RE.match(model.strip()):
        raise UnsafeTransportError(
            "Invalid model identifier; only alphanumeric, dot, hyphen, and underscore are allowed."
        )
    return quote(model.strip(), safe="._-")


def build_gemini_endpoint(model: str, base_url: str = "https://generativelanguage.googleapis.com") -> str:
    """Construct a validated HTTPS Gemini generateContent endpoint without embedding API keys."""
    safe_base = validate_https_url(base_url, allowed_hosts=ALLOWED_GEMINI_HOSTS).rstrip("/")
    safe_model = validate_model_name(model)
    return f"{safe_base}/v1beta/models/{safe_model}:generateContent"


def redact_secrets(text: str, secrets: list[str] | None = None) -> str:
    """Redact API keys and bearer tokens from diagnostic strings."""
    sanitized = re.sub(r"(?i)(api[_-]?key|x-goog-api-key|authorization)\s*[:=]\s*\S+", r"\1=[REDACTED]", text)
    sanitized = re.sub(r"AIza[0-9A-Za-z_-]{10,}", "[REDACTED_KEY]", sanitized)
    for secret in secrets or []:
        if secret:
            sanitized = sanitized.replace(secret, "[REDACTED]")
    return sanitized


@dataclass(frozen=True)
class AdvisoryResponse:
    """Structured advisory response with deterministic fallback metadata."""

    ok: bool
    advisory_only: bool
    source: str
    content: str
    model: str | None = None
    fallback_reason: str | None = None


def deterministic_fallback(prompt: str, reason: str = "ai_disabled") -> AdvisoryResponse:
    """Return a safe, deterministic advisory fallback when AI is disabled or unavailable."""
    summary = (
        "AI assistance is currently unavailable. Core pantry operations remain active; "
        "authorized staff must review and confirm all intake, eligibility, and inventory actions."
    )
    return AdvisoryResponse(
        ok=True,
        advisory_only=True,
        source="deterministic_fallback",
        content=summary,
        model=None,
        fallback_reason=reason,
    )


def validate_ai_response_payload(payload: Any) -> str:
    """Validate and extract text from a Gemini-style response payload."""
    if not isinstance(payload, dict):
        raise UnsafeTransportError("AI response payload must be a JSON object.")
    candidates = payload.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        raise UnsafeTransportError("AI response payload missing candidates.")
    first = candidates[0]
    if not isinstance(first, dict):
        raise UnsafeTransportError("Invalid candidate structure.")
    parts = first.get("content", {}).get("parts", [])
    if not isinstance(parts, list) or not parts:
        raise UnsafeTransportError("AI response candidate missing content parts.")
    text = parts[0].get("text")
    if not isinstance(text, str) or not text.strip():
        raise UnsafeTransportError("AI response text is empty.")
    return text.strip()
