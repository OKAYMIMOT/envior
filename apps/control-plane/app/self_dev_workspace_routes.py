"""FastAPI Control Plane API routes for P8-03 Isolated Self-Development Workspaces."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, status

from packages.common_models.self_dev_workspace import (
    L3_VERIFIED_CAPABILITIES,
    PROTECTED_BRANCH_PATTERNS,
    WorkspaceCleanupRequest,
    WorkspaceCreateRequest,
    WorkspaceEditRequest,
    WorkspaceTestRequest,
)
from workers.security.self_dev_workspace import (
    ProtectedBranchError,
    SandboxIsolationError,
    SecretAccessDeniedError,
    SelfDevWorkspaceManager,
    UnapprovedProposalError,
    WorkspaceIsolationError,
)

router = APIRouter(
    prefix="/api/v1/self-improvement/workspaces",
    tags=["self-dev-workspaces"],
)

_MANAGER = SelfDevWorkspaceManager()


def get_workspace_manager() -> SelfDevWorkspaceManager:
    """Return the active in-process SelfDevWorkspaceManager."""
    return _MANAGER


def reset_workspace_manager(base_dir: Path | None = None) -> SelfDevWorkspaceManager:
    """Reset the in-process SelfDevWorkspaceManager (used in tests)."""
    global _MANAGER
    _MANAGER = SelfDevWorkspaceManager(base_dir=base_dir)
    return _MANAGER


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P8-03."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/protected-branches")
def list_protected_branches() -> list[str]:
    """List protected production branch patterns blocked from self-modification."""
    return list(PROTECTED_BRANCH_PATTERNS)


@router.post("", status_code=status.HTTP_201_CREATED)
def provision_self_dev_workspace(request: WorkspaceCreateRequest) -> dict[str, Any]:
    """Provision a new isolated self-development workspace for an approved proposal."""
    try:
        record = get_workspace_manager().provision_workspace(request)
    except (
        ProtectedBranchError,
        UnapprovedProposalError,
        SecretAccessDeniedError,
        WorkspaceIsolationError,
    ) as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return record.model_dump(mode="json")


@router.get("")
def list_self_dev_workspaces() -> list[dict[str, Any]]:
    """List all provisioned self-development workspaces."""
    return [r.model_dump(mode="json") for r in get_workspace_manager().list_workspaces()]


@router.get("/{workspace_id}")
def get_self_dev_workspace(workspace_id: str) -> dict[str, Any]:
    """Retrieve a self-development workspace record by ID."""
    record = get_workspace_manager().get_workspace(workspace_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Workspace '{workspace_id}' not found.",
        )
    return record.model_dump(mode="json")


@router.post("/{workspace_id}/changes", status_code=status.HTTP_201_CREATED)
def apply_workspace_change(
    workspace_id: str,
    request: WorkspaceEditRequest,
) -> dict[str, Any]:
    """Apply a proposal-mapped file change inside an isolated workspace."""
    try:
        change = get_workspace_manager().apply_change(
            workspace_id,
            file_path=request.file_path,
            content=request.content,
            proposal_id=request.proposal_id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (UnapprovedProposalError, WorkspaceIsolationError) as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return change.model_dump(mode="json")


@router.post("/{workspace_id}/tests")
def run_workspace_sandboxed_tests(
    workspace_id: str,
    request: WorkspaceTestRequest,
) -> dict[str, Any]:
    """Run sandboxed tests with network and resource restrictions inside a workspace."""
    try:
        run_record = get_workspace_manager().run_sandboxed_tests(
            workspace_id,
            request.command,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (
        SandboxIsolationError,
        SecretAccessDeniedError,
        WorkspaceIsolationError,
    ) as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return run_record.model_dump(mode="json")


@router.post("/{workspace_id}/artifacts/diff")
def capture_workspace_diff(workspace_id: str) -> dict[str, Any]:
    """Capture redacted unified diff and reproducibility manifest for a workspace."""
    try:
        artifact = get_workspace_manager().capture_diff_and_artifacts(workspace_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except WorkspaceIsolationError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return artifact.model_dump(mode="json")


@router.post("/{workspace_id}/cleanup")
def cleanup_self_dev_workspace(
    workspace_id: str,
    request: WorkspaceCleanupRequest | None = None,
) -> dict[str, Any]:
    """Clean up a workspace, revoke scoped credentials, and preserve diff artifacts."""
    payload = request or WorkspaceCleanupRequest()
    try:
        cleanup = get_workspace_manager().cleanup_workspace(
            workspace_id,
            trigger=payload.trigger,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return cleanup.model_dump(mode="json")
