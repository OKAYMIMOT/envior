"""Canonical models for P3-04 Adapter and Integration Synthesis.

Defines explicit component interface contracts, field/schema mappings,
authentication/credential boundary mappings, resilience & error translation
policies, cost/maintenance burden reports, and synthesized adapter artifacts.
"""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from packages.common_models.capability_contract import OperationalBurden

ADAPTER_SYNTHESIS_SCHEMA_VERSION = "1.0.0"

_ENV_VAR_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,127}$")
_LITERAL_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bsk_(live|test)_[A-Za-z0-9]{8,}\b"),
    re.compile(r"\bpk_(live|test)_[A-Za-z0-9]{8,}\b"),
    re.compile(r"\bre_[A-Za-z0-9_]{12,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
)


def contains_literal_secret(value: str) -> bool:
    """Return True if a string appears to contain a literal credential or private key."""
    return any(pattern.search(value) for pattern in _LITERAL_SECRET_PATTERNS)


class AdapterKind(StrEnum):
    """Supported synthesized adapter architectures."""

    API_CLIENT = "api_client"
    EVENT_ADAPTER = "event_adapter"
    SCHEMA_BRIDGE = "schema_bridge"


class FieldType(StrEnum):
    """Canonical schema field types for pre-runtime compatibility validation."""

    STRING = "string"
    INTEGER = "integer"
    FLOAT = "float"
    BOOLEAN = "boolean"
    OBJECT = "object"
    ARRAY = "array"
    ANY = "any"


class CoercionRule(StrEnum):
    """Explicit deterministic type coercions applied during schema transformation."""

    NONE = "none"
    TO_STRING = "to_string"
    TO_INT = "to_int"
    TO_FLOAT = "to_float"
    TO_BOOL = "to_bool"
    ISO_DATE = "iso_date"
    JSON_SERIALIZE = "json_serialize"
    JSON_PARSE = "json_parse"


class AuthScheme(StrEnum):
    """Supported authentication/credential boundary schemes."""

    NONE = "none"
    BEARER_TOKEN = "bearer_token"
    API_KEY_HEADER = "api_key_header"
    BASIC = "basic"
    OAUTH2_CLIENT_CREDENTIALS = "oauth2_client_credentials"
    WEBHOOK_HMAC = "webhook_hmac"


class SchemaField(BaseModel):
    """Explicit field definition in a component's input or output contract."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=128)
    field_type: FieldType = FieldType.STRING
    required: bool = True
    default: Any = None
    description: str = Field(default="", max_length=256)


class ComponentInterfaceContract(BaseModel):
    """Explicit contract for a source or target component being bridged."""

    model_config = ConfigDict(extra="forbid")

    component_id: str = Field(min_length=1, max_length=128)
    capability_name: str | None = Field(default=None, max_length=128)
    protocol: str = Field(default="http", min_length=1, max_length=32)
    operation: str = Field(default="", max_length=256)
    input_schema: list[SchemaField] = Field(default_factory=list)
    output_schema: list[SchemaField] = Field(default_factory=list)
    error_codes: list[str] = Field(default_factory=list)
    auth_scheme: AuthScheme = AuthScheme.NONE
    required_scopes: list[str] = Field(default_factory=list)


class FieldMapping(BaseModel):
    """Explicit mapping from a source field path (or default) to a target field."""

    model_config = ConfigDict(extra="forbid")

    source_path: str = Field(default="", max_length=256)
    target_field: str = Field(min_length=1, max_length=128)
    coercion: CoercionRule = CoercionRule.NONE
    default_value: Any = None
    required: bool = True

    @model_validator(mode="after")
    def _validate_mapping_source(self) -> FieldMapping:
        if not self.source_path.strip() and self.default_value is None:
            raise ValueError(
                f"Mapping for target_field '{self.target_field}' must provide "
                "either source_path or default_value."
            )
        if isinstance(self.default_value, str) and contains_literal_secret(self.default_value):
            raise ValueError(
                f"Mapping for target_field '{self.target_field}' contains a literal secret."
            )
        return self


class AuthBoundaryMapping(BaseModel):
    """Authentication and credential boundary mapping (references env vars only)."""

    model_config = ConfigDict(extra="forbid")

    scheme: AuthScheme = AuthScheme.NONE
    secret_env_var: str = Field(default="", max_length=128)
    header_name: str = Field(default="Authorization", max_length=128)
    header_prefix: str = Field(default="Bearer ", max_length=64)
    provider: str = Field(default="", max_length=128)
    granted_scopes: list[str] = Field(default_factory=list)
    least_privilege: bool = True

    @field_validator("secret_env_var")
    @classmethod
    def _validate_secret_env_var(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            return ""
        if contains_literal_secret(cleaned):
            raise ValueError("secret_env_var must be an environment variable name, not a secret.")
        if not _ENV_VAR_RE.match(cleaned):
            raise ValueError(
                f"secret_env_var '{cleaned}' must be an uppercase env var name (e.g. STRIPE_API_KEY)."
            )
        return cleaned

    @field_validator("header_prefix")
    @classmethod
    def _validate_header_prefix(cls, value: str) -> str:
        if contains_literal_secret(value):
            raise ValueError("header_prefix must not contain a literal secret.")
        return value

    @model_validator(mode="after")
    def _validate_scheme_requirements(self) -> AuthBoundaryMapping:
        if self.scheme != AuthScheme.NONE and not self.secret_env_var:
            raise ValueError(
                f"Auth scheme '{self.scheme.value}' requires a non-empty secret_env_var."
            )
        return self


class ErrorTranslationRule(BaseModel):
    """Maps an upstream error code/exception into a normalized domain error."""

    model_config = ConfigDict(extra="forbid")

    source_error: str = Field(min_length=1, max_length=128)
    target_error_code: str = Field(min_length=1, max_length=128)
    retryable: bool = False
    http_status: int = Field(default=502, ge=400, le=599)


class ResiliencePolicy(BaseModel):
    """Retry, timeout, idempotency, fallback, and error translation configuration."""

    model_config = ConfigDict(extra="forbid")

    timeout_seconds: float = Field(default=10.0, gt=0.0, le=300.0)
    max_retries: int = Field(default=2, ge=0, le=10)
    backoff_base_seconds: float = Field(default=0.25, ge=0.0, le=60.0)
    idempotency_enabled: bool = True
    idempotency_header: str = Field(default="Idempotency-Key", min_length=1, max_length=128)
    fallback_mode: str = Field(default="fail_closed", max_length=32)
    error_translations: list[ErrorTranslationRule] = Field(default_factory=list)


class AdapterSynthesisRequest(BaseModel):
    """Full explicit contract request to synthesize an adapter and its contract tests."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default=ADAPTER_SYNTHESIS_SCHEMA_VERSION)
    adapter_name: str = Field(min_length=2, max_length=128)
    adapter_kind: AdapterKind
    source_contract: ComponentInterfaceContract
    target_contract: ComponentInterfaceContract
    request_mappings: list[FieldMapping] = Field(default_factory=list)
    response_mappings: list[FieldMapping] = Field(default_factory=list)
    auth_boundary: AuthBoundaryMapping = Field(default_factory=AuthBoundaryMapping)
    resilience: ResiliencePolicy = Field(default_factory=ResiliencePolicy)
    reused_capabilities: list[str] = Field(default_factory=list)
    event_topic: str = Field(default="", max_length=256)
    base_url_env_var: str = Field(default="", max_length=128)

    @field_validator("base_url_env_var")
    @classmethod
    def _validate_base_url_env_var(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            return ""
        if not _ENV_VAR_RE.match(cleaned):
            raise ValueError(
                f"base_url_env_var '{cleaned}' must be an uppercase env var name."
            )
        return cleaned


class MappingValidationIssue(BaseModel):
    """A single pre-runtime validation finding on an adapter contract or mapping."""

    model_config = ConfigDict(extra="forbid")

    severity: str = Field(pattern="^(error|warning)$")
    code: str = Field(min_length=1, max_length=64)
    field: str = Field(default="", max_length=128)
    message: str = Field(min_length=1, max_length=512)


class MappingValidationResult(BaseModel):
    """Aggregate pre-runtime validation result for an adapter synthesis request."""

    model_config = ConfigDict(extra="forbid")

    valid: bool
    issues: list[MappingValidationIssue] = Field(default_factory=list)


class AdapterCostReport(BaseModel):
    """Recorded adapter complexity, cost, and ongoing maintenance burden."""

    model_config = ConfigDict(extra="forbid")

    adapter_name: str
    generated_loc: int = Field(ge=0)
    mapping_count: int = Field(ge=0)
    coercion_count: int = Field(ge=0)
    auth_boundary_complexity: int = Field(ge=0)
    resilience_complexity: int = Field(ge=0)
    reused_capability_count: int = Field(ge=0)
    complexity_score: float = Field(ge=0.0)
    estimated_maintenance_hours_per_month: float = Field(ge=0.0)
    maintenance_burden: OperationalBurden
    notes: list[str] = Field(default_factory=list)


class GeneratedFile(BaseModel):
    """A synthesized source or test file with deterministic SHA-256 digest."""

    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1, max_length=256)
    content: str = Field(min_length=1)
    sha256: str = Field(min_length=64, max_length=64)


class SynthesizedAdapter(BaseModel):
    """Complete output of P3-04 adapter synthesis including code, tests, and cost."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default=ADAPTER_SYNTHESIS_SCHEMA_VERSION)
    adapter_name: str
    adapter_kind: AdapterKind
    source_component: str
    target_component: str
    reused_capabilities: list[str] = Field(default_factory=list)
    validation: MappingValidationResult
    adapter_file: GeneratedFile
    test_file: GeneratedFile
    cost_report: AdapterCostReport
    secret_scan_passed: bool
    contract_hash: str = Field(min_length=64, max_length=64)
