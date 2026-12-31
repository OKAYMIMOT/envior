"""P3-04 — Adapter and integration synthesis engine.

Bridges components that are useful but not directly compatible by synthesizing
typed adapters and unit/contract test suites from explicit contracts:
- Interface mapping & strict pre-runtime validation
- Deterministic schema transformation (nested paths, defaults, type coercion)
- API client generation & Event adapter generation & Schema bridge generation
- Authentication/credential boundary mapping (env-var references only; zero embedded secrets)
- Retry, timeout, idempotency, and error translation
- Automated unit & contract test generation
- Adapter cost and maintenance burden recording

Reuses existing ENVIOR modules (`workers.foundry.integrations`,
`workers.foundry.assembler`, `packages.common_models.capability_contract`) and
tracks L3-verified ENVIOR capabilities for reuse-first synthesis.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from packages.common_models.adapter_synthesis import (
    AdapterCostReport,
    AdapterKind,
    AdapterSynthesisRequest,
    AuthScheme,
    CoercionRule,
    ComponentInterfaceContract,
    FieldMapping,
    FieldType,
    GeneratedFile,
    MappingValidationIssue,
    MappingValidationResult,
    SchemaField,
    SynthesizedAdapter,
    contains_literal_secret,
)
from packages.common_models.capability_contract import CapabilityContract, OperationalBurden
from workers.foundry.assembler import validate_identifier
from workers.foundry.integrations import (
    ALLOWED_FALLBACK_MODES,
    FailurePolicy,
    IntegrationAdapterSpec,
    RateLimitPolicy,
    ScopePolicy,
    SecretRef,
)

# ---------------------------------------------------------------------------
# L3-verified ENVIOR capabilities available for reuse-first adapter synthesis
# ---------------------------------------------------------------------------

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "level": "blueprint",
        "maturity": "L3",
        "role": "Structured LLM extraction container runtime",
    },
    "instructor-data-models": {
        "level": "component",
        "maturity": "L3",
        "role": "Typed Pydantic extraction data models",
    },
    "instructor-api-subsystem": {
        "level": "subsystem",
        "maturity": "L3",
        "role": "Structured extraction API subsystem",
    },
    "resend-python-container-blueprint": {
        "level": "blueprint",
        "maturity": "L3",
        "role": "Transactional email delivery adapter runtime",
    },
    "openai-swarm-data-models": {
        "level": "component",
        "maturity": "L3",
        "role": "Agent handoff and message data models",
    },
    "qdrant-client-data-models": {
        "level": "component",
        "maturity": "L3",
        "role": "Vector search payload and filter data models",
    },
    "unleash-client-python-container-blueprint": {
        "level": "blueprint",
        "maturity": "L3",
        "role": "Feature flag evaluation container runtime",
    },
    "stripe-python-api-subsystem": {
        "level": "subsystem",
        "maturity": "L3",
        "role": "Billing, payment, and webhook API subsystem",
    },
}

# Coercion output type compatibility table
_COERCION_OUTPUT_TYPES: dict[CoercionRule, frozenset[FieldType]] = {
    CoercionRule.TO_STRING: frozenset({FieldType.STRING, FieldType.ANY}),
    CoercionRule.TO_INT: frozenset({FieldType.INTEGER, FieldType.FLOAT, FieldType.ANY}),
    CoercionRule.TO_FLOAT: frozenset({FieldType.FLOAT, FieldType.ANY}),
    CoercionRule.TO_BOOL: frozenset({FieldType.BOOLEAN, FieldType.ANY}),
    CoercionRule.ISO_DATE: frozenset({FieldType.STRING, FieldType.ANY}),
    CoercionRule.JSON_SERIALIZE: frozenset({FieldType.STRING, FieldType.ANY}),
    CoercionRule.JSON_PARSE: frozenset({FieldType.OBJECT, FieldType.ARRAY, FieldType.ANY}),
}

# Hardcoded secret assignment patterns in generated source
_HARDCODED_SECRET_RE = re.compile(
    r"""(?i)\b(api_key|secret_key|password|access_token|private_key|auth_token)\s*=\s*["'][^"']{6,}["']"""
)
_HARDCODED_BEARER_RE = re.compile(r"""["']Bearer\s+[A-Za-z0-9._\-]{10,}["']""")


class AdapterMappingError(ValueError):
    """Raised when pre-runtime contract or mapping validation fails."""

    def __init__(self, validation: MappingValidationResult) -> None:
        self.validation = validation
        errors = [
            f"[{i.code}] {i.field}: {i.message}" for i in validation.issues if i.severity == "error"
        ]
        super().__init__("Adapter mapping validation failed: " + "; ".join(errors))


class SecretLeakError(ValueError):
    """Raised if an embedded secret is detected in contract inputs or generated source."""

    def __init__(self, findings: Sequence[str]) -> None:
        self.findings = list(findings)
        super().__init__(
            "Embedded secret detected in generated adapter source: " + "; ".join(self.findings)
        )


# ---------------------------------------------------------------------------
# Secret scanning
# ---------------------------------------------------------------------------


def scan_for_embedded_secrets(source_text: str) -> list[str]:
    """Scan source text for literal secrets or hardcoded credential assignments."""
    findings: list[str] = []
    if contains_literal_secret(source_text):
        findings.append("Matched known literal credential or private key token pattern.")
    for match in _HARDCODED_SECRET_RE.finditer(source_text):
        findings.append(f"Hardcoded credential assignment detected near '{match.group(1)}'.")
    if _HARDCODED_BEARER_RE.search(source_text):
        findings.append("Hardcoded Bearer token literal detected.")
    return findings


# ---------------------------------------------------------------------------
# Bridges to existing ENVIOR models
# ---------------------------------------------------------------------------


def contract_from_capability(
    capability: CapabilityContract,
    *,
    protocol: str = "http",
    operation: str = "",
    input_schema: Sequence[SchemaField] | None = None,
    output_schema: Sequence[SchemaField] | None = None,
    auth_scheme: AuthScheme = AuthScheme.NONE,
) -> ComponentInterfaceContract:
    """Build a ComponentInterfaceContract directly from a P2-01 CapabilityContract."""
    derived_inputs = (
        list(input_schema)
        if input_schema is not None
        else [
            SchemaField(name=item, field_type=FieldType.ANY, required=True)
            for item in capability.interface_contract.inputs
        ]
    )
    derived_outputs = (
        list(output_schema)
        if output_schema is not None
        else [
            SchemaField(name=item, field_type=FieldType.ANY, required=True)
            for item in capability.interface_contract.outputs
        ]
    )
    return ComponentInterfaceContract(
        component_id=capability.name,
        capability_name=capability.name,
        protocol=protocol,
        operation=operation
        or (
            capability.interface_contract.api_contracts[0]
            if capability.interface_contract.api_contracts
            else capability.name
        ),
        input_schema=derived_inputs,
        output_schema=derived_outputs,
        error_codes=list(capability.operations.failure_modes),
        auth_scheme=auth_scheme,
        required_scopes=list(capability.trust_profile.permissions),
    )


def to_integration_adapter_spec(
    request: AdapterSynthesisRequest,
    *,
    requests_per_minute: int = 60,
    burst_limit: int = 10,
) -> IntegrationAdapterSpec:
    """Convert an AdapterSynthesisRequest into an ENVIOR IntegrationAdapterSpec."""
    scopes = tuple(request.auth_boundary.granted_scopes) or ("adapter:invoke",)
    env_var = request.auth_boundary.secret_env_var or f"{request.adapter_name.upper()}_API_KEY"
    provider = request.auth_boundary.provider or request.target_contract.component_id
    reused = (
        request.reused_capabilities[0]
        if request.reused_capabilities
        else request.target_contract.capability_name
    )
    return IntegrationAdapterSpec(
        name=request.adapter_name,
        provider=provider,
        scope_policy=ScopePolicy(
            scopes=scopes,
            least_privilege=request.auth_boundary.least_privilege,
        ),
        rate_limit=RateLimitPolicy(
            requests_per_minute=requests_per_minute,
            burst_limit=burst_limit,
        ),
        secret_ref=SecretRef(
            env_var=env_var,
            provider=provider,
            required=request.auth_boundary.scheme != AuthScheme.NONE,
        ),
        failure_policy=FailurePolicy(
            timeout_seconds=request.resilience.timeout_seconds,
            max_retries=request.resilience.max_retries,
            fallback_mode=request.resilience.fallback_mode,
        ),
        reused_capability=reused,
        approval_gated=True,
        sandbox_tested=True,
    )


# ---------------------------------------------------------------------------
# Pre-runtime mapping & contract validation
# ---------------------------------------------------------------------------


def _types_directly_compatible(source_type: FieldType, target_type: FieldType) -> bool:
    if source_type == target_type:
        return True
    if source_type == FieldType.ANY or target_type == FieldType.ANY:
        return True
    return source_type == FieldType.INTEGER and target_type == FieldType.FLOAT


def _validate_mapping_direction(
    mappings: Sequence[FieldMapping],
    *,
    source_fields: dict[str, SchemaField],
    target_fields: dict[str, SchemaField],
    direction_label: str,
    require_all_required_targets: bool,
) -> list[MappingValidationIssue]:
    issues: list[MappingValidationIssue] = []
    seen_targets: set[str] = set()

    for mapping in mappings:
        target_name = mapping.target_field
        if target_name in seen_targets:
            issues.append(
                MappingValidationIssue(
                    severity="error",
                    code="DUPLICATE_TARGET_FIELD",
                    field=target_name,
                    message=f"Duplicate {direction_label} mapping for target field '{target_name}'.",
                )
            )
        seen_targets.add(target_name)

        if target_fields and target_name not in target_fields:
            issues.append(
                MappingValidationIssue(
                    severity="error",
                    code="UNKNOWN_TARGET_FIELD",
                    field=target_name,
                    message=f"Target field '{target_name}' does not exist in target {direction_label} schema.",
                )
            )

        source_field: SchemaField | None = None
        if mapping.source_path.strip():
            root_key = mapping.source_path.split(".", 1)[0]
            if source_fields and root_key not in source_fields:
                issues.append(
                    MappingValidationIssue(
                        severity="error",
                        code="UNKNOWN_SOURCE_FIELD",
                        field=mapping.source_path,
                        message=f"Source field '{root_key}' (from '{mapping.source_path}') does not exist in source schema.",
                    )
                )
            elif root_key in source_fields:
                source_field = source_fields[root_key]

        target_field = target_fields.get(target_name)
        if target_field is not None and source_field is not None:
            # Nested dot-paths extract subfields from an object, so only enforce root type on direct fields.
            is_nested = "." in mapping.source_path
            if is_nested and source_field.field_type not in {FieldType.OBJECT, FieldType.ANY}:
                issues.append(
                    MappingValidationIssue(
                        severity="error",
                        code="INVALID_NESTED_PATH",
                        field=mapping.source_path,
                        message=(
                            f"Nested source path '{mapping.source_path}' requires root field "
                            f"'{source_field.name}' to have type 'object' or 'any', got '{source_field.field_type.value}'."
                        ),
                    )
                )
            elif not is_nested:
                if mapping.coercion == CoercionRule.NONE:
                    if not _types_directly_compatible(
                        source_field.field_type, target_field.field_type
                    ):
                        issues.append(
                            MappingValidationIssue(
                                severity="error",
                                code="INCOMPATIBLE_FIELD_TYPE",
                                field=target_name,
                                message=(
                                    f"Incompatible types for '{mapping.source_path}' -> '{target_name}': "
                                    f"source is '{source_field.field_type.value}' but target requires "
                                    f"'{target_field.field_type.value}' with no coercion rule."
                                ),
                            )
                        )
                else:
                    allowed_outputs = _COERCION_OUTPUT_TYPES.get(mapping.coercion, frozenset())
                    if target_field.field_type not in allowed_outputs:
                        issues.append(
                            MappingValidationIssue(
                                severity="error",
                                code="INVALID_COERCION_TARGET",
                                field=target_name,
                                message=(
                                    f"Coercion '{mapping.coercion.value}' cannot produce target type "
                                    f"'{target_field.field_type.value}' for field '{target_name}'."
                                ),
                            )
                        )

    if require_all_required_targets:
        for field_name, spec in target_fields.items():
            if spec.required and spec.default is None and field_name not in seen_targets:
                issues.append(
                    MappingValidationIssue(
                        severity="error",
                        code="MISSING_REQUIRED_TARGET_FIELD",
                        field=field_name,
                        message=f"Required target field '{field_name}' has no {direction_label} mapping.",
                    )
                )

    return issues


def validate_adapter_mappings(request: AdapterSynthesisRequest) -> MappingValidationResult:
    """Validate all interface, schema, auth boundary, and resilience contracts before runtime."""
    issues: list[MappingValidationIssue] = []

    try:
        validate_identifier(request.adapter_name)
    except ValueError as exc:
        issues.append(
            MappingValidationIssue(
                severity="error",
                code="INVALID_ADAPTER_NAME",
                field="adapter_name",
                message=str(exc),
            )
        )

    if request.resilience.fallback_mode not in ALLOWED_FALLBACK_MODES:
        issues.append(
            MappingValidationIssue(
                severity="error",
                code="INVALID_FALLBACK_MODE",
                field="resilience.fallback_mode",
                message=(
                    f"Fallback mode '{request.resilience.fallback_mode}' is not in "
                    f"{sorted(ALLOWED_FALLBACK_MODES)}."
                ),
            )
        )

    if request.adapter_kind == AdapterKind.EVENT_ADAPTER and not request.event_topic.strip():
        issues.append(
            MappingValidationIssue(
                severity="error",
                code="MISSING_EVENT_TOPIC",
                field="event_topic",
                message="Event adapters require a non-empty event_topic.",
            )
        )

    # Auth boundary validation
    target_auth = request.target_contract.auth_scheme
    if target_auth != AuthScheme.NONE:
        if request.auth_boundary.scheme != target_auth:
            issues.append(
                MappingValidationIssue(
                    severity="error",
                    code="AUTH_SCHEME_MISMATCH",
                    field="auth_boundary.scheme",
                    message=(
                        f"Target component requires auth scheme '{target_auth.value}', "
                        f"but adapter auth_boundary specifies '{request.auth_boundary.scheme.value}'."
                    ),
                )
            )
        if not request.auth_boundary.secret_env_var:
            issues.append(
                MappingValidationIssue(
                    severity="error",
                    code="MISSING_SECRET_ENV_VAR",
                    field="auth_boundary.secret_env_var",
                    message="Target component requires authentication but secret_env_var is empty.",
                )
            )

    granted = set(request.auth_boundary.granted_scopes)
    for scope in request.target_contract.required_scopes:
        if scope not in granted:
            issues.append(
                MappingValidationIssue(
                    severity="error",
                    code="MISSING_REQUIRED_SCOPE",
                    field="auth_boundary.granted_scopes",
                    message=f"Target requires scope '{scope}' which is missing from auth_boundary.granted_scopes.",
                )
            )

    # Request mapping validation (source output/input -> target input)
    source_out_fields = {
        f.name: f
        for f in (request.source_contract.output_schema or request.source_contract.input_schema)
    }
    target_in_fields = {f.name: f for f in request.target_contract.input_schema}
    issues.extend(
        _validate_mapping_direction(
            request.request_mappings,
            source_fields=source_out_fields,
            target_fields=target_in_fields,
            direction_label="request",
            require_all_required_targets=True,
        )
    )

    # Response mapping validation (target output -> source input, optional)
    if request.response_mappings:
        target_out_fields = {f.name: f for f in request.target_contract.output_schema}
        source_in_fields = {f.name: f for f in request.source_contract.input_schema}
        issues.extend(
            _validate_mapping_direction(
                request.response_mappings,
                source_fields=target_out_fields,
                target_fields=source_in_fields,
                direction_label="response",
                require_all_required_targets=False,
            )
        )

    # Warn if unverified capabilities are referenced
    for cap in request.reused_capabilities:
        if cap not in L3_VERIFIED_CAPABILITIES:
            issues.append(
                MappingValidationIssue(
                    severity="warning",
                    code="CAPABILITY_NOT_IN_L3_REGISTRY",
                    field="reused_capabilities",
                    message=f"Capability '{cap}' is not in the built-in L3 verified registry.",
                )
            )

    has_errors = any(issue.severity == "error" for issue in issues)
    return MappingValidationResult(valid=not has_errors, issues=issues)


# ---------------------------------------------------------------------------
# Runtime schema transformation helper
# ---------------------------------------------------------------------------


def _extract_path(payload: dict[str, Any], path: str) -> tuple[bool, Any]:
    current: Any = payload
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return False, None
    return True, current


def _apply_coercion(value: Any, rule: CoercionRule) -> Any:
    if value is None or rule == CoercionRule.NONE:
        return value
    if rule == CoercionRule.TO_STRING:
        return str(value)
    if rule == CoercionRule.TO_INT:
        return int(value)
    if rule == CoercionRule.TO_FLOAT:
        return float(value)
    if rule == CoercionRule.TO_BOOL:
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on"}
        return bool(value)
    if rule == CoercionRule.ISO_DATE:
        if isinstance(value, datetime):
            return value.isoformat()
        return str(value)
    if rule == CoercionRule.JSON_SERIALIZE:
        return json.dumps(value, sort_keys=True)
    if rule == CoercionRule.JSON_PARSE:
        return json.loads(value) if isinstance(value, str) else value
    return value


def apply_schema_transformation(
    payload: dict[str, Any],
    mappings: Sequence[FieldMapping],
) -> dict[str, Any]:
    """Deterministically transform a source payload according to explicit field mappings."""
    result: dict[str, Any] = {}
    for mapping in mappings:
        found = False
        raw_value: Any = None
        if mapping.source_path.strip():
            found, raw_value = _extract_path(payload, mapping.source_path)
        if not found or raw_value is None:
            if mapping.default_value is not None:
                raw_value = mapping.default_value
            elif mapping.required:
                raise KeyError(
                    f"Required source path '{mapping.source_path}' missing for target '{mapping.target_field}'."
                )
            else:
                continue
        result[mapping.target_field] = _apply_coercion(raw_value, mapping.coercion)
    return result


# ---------------------------------------------------------------------------
# Code & Contract Test Generation
# ---------------------------------------------------------------------------


def _pascal_case(name: str) -> str:
    return "".join(part.capitalize() for part in re.split(r"[_\-\s]+", name) if part)


def _serialize_mappings(mappings: Sequence[FieldMapping]) -> str:
    data = [
        {
            "source_path": m.source_path,
            "target_field": m.target_field,
            "coercion": m.coercion.value,
            "default_value": m.default_value,
            "required": m.required,
        }
        for m in mappings
    ]
    return repr(data)


def _serialize_error_translations(request: AdapterSynthesisRequest) -> str:
    data = {
        rule.source_error: {
            "target_error_code": rule.target_error_code,
            "retryable": rule.retryable,
            "http_status": rule.http_status,
        }
        for rule in request.resilience.error_translations
    }
    return repr(data)


def _render_common_helpers() -> str:
    return """
def _extract_path(payload: dict[str, Any], path: str) -> tuple[bool, Any]:
    current: Any = payload
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return False, None
    return True, current


def _apply_coercion(value: Any, rule: str) -> Any:
    if value is None or rule == "none":
        return value
    if rule == "to_string":
        return str(value)
    if rule == "to_int":
        return int(value)
    if rule == "to_float":
        return float(value)
    if rule == "to_bool":
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on"}
        return bool(value)
    if rule == "iso_date":
        return value.isoformat() if hasattr(value, "isoformat") else str(value)
    if rule == "json_serialize":
        return json.dumps(value, sort_keys=True)
    if rule == "json_parse":
        return json.loads(value) if isinstance(value, str) else value
    return value


def transform_payload(payload: dict[str, Any], mappings: list[dict[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for m in mappings:
        found = False
        value: Any = None
        if m["source_path"]:
            found, value = _extract_path(payload, m["source_path"])
        if not found or value is None:
            if m["default_value"] is not None:
                value = m["default_value"]
            elif m["required"]:
                raise AdapterValidationError(
                    f"Missing required field '{m['source_path']}' for target '{m['target_field']}'."
                )
            else:
                continue
        result[m["target_field"]] = _apply_coercion(value, m["coercion"])
    return result
"""


def _generate_adapter_source(request: AdapterSynthesisRequest) -> str:
    class_name = f"{_pascal_case(request.adapter_name)}Adapter"
    req_mappings_repr = _serialize_mappings(request.request_mappings)
    resp_mappings_repr = _serialize_mappings(request.response_mappings)
    err_trans_repr = _serialize_error_translations(request)
    reused_repr = repr(list(request.reused_capabilities))
    auth = request.auth_boundary
    res = request.resilience

    header = f'''"""Auto-generated P3-04 {request.adapter_kind.value} adapter: {request.adapter_name}.

Bridges '{request.source_contract.component_id}' -> '{request.target_contract.component_id}'.
Reused L3 capabilities: {", ".join(request.reused_capabilities) or "none"}.
Secrets are loaded strictly from environment variables at runtime; never embedded.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from collections.abc import Callable
from typing import Any

REUSED_CAPABILITIES: list[str] = {reused_repr}
REQUEST_MAPPINGS: list[dict[str, Any]] = {req_mappings_repr}
RESPONSE_MAPPINGS: list[dict[str, Any]] = {resp_mappings_repr}
ERROR_TRANSLATIONS: dict[str, dict[str, Any]] = {err_trans_repr}


class AdapterValidationError(ValueError):
    """Raised when input or output payload violates the explicit adapter contract."""


class AdapterAuthError(PermissionError):
    """Raised when required runtime credentials are missing from the environment."""


class AdapterTranslationError(RuntimeError):
    """Normalized domain error translated from an upstream component failure."""

    def __init__(self, code: str, message: str, *, retryable: bool = False, http_status: int = 502) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable
        self.http_status = http_status
'''
    helpers = _render_common_helpers()

    auth_method = f'''
    def _build_auth_headers(self) -> dict[str, str]:
        scheme = {auth.scheme.value!r}
        if scheme == "none":
            return {{}}
        env_var = {auth.secret_env_var!r}
        secret_value = os.environ.get(env_var, "").strip()
        if not secret_value:
            raise AdapterAuthError(
                f"Missing required credential environment variable '{{env_var}}' for adapter '{request.adapter_name}'."
            )
        return {{{auth.header_name!r}: f"{auth.header_prefix}{{secret_value}}"}}
'''

    translate_method = """
    def _translate_error(self, exc: Exception) -> AdapterTranslationError:
        key = getattr(exc, "code", None) or str(getattr(exc, "status_code", "")) or type(exc).__name__
        rule = ERROR_TRANSLATIONS.get(str(key)) or ERROR_TRANSLATIONS.get(type(exc).__name__)
        if rule is not None:
            return AdapterTranslationError(
                code=rule["target_error_code"],
                message=str(exc),
                retryable=bool(rule["retryable"]),
                http_status=int(rule["http_status"]),
            )
        return AdapterTranslationError(
            code="UPSTREAM_ERROR",
            message=str(exc),
            retryable=False,
            http_status=502,
        )
"""

    if request.adapter_kind == AdapterKind.API_CLIENT:
        base_url_env = request.base_url_env_var or f"{request.adapter_name.upper()}_BASE_URL"
        body = f'''
class {class_name}:
    """Synthesized API client adapter bridging {request.source_contract.component_id} to {request.target_contract.component_id}."""

    adapter_name = {request.adapter_name!r}
    operation = {request.target_contract.operation!r}
    timeout_seconds = {res.timeout_seconds!r}
    max_retries = {res.max_retries!r}
    backoff_base_seconds = {res.backoff_base_seconds!r}
    idempotency_enabled = {res.idempotency_enabled!r}
    idempotency_header = {res.idempotency_header!r}
    fallback_mode = {res.fallback_mode!r}
    base_url_env_var = {base_url_env!r}

    def __init__(
        self,
        transport: Callable[[dict[str, Any]], dict[str, Any]],
        *,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._transport = transport
        self._sleep = sleep_fn
{auth_method}{translate_method}
    def _compute_idempotency_key(self, payload: dict[str, Any]) -> str:
        canonical = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
        return hashlib.sha256(canonical).hexdigest()[:32]

    def invoke(
        self,
        source_payload: dict[str, Any],
        *,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        mapped_request = transform_payload(source_payload, REQUEST_MAPPINGS)
        headers = self._build_auth_headers()
        if self.idempotency_enabled:
            headers[self.idempotency_header] = idempotency_key or self._compute_idempotency_key(mapped_request)

        envelope = {{
            "base_url": os.environ.get(self.base_url_env_var, ""),
            "operation": self.operation,
            "headers": headers,
            "payload": mapped_request,
            "timeout_seconds": self.timeout_seconds,
        }}

        last_error: AdapterTranslationError | None = None
        for attempt in range(self.max_retries + 1):
            try:
                raw_response = self._transport(envelope)
                if RESPONSE_MAPPINGS:
                    return transform_payload(raw_response, RESPONSE_MAPPINGS)
                return raw_response
            except Exception as exc:
                translated = self._translate_error(exc)
                last_error = translated
                if translated.retryable and attempt < self.max_retries:
                    if self.backoff_base_seconds > 0:
                        self._sleep(self.backoff_base_seconds * (2 ** attempt))
                    continue
                if self.fallback_mode == "degrade":
                    return {{"status": "degraded", "error_code": translated.code}}
                raise translated from exc

        assert last_error is not None
        raise last_error
'''
    elif request.adapter_kind == AdapterKind.EVENT_ADAPTER:
        body = f'''
class {class_name}:
    """Synthesized event adapter publishing/bridging topic '{request.event_topic}'."""

    adapter_name = {request.adapter_name!r}
    event_topic = {request.event_topic!r}
    timeout_seconds = {res.timeout_seconds!r}
    max_retries = {res.max_retries!r}
    backoff_base_seconds = {res.backoff_base_seconds!r}
    idempotency_enabled = {res.idempotency_enabled!r}
    fallback_mode = {res.fallback_mode!r}

    def __init__(
        self,
        publisher: Callable[[str, dict[str, Any], dict[str, str]], dict[str, Any]],
        *,
        dead_letter: Callable[[str, dict[str, Any], str], None] | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._publisher = publisher
        self._dead_letter = dead_letter
        self._sleep = sleep_fn
        self._seen_keys: set[str] = set()
{auth_method}{translate_method}
    def _event_idempotency_key(self, payload: dict[str, Any]) -> str:
        canonical = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
        return hashlib.sha256(canonical).hexdigest()[:32]

    def emit(
        self,
        source_event: dict[str, Any],
        *,
        event_key: str | None = None,
    ) -> dict[str, Any]:
        mapped_event = transform_payload(source_event, REQUEST_MAPPINGS)
        headers = self._build_auth_headers()
        dedup_key = event_key or self._event_idempotency_key(mapped_event)
        if self.idempotency_enabled and dedup_key in self._seen_keys:
            return {{"status": "duplicate_skipped", "event_key": dedup_key, "topic": self.event_topic}}

        headers["X-Idempotency-Key"] = dedup_key
        last_error: AdapterTranslationError | None = None
        for attempt in range(self.max_retries + 1):
            try:
                ack = self._publisher(self.event_topic, mapped_event, headers)
                if self.idempotency_enabled:
                    self._seen_keys.add(dedup_key)
                if RESPONSE_MAPPINGS:
                    return transform_payload(ack, RESPONSE_MAPPINGS)
                return ack
            except Exception as exc:
                translated = self._translate_error(exc)
                last_error = translated
                if translated.retryable and attempt < self.max_retries:
                    if self.backoff_base_seconds > 0:
                        self._sleep(self.backoff_base_seconds * (2 ** attempt))
                    continue
                if self._dead_letter is not None:
                    self._dead_letter(self.event_topic, mapped_event, translated.code)
                if self.fallback_mode == "degrade":
                    return {{"status": "dead_lettered", "error_code": translated.code}}
                raise translated from exc

        assert last_error is not None
        raise last_error
'''
    else:
        body = f'''
class {class_name}:
    """Synthesized schema bridge adapter from {request.source_contract.component_id} to {request.target_contract.component_id}."""

    adapter_name = {request.adapter_name!r}
    fallback_mode = {res.fallback_mode!r}
{translate_method}
    def adapt_request(self, source_payload: dict[str, Any]) -> dict[str, Any]:
        return transform_payload(source_payload, REQUEST_MAPPINGS)

    def adapt_response(self, target_payload: dict[str, Any]) -> dict[str, Any]:
        if not RESPONSE_MAPPINGS:
            return dict(target_payload)
        return transform_payload(target_payload, RESPONSE_MAPPINGS)
'''

    return header + helpers + body


def _sample_value_for_field(field_type: FieldType, name: str) -> Any:
    if field_type == FieldType.INTEGER:
        return 42
    if field_type == FieldType.FLOAT:
        return 19.99
    if field_type == FieldType.BOOLEAN:
        return True
    if field_type == FieldType.OBJECT:
        return {"id": f"sample_{name}"}
    if field_type == FieldType.ARRAY:
        return ["item_1"]
    return f"sample_{name}"


def _build_sample_source_payload(request: AdapterSynthesisRequest) -> dict[str, Any]:
    source_fields = {
        f.name: f
        for f in (request.source_contract.output_schema or request.source_contract.input_schema)
    }
    payload: dict[str, Any] = {}
    for mapping in request.request_mappings:
        if not mapping.source_path.strip():
            continue
        parts = mapping.source_path.split(".")
        root_field = source_fields.get(parts[0])
        if len(parts) == 1:
            ftype = root_field.field_type if root_field else FieldType.STRING
            if mapping.coercion == CoercionRule.TO_INT:
                payload[parts[0]] = "42"
            elif mapping.coercion == CoercionRule.TO_FLOAT:
                payload[parts[0]] = "19.99"
            elif mapping.coercion == CoercionRule.TO_BOOL:
                payload[parts[0]] = "true"
            elif mapping.coercion == CoercionRule.JSON_PARSE:
                payload[parts[0]] = '{"ok": true}'
            else:
                payload[parts[0]] = _sample_value_for_field(ftype, parts[0])
        else:
            cursor = payload
            for part in parts[:-1]:
                cursor = cursor.setdefault(part, {})
            cursor[parts[-1]] = f"sample_{parts[-1]}"
    return payload


def _generate_contract_tests(request: AdapterSynthesisRequest) -> str:
    class_name = f"{_pascal_case(request.adapter_name)}Adapter"
    module_name = request.adapter_name
    sample_payload = repr(_build_sample_source_payload(request))
    auth_env = request.auth_boundary.secret_env_var
    requires_auth = request.auth_boundary.scheme != AuthScheme.NONE

    lines: list[str] = [
        f'"""Auto-generated P3-04 unit and contract tests for {request.adapter_name}."""',
        "",
        "from __future__ import annotations",
        "",
        "import pytest",
        f"from {module_name} import (",
        f"    {class_name},",
        "    AdapterAuthError,",
        "    AdapterTranslationError,",
        "    AdapterValidationError,",
        "    REQUEST_MAPPINGS,",
        "    transform_payload,",
        ")",
        "",
        f"SAMPLE_SOURCE_PAYLOAD = {sample_payload}",
        "",
        "",
        f"def test_{module_name}_schema_transformation_contract() -> None:",
        "    mapped = transform_payload(SAMPLE_SOURCE_PAYLOAD, REQUEST_MAPPINGS)",
        "    for m in REQUEST_MAPPINGS:",
        "        assert m['target_field'] in mapped",
        "",
        "",
        f"def test_{module_name}_rejects_missing_required_field() -> None:",
        "    required_sources = [m for m in REQUEST_MAPPINGS if m['required'] and m['default_value'] is None]",
        "    if not required_sources:",
        "        return",
        "    with pytest.raises(AdapterValidationError):",
        "        transform_payload({}, REQUEST_MAPPINGS)",
        "",
    ]

    if request.adapter_kind == AdapterKind.API_CLIENT:
        lines.extend(
            [
                f"def test_{module_name}_api_client_contract(monkeypatch: pytest.MonkeyPatch) -> None:",
                *(
                    [f"    monkeypatch.setenv({auth_env!r}, 'test-runtime-token')"]
                    if requires_auth
                    else []
                ),
                "    captured: dict = {}",
                "    def mock_transport(envelope: dict) -> dict:",
                "        captured.update(envelope)",
                "        return {'status': 'ok'}",
                f"    adapter = {class_name}(mock_transport, sleep_fn=lambda _: None)",
                "    result = adapter.invoke(SAMPLE_SOURCE_PAYLOAD, idempotency_key='idem-test-1')",
                "    assert isinstance(result, dict)",
                "    assert 'payload' in captured",
                *(
                    [f"    assert {request.resilience.idempotency_header!r} in captured['headers']"]
                    if request.resilience.idempotency_enabled
                    else []
                ),
                "",
            ]
        )
        if requires_auth:
            lines.extend(
                [
                    f"def test_{module_name}_fails_closed_without_secret_env(monkeypatch: pytest.MonkeyPatch) -> None:",
                    f"    monkeypatch.delenv({auth_env!r}, raising=False)",
                    f"    adapter = {class_name}(lambda env: {{'status': 'ok'}}, sleep_fn=lambda _: None)",
                    "    with pytest.raises(AdapterAuthError):",
                    "        adapter.invoke(SAMPLE_SOURCE_PAYLOAD)",
                    "",
                ]
            )
    elif request.adapter_kind == AdapterKind.EVENT_ADAPTER:
        lines.extend(
            [
                f"def test_{module_name}_event_adapter_contract(monkeypatch: pytest.MonkeyPatch) -> None:",
                *(
                    [f"    monkeypatch.setenv({auth_env!r}, 'test-runtime-token')"]
                    if requires_auth
                    else []
                ),
                "    published: list = []",
                "    def mock_pub(topic: str, payload: dict, headers: dict) -> dict:",
                "        published.append((topic, payload, headers))",
                "        return {'ack': True}",
                f"    adapter = {class_name}(mock_pub, sleep_fn=lambda _: None)",
                "    first = adapter.emit(SAMPLE_SOURCE_PAYLOAD, event_key='evt-1')",
                "    assert isinstance(first, dict)",
                "    assert len(published) == 1",
                *(
                    [
                        "    second = adapter.emit(SAMPLE_SOURCE_PAYLOAD, event_key='evt-1')",
                        "    assert second['status'] == 'duplicate_skipped'",
                    ]
                    if request.resilience.idempotency_enabled
                    else []
                ),
                "",
            ]
        )
    else:
        lines.extend(
            [
                f"def test_{module_name}_schema_bridge_contract() -> None:",
                f"    adapter = {class_name}()",
                "    mapped = adapter.adapt_request(SAMPLE_SOURCE_PAYLOAD)",
                "    assert isinstance(mapped, dict)",
                "",
            ]
        )

    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Cost & maintenance burden estimation
# ---------------------------------------------------------------------------


def estimate_adapter_cost(
    request: AdapterSynthesisRequest,
    generated_code: str,
) -> AdapterCostReport:
    """Compute deterministic adapter complexity, cost, and ongoing maintenance burden."""
    generated_loc = len([line for line in generated_code.splitlines() if line.strip()])
    mapping_count = len(request.request_mappings) + len(request.response_mappings)
    coercion_count = sum(
        1
        for m in (*request.request_mappings, *request.response_mappings)
        if m.coercion != CoercionRule.NONE
    )
    auth_complexity = (
        0
        if request.auth_boundary.scheme == AuthScheme.NONE
        else (
            2
            if request.auth_boundary.scheme
            in {AuthScheme.OAUTH2_CLIENT_CREDENTIALS, AuthScheme.WEBHOOK_HMAC}
            else 1
        )
    )
    resilience_complexity = (
        (1 if request.resilience.max_retries > 0 else 0)
        + (1 if request.resilience.idempotency_enabled else 0)
        + len(request.resilience.error_translations)
    )
    verified_reused = [c for c in request.reused_capabilities if c in L3_VERIFIED_CAPABILITIES]
    reused_count = len(verified_reused)

    raw_score = (
        1.0
        + mapping_count * 0.4
        + coercion_count * 0.6
        + auth_complexity * 1.2
        + resilience_complexity * 0.5
        + (
            0.8
            if request.adapter_kind == AdapterKind.EVENT_ADAPTER
            else 0.5
            if request.adapter_kind == AdapterKind.API_CLIENT
            else 0.2
        )
    )
    # Reuse of L3-verified capabilities reduces ongoing maintenance complexity (bounded floor).
    reuse_discount = min(reused_count * 0.35, raw_score * 0.3)
    complexity_score = round(max(0.5, raw_score - reuse_discount), 2)
    maintenance_hours = round(complexity_score * 0.45, 2)

    if complexity_score <= 4.0:
        burden = OperationalBurden.LOW
    elif complexity_score <= 8.0:
        burden = OperationalBurden.MEDIUM
    else:
        burden = OperationalBurden.HIGH

    notes: list[str] = [
        f"Adapter kind '{request.adapter_kind.value}' bridges '{request.source_contract.component_id}' -> '{request.target_contract.component_id}'.",
    ]
    if verified_reused:
        notes.append(
            f"Reuses {reused_count} L3-verified ENVIOR capability(ies): {', '.join(verified_reused)}."
        )
    if coercion_count > 0:
        notes.append(f"Includes {coercion_count} explicit schema type coercion(s).")
    if auth_complexity > 0:
        notes.append(
            f"Credential boundary uses '{request.auth_boundary.scheme.value}' via env var '{request.auth_boundary.secret_env_var}'."
        )

    return AdapterCostReport(
        adapter_name=request.adapter_name,
        generated_loc=generated_loc,
        mapping_count=mapping_count,
        coercion_count=coercion_count,
        auth_boundary_complexity=auth_complexity,
        resilience_complexity=resilience_complexity,
        reused_capability_count=reused_count,
        complexity_score=complexity_score,
        estimated_maintenance_hours_per_month=maintenance_hours,
        maintenance_burden=burden,
        notes=notes,
    )


# ---------------------------------------------------------------------------
# Main Synthesis Entrypoint & Registry
# ---------------------------------------------------------------------------


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def synthesize_adapter(request: AdapterSynthesisRequest) -> SynthesizedAdapter:
    """Validate explicit contracts, synthesize adapter + unit/contract tests, scan for secrets, and record cost."""
    validation = validate_adapter_mappings(request)
    if not validation.valid:
        raise AdapterMappingError(validation)

    adapter_code = _generate_adapter_source(request)
    test_code = _generate_contract_tests(request)

    # Verify generated Python syntax before returning
    ast.parse(adapter_code)
    ast.parse(test_code)

    # Enforce zero embedded secrets across all generated artifacts
    secret_findings = scan_for_embedded_secrets(adapter_code) + scan_for_embedded_secrets(test_code)
    if secret_findings:
        raise SecretLeakError(secret_findings)

    cost_report = estimate_adapter_cost(request, adapter_code)
    contract_canonical = json.dumps(request.model_dump(mode="json"), sort_keys=True)
    contract_hash = _sha256_text(contract_canonical)

    return SynthesizedAdapter(
        adapter_name=request.adapter_name,
        adapter_kind=request.adapter_kind,
        source_component=request.source_contract.component_id,
        target_component=request.target_contract.component_id,
        reused_capabilities=list(request.reused_capabilities),
        validation=validation,
        adapter_file=GeneratedFile(
            path=f"adapters/{request.adapter_name}.py",
            content=adapter_code,
            sha256=_sha256_text(adapter_code),
        ),
        test_file=GeneratedFile(
            path=f"tests/test_{request.adapter_name}.py",
            content=test_code,
            sha256=_sha256_text(test_code),
        ),
        cost_report=cost_report,
        secret_scan_passed=True,
        contract_hash=contract_hash,
    )


class AdapterSynthesisRegistry:
    """In-process registry for synthesized adapters and their recorded maintenance burden."""

    def __init__(self) -> None:
        self._adapters: dict[str, SynthesizedAdapter] = {}

    def validate(self, request: AdapterSynthesisRequest) -> MappingValidationResult:
        return validate_adapter_mappings(request)

    def synthesize_and_record(self, request: AdapterSynthesisRequest) -> SynthesizedAdapter:
        synthesized = synthesize_adapter(request)
        self._adapters[synthesized.adapter_name] = synthesized
        return synthesized

    def get(self, adapter_name: str) -> SynthesizedAdapter | None:
        return self._adapters.get(adapter_name)

    def list_all(self) -> list[SynthesizedAdapter]:
        return list(self._adapters.values())
