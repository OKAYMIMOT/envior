"""Unit, contract, and API tests for P3-04 Adapter and Integration Synthesis."""

from __future__ import annotations

import ast
import importlib.util
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from packages.common_models.adapter_synthesis import (
    AdapterKind,
    AdapterSynthesisRequest,
    AuthBoundaryMapping,
    AuthScheme,
    CoercionRule,
    ComponentInterfaceContract,
    ErrorTranslationRule,
    FieldMapping,
    FieldType,
    ResiliencePolicy,
    SchemaField,
)
from packages.common_models.capability_contract import (
    CapabilityContract,
    InterfaceContract,
    OperationalBurden,
    OperationalProfile,
    TrustProfile,
)
from workers.foundry.adapter_synthesis import (
    L3_VERIFIED_CAPABILITIES,
    AdapterMappingError,
    apply_schema_transformation,
    contract_from_capability,
    scan_for_embedded_secrets,
    synthesize_adapter,
    to_integration_adapter_spec,
    validate_adapter_mappings,
)
from workers.foundry.integrations import execute_adapter_in_sandbox


def _load_routes_module() -> Any:
    routes_path = (
        Path(__file__).resolve().parents[2]
        / "apps"
        / "control-plane"
        / "app"
        / "adapter_synthesis_routes.py"
    )
    spec = importlib.util.spec_from_file_location("adapter_synthesis_routes", routes_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _exec_generated_module(source: str) -> dict[str, Any]:
    namespace: dict[str, Any] = {}
    exec(compile(source, "<synthesized_adapter>", "exec"), namespace)
    return namespace


def _make_stripe_api_request() -> AdapterSynthesisRequest:
    """Bridge instructor-data-models -> stripe-python-api-subsystem."""
    source = ComponentInterfaceContract(
        component_id="invoice_extractor",
        capability_name="instructor-data-models",
        protocol="python",
        operation="extract_invoice",
        output_schema=[
            SchemaField(name="amount_dollars", field_type=FieldType.STRING, required=True),
            SchemaField(name="currency_code", field_type=FieldType.STRING, required=True),
            SchemaField(name="customer", field_type=FieldType.OBJECT, required=True),
        ],
        input_schema=[
            SchemaField(name="charge_id", field_type=FieldType.STRING, required=True),
            SchemaField(name="paid", field_type=FieldType.BOOLEAN, required=True),
        ],
    )
    target = ComponentInterfaceContract(
        component_id="stripe_billing",
        capability_name="stripe-python-api-subsystem",
        protocol="http",
        operation="POST /v1/charges",
        input_schema=[
            SchemaField(name="amount", field_type=FieldType.INTEGER, required=True),
            SchemaField(name="currency", field_type=FieldType.STRING, required=True),
            SchemaField(name="receipt_email", field_type=FieldType.STRING, required=True),
            SchemaField(name="description", field_type=FieldType.STRING, required=False),
        ],
        output_schema=[
            SchemaField(name="id", field_type=FieldType.STRING, required=True),
            SchemaField(name="status", field_type=FieldType.STRING, required=True),
        ],
        error_codes=["401", "429", "500"],
        auth_scheme=AuthScheme.BEARER_TOKEN,
        required_scopes=["charges:write"],
    )
    return AdapterSynthesisRequest(
        adapter_name="invoice_to_stripe",
        adapter_kind=AdapterKind.API_CLIENT,
        source_contract=source,
        target_contract=target,
        request_mappings=[
            FieldMapping(
                source_path="amount_dollars",
                target_field="amount",
                coercion=CoercionRule.TO_INT,
            ),
            FieldMapping(source_path="currency_code", target_field="currency"),
            FieldMapping(source_path="customer.email", target_field="receipt_email"),
            FieldMapping(
                source_path="",
                target_field="description",
                default_value="ENVIOR synthesized charge",
                required=False,
            ),
        ],
        response_mappings=[
            FieldMapping(source_path="id", target_field="charge_id"),
            FieldMapping(source_path="status", target_field="paid", coercion=CoercionRule.TO_BOOL),
        ],
        auth_boundary=AuthBoundaryMapping(
            scheme=AuthScheme.BEARER_TOKEN,
            secret_env_var="STRIPE_API_KEY",
            header_name="Authorization",
            header_prefix="Bearer ",
            provider="stripe",
            granted_scopes=["charges:write"],
            least_privilege=True,
        ),
        resilience=ResiliencePolicy(
            timeout_seconds=15.0,
            max_retries=2,
            backoff_base_seconds=0.0,
            idempotency_enabled=True,
            idempotency_header="Idempotency-Key",
            fallback_mode="fail_closed",
            error_translations=[
                ErrorTranslationRule(
                    source_error="429",
                    target_error_code="STRIPE_RATE_LIMITED",
                    retryable=True,
                    http_status=429,
                ),
                ErrorTranslationRule(
                    source_error="401",
                    target_error_code="STRIPE_UNAUTHORIZED",
                    retryable=False,
                    http_status=401,
                ),
            ],
        ),
        reused_capabilities=["instructor-data-models", "stripe-python-api-subsystem"],
        base_url_env_var="STRIPE_API_BASE_URL",
    )


def _make_resend_event_request() -> AdapterSynthesisRequest:
    """Bridge openai-swarm-data-models -> resend-python-container-blueprint via event adapter."""
    source = ComponentInterfaceContract(
        component_id="swarm_notifier",
        capability_name="openai-swarm-data-models",
        protocol="event",
        operation="agent.handoff.completed",
        output_schema=[
            SchemaField(name="recipient", field_type=FieldType.STRING, required=True),
            SchemaField(name="summary", field_type=FieldType.STRING, required=True),
        ],
    )
    target = ComponentInterfaceContract(
        component_id="resend_mailer",
        capability_name="resend-python-container-blueprint",
        protocol="event",
        operation="email.dispatch",
        input_schema=[
            SchemaField(name="to", field_type=FieldType.STRING, required=True),
            SchemaField(name="html", field_type=FieldType.STRING, required=True),
        ],
        auth_scheme=AuthScheme.BEARER_TOKEN,
        required_scopes=["emails:send"],
    )
    return AdapterSynthesisRequest(
        adapter_name="swarm_to_resend_event",
        adapter_kind=AdapterKind.EVENT_ADAPTER,
        source_contract=source,
        target_contract=target,
        request_mappings=[
            FieldMapping(source_path="recipient", target_field="to"),
            FieldMapping(source_path="summary", target_field="html"),
        ],
        auth_boundary=AuthBoundaryMapping(
            scheme=AuthScheme.BEARER_TOKEN,
            secret_env_var="RESEND_API_KEY",
            provider="resend",
            granted_scopes=["emails:send"],
        ),
        resilience=ResiliencePolicy(
            timeout_seconds=8.0,
            max_retries=1,
            backoff_base_seconds=0.0,
            idempotency_enabled=True,
            fallback_mode="fail_closed",
            error_translations=[
                ErrorTranslationRule(
                    source_error="TimeoutError",
                    target_error_code="BROKER_TIMEOUT",
                    retryable=True,
                    http_status=504,
                )
            ],
        ),
        reused_capabilities=["openai-swarm-data-models", "resend-python-container-blueprint"],
        event_topic="notifications.email.dispatch",
    )


# ---------------------------------------------------------------------------
# 1. API Client Synthesis & Runtime Contract Verification
# ---------------------------------------------------------------------------


def test_synthesize_api_client_executes_contract_with_retry_auth_and_idempotency(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = _make_stripe_api_request()
    synthesized = synthesize_adapter(request)

    assert synthesized.validation.valid is True
    assert synthesized.secret_scan_passed is True
    assert synthesized.adapter_file.path == "adapters/invoice_to_stripe.py"
    assert synthesized.test_file.path == "tests/test_invoice_to_stripe.py"
    assert "stripe-python-api-subsystem" in synthesized.reused_capabilities

    # Both generated files must parse cleanly as valid Python ASTs
    ast.parse(synthesized.adapter_file.content)
    ast.parse(synthesized.test_file.content)
    assert (
        "def test_invoice_to_stripe_schema_transformation_contract" in synthesized.test_file.content
    )
    assert "def test_invoice_to_stripe_api_client_contract" in synthesized.test_file.content

    # Execute generated adapter module and verify real runtime contract behavior
    ns = _exec_generated_module(synthesized.adapter_file.content)
    adapter_cls = ns["InvoiceToStripeAdapter"]
    auth_err = ns["AdapterAuthError"]
    trans_err = ns["AdapterTranslationError"]

    # Fail closed when secret env var is absent
    monkeypatch.delenv("STRIPE_API_KEY", raising=False)
    adapter_no_key = adapter_cls(
        lambda env: {"id": "ch_1", "status": "true"}, sleep_fn=lambda _: None
    )
    with pytest.raises(auth_err):
        adapter_no_key.invoke(
            {"amount_dollars": "2500", "currency_code": "usd", "customer": {"email": "a@b.com"}}
        )

    # Succeed with retry on transient 429 and verify auth header + idempotency key + schema transform
    monkeypatch.setenv("STRIPE_API_KEY", "runtime-only-token-value")
    attempts = {"count": 0}
    seen_envelopes: list[dict[str, Any]] = []

    class _RateLimitError(RuntimeError):
        status_code = 429

    def mock_transport(envelope: dict[str, Any]) -> dict[str, Any]:
        attempts["count"] += 1
        seen_envelopes.append(envelope)
        if attempts["count"] == 1:
            raise _RateLimitError("rate limited")
        return {"id": "ch_123", "status": "true"}

    adapter = adapter_cls(mock_transport, sleep_fn=lambda _: None)
    result = adapter.invoke(
        {"amount_dollars": "2500", "currency_code": "usd", "customer": {"email": "a@b.com"}},
        idempotency_key="idem-key-001",
    )

    assert attempts["count"] == 2
    assert result == {"charge_id": "ch_123", "paid": True}
    assert seen_envelopes[0]["headers"]["Authorization"] == "Bearer runtime-only-token-value"
    assert seen_envelopes[0]["headers"]["Idempotency-Key"] == "idem-key-001"
    assert seen_envelopes[0]["payload"] == {
        "amount": 2500,
        "currency": "usd",
        "receipt_email": "a@b.com",
        "description": "ENVIOR synthesized charge",
    }

    # Non-retryable 401 translates immediately without retrying
    class _AuthFailError(RuntimeError):
        status_code = 401

    fail_calls = {"count": 0}

    def fail_transport(_: dict[str, Any]) -> dict[str, Any]:
        fail_calls["count"] += 1
        raise _AuthFailError("unauthorized")

    failing_adapter = adapter_cls(fail_transport, sleep_fn=lambda _: None)
    with pytest.raises(trans_err) as exc_info:
        failing_adapter.invoke(
            {"amount_dollars": "100", "currency_code": "usd", "customer": {"email": "x@y.com"}}
        )
    assert fail_calls["count"] == 1
    assert exc_info.value.code == "STRIPE_UNAUTHORIZED"
    assert exc_info.value.http_status == 401


# ---------------------------------------------------------------------------
# 2. Event Adapter Synthesis (Idempotency Deduplication & Dead-Letter)
# ---------------------------------------------------------------------------


def test_synthesize_event_adapter_dedup_and_dead_letter(monkeypatch: pytest.MonkeyPatch) -> None:
    request = _make_resend_event_request()
    synthesized = synthesize_adapter(request)
    assert synthesized.validation.valid is True
    assert synthesized.secret_scan_passed is True

    ns = _exec_generated_module(synthesized.adapter_file.content)
    adapter_cls = ns["SwarmToResendEventAdapter"]
    trans_err = ns["AdapterTranslationError"]

    monkeypatch.setenv("RESEND_API_KEY", "runtime-resend-key")
    published: list[tuple[str, dict[str, Any], dict[str, str]]] = []
    dead_letters: list[tuple[str, dict[str, Any], str]] = []

    def mock_pub(topic: str, payload: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
        published.append((topic, payload, headers))
        return {"published": True}

    adapter = adapter_cls(
        mock_pub,
        dead_letter=lambda t, p, c: dead_letters.append((t, p, c)),
        sleep_fn=lambda _: None,
    )
    first = adapter.emit(
        {"recipient": "dev@envior.app", "summary": "<p>Done</p>"}, event_key="evt-1"
    )
    second = adapter.emit(
        {"recipient": "dev@envior.app", "summary": "<p>Done</p>"}, event_key="evt-1"
    )

    assert first == {"published": True}
    assert second["status"] == "duplicate_skipped"
    assert len(published) == 1
    assert published[0][0] == "notifications.email.dispatch"
    assert published[0][1] == {"to": "dev@envior.app", "html": "<p>Done</p>"}

    # Non-retryable failure routes to dead_letter and raises translated error
    def broken_pub(_t: str, _p: dict[str, Any], _h: dict[str, str]) -> dict[str, Any]:
        raise RuntimeError("broker rejected")

    broken = adapter_cls(
        broken_pub,
        dead_letter=lambda t, p, c: dead_letters.append((t, p, c)),
        sleep_fn=lambda _: None,
    )
    with pytest.raises(trans_err):
        broken.emit({"recipient": "dev@envior.app", "summary": "fail"}, event_key="evt-2")
    assert len(dead_letters) == 1
    assert dead_letters[0][2] == "UPSTREAM_ERROR"


# ---------------------------------------------------------------------------
# 3. Pre-Runtime Validation Failures (Invalid Mappings Fail Before Runtime)
# ---------------------------------------------------------------------------


def test_invalid_mappings_fail_before_runtime() -> None:
    # Missing required target field + incompatible type without coercion + missing scope
    source = ComponentInterfaceContract(
        component_id="qdrant_reader",
        capability_name="qdrant-client-data-models",
        output_schema=[
            SchemaField(name="score_text", field_type=FieldType.STRING, required=True),
        ],
    )
    target = ComponentInterfaceContract(
        component_id="instructor_api",
        capability_name="instructor-api-subsystem",
        input_schema=[
            SchemaField(name="score", field_type=FieldType.FLOAT, required=True),
            SchemaField(name="document_id", field_type=FieldType.STRING, required=True),
        ],
        auth_scheme=AuthScheme.API_KEY_HEADER,
        required_scopes=["extract:run"],
    )
    bad_request = AdapterSynthesisRequest(
        adapter_name="qdrant_to_instructor",
        adapter_kind=AdapterKind.API_CLIENT,
        source_contract=source,
        target_contract=target,
        request_mappings=[
            # Type mismatch (STRING -> FLOAT) without coercion; document_id omitted
            FieldMapping(
                source_path="score_text", target_field="score", coercion=CoercionRule.NONE
            ),
        ],
        auth_boundary=AuthBoundaryMapping(
            scheme=AuthScheme.NONE,
            granted_scopes=[],
        ),
    )

    validation = validate_adapter_mappings(bad_request)
    assert validation.valid is False
    codes = {issue.code for issue in validation.issues if issue.severity == "error"}
    assert "INCOMPATIBLE_FIELD_TYPE" in codes
    assert "MISSING_REQUIRED_TARGET_FIELD" in codes
    assert "AUTH_SCHEME_MISMATCH" in codes
    assert "MISSING_REQUIRED_SCOPE" in codes

    with pytest.raises(AdapterMappingError):
        synthesize_adapter(bad_request)


def test_invalid_coercion_and_missing_event_topic_fail_validation() -> None:
    req = _make_resend_event_request().model_copy(update={"event_topic": ""})
    validation = validate_adapter_mappings(req)
    assert validation.valid is False
    assert any(i.code == "MISSING_EVENT_TOPIC" for i in validation.issues)

    # Incompatible coercion (TO_INT cannot produce BOOLEAN)
    source = ComponentInterfaceContract(
        component_id="src",
        output_schema=[SchemaField(name="flag_str", field_type=FieldType.STRING)],
    )
    target = ComponentInterfaceContract(
        component_id="dst",
        input_schema=[SchemaField(name="enabled", field_type=FieldType.BOOLEAN)],
    )
    bad_coercion = AdapterSynthesisRequest(
        adapter_name="bad_coercion_bridge",
        adapter_kind=AdapterKind.SCHEMA_BRIDGE,
        source_contract=source,
        target_contract=target,
        request_mappings=[
            FieldMapping(
                source_path="flag_str", target_field="enabled", coercion=CoercionRule.TO_INT
            )
        ],
    )
    result = validate_adapter_mappings(bad_coercion)
    assert result.valid is False
    assert any(i.code == "INVALID_COERCION_TARGET" for i in result.issues)


# ---------------------------------------------------------------------------
# 4. Secret Protection (Never Embed Secrets in Generated Source)
# ---------------------------------------------------------------------------


def test_secrets_are_rejected_in_models_and_scanner() -> None:
    # Literal Stripe key in secret_env_var rejected by Pydantic model
    with pytest.raises(ValidationError):
        AuthBoundaryMapping(
            scheme=AuthScheme.BEARER_TOKEN,
            secret_env_var="sk_" + "live_51AbCdEfGhIjKlMnOpQrStUv",
        )

    # Literal secret in default_value rejected by Pydantic model
    with pytest.raises(ValidationError):
        FieldMapping(
            source_path="",
            target_field="token",
            default_value="ghp_abcdefghijklmnopqrstuvwxyz1234",
        )

    # Scanner catches hardcoded assignments and literal keys
    findings = scan_for_embedded_secrets('api_key = "super_secret_value_123"\n')
    assert len(findings) >= 1

    # Generated source never contains any secret literals
    synthesized = synthesize_adapter(_make_stripe_api_request())
    assert scan_for_embedded_secrets(synthesized.adapter_file.content) == []
    assert scan_for_embedded_secrets(synthesized.test_file.content) == []
    assert 'os.environ.get(env_var, "")' in synthesized.adapter_file.content


# ---------------------------------------------------------------------------
# 5. Cost & Maintenance Burden Recording + Schema Transformation Helper
# ---------------------------------------------------------------------------


def test_cost_and_maintenance_burden_recorded_deterministically() -> None:
    simple_bridge = AdapterSynthesisRequest(
        adapter_name="simple_qdrant_bridge",
        adapter_kind=AdapterKind.SCHEMA_BRIDGE,
        source_contract=ComponentInterfaceContract(
            component_id="qdrant_src",
            output_schema=[SchemaField(name="id", field_type=FieldType.STRING)],
        ),
        target_contract=ComponentInterfaceContract(
            component_id="target_dst",
            input_schema=[SchemaField(name="doc_id", field_type=FieldType.STRING)],
        ),
        request_mappings=[FieldMapping(source_path="id", target_field="doc_id")],
        resilience=ResiliencePolicy(max_retries=0, idempotency_enabled=False),
        reused_capabilities=["qdrant-client-data-models"],
    )
    simple_out = synthesize_adapter(simple_bridge)
    complex_out = synthesize_adapter(_make_stripe_api_request())

    assert simple_out.cost_report.maintenance_burden == OperationalBurden.LOW
    assert simple_out.cost_report.generated_loc > 0
    assert simple_out.cost_report.reused_capability_count == 1
    assert complex_out.cost_report.complexity_score > simple_out.cost_report.complexity_score
    assert complex_out.cost_report.estimated_maintenance_hours_per_month > 0.0
    assert complex_out.cost_report.coercion_count == 2


def test_apply_schema_transformation_nested_and_coercions() -> None:
    mappings = [
        FieldMapping(source_path="meta.count", target_field="total", coercion=CoercionRule.TO_INT),
        FieldMapping(
            source_path="meta.active", target_field="is_active", coercion=CoercionRule.TO_BOOL
        ),
        FieldMapping(
            source_path="tags", target_field="tags_json", coercion=CoercionRule.JSON_SERIALIZE
        ),
        FieldMapping(source_path="", target_field="source", default_value="envior"),
    ]
    transformed = apply_schema_transformation(
        {"meta": {"count": "7", "active": "true"}, "tags": ["a", "b"]},
        mappings,
    )
    assert transformed == {
        "total": 7,
        "is_active": True,
        "tags_json": '["a", "b"]',
        "source": "envior",
    }


# ---------------------------------------------------------------------------
# 6. ENVIOR Integration Bridges (CapabilityContract & IntegrationAdapterSpec)
# ---------------------------------------------------------------------------


def test_bridges_to_capability_contract_and_integration_spec() -> None:
    cap = CapabilityContract(
        name="unleash-client-python-container-blueprint",
        level="blueprint",
        interface_contract=InterfaceContract(
            inputs=["flag_name", "user_id"],
            outputs=["enabled"],
            api_contracts=["POST /api/client/features"],
        ),
        trust_profile=TrustProfile(permissions=["flags:read"]),
        operations=OperationalProfile(failure_modes=["503"]),
    )
    contract = contract_from_capability(cap, auth_scheme=AuthScheme.API_KEY_HEADER)
    assert contract.component_id == "unleash-client-python-container-blueprint"
    assert contract.required_scopes == ["flags:read"]
    assert len(contract.input_schema) == 2

    spec = to_integration_adapter_spec(_make_stripe_api_request())
    result = execute_adapter_in_sandbox(
        spec,
        {"amount": 100},
        approved=True,
        mock_transport=lambda adapter, payload: {"adapter": adapter.name, "echo": payload},
    )
    assert result["status"] == "ok"
    assert result["reused_capability"] == "instructor-data-models"


# ---------------------------------------------------------------------------
# 7. Control-Plane FastAPI Routes
# ---------------------------------------------------------------------------


def test_control_plane_adapter_synthesis_routes() -> None:
    routes_mod = _load_routes_module()
    routes_mod.reset_adapter_registry()

    app = FastAPI()
    app.include_router(routes_mod.router)
    client = TestClient(app)

    # L3 capabilities endpoint
    caps_resp = client.get("/api/v1/foundry/adapters/capabilities/l3")
    assert caps_resp.status_code == 200
    assert set(L3_VERIFIED_CAPABILITIES.keys()).issubset(set(caps_resp.json().keys()))

    # Validate endpoint
    payload = _make_stripe_api_request().model_dump(mode="json")
    val_resp = client.post("/api/v1/foundry/adapters/validate", json=payload)
    assert val_resp.status_code == 200
    assert val_resp.json()["valid"] is True

    # Synthesize endpoint
    syn_resp = client.post("/api/v1/foundry/adapters/synthesize", json=payload)
    assert syn_resp.status_code == 201
    body = syn_resp.json()
    assert body["adapter_name"] == "invoice_to_stripe"
    assert body["secret_scan_passed"] is True
    assert body["cost_report"]["mapping_count"] == 6

    # List, Get, and Cost endpoints
    list_resp = client.get("/api/v1/foundry/adapters")
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 1

    get_resp = client.get("/api/v1/foundry/adapters/invoice_to_stripe")
    assert get_resp.status_code == 200
    assert get_resp.json()["contract_hash"] == body["contract_hash"]

    cost_resp = client.get("/api/v1/foundry/adapters/invoice_to_stripe/cost")
    assert cost_resp.status_code == 200
    assert cost_resp.json()["adapter_name"] == "invoice_to_stripe"

    # Invalid mapping returns 422
    bad_payload = (
        _make_resend_event_request().model_copy(update={"event_topic": ""}).model_dump(mode="json")
    )
    bad_resp = client.post("/api/v1/foundry/adapters/synthesize", json=bad_payload)
    assert bad_resp.status_code == 422
    assert bad_resp.json()["detail"]["error"] == "adapter_mapping_invalid"
