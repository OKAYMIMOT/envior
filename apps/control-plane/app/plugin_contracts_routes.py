"""FastAPI Control Plane routes for P9-06 Plugin, Tool, API, and SDK Contracts."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status

from packages.common_models.permission_boundaries import PermissionBoundaryError
from packages.common_models.plugin_contracts import (
    L3_VERIFIED_CAPABILITIES,
    CompatibilityCheckRequest,
    PluginDeprecateRequest,
    PluginInvokeRequest,
    PluginRegisterRequest,
    PluginReviewRequest,
    PluginStatus,
)
from workers.foundry.plugin_contracts import (
    PluginActivationError,
    PluginCompatibilityError,
    PluginContractError,
    PluginContractRegistry,
    PluginNotFoundError,
    PluginSchemaValidationError,
    evaluate_compatibility,
)
from workers.security.approval_gates import ApprovalError
from workers.security.secrets_management import SecretAccessDeniedError

router = APIRouter(
    prefix="/api/v1/plugins",
    tags=["plugin-contracts"],
)

_REGISTRY = PluginContractRegistry()


def get_plugin_registry() -> PluginContractRegistry:
    """Return the active in-process PluginContractRegistry."""
    return _REGISTRY


def reset_plugin_registry() -> None:
    """Reset the in-process PluginContractRegistry (used in tests)."""
    global _REGISTRY
    _REGISTRY = PluginContractRegistry()


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P9-06."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/sdk-contract")
def get_sdk_contract() -> dict[str, Any]:
    """Return machine-readable API and SDK contract metadata."""
    return get_plugin_registry().sdk_contract_metadata()


@router.post("/manifests", status_code=status.HTTP_201_CREATED)
def register_manifest(request: PluginRegisterRequest) -> dict[str, Any]:
    """Register a versioned plugin manifest in pending_review state."""
    try:
        record = get_plugin_registry().register_manifest(
            request.manifest, actor_id=request.actor_id
        )
    except PluginCompatibilityError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    except PluginContractError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    return record.model_dump(mode="json")


@router.get("/manifests")
def list_manifests(
    plugin_status: PluginStatus | None = Query(default=None, alias="status"),
) -> list[dict[str, Any]]:
    """List registered plugin manifests with optional status filter."""
    records = get_plugin_registry().list_records(status=plugin_status)
    return [r.model_dump(mode="json") for r in records]


@router.get("/manifests/{plugin_id}/{version}")
def get_manifest(plugin_id: str, version: str) -> dict[str, Any]:
    """Retrieve a specific registered plugin version."""
    try:
        record = get_plugin_registry().get_record(plugin_id, version)
    except PluginNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    return record.model_dump(mode="json")


@router.post("/manifests/{plugin_id}/{version}/review")
def review_manifest(
    plugin_id: str, version: str, request: PluginReviewRequest
) -> dict[str, Any]:
    """Review declared plugin permissions and activate or revoke the plugin."""
    try:
        record = get_plugin_registry().review_and_activate(
            plugin_id,
            version,
            approver_id=request.approver_id,
            approver_role=request.approver_role,
            approve=request.approve,
            note=request.note,
        )
    except PluginNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except ApprovalError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
        ) from exc
    return record.model_dump(mode="json")


@router.post("/manifests/{plugin_id}/{version}/health")
def run_health_check(plugin_id: str, version: str) -> dict[str, Any]:
    """Execute a health check for a registered plugin version."""
    try:
        result = get_plugin_registry().run_health_check(plugin_id, version)
    except PluginNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    return result.model_dump(mode="json")


@router.post("/manifests/{plugin_id}/{version}/deprecate")
def deprecate_manifest(
    plugin_id: str, version: str, request: PluginDeprecateRequest
) -> dict[str, Any]:
    """Apply a deprecation or sunset policy to a registered plugin version."""
    try:
        record = get_plugin_registry().deprecate_plugin(
            plugin_id, version, request.policy
        )
    except PluginNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    return record.model_dump(mode="json")


@router.post("/manifests/{plugin_id}/{version}/tools/{tool_id}/invoke")
def invoke_plugin_tool(
    plugin_id: str,
    version: str,
    tool_id: str,
    request: PluginInvokeRequest,
) -> dict[str, Any]:
    """Invoke a plugin tool with schema validation and canonical project state isolation."""
    try:
        result = get_plugin_registry().invoke_tool(
            plugin_id,
            version,
            tool_id,
            request.payload,
            canonical_project_state=request.canonical_project_state,
            actor_id=request.actor_id,
        )
    except PluginNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except (PluginActivationError, PermissionBoundaryError, SecretAccessDeniedError) as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)
        ) from exc
    except PluginSchemaValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    return result.model_dump(mode="json")


@router.post("/compatibility/check")
def check_compatibility(request: CompatibilityCheckRequest) -> dict[str, Any]:
    """Evaluate a plugin manifest's compatibility against target platform and SDK versions."""
    report = evaluate_compatibility(
        request.manifest,
        platform_version=request.platform_version,
        sdk_version=request.sdk_version,
    )
    return report.model_dump(mode="json")


@router.get("/compatibility/upgrade")
def check_upgrade_compatibility(
    plugin_id: str = Query(min_length=2, max_length=64),
    from_version: str = Query(min_length=5, max_length=32),
    to_version: str = Query(min_length=5, max_length=32),
) -> dict[str, Any]:
    """Check backward compatibility between two registered versions of a plugin."""
    try:
        report = get_plugin_registry().check_upgrade_compatibility(
            plugin_id, from_version, to_version
        )
    except PluginNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except PluginContractError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    return report.model_dump(mode="json")
