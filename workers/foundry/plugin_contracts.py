"""P9-06 Plugin, Tool, API, and SDK Contract Registry and Isolated Execution Engine.

Reuses ENVIOR's existing security primitives:
- ``workers.security.approval_gates.ApprovalGateEnforcer`` (human permission review)
- ``workers.security.secrets_management.SecretVault`` (scoped execution secrets & redaction)
- ``packages.common_models.permission_boundaries.PermissionBoundary`` (capability checks)
"""

from __future__ import annotations

import copy
import hashlib
import json
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from packages.common_models.permission_boundaries import (
    ActorType,
    Capability,
    PermissionBoundary,
    enforce_capability,
)
from packages.common_models.plugin_contracts import (
    L3_VERIFIED_CAPABILITIES,
    PLATFORM_API_VERSION,
    PLUGIN_CONTRACT_SCHEMA_VERSION,
    SDK_CONTRACT_VERSION,
    CompatibilityLevel,
    CompatibilityReport,
    DeprecationPolicy,
    HealthCheckResult,
    HealthStatus,
    PluginInvocationResult,
    PluginManifest,
    PluginRecord,
    PluginStatus,
    SchemaFieldType,
    ToolContract,
    ToolPayloadSchema,
    ToolSchemaProperty,
    UpgradeCompatibilityReport,
    parse_semver,
)
from workers.security.approval_gates import ApprovalGateEnforcer, GateCategory
from workers.security.secrets_management import (
    SecretAccessDeniedError,
    SecretLeakageError,
    SecretScope,
    SecretVault,
)

ToolHandler = Callable[[dict[str, Any], dict[str, Any], dict[str, str]], dict[str, Any]]
HealthProbe = Callable[[PluginManifest], tuple[HealthStatus, str]]


class PluginContractError(ValueError):
    """Base contract error for plugin registration and validation."""


class PluginNotFoundError(LookupError):
    """Raised when a requested plugin version or tool is not registered."""


class PluginSchemaValidationError(PluginContractError):
    """Raised when a tool input or output payload violates its schema contract."""


class PluginActivationError(PermissionError):
    """Raised when an unreviewed, revoked, sunset, or disabled plugin is invoked."""


class PluginCompatibilityError(PluginContractError):
    """Raised when a plugin manifest is incompatible with the current platform/SDK."""


def _state_checksum(state: dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 digest of a canonical project state dict."""
    serialized = json.dumps(state, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _check_value_type(value: Any, field_type: SchemaFieldType) -> bool:
    if field_type == SchemaFieldType.STRING:
        return isinstance(value, str)
    if field_type == SchemaFieldType.INTEGER:
        return isinstance(value, int) and not isinstance(value, bool)
    if field_type == SchemaFieldType.NUMBER:
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if field_type == SchemaFieldType.BOOLEAN:
        return isinstance(value, bool)
    if field_type == SchemaFieldType.ARRAY:
        return isinstance(value, list)
    if field_type == SchemaFieldType.OBJECT:
        return isinstance(value, dict)
    return False


def _validate_property_value(
    field_name: str,
    value: Any,
    prop: ToolSchemaProperty,
    *,
    direction: str,
) -> None:
    if not _check_value_type(value, prop.type):
        raise PluginSchemaValidationError(
            f"{direction} field {field_name!r} expected type {prop.type.value!r}, "
            f"got {type(value).__name__!r}"
        )
    if prop.enum is not None and value not in prop.enum:
        raise PluginSchemaValidationError(
            f"{direction} field {field_name!r} value {value!r} not in allowed enum {prop.enum}"
        )
    if isinstance(value, str):
        if prop.min_length is not None and len(value) < prop.min_length:
            raise PluginSchemaValidationError(
                f"{direction} field {field_name!r} length {len(value)} < min_length {prop.min_length}"
            )
        if prop.max_length is not None and len(value) > prop.max_length:
            raise PluginSchemaValidationError(
                f"{direction} field {field_name!r} length {len(value)} > max_length {prop.max_length}"
            )
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if prop.minimum is not None and value < prop.minimum:
            raise PluginSchemaValidationError(
                f"{direction} field {field_name!r} value {value} < minimum {prop.minimum}"
            )
        if prop.maximum is not None and value > prop.maximum:
            raise PluginSchemaValidationError(
                f"{direction} field {field_name!r} value {value} > maximum {prop.maximum}"
            )
    if isinstance(value, list) and prop.items_type is not None:
        for idx, item in enumerate(value):
            if not _check_value_type(item, prop.items_type):
                raise PluginSchemaValidationError(
                    f"{direction} field {field_name!r}[{idx}] expected item type "
                    f"{prop.items_type.value!r}, got {type(item).__name__!r}"
                )
    if isinstance(value, dict) and prop.required_keys:
        missing_nested = [k for k in prop.required_keys if k not in value]
        if missing_nested:
            raise PluginSchemaValidationError(
                f"{direction} field {field_name!r} missing required object keys: {missing_nested}"
            )


def validate_payload_against_schema(
    payload: Any,
    schema: ToolPayloadSchema,
    *,
    direction: str = "input",
) -> None:
    """Validate a tool input or output payload strictly against its ToolPayloadSchema."""
    if not isinstance(payload, dict):
        raise PluginSchemaValidationError(
            f"{direction} payload must be a JSON object, got {type(payload).__name__!r}"
        )
    missing = [req for req in schema.required if req not in payload]
    if missing:
        raise PluginSchemaValidationError(
            f"{direction} payload missing required fields: {missing}"
        )
    if not schema.additional_properties:
        unknown = [k for k in payload if k not in schema.properties]
        if unknown:
            raise PluginSchemaValidationError(
                f"{direction} payload contains undeclared fields: {unknown}"
            )
    for field_name, value in payload.items():
        prop = schema.properties.get(field_name)
        if prop is not None:
            _validate_property_value(field_name, value, prop, direction=direction)


def evaluate_compatibility(
    manifest: PluginManifest,
    *,
    platform_version: str = PLATFORM_API_VERSION,
    sdk_version: str = SDK_CONTRACT_VERSION,
    now: datetime | None = None,
) -> CompatibilityReport:
    """Evaluate a plugin manifest's compatibility against platform and SDK versions."""
    current_time = now or datetime.now(UTC)
    plat_ver = parse_semver(platform_version)
    sdk_ver = parse_semver(sdk_version)
    min_plat = parse_semver(manifest.compatibility.min_platform_version)
    min_sdk = parse_semver(manifest.compatibility.min_sdk_version)

    reasons: list[str] = []
    warnings: list[str] = []

    if plat_ver < min_plat:
        reasons.append(
            f"Platform version {platform_version} is below minimum required "
            f"{manifest.compatibility.min_platform_version}"
        )
    if manifest.compatibility.max_platform_version is not None:
        max_plat = parse_semver(manifest.compatibility.max_platform_version)
        if plat_ver > max_plat:
            reasons.append(
                f"Platform version {platform_version} exceeds maximum supported "
                f"{manifest.compatibility.max_platform_version}"
            )
    elif plat_ver[0] != min_plat[0]:
        reasons.append(
            f"Platform major version {plat_ver[0]} is incompatible with manifest "
            f"major version {min_plat[0]}"
        )

    if sdk_ver < min_sdk:
        reasons.append(
            f"SDK version {sdk_version} is below minimum required "
            f"{manifest.compatibility.min_sdk_version}"
        )
    elif sdk_ver[0] != min_sdk[0]:
        reasons.append(
            f"SDK major version {sdk_ver[0]} is incompatible with manifest "
            f"SDK major version {min_sdk[0]}"
        )

    dep = manifest.deprecation
    if dep.deprecated:
        if dep.sunset_date is not None and current_time >= dep.sunset_date:
            reasons.append(
                f"Plugin {manifest.plugin_id}@{manifest.version} passed sunset date "
                f"{dep.sunset_date.isoformat()}"
            )
        if dep.sunset_version is not None and plat_ver >= parse_semver(dep.sunset_version):
            reasons.append(
                f"Plugin {manifest.plugin_id}@{manifest.version} is sunset at "
                f"platform version {dep.sunset_version}"
            )
        if not reasons:
            replacement = (
                f" Migrate to {dep.replacement_plugin_id}."
                if dep.replacement_plugin_id
                else ""
            )
            warnings.append(
                f"Plugin {manifest.plugin_id}@{manifest.version} is deprecated.{replacement}"
            )

    if reasons:
        level = CompatibilityLevel.INCOMPATIBLE
        compatible = False
    elif warnings:
        level = CompatibilityLevel.DEPRECATED_COMPATIBLE
        compatible = True
    else:
        level = CompatibilityLevel.COMPATIBLE
        compatible = True

    return CompatibilityReport(
        plugin_id=manifest.plugin_id,
        plugin_version=manifest.version,
        platform_version=platform_version,
        sdk_version=sdk_version,
        level=level,
        compatible=compatible,
        warnings=warnings,
        reasons=reasons,
    )


def check_manifest_upgrade_compatibility(
    old_manifest: PluginManifest,
    new_manifest: PluginManifest,
) -> UpgradeCompatibilityReport:
    """Verify contract backward compatibility between two versions of the same plugin."""
    if old_manifest.plugin_id != new_manifest.plugin_id:
        raise PluginContractError(
            f"Cannot compare different plugins: {old_manifest.plugin_id!r} vs "
            f"{new_manifest.plugin_id!r}"
        )
    old_ver = parse_semver(old_manifest.version)
    new_ver = parse_semver(new_manifest.version)
    is_major_bump = new_ver[0] > old_ver[0]

    old_tools = {t.tool_id: t for t in old_manifest.tools}
    new_tools = {t.tool_id: t for t in new_manifest.tools}

    breaking: list[str] = []
    non_breaking: list[str] = []

    for tool_id, old_tool in old_tools.items():
        if tool_id not in new_tools:
            breaking.append(f"Removed tool {tool_id!r}")
            continue
        new_tool = new_tools[tool_id]
        # Adding a new required input field breaks existing callers.
        added_required_inputs = set(new_tool.input_schema.required) - set(
            old_tool.input_schema.required
        )
        for field_name in sorted(added_required_inputs):
            breaking.append(
                f"Tool {tool_id!r} added required input field {field_name!r}"
            )
        # Changing an existing input property's type breaks callers.
        for field_name, old_prop in old_tool.input_schema.properties.items():
            new_prop = new_tool.input_schema.properties.get(field_name)
            if new_prop is None:
                breaking.append(f"Tool {tool_id!r} removed input field {field_name!r}")
            elif new_prop.type != old_prop.type:
                breaking.append(
                    f"Tool {tool_id!r} changed input field {field_name!r} type "
                    f"from {old_prop.type.value!r} to {new_prop.type.value!r}"
                )
        # Removing an existing output field or changing its type breaks consumers.
        for field_name, old_prop in old_tool.output_schema.properties.items():
            new_prop = new_tool.output_schema.properties.get(field_name)
            if new_prop is None:
                breaking.append(f"Tool {tool_id!r} removed output field {field_name!r}")
            elif new_prop.type != old_prop.type:
                breaking.append(
                    f"Tool {tool_id!r} changed output field {field_name!r} type "
                    f"from {old_prop.type.value!r} to {new_prop.type.value!r}"
                )
        # Adding optional input or new output fields is non-breaking.
        added_optional_inputs = (
            set(new_tool.input_schema.properties)
            - set(old_tool.input_schema.properties)
            - set(new_tool.input_schema.required)
        )
        for field_name in sorted(added_optional_inputs):
            non_breaking.append(
                f"Tool {tool_id!r} added optional input field {field_name!r}"
            )
        added_outputs = set(new_tool.output_schema.properties) - set(
            old_tool.output_schema.properties
        )
        for field_name in sorted(added_outputs):
            non_breaking.append(f"Tool {tool_id!r} added output field {field_name!r}")

    for tool_id in sorted(set(new_tools) - set(old_tools)):
        non_breaking.append(f"Added tool {tool_id!r}")

    backward_compatible = len(breaking) == 0
    semver_compliant = backward_compatible or is_major_bump

    return UpgradeCompatibilityReport(
        plugin_id=old_manifest.plugin_id,
        from_version=old_manifest.version,
        to_version=new_manifest.version,
        is_major_bump=is_major_bump,
        backward_compatible=backward_compatible,
        breaking_changes=breaking,
        non_breaking_changes=non_breaking,
        semver_compliant=semver_compliant,
    )


class PluginContractRegistry:
    """Manages versioned plugin manifests, permission reviews, secrets, health, and isolated invocation."""

    def __init__(
        self,
        *,
        platform_version: str = PLATFORM_API_VERSION,
        sdk_version: str = SDK_CONTRACT_VERSION,
        approval_enforcer: ApprovalGateEnforcer | None = None,
        secret_vault: SecretVault | None = None,
    ) -> None:
        parse_semver(platform_version)
        parse_semver(sdk_version)
        self.platform_version = platform_version
        self.sdk_version = sdk_version
        self._approvals = approval_enforcer or ApprovalGateEnforcer()
        self._vault = secret_vault or SecretVault()
        self._records: dict[tuple[str, str], PluginRecord] = {}
        self._handlers: dict[tuple[str, str, str], ToolHandler] = {}

    def register_secret(self, name: str, value: str) -> None:
        """Register an execution-scoped secret in the server-side vault."""
        self._vault.register_secret(
            name, value, allowed_scopes=frozenset({SecretScope.EXECUTION})
        )

    def register_manifest(
        self,
        manifest: PluginManifest,
        *,
        actor_id: str = "developer",
        handlers: dict[str, ToolHandler] | None = None,
    ) -> PluginRecord:
        """Register a versioned plugin manifest in PENDING_REVIEW state.

        Plugins are NEVER auto-activated; their declared permissions must be
        reviewed by a human approver via ``review_and_activate``.
        """
        key = (manifest.plugin_id, manifest.version)
        if key in self._records:
            raise PluginContractError(
                f"Plugin {manifest.plugin_id}@{manifest.version} is already registered"
            )

        compat = evaluate_compatibility(
            manifest,
            platform_version=self.platform_version,
            sdk_version=self.sdk_version,
        )
        if not compat.compatible:
            raise PluginCompatibilityError(
                f"Incompatible manifest {manifest.plugin_id}@{manifest.version}: "
                + "; ".join(compat.reasons)
            )

        approval_req = self._approvals.request_approval(
            category=GateCategory.HIGH_IMPACT,
            action=f"plugin.activate:{manifest.plugin_id}@{manifest.version}",
            actor_id=actor_id,
            resource=f"plugin://{manifest.plugin_id}@{manifest.version}",
            reason=manifest.permissions.justification,
        )

        record = PluginRecord(
            manifest=manifest,
            status=PluginStatus.PENDING_REVIEW,
            approval_request_id=approval_req.request_id,
            registered_by=actor_id,
        )
        self._records[key] = record

        if handlers:
            valid_tool_ids = {t.tool_id for t in manifest.tools}
            for tool_id, fn in handlers.items():
                if tool_id not in valid_tool_ids:
                    raise PluginContractError(
                        f"Handler provided for unknown tool_id {tool_id!r}"
                    )
                self._handlers[(manifest.plugin_id, manifest.version, tool_id)] = fn

        return record

    def register_tool_handler(
        self, plugin_id: str, version: str, tool_id: str, handler: ToolHandler
    ) -> None:
        """Attach an in-process callable handler for a registered plugin tool."""
        record = self.get_record(plugin_id, version)
        if not any(t.tool_id == tool_id for t in record.manifest.tools):
            raise PluginNotFoundError(
                f"Tool {tool_id!r} not declared in {plugin_id}@{version}"
            )
        self._handlers[(plugin_id, version, tool_id)] = handler

    def get_record(self, plugin_id: str, version: str) -> PluginRecord:
        """Retrieve a registered plugin record."""
        record = self._records.get((plugin_id, version))
        if record is None:
            raise PluginNotFoundError(f"Plugin {plugin_id}@{version} not found")
        return record

    def list_records(self, *, status: PluginStatus | None = None) -> list[PluginRecord]:
        """List registered plugin records, optionally filtered by status."""
        records = list(self._records.values())
        if status is not None:
            records = [r for r in records if r.status == status]
        return records

    def review_and_activate(
        self,
        plugin_id: str,
        version: str,
        *,
        approver_id: str,
        approver_role: str,
        approve: bool = True,
        note: str = "",
    ) -> PluginRecord:
        """Review a plugin's declared permissions and activate or revoke it."""
        record = self.get_record(plugin_id, version)
        if approve:
            decided = self._approvals.approve(
                record.approval_request_id,
                approver_id=approver_id,
                approver_role=approver_role,
                note=note,
            )
            record.status = (
                PluginStatus.DEPRECATED
                if record.manifest.deprecation.deprecated
                else PluginStatus.ACTIVE
            )
        else:
            decided = self._approvals.deny(
                record.approval_request_id,
                approver_id=approver_id,
                approver_role=approver_role,
                note=note,
            )
            record.status = PluginStatus.REVOKED

        record.reviewed_by = decided.decided_by
        record.reviewed_at = decided.decided_at
        record.review_note = decided.decision_note
        return record

    def deprecate_plugin(
        self,
        plugin_id: str,
        version: str,
        policy: DeprecationPolicy,
        *,
        now: datetime | None = None,
    ) -> PluginRecord:
        """Apply a deprecation/sunset policy to a registered plugin version."""
        record = self.get_record(plugin_id, version)
        current_time = now or datetime.now(UTC)
        record.manifest = record.manifest.model_copy(update={"deprecation": policy})
        if policy.deprecated:
            is_sunset = (
                policy.sunset_date is not None and current_time >= policy.sunset_date
            ) or (
                policy.sunset_version is not None
                and parse_semver(self.platform_version)
                >= parse_semver(policy.sunset_version)
            )
            record.status = PluginStatus.SUNSET if is_sunset else PluginStatus.DEPRECATED
        return record

    def build_permission_boundary(self, plugin_id: str, version: str) -> PermissionBoundary:
        """Build an ENVIOR PermissionBoundary from the plugin's reviewed permissions."""
        record = self.get_record(plugin_id, version)
        return PermissionBoundary(
            actor_type=ActorType.SERVICE,
            actor_id=f"plugin:{plugin_id}@{version}",
            allowed_capabilities=frozenset(record.manifest.permissions.capabilities),
            resource_scopes=tuple(record.manifest.permissions.resource_scopes),
        )

    def resolve_plugin_secrets(self, plugin_id: str, version: str) -> dict[str, str]:
        """Inject only execution-scoped secrets explicitly declared by an active plugin."""
        record = self.get_record(plugin_id, version)
        if record.status not in {PluginStatus.ACTIVE, PluginStatus.DEPRECATED}:
            raise PluginActivationError(
                f"Cannot inject secrets for plugin {plugin_id}@{version} in status {record.status.value!r}"
            )
        if not record.manifest.secret_scopes:
            return {}
        boundary = self.build_permission_boundary(plugin_id, version)
        enforce_capability(boundary, Capability.READ_SECRETS)

        resolved: dict[str, str] = {}
        for decl in record.manifest.secret_scopes:
            try:
                injected = self._vault.inject_into_env(
                    [decl.secret_name],
                    actor_authorized=True,
                )
                resolved.update(injected)
            except SecretAccessDeniedError:
                if decl.required:
                    raise
        return resolved

    def run_health_check(
        self,
        plugin_id: str,
        version: str,
        *,
        probe: HealthProbe | None = None,
    ) -> HealthCheckResult:
        """Run a health check against a plugin and disable it after threshold failures."""
        record = self.get_record(plugin_id, version)
        start = time.perf_counter()
        try:
            if probe is not None:
                status, detail = probe(record.manifest)
            else:
                if record.status in {PluginStatus.ACTIVE, PluginStatus.DEPRECATED}:
                    status = HealthStatus.HEALTHY
                    detail = f"Contract healthy at {record.manifest.health_check.endpoint}"
                else:
                    status = HealthStatus.UNHEALTHY
                    detail = f"Plugin is not active (status={record.status.value})"
        except Exception as exc:
            status = HealthStatus.UNHEALTHY
            detail = self._vault.redact_text(f"Health probe error: {exc}")

        latency_ms = round((time.perf_counter() - start) * 1000.0, 3)
        if status == HealthStatus.UNHEALTHY:
            record.consecutive_failures += 1
            if record.consecutive_failures >= record.manifest.health_check.failure_threshold:
                record.status = PluginStatus.DISABLED
        else:
            record.consecutive_failures = 0

        result = HealthCheckResult(
            plugin_id=plugin_id,
            version=version,
            status=status,
            latency_ms=latency_ms,
            detail=detail,
            consecutive_failures=record.consecutive_failures,
        )
        record.last_health = result
        return result

    def _get_tool(self, record: PluginRecord, tool_id: str) -> ToolContract:
        for tool in record.manifest.tools:
            if tool.tool_id == tool_id:
                return tool
        raise PluginNotFoundError(
            f"Tool {tool_id!r} not found in plugin {record.manifest.plugin_id}@{record.manifest.version}"
        )

    def invoke_tool(
        self,
        plugin_id: str,
        version: str,
        tool_id: str,
        payload: dict[str, Any],
        *,
        canonical_project_state: dict[str, Any],
        handler: ToolHandler | None = None,
        actor_id: str = "agent",
    ) -> PluginInvocationResult:
        """Invoke a plugin tool with strict schema validation and canonical state isolation.

        Guarantees:
        1. Unreviewed, revoked, disabled, or sunset plugins cannot execute.
        2. Input payload is strictly validated against ``tool.input_schema``.
        3. The plugin receives only a deep-copied snapshot of ``canonical_project_state``.
        4. Any plugin exception, snapshot mutation, output schema violation, or
           secret leakage cannot corrupt ``canonical_project_state``.
        """
        record = self.get_record(plugin_id, version)
        if record.status not in {PluginStatus.ACTIVE, PluginStatus.DEPRECATED}:
            raise PluginActivationError(
                f"Plugin {plugin_id}@{version} is not active (status={record.status.value!r}); "
                "permissions must be reviewed and approved before activation"
            )

        tool = self._get_tool(record, tool_id)
        # Validate input schema strictly before executing any plugin code.
        validate_payload_against_schema(payload, tool.input_schema, direction="input")

        resolved_secrets = self.resolve_plugin_secrets(plugin_id, version)
        checksum_before = _state_checksum(canonical_project_state)
        isolated_state_snapshot = copy.deepcopy(canonical_project_state)
        isolated_payload = copy.deepcopy(payload)

        exec_handler = handler or self._handlers.get((plugin_id, version, tool_id))
        invocation_id = f"inv_{uuid.uuid4().hex[:12]}"
        start = time.perf_counter()

        try:
            if exec_handler is not None:
                raw_output = exec_handler(
                    isolated_payload, isolated_state_snapshot, dict(resolved_secrets)
                )
            else:
                # Default deterministic contract-echo stub when no custom handler is bound.
                raw_output = {
                    k: isolated_payload.get(k, "")
                    for k in tool.output_schema.properties
                }

            validate_payload_against_schema(
                raw_output, tool.output_schema, direction="output"
            )
            serialized_output = json.dumps(raw_output, sort_keys=True, default=str)
            self._vault.assert_no_secret_leak(serialized_output, SecretScope.ARTIFACT)

            checksum_after = _state_checksum(canonical_project_state)
            duration_ms = round((time.perf_counter() - start) * 1000.0, 3)
            return PluginInvocationResult(
                invocation_id=invocation_id,
                plugin_id=plugin_id,
                plugin_version=version,
                tool_id=tool_id,
                success=True,
                output=raw_output,
                error=None,
                duration_ms=duration_ms,
                state_preserved=(checksum_before == checksum_after),
                state_checksum_before=checksum_before,
                state_checksum_after=checksum_after,
            )
        except (PluginSchemaValidationError, SecretLeakageError, Exception) as exc:
            # Canonical project state was never passed directly; verify integrity.
            checksum_after = _state_checksum(canonical_project_state)
            duration_ms = round((time.perf_counter() - start) * 1000.0, 3)
            safe_error = self._vault.redact_text(str(exc))
            return PluginInvocationResult(
                invocation_id=invocation_id,
                plugin_id=plugin_id,
                plugin_version=version,
                tool_id=tool_id,
                success=False,
                output=None,
                error=safe_error,
                duration_ms=duration_ms,
                state_preserved=(checksum_before == checksum_after),
                state_checksum_before=checksum_before,
                state_checksum_after=checksum_after,
            )

    def check_upgrade_compatibility(
        self, plugin_id: str, from_version: str, to_version: str
    ) -> UpgradeCompatibilityReport:
        """Check contract compatibility between two registered versions of a plugin."""
        old_rec = self.get_record(plugin_id, from_version)
        new_rec = self.get_record(plugin_id, to_version)
        return check_manifest_upgrade_compatibility(old_rec.manifest, new_rec.manifest)

    def sdk_contract_metadata(self) -> dict[str, Any]:
        """Return machine-readable API & SDK contract documentation metadata."""
        return {
            "contract_schema_version": PLUGIN_CONTRACT_SCHEMA_VERSION,
            "platform_api_version": self.platform_version,
            "sdk_contract_version": self.sdk_version,
            "semver_policy": {
                "breaking_changes_require_major_bump": True,
                "default_deprecation_grace_period_days": 90,
                "sunset_enforced_at_registration_and_invocation": True,
            },
            "security_guarantees": [
                "Human permission review required before plugin activation",
                "Host shell, platform admin, and secret-management capabilities forbidden",
                "Secrets restricted to execution scope only with output leakage detection",
                "Canonical project state isolated via deep-copy snapshot and SHA-256 verification",
            ],
            "endpoints": {
                "register_manifest": "POST /api/v1/plugins/manifests",
                "list_manifests": "GET /api/v1/plugins/manifests",
                "get_manifest": "GET /api/v1/plugins/manifests/{plugin_id}/{version}",
                "review_permissions": "POST /api/v1/plugins/manifests/{plugin_id}/{version}/review",
                "health_check": "POST /api/v1/plugins/manifests/{plugin_id}/{version}/health",
                "deprecate": "POST /api/v1/plugins/manifests/{plugin_id}/{version}/deprecate",
                "invoke_tool": "POST /api/v1/plugins/manifests/{plugin_id}/{version}/tools/{tool_id}/invoke",
                "compatibility_check": "POST /api/v1/plugins/compatibility/check",
                "upgrade_compatibility": "GET /api/v1/plugins/compatibility/upgrade",
            },
            "l3_capabilities_reused": list(L3_VERIFIED_CAPABILITIES.keys()),
        }
