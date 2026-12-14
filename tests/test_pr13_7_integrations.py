"""Unit tests for PR 13.7 — Integrations."""

from __future__ import annotations

import pytest

from workers.foundry.integrations import (
    FailurePolicy,
    IntegrationAdapterSpec,
    RateLimitPolicy,
    ScopePolicy,
    SecretRef,
    assemble_integrations,
    execute_adapter_in_sandbox,
)


def _sample_adapters() -> tuple[IntegrationAdapterSpec, ...]:
    return (
        IntegrationAdapterSpec(
            name="stripe_billing",
            provider="stripe",
            reused_capability="stripe-python-api-subsystem",
            scope_policy=ScopePolicy(scopes=("billing:read", "charges:write")),
            rate_limit=RateLimitPolicy(requests_per_minute=120, burst_limit=20),
            secret_ref=SecretRef(env_var="STRIPE_API_KEY", provider="stripe"),
            failure_policy=FailurePolicy(
                timeout_seconds=10.0, max_retries=2, fallback_mode="fail_closed"
            ),
        ),
        IntegrationAdapterSpec(
            name="resend_email",
            provider="resend",
            reused_capability="resend-python-container-blueprint",
            scope_policy=ScopePolicy(scopes=("emails:send",)),
            rate_limit=RateLimitPolicy(requests_per_minute=60, burst_limit=10),
            secret_ref=SecretRef(env_var="RESEND_API_KEY", provider="resend"),
            failure_policy=FailurePolicy(
                timeout_seconds=5.0, max_retries=1, fallback_mode="queue_retry"
            ),
        ),
    )


def test_assemble_integrations_success_with_reuse_first() -> None:
    result = assemble_integrations(project_name="envior-demo", adapters=_sample_adapters())
    assert result.project_name == "envior-demo"
    assert len(result.adapters) == 2
    assert result.reuse_result.to_dict()
    payload = result.to_dict()
    assert payload["adapters"][0]["reused_capability"] == "stripe-python-api-subsystem"


def test_rejects_missing_scopes_or_invalid_rate_limits() -> None:
    bad_scope = IntegrationAdapterSpec(
        name="qdrant_vec",
        provider="qdrant",
        reused_capability="qdrant-client-data-models",
        scope_policy=ScopePolicy(scopes=()),
        rate_limit=RateLimitPolicy(requests_per_minute=60, burst_limit=10),
        secret_ref=SecretRef(env_var="QDRANT_API_KEY", provider="qdrant"),
    )
    with pytest.raises(ValueError, match="explicit non-empty scopes"):
        assemble_integrations(project_name="envior-demo", adapters=[bad_scope])

    bad_rate = IntegrationAdapterSpec(
        name="qdrant_vec",
        provider="qdrant",
        reused_capability="qdrant-client-data-models",
        scope_policy=ScopePolicy(scopes=("vectors:read",)),
        rate_limit=RateLimitPolicy(requests_per_minute=0, burst_limit=10),
        secret_ref=SecretRef(env_var="QDRANT_API_KEY", provider="qdrant"),
    )
    with pytest.raises(ValueError, match="positive rate limits"):
        assemble_integrations(project_name="envior-demo", adapters=[bad_rate])


def test_rejects_unapproved_or_untested_adapter() -> None:
    unapproved = IntegrationAdapterSpec(
        name="stripe_billing",
        provider="stripe",
        scope_policy=ScopePolicy(scopes=("billing:read",)),
        rate_limit=RateLimitPolicy(requests_per_minute=60, burst_limit=10),
        secret_ref=SecretRef(env_var="STRIPE_API_KEY", provider="stripe"),
        approval_gated=False,
    )
    with pytest.raises(ValueError, match="approval_gated"):
        assemble_integrations(project_name="envior-demo", adapters=[unapproved])

    untested = IntegrationAdapterSpec(
        name="stripe_billing",
        provider="stripe",
        scope_policy=ScopePolicy(scopes=("billing:read",)),
        rate_limit=RateLimitPolicy(requests_per_minute=60, burst_limit=10),
        secret_ref=SecretRef(env_var="STRIPE_API_KEY", provider="stripe"),
        sandbox_tested=False,
    )
    with pytest.raises(ValueError, match="sandbox_tested"):
        assemble_integrations(project_name="envior-demo", adapters=[untested])


def test_rejects_duplicate_adapter_names() -> None:
    adapter = _sample_adapters()[0]
    with pytest.raises(ValueError, match="Duplicate adapter name"):
        assemble_integrations(project_name="envior-demo", adapters=[adapter, adapter])


def test_execute_adapter_in_sandbox_requires_approval_and_uses_mock() -> None:
    adapter = _sample_adapters()[0]

    def mock_transport(
        spec: IntegrationAdapterSpec, payload: dict[str, object]
    ) -> dict[str, object]:
        return {"mocked": True, "provider": spec.provider, "echo": payload}

    with pytest.raises(PermissionError, match="requires approval"):
        execute_adapter_in_sandbox(
            adapter, {"amount": 100}, approved=False, mock_transport=mock_transport
        )

    res = execute_adapter_in_sandbox(
        adapter, {"amount": 100}, approved=True, mock_transport=mock_transport
    )
    assert res["status"] == "ok"
    assert res["adapter"] == "stripe_billing"
    assert res["response"]["mocked"] is True
