"""FastAPI Control Plane API routes for P7-04 Agent Contracts and Role Specialization."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status

from packages.agent_orchestration.agent_contracts import (
    L3_VERIFIED_CAPABILITIES,
    AgentContractEngine,
    FileConflictError,
    IndependentReviewError,
)
from packages.agent_orchestration.task_assignment import (
    BudgetExceededError,
    ContractValidationError,
    ScopeViolationError,
)
from packages.common_models.agent_contracts import (
    AgentHandoff,
    AgentRole,
    CreateContractRequest,
    IndependentReviewRequest,
    TaskCompletionRequest,
    TaskFailureRequest,
    ToolAuthorizationRequest,
)
from packages.common_models.permission_boundaries import PermissionBoundaryError

router = APIRouter(
    prefix="/api/v1/agent-contracts",
    tags=["agent-contracts"],
)

_ENGINE = AgentContractEngine()


def get_agent_contract_engine() -> AgentContractEngine:
    """Return the active in-process AgentContractEngine."""
    return _ENGINE


def reset_agent_contract_engine() -> None:
    """Reset the in-process AgentContractEngine (used in tests)."""
    global _ENGINE
    _ENGINE = AgentContractEngine()


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P7-04."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/roles")
def list_roles() -> list[dict[str, Any]]:
    """List all canonical specialist agent roles and their least-privilege defaults."""
    return [r.model_dump(mode="json") for r in get_agent_contract_engine().list_roles()]


@router.get("/roles/{role}")
def get_role(role: AgentRole) -> dict[str, Any]:
    """Retrieve a single specialist agent role specification."""
    try:
        return get_agent_contract_engine().get_role(role).model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/contracts", status_code=status.HTTP_201_CREATED)
def create_contract(request: CreateContractRequest) -> dict[str, Any]:
    """Create a bounded agent task contract with typed inputs and file ownership."""
    try:
        contract, conflicts = get_agent_contract_engine().create_contract(
            task_id=request.task_id,
            agent_id=request.agent_id,
            role=request.role,
            title=request.title,
            input_schema=request.input_schema,
            input_payload=request.input_payload,
            output_schema=request.output_schema,
            deadline=request.deadline,
            tool_scope=request.tool_scope,
            owned_paths=request.owned_paths,
            conflict_policy=request.conflict_policy,
            budget=request.budget,
            retry_policy=request.retry_policy,
            definition_of_done=request.definition_of_done,
            required_evidence=request.required_evidence,
            requires_independent_review=request.requires_independent_review,
        )
    except ContractValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    except PermissionBoundaryError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except FileConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    return {
        "contract": contract.model_dump(mode="json"),
        "conflicts": [c.model_dump(mode="json") for c in conflicts],
    }


@router.get("/contracts")
def list_contracts() -> list[dict[str, Any]]:
    """List all registered agent task contracts."""
    return [c.model_dump(mode="json") for c in get_agent_contract_engine().list_contracts()]


@router.get("/contracts/{task_id}")
def get_contract(task_id: str) -> dict[str, Any]:
    """Retrieve a registered agent task contract by task_id."""
    contract = get_agent_contract_engine().get_contract(task_id)
    if contract is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Task contract '{task_id}' not found.",
        )
    return contract.model_dump(mode="json")


@router.post("/contracts/{task_id}/authorize-tool")
def authorize_tool_call(task_id: str, request: ToolAuthorizationRequest) -> dict[str, Any]:
    """Enforce tool, action, capability, path, and deadline boundaries."""
    try:
        allowed = get_agent_contract_engine().authorize_tool_call(
            task_id,
            tool=request.tool,
            action=request.action,
            capability=request.capability,
            target_path=request.target_path,
            is_write=request.is_write,
            uses_network=request.uses_network,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (ScopeViolationError, PermissionBoundaryError) as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    return {"task_id": task_id, "tool": request.tool, "action": request.action, "authorized": allowed}


@router.post("/contracts/{task_id}/complete")
def complete_task(task_id: str, request: TaskCompletionRequest) -> dict[str, Any]:
    """Validate typed agent output, budget, deadline, and evidence artifacts."""
    try:
        updated = get_agent_contract_engine().complete_task(
            task_id,
            output_payload=request.output_payload,
            usage=request.usage,
            evidence_artifacts=request.evidence_artifacts,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ContractValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    except BudgetExceededError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except ScopeViolationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    return updated.model_dump(mode="json")


@router.post("/contracts/{task_id}/failure")
def evaluate_failure(task_id: str, request: TaskFailureRequest) -> dict[str, Any]:
    """Evaluate a task failure against its retry and escalation policy."""
    try:
        decision = get_agent_contract_engine().evaluate_failure(
            task_id,
            error_category=request.error_category,
            error_message=request.error_message,
        )
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return decision.model_dump(mode="json")


@router.post("/handoffs/validate")
def validate_handoff(handoff: AgentHandoff) -> dict[str, Any]:
    """Validate and record a structured handoff between producer and consumer tasks."""
    result = get_agent_contract_engine().validate_and_record_handoff(handoff)
    if not result.valid:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"handoff_id": result.handoff_id, "errors": result.errors},
        )
    return result.model_dump(mode="json")


@router.post("/contracts/{task_id}/independent-review", status_code=status.HTTP_201_CREATED)
def submit_independent_review(
    task_id: str, request: IndependentReviewRequest
) -> dict[str, Any]:
    """Submit an independent verification review enforcing separation of duties."""
    if request.task_id != task_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Path task_id '{task_id}' does not match request task_id '{request.task_id}'.",
        )
    try:
        verdict = get_agent_contract_engine().submit_independent_review(request)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except IndependentReviewError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    return verdict.model_dump(mode="json")


@router.get("/ownership")
def list_ownership_claims() -> list[dict[str, Any]]:
    """Inspect active file ownership claims across running agent tasks."""
    return [c.model_dump(mode="json") for c in get_agent_contract_engine().list_ownership_claims()]
