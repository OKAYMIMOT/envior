"""FastAPI Control Plane routes for P9-03 Deployment Provider Framework."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status

from packages.common_models.deployment_provider import (
    L3_VERIFIED_CAPABILITIES,
    CostEstimateRequest,
    DeploymentApprovalCreateRequest,
    DeploymentApprovalDecisionRequest,
    DeployRequest,
    IaCGenerateRequest,
    RegisterSecretRequest,
    RollbackRequest,
    SmokeCheckRequest,
)
from workers.deployment.provider_framework import (
    DeploymentNotFoundError,
    DeploymentOptInError,
    DeploymentOrchestrator,
    EnvironmentContractError,
    ProviderNotFoundError,
    RollbackError,
)
from workers.security.approval_gates import ApprovalError
from workers.security.secrets_management import SecretAccessDeniedError, SecretLeakageError

router = APIRouter(
    prefix="/api/v1/deployments/providers",
    tags=["deployment-providers"],
)

_ORCHESTRATOR = DeploymentOrchestrator()


def get_deployment_orchestrator() -> DeploymentOrchestrator:
    """Return the active in-process DeploymentOrchestrator."""
    return _ORCHESTRATOR


def reset_deployment_orchestrator() -> None:
    """Reset the in-process DeploymentOrchestrator (used in tests)."""
    global _ORCHESTRATOR
    _ORCHESTRATOR = DeploymentOrchestrator()


def _serialize_approval(req: Any) -> dict[str, Any]:
    return {
        "request_id": req.request_id,
        "category": req.category.value,
        "action": req.action,
        "actor_id": req.actor_id,
        "resource": req.resource,
        "reason": req.reason,
        "amount_usd": req.amount_usd,
        "status": req.status.value,
        "created_at": req.created_at.isoformat(),
        "expires_at": req.expires_at.isoformat(),
        "decided_by": req.decided_by,
        "decided_at": req.decided_at.isoformat() if req.decided_at else None,
        "decision_note": req.decision_note,
    }


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P9-03."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/matrix")
def get_capability_matrix() -> dict[str, Any]:
    """Return the deployment provider capability matrix."""
    return get_deployment_orchestrator().capability_matrix().model_dump(mode="json")


@router.post("/secrets", status_code=status.HTTP_201_CREATED)
def register_secret(request: RegisterSecretRequest) -> dict[str, str]:
    """Register an execution-scoped secret in the server-side vault (value is never returned)."""
    try:
        get_deployment_orchestrator().register_secret(request.name, request.value)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"name": request.name, "scope": "execution", "status": "registered"}


@router.post("/approvals", status_code=status.HTTP_201_CREATED)
def create_approval(request: DeploymentApprovalCreateRequest) -> dict[str, Any]:
    """Request human approval for an opt-in deployment or rollback."""
    req = get_deployment_orchestrator().request_deployment_approval(
        action=request.action,
        actor_id=request.actor_id,
        resource=request.resource,
        environment=request.environment,
        reason=request.reason,
        amount_usd=request.amount_usd,
    )
    return _serialize_approval(req)


@router.post("/approvals/{request_id}/approve")
def approve_deployment(
    request_id: str,
    decision: DeploymentApprovalDecisionRequest,
) -> dict[str, Any]:
    """Approve a pending deployment approval request."""
    try:
        req = get_deployment_orchestrator().approve_request(
            request_id,
            approver_id=decision.approver_id,
            approver_role=decision.approver_role,
            note=decision.note,
        )
    except ApprovalError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return _serialize_approval(req)


@router.post("/approvals/{request_id}/deny")
def deny_deployment(
    request_id: str,
    decision: DeploymentApprovalDecisionRequest,
) -> dict[str, Any]:
    """Deny a pending deployment approval request."""
    try:
        req = get_deployment_orchestrator().deny_request(
            request_id,
            approver_id=decision.approver_id,
            approver_role=decision.approver_role,
            note=decision.note,
        )
    except ApprovalError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    return _serialize_approval(req)


@router.post("/iac")
def generate_iac(request: IaCGenerateRequest) -> dict[str, Any]:
    """Generate provider-native IaC template with secret references only."""
    try:
        artifact = get_deployment_orchestrator().generate_iac(
            request.provider_id,
            request.contract,
            request.release_version,
        )
    except ProviderNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (EnvironmentContractError, SecretLeakageError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return artifact.model_dump(mode="json")


@router.post("/cost-estimate")
def estimate_cost(request: CostEstimateRequest) -> dict[str, Any]:
    """Estimate hourly and monthly runtime cost for a provider + contract."""
    try:
        estimate = get_deployment_orchestrator().estimate_cost(
            request.provider_id,
            request.contract,
        )
    except ProviderNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except EnvironmentContractError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return estimate.model_dump(mode="json")


@router.post("/deploy", status_code=status.HTTP_201_CREATED)
def deploy_project(request: DeployRequest) -> dict[str, Any]:
    """Execute an opt-in, human-approved deployment or preview deployment."""
    try:
        record = get_deployment_orchestrator().deploy(
            provider_id=request.provider_id,
            contract=request.contract,
            release_version=request.release_version,
            actor_id=request.actor_id,
            approval_id=request.approval_id,
            is_preview=request.is_preview,
        )
    except ProviderNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (DeploymentOptInError, ApprovalError, SecretAccessDeniedError) as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except (EnvironmentContractError, SecretLeakageError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return record.model_dump(mode="json")


@router.get("/records")
def list_deployments(
    project_id: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    """List deployments managed by the deployment provider framework."""
    records = get_deployment_orchestrator().list_deployments(project_id=project_id)
    return [r.model_dump(mode="json") for r in records]


@router.get("/records/{deployment_id}")
def get_deployment(deployment_id: str) -> dict[str, Any]:
    """Retrieve a single deployment record by ID."""
    try:
        record = get_deployment_orchestrator().get_deployment(deployment_id)
    except DeploymentNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return record.model_dump(mode="json")


@router.post("/records/{deployment_id}/smoke-check")
def run_smoke_check(
    deployment_id: str,
    request: SmokeCheckRequest,
) -> dict[str, Any]:
    """Run health and smoke checks against an existing deployment and retain evidence."""
    try:
        evidence = get_deployment_orchestrator().run_health_and_smoke_checks(
            deployment_id,
            extra_endpoints=request.extra_endpoints,
        )
    except DeploymentNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return evidence.model_dump(mode="json")


@router.post("/records/{deployment_id}/rollback")
def rollback_deployment(
    deployment_id: str,
    request: RollbackRequest,
) -> dict[str, Any]:
    """Roll back a deployment to a previous revision with approval and retained evidence."""
    try:
        evidence = get_deployment_orchestrator().rollback(
            deployment_id=deployment_id,
            target_revision=request.target_revision,
            actor_id=request.actor_id,
            approval_id=request.approval_id,
            reason=request.reason,
        )
    except DeploymentNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ApprovalError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except RollbackError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return evidence.model_dump(mode="json")


@router.get("/records/{deployment_id}/evidence")
def get_deployment_evidence(deployment_id: str) -> dict[str, Any]:
    """Retrieve retained smoke-test and rollback evidence for a deployment."""
    try:
        bundle = get_deployment_orchestrator().get_evidence_bundle(deployment_id)
    except DeploymentNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return bundle.model_dump(mode="json")
