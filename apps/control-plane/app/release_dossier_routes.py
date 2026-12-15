"""FastAPI Control Plane API routes for P4-06 Release Decision & Evidence Dossier."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status

from packages.common_models.release_dossier import (
    HumanApprovalUpdateRequest,
    ReleaseDossierInput,
)
from workers.testing.release_dossier import (
    L3_VERIFIED_CAPABILITIES,
    ReleaseDossierRegistry,
    regenerate_dossier,
)

router = APIRouter(
    prefix="/api/v1/testing/release-dossier",
    tags=["release-decision-dossier"],
)

_REGISTRY = ReleaseDossierRegistry()


def get_release_dossier_registry() -> ReleaseDossierRegistry:
    """Return the active in-process ReleaseDossierRegistry."""
    return _REGISTRY


def reset_release_dossier_registry() -> None:
    """Reset the in-process ReleaseDossierRegistry (used in tests)."""
    global _REGISTRY
    _REGISTRY = ReleaseDossierRegistry()


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P4-06 release dossier."""
    return L3_VERIFIED_CAPABILITIES


@router.post("/evaluate", status_code=status.HTTP_201_CREATED)
def evaluate_release_dossier(dossier_input: ReleaseDossierInput) -> dict[str, Any]:
    """Evaluate release readiness and generate an immutable evidence dossier."""
    dossier = get_release_dossier_registry().generate_and_record(dossier_input)
    return dossier.model_dump(mode="json")


@router.get("/dossiers")
def list_release_dossiers() -> list[dict[str, Any]]:
    """List summary records of all generated release dossiers."""
    dossiers = get_release_dossier_registry().list_all()
    return [
        {
            "dossier_id": d.dossier_id,
            "project_slug": d.project_slug,
            "release_version": d.release_version,
            "decision": d.decision.value,
            "is_ready": d.is_ready,
            "blocking_count": len(d.blocking_reasons),
            "pending_approvals": d.pending_approvals,
            "content_sha256": d.content_sha256,
        }
        for d in dossiers
    ]


@router.get("/dossiers/{dossier_id}")
def get_release_dossier(dossier_id: str) -> dict[str, Any]:
    """Retrieve a full P4-06 release decision dossier by ID."""
    dossier = get_release_dossier_registry().get(dossier_id)
    if dossier is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Release dossier '{dossier_id}' not found.",
        )
    return dossier.model_dump(mode="json")


@router.get("/dossiers/{dossier_id}/summary")
def get_release_dossier_summary(dossier_id: str) -> dict[str, Any]:
    """Retrieve the user-facing summary (what works, what does not, what remains uncertain)."""
    dossier = get_release_dossier_registry().get(dossier_id)
    if dossier is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Release dossier '{dossier_id}' not found.",
        )
    return dossier.user_summary.model_dump(mode="json")


@router.post("/dossiers/{dossier_id}/regenerate", status_code=status.HTTP_200_OK)
def verify_dossier_reproducibility(dossier_id: str) -> dict[str, Any]:
    """Independently regenerate a stored dossier and verify deterministic equivalence."""
    check = get_release_dossier_registry().regenerate_and_verify(dossier_id)
    if check is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Release dossier '{dossier_id}' not found.",
        )
    return check.model_dump(mode="json")


@router.post("/regenerate-from-snapshot", status_code=status.HTTP_200_OK)
def regenerate_from_canonical_snapshot(canonical_input: dict[str, Any]) -> dict[str, Any]:
    """Independently regenerate a dossier directly from a canonical input snapshot."""
    dossier = regenerate_dossier(canonical_input)
    return dossier.model_dump(mode="json")


@router.post("/dossiers/{dossier_id}/approvals", status_code=status.HTTP_200_OK)
def record_dossier_human_approval(
    dossier_id: str,
    update: HumanApprovalUpdateRequest,
) -> dict[str, Any]:
    """Record a human approval decision and re-evaluate release readiness."""
    try:
        updated = get_release_dossier_registry().record_human_approval(dossier_id, update)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Release dossier '{dossier_id}' not found.",
        )
    return updated.model_dump(mode="json")
