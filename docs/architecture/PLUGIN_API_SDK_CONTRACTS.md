# ENVIOR Plugin, Tool, API, and SDK Contracts (P9-06)

**Contract Schema Version:** `1.0.0`  
**Platform API Version:** `1.0.0`  
**SDK Contract Version:** `1.0.0`

## Purpose

ENVIOR supports third-party and internal plugins, tools, connectors, and SDK adapters through strict, versioned contracts so extensibility never introduces uncontrolled integrations or state corruption.

## Architecture & Reused ENVIOR Primitives

- **Models:** `packages/common_models/plugin_contracts.py` (reuses `Capability` from `packages.common_models.permission_boundaries` and `SecretScope` from `workers.security.secrets_management`)
- **Registry & Isolated Execution Engine:** `workers/foundry/plugin_contracts.py` (reuses `ApprovalGateEnforcer` from `workers.security.approval_gates`, `SecretVault` from `workers.security.secrets_management`, and `PermissionBoundary` from `packages.common_models.permission_boundaries`)
- **Control Plane API:** `apps/control-plane/app/plugin_contracts_routes.py` mounted at `/api/v1/plugins`

## Versioned Plugin Manifest (`schema_version = "1.0.0"`)

Every plugin registration submits a `PluginManifest`:

| Field | Requirement |
| --- | --- |
| `schema_version` | Must be in `SUPPORTED_PLUGIN_CONTRACT_VERSIONS` (`1.0.0`) |
| `plugin_id` | Lowercase slug (`^[a-z][a-z0-9_-]{1,63}$`) |
| `version` | Strict SemVer (`MAJOR.MINOR.PATCH`) |
| `kind` | `plugin`, `tool`, `connector`, or `sdk_adapter` |
| `permissions` | Declared `Capability` list, resource scopes, egress hosts, and justification |
| `secret_scopes` | Declared secrets restricted to `execution` scope only |
| `tools` | Non-empty list of `ToolContract` items with unique `tool_id`s and strict input/output schemas |
| `health_check` | Endpoint, interval, timeout, and `failure_threshold` |
| `compatibility` | `min_platform_version`, optional `max_platform_version`, `min_sdk_version` |
| `deprecation` | Explicit `deprecated`, `sunset_version` / `sunset_date`, and `grace_period_days` |

## Security & Isolation Guarantees

1. **Mandatory Permission Review Before Activation:** Newly registered manifests enter `pending_review` and cannot be invoked until a human reviewer (`admin`, `owner`, `reviewer`, or `security_officer`) approves the request via `ApprovalGateEnforcer`. Self-approval and non-human approver roles are rejected.
2. **Forbidden Capabilities:** `host:shell`, `platform:administer`, and `secrets:manage` are unconditionally rejected in plugin manifests.
3. **Strict Tool Input/Output Schema Validation:** Invalid schema definitions (e.g. required fields not in `properties`, inverted numeric/length bounds) and invalid invocation payloads (wrong type, missing required fields, undeclared extra fields, booleans passed as integers) are rejected.
4. **Scoped Secrets & Leakage Prevention:** Plugins may only declare `SecretScope.EXECUTION`. Secrets are injected only when the plugin is active and declares `secrets:read`. Outputs are scanned with `SecretVault.assert_no_leakage`, and errors are redacted.
5. **Canonical Project State Isolation:** Tool handlers receive only a `copy.deepcopy` snapshot of `canonical_project_state`. SHA-256 checksums before and after execution verify that exceptions, snapshot mutations, invalid outputs, or secret leaks cannot corrupt canonical project state.
6. **Health Checks & Auto-Disable:** Consecutive `unhealthy` checks reaching `health_check.failure_threshold` automatically transition the plugin to `disabled`.

## Compatibility & Deprecation Policy

- **Platform & SDK Compatibility:** Checked on registration and via `POST /api/v1/plugins/compatibility/check`. Major version mismatches or out-of-range versions are rejected as `incompatible`.
- **SemVer Upgrade Contract:** `GET /api/v1/plugins/compatibility/upgrade` compares two versions of a plugin. Removing tools, removing input/output fields, adding new required input fields, or changing field types are classified as breaking changes and require a **MAJOR** version bump.
- **Deprecation & Sunset:** Deprecated plugins remain `deprecated_compatible` with warnings until `sunset_version` or `sunset_date` is reached, after which they transition to `sunset` and are rejected.

## Control Plane REST API

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/api/v1/plugins/capabilities/l3` | List L3-verified ENVIOR capabilities reused |
| `GET` | `/api/v1/plugins/sdk-contract` | Machine-readable API/SDK contract metadata |
| `POST` | `/api/v1/plugins/manifests` | Register a versioned plugin manifest (`201`, `pending_review`) |
| `GET` | `/api/v1/plugins/manifests` | List manifests (optional `?status=...`) |
| `GET` | `/api/v1/plugins/manifests/{plugin_id}/{version}` | Get a specific plugin record |
| `POST` | `/api/v1/plugins/manifests/{plugin_id}/{version}/review` | Approve or deny plugin permissions |
| `POST` | `/api/v1/plugins/manifests/{plugin_id}/{version}/health` | Run health check |
| `POST` | `/api/v1/plugins/manifests/{plugin_id}/{version}/deprecate` | Apply deprecation/sunset policy |
| `POST` | `/api/v1/plugins/manifests/{plugin_id}/{version}/tools/{tool_id}/invoke` | Invoke tool with schema validation and state isolation |
| `POST` | `/api/v1/plugins/compatibility/check` | Check manifest compatibility against platform/SDK versions |
| `GET` | `/api/v1/plugins/compatibility/upgrade` | Compare two versions of a plugin for breaking changes |

## Python SDK Usage Example

```python
from packages.common_models.permission_boundaries import Capability
from packages.common_models.plugin_contracts import (
    PermissionDeclaration,
    PluginManifest,
    SchemaFieldType,
    ToolContract,
    ToolPayloadSchema,
    ToolSchemaProperty,
)
from workers.foundry.plugin_contracts import PluginContractRegistry

registry = PluginContractRegistry()
manifest = PluginManifest(
    plugin_id="lint_helper",
    name="Lint Helper",
    version="1.0.0",
    author="envior-team",
    permissions=PermissionDeclaration(
        capabilities=[Capability.READ_REPO],
        resource_scopes=["workspaces/"],
        justification="Read workspace files for static lint checks",
    ),
    tools=[
        ToolContract(
            tool_id="lint_file",
            name="Lint File",
            input_schema=ToolPayloadSchema(
                properties={"path": ToolSchemaProperty(type=SchemaFieldType.STRING, min_length=1)},
                required=["path"],
            ),
            output_schema=ToolPayloadSchema(
                properties={"issues": ToolSchemaProperty(type=SchemaFieldType.INTEGER, minimum=0)},
                required=["issues"],
            ),
        )
    ],
)

registry.register_manifest(manifest, actor_id="dev-1")
registry.review_and_activate(
    "lint_helper", "1.0.0", approver_id="sec-1", approver_role="security_officer"
)
result = registry.invoke_tool(
    "lint_helper",
    "1.0.0",
    "lint_file",
    {"path": "app/main.py"},
    canonical_project_state={"project_id": "proj-1", "status": "ready"},
    handler=lambda payload, state, secrets: {"issues": 0},
)
assert result.success and result.state_preserved
```
