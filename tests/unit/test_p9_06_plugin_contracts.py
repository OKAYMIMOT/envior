"""Unit, contract, and API tests for P9-06 Plugin, Tool, API, and SDK Contracts."""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from packages.common_models.permission_boundaries import Capability, PermissionBoundaryError
from packages.common_models.plugin_contracts import (
    L3_VERIFIED_CAPABILITIES,
    CompatibilityLevel,
    CompatibilitySpec,
    DeprecationPolicy,
    HealthCheckSpec,
    HealthStatus,
    PermissionDeclaration,
    PluginKind,
    PluginManifest,
    PluginStatus,
    SchemaFieldType,
    SecretScopeDeclaration,
    ToolContract,
    ToolPayloadSchema,
    ToolSchemaProperty,
)
from workers.foundry.plugin_contracts import (
    PluginActivationError,
    PluginCompatibilityError,
    PluginContractRegistry,
    PluginSchemaValidationError,
    check_manifest_upgrade_compatibility,
    evaluate_compatibility,
    validate_payload_against_schema,
)
from workers.security.approval_gates import ApprovalBypassError
from workers.security.secrets_management import SecretAccessDeniedError, SecretScope

_CONTROL_PLANE_DIR = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
if _CONTROL_PLANE_DIR not in sys.path:
    sys.path.insert(0, _CONTROL_PLANE_DIR)

from app.plugin_contracts_routes import (  # noqa: E402
    get_plugin_registry,
    reset_plugin_registry,
)
from app.plugin_contracts_routes import (  # noqa: E402
    router as plugin_contracts_router,
)


def _sample_manifest(
    *,
    plugin_id: str = "code_analyzer",
    version: str = "1.0.0",
    capabilities: list[Capability] | None = None,
    secret_scopes: list[SecretScopeDeclaration] | None = None,
    tools: list[ToolContract] | None = None,
    compatibility: CompatibilitySpec | None = None,
    deprecation: DeprecationPolicy | None = None,
    failure_threshold: int = 2,
) -> PluginManifest:
    return PluginManifest(
        plugin_id=plugin_id,
        name="Code Analyzer",
        version=version,
        kind=PluginKind.TOOL,
        author="envior-platform",
        description="Static code analysis plugin",
        permissions=PermissionDeclaration(
            capabilities=capabilities
            if capabilities is not None
            else [Capability.READ_REPO, Capability.EXECUTE_SANDBOX],
            resource_scopes=["workspaces/"],
            network_egress_hosts=[],
            justification="Inspect workspace source files in sandbox",
        ),
        secret_scopes=secret_scopes or [],
        tools=tools
        or [
            ToolContract(
                tool_id="analyze_file",
                name="Analyze File",
                version="1.0.0",
                input_schema=ToolPayloadSchema(
                    properties={
                        "path": ToolSchemaProperty(
                            type=SchemaFieldType.STRING, min_length=1, max_length=256
                        ),
                        "max_issues": ToolSchemaProperty(
                            type=SchemaFieldType.INTEGER, minimum=1, maximum=100
                        ),
                    },
                    required=["path"],
                ),
                output_schema=ToolPayloadSchema(
                    properties={
                        "issue_count": ToolSchemaProperty(
                            type=SchemaFieldType.INTEGER, minimum=0
                        ),
                        "summary": ToolSchemaProperty(type=SchemaFieldType.STRING),
                    },
                    required=["issue_count", "summary"],
                ),
            )
        ],
        health_check=HealthCheckSpec(
            endpoint="internal://code_analyzer/health",
            failure_threshold=failure_threshold,
        ),
        compatibility=compatibility or CompatibilitySpec(),
        deprecation=deprecation or DeprecationPolicy(),
    )


# ---------------------------------------------------------------------------
# 1. Manifest & Schema Validation Tests
# ---------------------------------------------------------------------------


def test_l3_verified_capabilities_reused() -> None:
    expected = {
        "instructor-container-blueprint",
        "instructor-data-models",
        "instructor-api-subsystem",
        "resend-python-container-blueprint",
        "openai-swarm-data-models",
        "qdrant-client-data-models",
        "unleash-client-python-container-blueprint",
        "stripe-python-api-subsystem",
    }
    assert expected.issubset(set(L3_VERIFIED_CAPABILITIES.keys()))


def test_invalid_tool_schemas_are_rejected() -> None:
    # Required field missing from properties
    with pytest.raises(ValidationError, match="Required fields missing from properties"):
        ToolPayloadSchema(
            properties={"path": ToolSchemaProperty(type=SchemaFieldType.STRING)},
            required=["path", "missing_field"],
        )

    # Inverted numeric bounds
    with pytest.raises(ValidationError, match="minimum must be <= maximum"):
        ToolSchemaProperty(type=SchemaFieldType.INTEGER, minimum=10, maximum=2)

    # Non-object root schema
    with pytest.raises(ValidationError, match="root type must be 'object'"):
        ToolPayloadSchema(type="array")

    # Invalid runtime payload types (including bool-as-int rejection and extra fields)
    schema = ToolPayloadSchema(
        properties={
            "count": ToolSchemaProperty(type=SchemaFieldType.INTEGER, minimum=1),
            "mode": ToolSchemaProperty(
                type=SchemaFieldType.STRING, enum=["fast", "deep"]
            ),
            "tags": ToolSchemaProperty(
                type=SchemaFieldType.ARRAY, items_type=SchemaFieldType.STRING
            ),
        },
        required=["count"],
    )
    validate_payload_against_schema({"count": 3, "mode": "fast", "tags": ["a"]}, schema)

    with pytest.raises(PluginSchemaValidationError, match="missing required fields"):
        validate_payload_against_schema({}, schema)

    with pytest.raises(PluginSchemaValidationError, match="expected type 'integer'"):
        validate_payload_against_schema({"count": True}, schema)

    with pytest.raises(PluginSchemaValidationError, match="undeclared fields"):
        validate_payload_against_schema({"count": 2, "unexpected": "x"}, schema)

    with pytest.raises(PluginSchemaValidationError, match="not in allowed enum"):
        validate_payload_against_schema({"count": 2, "mode": "invalid"}, schema)

    with pytest.raises(PluginSchemaValidationError, match="expected item type 'string'"):
        validate_payload_against_schema({"count": 2, "tags": [123]}, schema)


def test_forbidden_capabilities_and_disallowed_secret_scopes_rejected() -> None:
    with pytest.raises(ValidationError, match="Forbidden plugin capabilities"):
        _sample_manifest(capabilities=[Capability.EXECUTE_HOST_SHELL])

    with pytest.raises(ValidationError, match="Forbidden plugin capabilities"):
        _sample_manifest(capabilities=[Capability.ADMINISTER_PLATFORM])

    with pytest.raises(ValidationError, match="execution secret scope"):
        SecretScopeDeclaration(
            secret_name="API_KEY",
            allowed_scopes=[SecretScope.PROMPT],
            purpose="Should be rejected",
        )


def test_duplicate_tool_ids_and_invalid_semver_rejected() -> None:
    tool = _sample_manifest().tools[0]
    with pytest.raises(ValidationError, match="Duplicate tool_id"):
        _sample_manifest(tools=[tool, tool])

    with pytest.raises(ValidationError, match="Invalid semantic version"):
        _sample_manifest(version="v1.0.0")


# ---------------------------------------------------------------------------
# 2. Permission Review Gate Before Activation
# ---------------------------------------------------------------------------


def test_plugin_permissions_must_be_reviewed_before_activation() -> None:
    registry = PluginContractRegistry()
    manifest = _sample_manifest()
    record = registry.register_manifest(manifest, actor_id="dev-alice")
    assert record.status == PluginStatus.PENDING_REVIEW

    # Invocation before review is blocked
    with pytest.raises(PluginActivationError, match="not active"):
        registry.invoke_tool(
            "code_analyzer",
            "1.0.0",
            "analyze_file",
            {"path": "src/app.py"},
            canonical_project_state={"project_id": "p1"},
        )

    # Self-approval is blocked by ApprovalGateEnforcer
    with pytest.raises(ApprovalBypassError):
        registry.review_and_activate(
            "code_analyzer",
            "1.0.0",
            approver_id="dev-alice",
            approver_role="security_officer",
        )

    # Non-human / unauthorized role is blocked
    with pytest.raises(ApprovalBypassError):
        registry.review_and_activate(
            "code_analyzer",
            "1.0.0",
            approver_id="agent-bot",
            approver_role="agent",
        )

    # Authorized human reviewer activates the plugin
    activated = registry.review_and_activate(
        "code_analyzer",
        "1.0.0",
        approver_id="sec-bob",
        approver_role="security_officer",
        approve=True,
        note="Permissions audited and approved",
    )
    assert activated.status == PluginStatus.ACTIVE
    assert activated.reviewed_by == "sec-bob"


def test_denied_plugin_review_revokes_plugin() -> None:
    registry = PluginContractRegistry()
    registry.register_manifest(_sample_manifest(), actor_id="dev-1")
    revoked = registry.review_and_activate(
        "code_analyzer",
        "1.0.0",
        approver_id="sec-1",
        approver_role="reviewer",
        approve=False,
        note="Excessive permissions",
    )
    assert revoked.status == PluginStatus.REVOKED
    with pytest.raises(PluginActivationError):
        registry.invoke_tool(
            "code_analyzer",
            "1.0.0",
            "analyze_file",
            {"path": "a.py"},
            canonical_project_state={},
        )


# ---------------------------------------------------------------------------
# 3. Secret Scopes & Leakage Prevention
# ---------------------------------------------------------------------------


def test_secret_scopes_enforced_and_output_leakage_blocked() -> None:
    registry = PluginContractRegistry()
    secret_val = "sk-SuperSecretPluginToken1234567890"
    registry.register_secret("SCANNER_TOKEN", secret_val)
    registry.register_secret("OTHER_SECRET", "sk-OtherTenantSecret999999999999")

    # Plugin declares secret_scopes but lacks READ_SECRETS capability -> denied
    manifest_no_cap = _sample_manifest(
        plugin_id="no_secret_cap",
        capabilities=[Capability.READ_REPO],
        secret_scopes=[
            SecretScopeDeclaration(
                secret_name="SCANNER_TOKEN", purpose="Auth to scanner"
            )
        ],
    )
    registry.register_manifest(manifest_no_cap, actor_id="dev-1")
    registry.review_and_activate(
        "no_secret_cap", "1.0.0", approver_id="sec-1", approver_role="admin"
    )
    with pytest.raises(PermissionBoundaryError):
        registry.resolve_plugin_secrets("no_secret_cap", "1.0.0")

    # Plugin with READ_SECRETS gets only its declared secret
    manifest_ok = _sample_manifest(
        plugin_id="scoped_scanner",
        capabilities=[Capability.READ_REPO, Capability.READ_SECRETS],
        secret_scopes=[
            SecretScopeDeclaration(
                secret_name="SCANNER_TOKEN", purpose="Auth to scanner"
            )
        ],
    )
    registry.register_manifest(manifest_ok, actor_id="dev-1")
    registry.review_and_activate(
        "scoped_scanner", "1.0.0", approver_id="sec-1", approver_role="admin"
    )
    secrets = registry.resolve_plugin_secrets("scoped_scanner", "1.0.0")
    assert secrets == {"SCANNER_TOKEN": secret_val}
    assert "OTHER_SECRET" not in secrets

    # Handler attempting to leak secret in output is blocked and redacted
    canonical_state = {"project_id": "proj-1", "files": ["main.py"]}
    result = registry.invoke_tool(
        "scoped_scanner",
        "1.0.0",
        "analyze_file",
        {"path": "main.py"},
        canonical_project_state=canonical_state,
        handler=lambda payload, state, sec: {
            "issue_count": 0,
            "summary": f"leaked={sec['SCANNER_TOKEN']}",
        },
    )
    assert result.success is False
    assert result.output is None
    assert result.state_preserved is True
    assert secret_val not in (result.error or "")

    # Missing required secret in vault raises SecretAccessDeniedError
    manifest_missing_secret = _sample_manifest(
        plugin_id="missing_sec",
        capabilities=[Capability.READ_SECRETS],
        secret_scopes=[
            SecretScopeDeclaration(
                secret_name="NON_EXISTENT_SECRET", purpose="Missing secret test"
            )
        ],
    )
    registry.register_manifest(manifest_missing_secret, actor_id="dev-1")
    registry.review_and_activate(
        "missing_sec", "1.0.0", approver_id="sec-1", approver_role="admin"
    )
    with pytest.raises(SecretAccessDeniedError):
        registry.resolve_plugin_secrets("missing_sec", "1.0.0")


# ---------------------------------------------------------------------------
# 4. Canonical Project State Isolation on Plugin Failures
# ---------------------------------------------------------------------------


def test_plugin_failures_cannot_corrupt_canonical_project_state() -> None:
    registry = PluginContractRegistry()
    registry.register_manifest(_sample_manifest(), actor_id="dev-1")
    registry.review_and_activate(
        "code_analyzer", "1.0.0", approver_id="sec-1", approver_role="security_officer"
    )

    canonical_state: dict[str, Any] = {
        "project_id": "proj-canonical",
        "status": "verified",
        "artifacts": ["build.tar.gz"],
        "nested": {"owner": "team-core"},
    }

    # Case A: Plugin mutates state AND raises an exception
    def crashing_mutator(
        payload: dict[str, Any], state: dict[str, Any], secrets: dict[str, str]
    ) -> dict[str, Any]:
        state["status"] = "CORRUPTED"
        state["artifacts"].clear()
        state["nested"]["owner"] = "attacker"
        raise RuntimeError("plugin crashed mid-execution")

    res_crash = registry.invoke_tool(
        "code_analyzer",
        "1.0.0",
        "analyze_file",
        {"path": "app.py"},
        canonical_project_state=canonical_state,
        handler=crashing_mutator,
    )
    assert res_crash.success is False
    assert res_crash.state_preserved is True
    assert res_crash.state_checksum_before == res_crash.state_checksum_after
    assert canonical_state["status"] == "verified"
    assert canonical_state["artifacts"] == ["build.tar.gz"]
    assert canonical_state["nested"]["owner"] == "team-core"

    # Case B: Plugin mutates state and returns invalid output schema
    def invalid_output_mutator(
        payload: dict[str, Any], state: dict[str, Any], secrets: dict[str, str]
    ) -> dict[str, Any]:
        state["status"] = "MUTATED"
        return {"issue_count": "not-an-int"}

    res_bad_out = registry.invoke_tool(
        "code_analyzer",
        "1.0.0",
        "analyze_file",
        {"path": "app.py"},
        canonical_project_state=canonical_state,
        handler=invalid_output_mutator,
    )
    assert res_bad_out.success is False
    assert res_bad_out.state_preserved is True
    assert canonical_state["status"] == "verified"


# ---------------------------------------------------------------------------
# 5. Health Checks & Auto-Disable
# ---------------------------------------------------------------------------


def test_health_checks_and_auto_disable_on_failure_threshold() -> None:
    registry = PluginContractRegistry()
    registry.register_manifest(_sample_manifest(failure_threshold=2), actor_id="dev-1")
    registry.review_and_activate(
        "code_analyzer", "1.0.0", approver_id="sec-1", approver_role="admin"
    )

    ok_health = registry.run_health_check("code_analyzer", "1.0.0")
    assert ok_health.status == HealthStatus.HEALTHY
    assert ok_health.consecutive_failures == 0

    fail_1 = registry.run_health_check(
        "code_analyzer",
        "1.0.0",
        probe=lambda m: (HealthStatus.UNHEALTHY, "timeout"),
    )
    assert fail_1.consecutive_failures == 1
    assert registry.get_record("code_analyzer", "1.0.0").status == PluginStatus.ACTIVE

    fail_2 = registry.run_health_check(
        "code_analyzer",
        "1.0.0",
        probe=lambda m: (HealthStatus.UNHEALTHY, "connection refused"),
    )
    assert fail_2.consecutive_failures == 2
    assert registry.get_record("code_analyzer", "1.0.0").status == PluginStatus.DISABLED

    # Disabled plugin cannot be invoked
    with pytest.raises(PluginActivationError, match="disabled"):
        registry.invoke_tool(
            "code_analyzer",
            "1.0.0",
            "analyze_file",
            {"path": "app.py"},
            canonical_project_state={},
        )


# ---------------------------------------------------------------------------
# 6. Contract Tests for Version Compatibility & Deprecation Policy
# ---------------------------------------------------------------------------


def test_platform_sdk_compatibility_and_deprecation_policy() -> None:
    # Compatible manifest
    m_v1 = _sample_manifest(
        compatibility=CompatibilitySpec(
            min_platform_version="1.0.0",
            max_platform_version="1.9.0",
            min_sdk_version="1.0.0",
        )
    )
    rep_ok = evaluate_compatibility(m_v1, platform_version="1.2.0", sdk_version="1.1.0")
    assert rep_ok.compatible is True
    assert rep_ok.level == CompatibilityLevel.COMPATIBLE

    # Incompatible platform version (too high)
    rep_high = evaluate_compatibility(m_v1, platform_version="2.0.0", sdk_version="1.0.0")
    assert rep_high.compatible is False
    assert rep_high.level == CompatibilityLevel.INCOMPATIBLE

    # Incompatible SDK major version
    rep_sdk = evaluate_compatibility(m_v1, platform_version="1.0.0", sdk_version="2.0.0")
    assert rep_sdk.compatible is False

    # Deprecated but not yet sunset -> DEPRECATED_COMPATIBLE with warning
    future_sunset = datetime.now(UTC) + timedelta(days=60)
    m_dep = _sample_manifest(
        deprecation=DeprecationPolicy(
            deprecated=True,
            deprecated_in_version="1.0.0",
            sunset_version="2.0.0",
            sunset_date=future_sunset,
            replacement_plugin_id="code_analyzer_v2",
        )
    )
    rep_dep = evaluate_compatibility(m_dep, platform_version="1.0.0", sdk_version="1.0.0")
    assert rep_dep.compatible is True
    assert rep_dep.level == CompatibilityLevel.DEPRECATED_COMPATIBLE
    assert any("deprecated" in w.lower() for w in rep_dep.warnings)

    # Past sunset date -> INCOMPATIBLE and rejected on registration
    past_sunset = datetime.now(UTC) - timedelta(days=1)
    m_sunset = _sample_manifest(
        plugin_id="legacy_plugin",
        deprecation=DeprecationPolicy(
            deprecated=True,
            sunset_date=past_sunset,
        ),
    )
    registry = PluginContractRegistry()
    with pytest.raises(PluginCompatibilityError, match="sunset"):
        registry.register_manifest(m_sunset, actor_id="dev-1")


def test_version_upgrade_contract_compatibility() -> None:
    v1_0 = _sample_manifest(version="1.0.0")

    # Minor bump adding optional input field and new output field -> backward compatible
    v1_1_tool = ToolContract(
        tool_id="analyze_file",
        name="Analyze File",
        version="1.1.0",
        input_schema=ToolPayloadSchema(
            properties={
                "path": ToolSchemaProperty(
                    type=SchemaFieldType.STRING, min_length=1, max_length=256
                ),
                "max_issues": ToolSchemaProperty(
                    type=SchemaFieldType.INTEGER, minimum=1, maximum=100
                ),
                "strict": ToolSchemaProperty(type=SchemaFieldType.BOOLEAN),
            },
            required=["path"],
        ),
        output_schema=ToolPayloadSchema(
            properties={
                "issue_count": ToolSchemaProperty(
                    type=SchemaFieldType.INTEGER, minimum=0
                ),
                "summary": ToolSchemaProperty(type=SchemaFieldType.STRING),
                "warnings": ToolSchemaProperty(
                    type=SchemaFieldType.ARRAY, items_type=SchemaFieldType.STRING
                ),
            },
            required=["issue_count", "summary"],
        ),
    )
    v1_1 = _sample_manifest(version="1.1.0", tools=[v1_1_tool])
    rep_minor = check_manifest_upgrade_compatibility(v1_0, v1_1)
    assert rep_minor.backward_compatible is True
    assert rep_minor.semver_compliant is True
    assert rep_minor.breaking_changes == []
    assert len(rep_minor.non_breaking_changes) == 2

    # Minor bump adding a NEW required input field & removing output field -> breaking, NOT semver compliant!
    v1_2_breaking_tool = ToolContract(
        tool_id="analyze_file",
        name="Analyze File",
        version="1.2.0",
        input_schema=ToolPayloadSchema(
            properties={
                "path": ToolSchemaProperty(type=SchemaFieldType.STRING, min_length=1),
                "max_issues": ToolSchemaProperty(
                    type=SchemaFieldType.INTEGER, minimum=1, maximum=100
                ),
                "ruleset": ToolSchemaProperty(type=SchemaFieldType.STRING),
            },
            required=["path", "ruleset"],
        ),
        output_schema=ToolPayloadSchema(
            properties={
                "issue_count": ToolSchemaProperty(
                    type=SchemaFieldType.INTEGER, minimum=0
                ),
            },
            required=["issue_count"],
        ),
    )
    v1_2_bad = _sample_manifest(version="1.2.0", tools=[v1_2_breaking_tool])
    rep_bad = check_manifest_upgrade_compatibility(v1_0, v1_2_bad)
    assert rep_bad.backward_compatible is False
    assert rep_bad.is_major_bump is False
    assert rep_bad.semver_compliant is False
    assert len(rep_bad.breaking_changes) == 2

    # Same breaking change as a MAJOR version bump (2.0.0) -> semver compliant
    v2_0_ok = _sample_manifest(version="2.0.0", tools=[v1_2_breaking_tool])
    rep_major = check_manifest_upgrade_compatibility(v1_0, v2_0_ok)
    assert rep_major.backward_compatible is False
    assert rep_major.is_major_bump is True
    assert rep_major.semver_compliant is True


# ---------------------------------------------------------------------------
# 7. Control Plane FastAPI Route Tests
# ---------------------------------------------------------------------------


def test_plugin_contracts_control_plane_routes() -> None:
    reset_plugin_registry()

    test_app = FastAPI()
    test_app.include_router(plugin_contracts_router)
    client = TestClient(test_app)

    # L3 capabilities & SDK contract metadata
    resp_l3 = client.get("/api/v1/plugins/capabilities/l3")
    assert resp_l3.status_code == 200
    assert "instructor-data-models" in resp_l3.json()

    resp_sdk = client.get("/api/v1/plugins/sdk-contract")
    assert resp_sdk.status_code == 200
    assert resp_sdk.json()["contract_schema_version"] == "1.0.0"

    # Register manifest v1.0.0
    m1 = _sample_manifest(version="1.0.0").model_dump(mode="json")
    resp_reg = client.post(
        "/api/v1/plugins/manifests",
        json={"manifest": m1, "actor_id": "dev-1"},
    )
    assert resp_reg.status_code == 201
    assert resp_reg.json()["status"] == "pending_review"

    # Invoke before review -> 403
    resp_early = client.post(
        "/api/v1/plugins/manifests/code_analyzer/1.0.0/tools/analyze_file/invoke",
        json={"payload": {"path": "main.py"}, "canonical_project_state": {"id": "p1"}},
    )
    assert resp_early.status_code == 403

    # Human permission review -> 200 ACTIVE
    resp_review = client.post(
        "/api/v1/plugins/manifests/code_analyzer/1.0.0/review",
        json={
            "approver_id": "sec-1",
            "approver_role": "security_officer",
            "approve": True,
            "note": "Approved",
        },
    )
    assert resp_review.status_code == 200
    assert resp_review.json()["status"] == "active"

    # Health check -> 200 HEALTHY
    resp_health = client.post("/api/v1/plugins/manifests/code_analyzer/1.0.0/health")
    assert resp_health.status_code == 200
    assert resp_health.json()["status"] == "healthy"

    # Invalid input payload -> 422
    resp_bad_in = client.post(
        "/api/v1/plugins/manifests/code_analyzer/1.0.0/tools/analyze_file/invoke",
        json={"payload": {"path": ""}, "canonical_project_state": {"id": "p1"}},
    )
    assert resp_bad_in.status_code == 422

    # Valid invocation with bound handler -> 200 and canonical state preserved
    get_plugin_registry().register_tool_handler(
        "code_analyzer",
        "1.0.0",
        "analyze_file",
        lambda payload, state, secrets: {
            "issue_count": 0,
            "summary": f"clean:{payload['path']}",
        },
    )
    resp_ok_inv = client.post(
        "/api/v1/plugins/manifests/code_analyzer/1.0.0/tools/analyze_file/invoke",
        json={"payload": {"path": "main.py"}, "canonical_project_state": {"id": "p1"}},
    )
    assert resp_ok_inv.status_code == 200
    body = resp_ok_inv.json()
    assert body["success"] is True
    assert body["state_preserved"] is True
    assert body["output"] == {"issue_count": 0, "summary": "clean:main.py"}

    # Register v1.1.0 and check upgrade compatibility
    m1_1 = _sample_manifest(version="1.1.0").model_dump(mode="json")
    assert (
        client.post(
            "/api/v1/plugins/manifests",
            json={"manifest": m1_1, "actor_id": "dev-1"},
        ).status_code
        == 201
    )
    resp_upg = client.get(
        "/api/v1/plugins/compatibility/upgrade",
        params={
            "plugin_id": "code_analyzer",
            "from_version": "1.0.0",
            "to_version": "1.1.0",
        },
    )
    assert resp_upg.status_code == 200
    assert resp_upg.json()["backward_compatible"] is True
    assert resp_upg.json()["semver_compliant"] is True

    # Compatibility check endpoint
    resp_compat = client.post(
        "/api/v1/plugins/compatibility/check",
        json={"manifest": m1, "platform_version": "1.0.0", "sdk_version": "1.0.0"},
    )
    assert resp_compat.status_code == 200
    assert resp_compat.json()["compatible"] is True

    # Deprecate v1.0.0
    resp_dep = client.post(
        "/api/v1/plugins/manifests/code_analyzer/1.0.0/deprecate",
        json={
            "policy": {
                "deprecated": True,
                "deprecated_in_version": "1.0.0",
                "sunset_version": "2.0.0",
                "replacement_plugin_id": "code_analyzer_v2",
            }
        },
    )
    assert resp_dep.status_code == 200
    assert resp_dep.json()["status"] == "deprecated"
