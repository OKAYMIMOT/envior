"""PR 21.4 — Secrets management: secure secret injection and leakage prevention.

Provides server-side secret vaulting, scoped execution injection, and
redaction/leakage checks for prompts, logs, artifacts, and exports.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class SecretAccessDeniedError(PermissionError):
    """Raised when an unauthorized actor or scope requests a secret."""


class SecretLeakageError(ValueError):
    """Raised when a secret is detected in a disallowed output surface."""


class SecretScope(str, Enum):
    EXECUTION = "execution"
    PROMPT = "prompt"
    LOG = "log"
    ARTIFACT = "artifact"
    EXPORT = "export"


_SENSITIVE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bsk-[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bBearer\s+[A-Za-z0-9\-._~+/]+=*\b", re.IGNORECASE),
    re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"
    ),
)

_REDACTED = "[REDACTED]"


@dataclass(frozen=True)
class SecretRecord:
    name: str
    value: str
    allowed_scopes: frozenset[SecretScope] = field(
        default_factory=lambda: frozenset({SecretScope.EXECUTION})
    )


class SecretVault:
    """Server-side secret store with scoped injection and leakage prevention."""

    def __init__(self) -> None:
        self._secrets: dict[str, SecretRecord] = {}

    def register_secret(
        self,
        name: str,
        value: str,
        allowed_scopes: frozenset[SecretScope] | None = None,
    ) -> None:
        if not name or not name.strip():
            raise ValueError("Secret name must be non-empty")
        if not value:
            raise ValueError("Secret value must be non-empty")
        scopes = (
            allowed_scopes
            if allowed_scopes is not None
            else frozenset({SecretScope.EXECUTION})
        )
        self._secrets[name] = SecretRecord(
            name=name, value=value, allowed_scopes=scopes
        )

    def inject_into_env(
        self,
        secret_names: list[str] | tuple[str, ...],
        base_env: dict[str, str] | None = None,
        *,
        actor_authorized: bool = False,
    ) -> dict[str, str]:
        """Inject authorized execution-scoped secrets into an environment dict."""
        if not actor_authorized:
            raise SecretAccessDeniedError(
                "Actor is not authorized for secret injection"
            )
        env = dict(base_env) if base_env is not None else {}
        for name in secret_names:
            record = self._secrets.get(name)
            if record is None:
                raise SecretAccessDeniedError(f"Unknown secret: {name!r}")
            if SecretScope.EXECUTION not in record.allowed_scopes:
                raise SecretAccessDeniedError(
                    f"Secret {name!r} is not permitted for execution injection"
                )
            env[name] = record.value
        return env

    def redact_text(self, text: str) -> str:
        """Redact all registered secret values and common secret patterns."""
        result = text
        for record in sorted(
            self._secrets.values(), key=lambda r: len(r.value), reverse=True
        ):
            if record.value in result:
                result = result.replace(record.value, _REDACTED)
        for pattern in _SENSITIVE_PATTERNS:
            result = pattern.sub(_REDACTED, result)
        return result

    def assert_no_secret_leak(self, text: str, target_scope: SecretScope) -> None:
        """Raise SecretLeakageError if any secret or pattern appears in text."""
        if target_scope == SecretScope.EXECUTION:
            return
        for record in self._secrets.values():
            if record.value in text:
                raise SecretLeakageError(
                    f"Secret {record.name!r} leaked into {target_scope.value}"
                )
        for pattern in _SENSITIVE_PATTERNS:
            if pattern.search(text):
                raise SecretLeakageError(
                    f"Sensitive credential pattern leaked into {target_scope.value}"
                )

    def sanitize_prompt(self, prompt: str) -> str:
        return self.redact_text(prompt)

    def sanitize_log(self, log_line: str) -> str:
        return self.redact_text(log_line)

    def sanitize_artifact(self, content: str) -> str:
        return self.redact_text(content)

    def sanitize_export(self, content: str) -> str:
        return self.redact_text(content)

    def sanitize_dict(self, data: dict[str, Any]) -> dict[str, Any]:
        """Recursively redact secret values inside nested dicts and lists."""
        return {k: self._sanitize_value(v) for k, v in data.items()}

    def _sanitize_value(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.redact_text(value)
        if isinstance(value, dict):
            return self.sanitize_dict(value)
        if isinstance(value, list):
            return [self._sanitize_value(item) for item in value]
        if isinstance(value, tuple):
            return tuple(self._sanitize_value(item) for item in value)
        return value
