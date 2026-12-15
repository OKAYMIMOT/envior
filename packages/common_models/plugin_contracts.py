"""Canonical versioned schemas for P9-06 Plugin, Tool, API, and SDK Contracts.

Reuses ENVIOR's existing ``Capability`` and ``ActorType``
(``packages.common_models.permission_boundaries``) and ``SecretScope``
(``workers.security.secrets_management``) without duplicating security primitives.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from packages.common_models.permission_boundaries import Capability
from workers.security.secrets_management import SecretScope

PLUGIN_CONTRACT_SCHEMA_VERSION = "1.0.0"
SUPPORTED_PLUGIN_CONTRACT_VERSIONS: frozenset[str] = frozenset(
    {PLUGIN_CONTRACT_SCHEMA_VERSION}
)
PLATFORM_API_VERSION = "1.0.0"
SDK_CONTRACT_VERSION = "1.0.0"

_SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
_SLUG_RE = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")

FORBIDDEN_PLUGIN_CAPABILITIES: frozenset[Capability] = frozenset(
    {
        Capability.EXECUTE_HOST_SHELL,
        Capability.ADMINISTER_PLATFORM,
        Capability.MANAGE_SECRETS,
    }
)

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Isolated non-root container runtime conventions for untrusted plugin execution",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Strict Pydantic v2 schemas for versioned plugin manifests, tools, and SDK contracts",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "Thin FastAPI control-plane endpoints for plugin lifecycle and invocation",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Health-check probing and readiness contract conventions for plugins",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Structured tool-call input/output contracts and actor attribution metadata",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Typed contract compatibility and registry query response models",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Controlled activation, deprecation, and sunset lifecycle gating",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Strict API versioning, backward-compatibility checks, and secret redaction",
    },
}


def parse_semver(version: str) -> tuple[int, int, int]:
    """Parse a strict MAJOR.MINOR.PATCH semantic version string."""
    match = _SEMVER_RE.match(version.strip())
    if not match:
        raise ValueError(f"Invalid semantic version {version!r}; expected MAJOR.MINOR.PATCH")
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


class PluginKind(StrEnum):
    """Supported extension categories."""

    PLUGIN = "plugin"
    TOOL = "tool"
    CONNECTOR = "connector"
    SDK_ADAPTER = "sdk_adapter"


class PluginStatus(StrEnum):
    """Lifecycle states of a registered plugin version."""

    PENDING_REVIEW = "pending_review"
    ACTIVE = "active"
    DEPRECATED = "deprecated"
    SUNSET = "sunset"
    DISABLED = "disabled"
    REVOKED = "revoked"


class HealthStatus(StrEnum):
    """Operational health status returned by plugin health checks."""

    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"
    UNKNOWN = "unknown"


class CompatibilityLevel(StrEnum):
    """Compatibility verdict against a target platform and SDK version."""

    COMPATIBLE = "compatible"
    DEPRECATED_COMPATIBLE = "deprecated_compatible"
    INCOMPATIBLE = "incompatible"


class SchemaFieldType(StrEnum):
    """Allowed JSON-schema-like primitive and container types for tool contracts."""

    STRING = "string"
    INTEGER = "integer"
    NUMBER = "number"
    BOOLEAN = "boolean"
    ARRAY = "array"
    OBJECT = "object"


class ToolSchemaProperty(BaseModel):
    """Typed property definition within a tool input or output schema."""

    model_config = ConfigDict(extra="forbid")

    type: SchemaFieldType
    description: str = Field(default="", max_length=512)
    enum: list[Any] | None = None
    min_length: int | None = Field(default=None, ge=0)
    max_length: int | None = Field(default=None, ge=0)
    minimum: float | None = None
    maximum: float | None = None
    items_type: SchemaFieldType | None = None
    required_keys: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_bounds(self) -> ToolSchemaProperty:
        if (
            self.min_length is not None
            and self.max_length is not None
            and self.min_length > self.max_length
        ):
            raise ValueError("min_length must be <= max_length")
        if (
            self.minimum is not None
            and self.maximum is not None
            and self.minimum > self.maximum
        ):
            raise ValueError("minimum must be <= maximum")
        if self.items_type is not None and self.type != SchemaFieldType.ARRAY:
            raise ValueError("items_type is only valid when type == 'array'")
        if self.required_keys and self.type != SchemaFieldType.OBJECT:
            raise ValueError("required_keys is only valid when type == 'object'")
        if self.enum is not None and len(self.enum) == 0:
            raise ValueError("enum must be non-empty when specified")
        return self


class ToolPayloadSchema(BaseModel):
    """Strict object schema for tool input or output payloads."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default=PLUGIN_CONTRACT_SCHEMA_VERSION)
    type: str = Field(default="object")
    properties: dict[str, ToolSchemaProperty] = Field(default_factory=dict)
    required: list[str] = Field(default_factory=list)
    additional_properties: bool = False

    @field_validator("schema_version")
    @classmethod
    def _validate_schema_version(cls, value: str) -> str:
        parse_semver(value)
        return value

    @field_validator("type")
    @classmethod
    def _validate_root_type(cls, value: str) -> str:
        if value != "object":
            raise ValueError("ToolPayloadSchema root type must be 'object'")
        return value

    @model_validator(mode="after")
    def _validate_properties_and_required(self) -> ToolPayloadSchema:
        for prop_name in self.properties:
            if not prop_name or not prop_name.strip():
                raise ValueError("Schema property names must be non-empty")
        missing = [req for req in self.required if req not in self.properties]
        if missing:
            raise ValueError(f"Required fields missing from properties: {missing}")
        if len(set(self.required)) != len(self.required):
            raise ValueError("Duplicate entries in required field list")
        return self


class ToolContract(BaseModel):
    """Contract for a single callable tool exposed by a plugin."""

    model_config = ConfigDict(extra="forbid")

    tool_id: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=512)
    version: str = Field(default="1.0.0")
    input_schema: ToolPayloadSchema
    output_schema: ToolPayloadSchema
    idempotent: bool = False
    timeout_seconds: int = Field(default=30, ge=1, le=300)
    mutates_project_state: bool = False

    @field_validator("tool_id")
    @classmethod
    def _validate_tool_id(cls, value: str) -> str:
        if not _SLUG_RE.match(value):
            raise ValueError(
                f"Invalid tool_id {value!r}; must match {_SLUG_RE.pattern}"
            )
        return value

    @field_validator("version")
    @classmethod
    def _validate_version(cls, value: str) -> str:
        parse_semver(value)
        return value


class PermissionDeclaration(BaseModel):
    """Explicit permissions requested by a plugin before human review."""

    model_config = ConfigDict(extra="forbid")

    capabilities: list[Capability] = Field(default_factory=list)
    resource_scopes: list[str] = Field(default_factory=list)
    network_egress_hosts: list[str] = Field(default_factory=list)
    justification: str = Field(min_length=5, max_length=512)

    @field_validator("capabilities")
    @classmethod
    def _reject_forbidden_capabilities(cls, value: list[Capability]) -> list[Capability]:
        forbidden = [cap for cap in value if cap in FORBIDDEN_PLUGIN_CAPABILITIES]
        if forbidden:
            names = ", ".join(cap.value for cap in forbidden)
            raise ValueError(f"Forbidden plugin capabilities declared: {names}")
        return list(dict.fromkeys(value))


class SecretScopeDeclaration(BaseModel):
    """Scoped secret requirement declared by a plugin."""

    model_config = ConfigDict(extra="forbid")

    secret_name: str = Field(min_length=1, max_length=128)
    allowed_scopes: list[SecretScope] = Field(
        default_factory=lambda: [SecretScope.EXECUTION], min_length=1
    )
    required: bool = True
    purpose: str = Field(min_length=3, max_length=256)

    @field_validator("allowed_scopes")
    @classmethod
    def _enforce_execution_scope_only(cls, value: list[SecretScope]) -> list[SecretScope]:
        disallowed = [scope for scope in value if scope != SecretScope.EXECUTION]
        if disallowed:
            names = ", ".join(scope.value for scope in disallowed)
            raise ValueError(
                f"Plugins may only declare execution secret scope; disallowed: {names}"
            )
        return [SecretScope.EXECUTION]


class HealthCheckSpec(BaseModel):
    """Health-check specification for a plugin."""

    model_config = ConfigDict(extra="forbid")

    endpoint: str = Field(default="internal://health", min_length=1, max_length=256)
    interval_seconds: int = Field(default=60, ge=5, le=3600)
    timeout_seconds: int = Field(default=5, ge=1, le=60)
    failure_threshold: int = Field(default=3, ge=1, le=20)


class HealthCheckResult(BaseModel):
    """Outcome of executing a plugin health check."""

    plugin_id: str
    version: str
    status: HealthStatus
    latency_ms: float = Field(ge=0.0)
    checked_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    detail: str = ""
    consecutive_failures: int = Field(default=0, ge=0)


class CompatibilitySpec(BaseModel):
    """Platform and SDK version compatibility bounds for a plugin."""

    model_config = ConfigDict(extra="forbid")

    min_platform_version: str = Field(default=PLATFORM_API_VERSION)
    max_platform_version: str | None = None
    min_sdk_version: str = Field(default=SDK_CONTRACT_VERSION)
    breaking_changes: list[str] = Field(default_factory=list)

    @field_validator("min_platform_version", "min_sdk_version")
    @classmethod
    def _validate_required_semver(cls, value: str) -> str:
        parse_semver(value)
        return value

    @field_validator("max_platform_version")
    @classmethod
    def _validate_optional_semver(cls, value: str | None) -> str | None:
        if value is not None:
            parse_semver(value)
        return value

    @model_validator(mode="after")
    def _validate_range(self) -> CompatibilitySpec:
        if self.max_platform_version is not None and parse_semver(
            self.max_platform_version
        ) < parse_semver(self.min_platform_version):
            raise ValueError("max_platform_version must be >= min_platform_version")
        return self


class DeprecationPolicy(BaseModel):
    """Explicit deprecation and sunset lifecycle policy."""

    model_config = ConfigDict(extra="forbid")

    deprecated: bool = False
    deprecated_in_version: str | None = None
    sunset_version: str | None = None
    sunset_date: datetime | None = None
    replacement_plugin_id: str | None = None
    migration_guide_url: str = Field(default="", max_length=512)
    grace_period_days: int = Field(default=90, ge=0, le=730)

    @field_validator("deprecated_in_version", "sunset_version")
    @classmethod
    def _validate_optional_semver(cls, value: str | None) -> str | None:
        if value is not None:
            parse_semver(value)
        return value

    @model_validator(mode="after")
    def _validate_deprecation_consistency(self) -> DeprecationPolicy:
        if self.deprecated:
            if self.sunset_version is None and self.sunset_date is None:
                raise ValueError(
                    "Deprecated plugins must specify sunset_version or sunset_date"
                )
            if (
                self.deprecated_in_version is not None
                and self.sunset_version is not None
                and parse_semver(self.sunset_version)
                <= parse_semver(self.deprecated_in_version)
            ):
                raise ValueError(
                    "sunset_version must be strictly greater than deprecated_in_version"
                )
        return self


class PluginManifest(BaseModel):
    """Canonical versioned manifest for an ENVIOR plugin or tool integration."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default=PLUGIN_CONTRACT_SCHEMA_VERSION)
    plugin_id: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    version: str = Field(min_length=5, max_length=32)
    kind: PluginKind = PluginKind.PLUGIN
    author: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=1024)
    permissions: PermissionDeclaration
    secret_scopes: list[SecretScopeDeclaration] = Field(default_factory=list)
    tools: list[ToolContract] = Field(min_length=1)
    health_check: HealthCheckSpec = Field(default_factory=HealthCheckSpec)
    compatibility: CompatibilitySpec = Field(default_factory=CompatibilitySpec)
    deprecation: DeprecationPolicy = Field(default_factory=DeprecationPolicy)

    @field_validator("schema_version")
    @classmethod
    def _validate_manifest_schema_version(cls, value: str) -> str:
        if value not in SUPPORTED_PLUGIN_CONTRACT_VERSIONS:
            raise ValueError(
                f"Unsupported plugin contract schema_version {value!r}; "
                f"supported: {sorted(SUPPORTED_PLUGIN_CONTRACT_VERSIONS)}"
            )
        return value

    @field_validator("plugin_id")
    @classmethod
    def _validate_plugin_id(cls, value: str) -> str:
        if not _SLUG_RE.match(value):
            raise ValueError(
                f"Invalid plugin_id {value!r}; must match {_SLUG_RE.pattern}"
            )
        return value

    @field_validator("version")
    @classmethod
    def _validate_plugin_version(cls, value: str) -> str:
        parse_semver(value)
        return value

    @model_validator(mode="after")
    def _validate_unique_tools_and_secrets(self) -> PluginManifest:
        tool_ids = [t.tool_id for t in self.tools]
        if len(set(tool_ids)) != len(tool_ids):
            raise ValueError("Duplicate tool_id values in plugin manifest")
        secret_names = [s.secret_name for s in self.secret_scopes]
        if len(set(secret_names)) != len(secret_names):
            raise ValueError("Duplicate secret_name entries in secret_scopes")
        return self


class CompatibilityReport(BaseModel):
    """Result of evaluating a plugin manifest against platform and SDK versions."""

    plugin_id: str
    plugin_version: str
    platform_version: str
    sdk_version: str
    level: CompatibilityLevel
    compatible: bool
    warnings: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)


class UpgradeCompatibilityReport(BaseModel):
    """Contract compatibility analysis between two versions of the same plugin."""

    plugin_id: str
    from_version: str
    to_version: str
    is_major_bump: bool
    backward_compatible: bool
    breaking_changes: list[str] = Field(default_factory=list)
    non_breaking_changes: list[str] = Field(default_factory=list)
    semver_compliant: bool


class PluginRecord(BaseModel):
    """Registry state for a registered versioned plugin."""

    manifest: PluginManifest
    status: PluginStatus
    approval_request_id: str
    registered_by: str
    registered_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    reviewed_by: str | None = None
    reviewed_at: datetime | None = None
    review_note: str = ""
    last_health: HealthCheckResult | None = None
    consecutive_failures: int = 0
    l3_capabilities_used: list[str] = Field(
        default_factory=lambda: list(L3_VERIFIED_CAPABILITIES.keys())
    )


class PluginInvocationResult(BaseModel):
    """Result of executing a plugin tool with canonical state protection."""

    invocation_id: str
    plugin_id: str
    plugin_version: str
    tool_id: str
    success: bool
    output: dict[str, Any] | None = None
    error: str | None = None
    duration_ms: float = Field(ge=0.0)
    state_preserved: bool = True
    state_checksum_before: str
    state_checksum_after: str
    executed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


# --- API Request Models ---


class PluginRegisterRequest(BaseModel):
    """Request body to register a new versioned plugin manifest."""

    manifest: PluginManifest
    actor_id: str = Field(default="developer", min_length=1, max_length=128)


class PluginReviewRequest(BaseModel):
    """Request body for human permission review prior to plugin activation."""

    approver_id: str = Field(min_length=1, max_length=128)
    approver_role: str = Field(min_length=1, max_length=64)
    approve: bool = True
    note: str = Field(default="", max_length=512)


class PluginInvokeRequest(BaseModel):
    """Request body to invoke a registered plugin tool."""

    payload: dict[str, Any] = Field(default_factory=dict)
    canonical_project_state: dict[str, Any] = Field(default_factory=dict)
    actor_id: str = Field(default="agent", min_length=1, max_length=128)


class PluginDeprecateRequest(BaseModel):
    """Request body to apply a deprecation policy to a plugin version."""

    policy: DeprecationPolicy


class CompatibilityCheckRequest(BaseModel):
    """Request body to evaluate manifest compatibility against platform/SDK versions."""

    manifest: PluginManifest
    platform_version: str = Field(default=PLATFORM_API_VERSION)
    sdk_version: str = Field(default=SDK_CONTRACT_VERSION)

    @field_validator("platform_version", "sdk_version")
    @classmethod
    def _validate_versions(cls, value: str) -> str:
        parse_semver(value)
        return value
