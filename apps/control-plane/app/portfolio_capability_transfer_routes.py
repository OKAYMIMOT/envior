"""FastAPI Control Plane API routes for P10-05 Portfolio-Wide Capability Transfer."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status

from packages.common_models.portfolio_capability_transfer import (
    L3_VERIFIED_CAPABILITIES,
    EvaluateTransferRequest,
    ExecuteTransferRequest,
    RegisterProjectCapabilityRequest,
    RegisterProjectProfileRequest,
    RollbackTransferRequest,
    TransferStatus,
    VerifyDestinationTransferRequest,
)
from workers.intelligence.portfolio_capability_transfer import (
    PortfolioCapabilityTransferEngine,
    TransferConflictError,
    TransferNotFoundError,
    TransferValidationError,
)

router = APIRouter(
    prefix="/api/v1/portfolio-transfer",
    tags=["portfolio-capability-transfer"],
)

_ENGINE = PortfolioCapabilityTransferEngine()


def get_portfolio_transfer_engine() -> PortfolioCapabilityTransferEngine:
    """Return the active in-process PortfolioCapabilityTransferEngine."""
    return _ENGINE


def reset_portfolio_transfer_engine() -> PortfolioCapabilityTransferEngine:
    """Reset the in-process PortfolioCapabilityTransferEngine (used in tests)."""
    global _ENGINE
    _ENGINE = PortfolioCapabilityTransferEngine()
    return _ENGINE


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P10-05."""
    return L3_VERIFIED_CAPABILITIES


@router.post("/projects", status_code=status.HTTP_201_CREATED)
def register_project(request: RegisterProjectProfileRequest) -> dict[str, Any]:
    """Register or update a project profile in the portfolio transfer registry."""
    profile = get_portfolio_transfer_engine().register_project(request)
    return profile.model_dump(mode="json")


@router.get("/projects")
def list_projects() -> list[dict[str, Any]]:
    """List all registered portfolio projects."""
    return [p.model_dump(mode="json") for p in get_portfolio_transfer_engine().list_projects()]


@router.get("/projects/{project_id}")
def get_project(project_id: str) -> dict[str, Any]:
    """Fetch a single project profile by ID."""
    try:
        profile = get_portfolio_transfer_engine().get_project(project_id)
    except TransferNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return profile.model_dump(mode="json")


@router.post("/projects/{project_id}/capabilities", status_code=status.HTTP_201_CREATED)
def register_project_capability(
    project_id: str, request: RegisterProjectCapabilityRequest
) -> dict[str, Any]:
    """Register a proven capability on a project."""
    try:
        record = get_portfolio_transfer_engine().register_capability(project_id, request)
    except TransferNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return record.model_dump(mode="json")


@router.get("/projects/{project_id}/capabilities")
def list_project_capabilities(project_id: str) -> list[dict[str, Any]]:
    """List all capabilities registered under a project."""
    try:
        records = get_portfolio_transfer_engine().list_project_capabilities(project_id)
    except TransferNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return [r.model_dump(mode="json") for r in records]


@router.post("/evaluate")
def evaluate_transfer(request: EvaluateTransferRequest) -> dict[str, Any]:
    """Evaluate provenance, license, compatibility, migration, and security gates."""
    try:
        report = get_portfolio_transfer_engine().evaluate_transfer(request)
    except TransferNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return report.model_dump(mode="json")


@router.post("/transfers", status_code=status.HTTP_201_CREATED)
def execute_transfer(request: ExecuteTransferRequest) -> dict[str, Any]:
    """Execute a portfolio-wide capability transfer between two projects."""
    try:
        record = get_portfolio_transfer_engine().execute_transfer(request)
    except TransferNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return record.model_dump(mode="json")


@router.get("/transfers")
def list_transfers(
    project_id: str | None = Query(default=None),
    transfer_status: TransferStatus | None = Query(default=None, alias="status"),
) -> list[dict[str, Any]]:
    """List capability transfer records with optional project or status filters."""
    records = get_portfolio_transfer_engine().list_transfers(
        project_id=project_id, status=transfer_status
    )
    return [r.model_dump(mode="json") for r in records]


@router.get("/transfers/{transfer_id}")
def get_transfer(transfer_id: str) -> dict[str, Any]:
    """Retrieve a single capability transfer record by ID."""
    try:
        record = get_portfolio_transfer_engine().get_transfer(transfer_id)
    except TransferNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return record.model_dump(mode="json")


@router.post("/transfers/{transfer_id}/verify")
def verify_destination_transfer(
    transfer_id: str, request: VerifyDestinationTransferRequest
) -> dict[str, Any]:
    """Record independent verification in the destination project."""
    try:
        record = get_portfolio_transfer_engine().verify_destination_transfer(
            transfer_id, request
        )
    except TransferNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except TransferConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except TransferValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return record.model_dump(mode="json")


@router.post("/transfers/{transfer_id}/rollback")
def rollback_transfer(
    transfer_id: str, request: RollbackTransferRequest
) -> dict[str, Any]:
    """Roll back a transferred capability from the destination project."""
    try:
        record = get_portfolio_transfer_engine().rollback_transfer(transfer_id, request)
    except TransferNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except TransferConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return record.model_dump(mode="json")


@router.get("/lineage/{capability_name}")
def get_capability_lineage(capability_name: str) -> dict[str, Any]:
    """Return portfolio-wide lineage for a capability across projects."""
    lineage = get_portfolio_transfer_engine().get_capability_lineage(capability_name)
    return lineage.model_dump(mode="json")
