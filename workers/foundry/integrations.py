"""PR 13.7 — Integrations: external adapters with explicit scopes, rate limits, secrets, and failure behavior."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from typing import Any

from workers.foundry.assembler import validate_identifier, validate_project_name
from workers.foundry.reuse_first_assembly import (
    ReuseAssemblyResult,
    assemble_reuse_first,
)

ALLOWED_FALLBACK_MODES = frozenset({"fail_closed", "degrade", "queue_retry"})


@dataclass(frozen=True)
class ScopePolicy:
    """Explicit permission scopes for an external integration."""

    scopes: tuple[str, ...]
    least_privilege: bool = True


@dataclass(frozen=True)
class RateLimitPolicy:
    """Rate limit configuration for an external integration."""

    requests_per_minute: int
    burst_limit: int


@dataclass(frozen=True)
class SecretRef:
    """Reference to an external secret (never stores raw secret values)."""

    env_var: str
    provider: str
    required: bool = True


@dataclass(frozen=True)
class FailurePolicy:
    """Timeout, retry, and fallback behavior for an external integration."""

    timeout_seconds: float = 10.0
    max_retries: int = 2
    fallback_mode: str = "fail_closed"


@dataclass(frozen=True)
class IntegrationAdapterSpec:
    """External integration adapter specification."""

    name: str
    provider: str
    scope_policy: ScopePolicy
    rate_limit: RateLimitPolicy
    secret_ref: SecretRef
    failure_policy: FailurePolicy = FailurePolicy()
    reused_capability: str | None = None
    approval_gated: bool = True
    sandbox_tested: bool = True


@dataclass(frozen=True)
class IntegrationAssemblyResult:
    """Result of assembling external integrations."""

    project_name: str
    adapters: tuple[IntegrationAdapterSpec, ...]
    reuse_result: ReuseAssemblyResult

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_name": self.project_name,
            "adapters": [asdict(adapter) for adapter in self.adapters],
            "reuse_result": self.reuse_result.to_dict(),
        }


def _validate_adapter(adapter: IntegrationAdapterSpec) -> None:
    validate_identifier(adapter.name)
    if not adapter.provider.strip():
        raise ValueError(f"Adapter {adapter.name!r} must define a non-empty provider")
    if not adapter.scope_policy.scopes or any(not s.strip() for s in adapter.scope_policy.scopes):
        raise ValueError(f"Adapter {adapter.name!r} must define explicit non-empty scopes")
    if adapter.rate_limit.requests_per_minute <= 0 or adapter.rate_limit.burst_limit <= 0:
        raise ValueError(f"Adapter {adapter.name!r} must define positive rate limits")
    if not adapter.secret_ref.env_var.strip():
        raise ValueError(f"Adapter {adapter.name!r} must define a secret env_var reference")
    if adapter.failure_policy.timeout_seconds <= 0:
        raise ValueError(f"Adapter {adapter.name!r} timeout_seconds must be positive")
    if adapter.failure_policy.max_retries < 0:
        raise ValueError(f"Adapter {adapter.name!r} max_retries cannot be negative")
    if adapter.failure_policy.fallback_mode not in ALLOWED_FALLBACK_MODES:
        raise ValueError(
            f"Adapter {adapter.name!r} has invalid fallback_mode {adapter.failure_policy.fallback_mode!r}"
        )
    if not adapter.approval_gated:
        raise ValueError(
            f"Adapter {adapter.name!r} must be approval_gated for external side effects"
        )
    if not adapter.sandbox_tested:
        raise ValueError(f"Adapter {adapter.name!r} must be sandbox_tested before assembly")


def assemble_integrations(
    project_name: str,
    adapters: Sequence[IntegrationAdapterSpec],
) -> IntegrationAssemblyResult:
    """Assemble external integration adapters with reuse-first capability resolution."""
    validate_project_name(project_name)
    if not adapters:
        raise ValueError("At least one integration adapter is required")

    seen: set[str] = set()
    for adapter in adapters:
        _validate_adapter(adapter)
        if adapter.name in seen:
            raise ValueError(f"Duplicate adapter name: {adapter.name!r}")
        seen.add(adapter.name)

    reuse_result = assemble_reuse_first(project_name=project_name)
    return IntegrationAssemblyResult(
        project_name=project_name,
        adapters=tuple(adapters),
        reuse_result=reuse_result,
    )


def execute_adapter_in_sandbox(
    adapter: IntegrationAdapterSpec,
    payload: dict[str, Any],
    *,
    approved: bool,
    mock_transport: Callable[[IntegrationAdapterSpec, dict[str, Any]], dict[str, Any]],
) -> dict[str, Any]:
    """Execute an integration adapter against a mock/sandbox transport with approval gating."""
    _validate_adapter(adapter)
    if not approved:
        raise PermissionError(
            f"External side effect for adapter {adapter.name!r} requires approval"
        )

    response = mock_transport(adapter, payload)
    return {
        "status": "ok",
        "adapter": adapter.name,
        "provider": adapter.provider,
        "reused_capability": adapter.reused_capability,
        "response": response,
    }
