"""FastAPI API routes for Current-State Inventory & Big Bear Workflow Discovery (PR 1.27 / PR 00)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Request, status

from app.workflow_discovery import (
    DiscoveryStatus,
    DiscoverySummary,
    LiveInventorySnapshot,
    PantryDecisionQuestion,
    QuestionAnswerUpdate,
    QuestionCreate,
    QuestionStatus,
    WorkflowMapping,
    WorkflowStatusUpdate,
    build_live_inventory,
    workflow_discovery_service,
)

router = APIRouter(prefix="/api/v1/discovery", tags=["workflow-discovery"])


@router.get("/summary", response_model=DiscoverySummary)
def get_discovery_summary() -> DiscoverySummary:
    return workflow_discovery_service.summary()


@router.get("/inventory", response_model=LiveInventorySnapshot)
def get_live_inventory(request: Request) -> LiveInventorySnapshot:
    return build_live_inventory(request.app)


@router.get("/workflows", response_model=list[WorkflowMapping])
def list_workflows(
    wf_status: Optional[DiscoveryStatus] = Query(default=None, alias="status"),
    domain: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
) -> list[WorkflowMapping]:
    return workflow_discovery_service.list_workflows(status=wf_status, domain=domain, q=q)


@router.get("/workflows/{workflow_id}", response_model=WorkflowMapping)
def get_workflow(workflow_id: str) -> WorkflowMapping:
    wf = workflow_discovery_service.get_workflow(workflow_id)
    if wf is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Workflow '{workflow_id}' not found.",
        )
    return wf


@router.post("/workflows/{workflow_id}/status", response_model=WorkflowMapping)
def update_workflow_status(
    workflow_id: str, update: WorkflowStatusUpdate
) -> WorkflowMapping:
    try:
        return workflow_discovery_service.update_workflow_status(workflow_id, update)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.get("/questions", response_model=list[PantryDecisionQuestion])
def list_questions(
    q_status: Optional[QuestionStatus] = Query(default=None, alias="status"),
    owner: Optional[str] = Query(default=None),
) -> list[PantryDecisionQuestion]:
    return workflow_discovery_service.list_questions(status=q_status, owner=owner)


@router.post(
    "/questions",
    response_model=PantryDecisionQuestion,
    status_code=status.HTTP_201_CREATED,
)
def create_question(payload: QuestionCreate) -> PantryDecisionQuestion:
    try:
        return workflow_discovery_service.add_question(payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.post(
    "/questions/{question_id}/answer",
    response_model=PantryDecisionQuestion,
)
def answer_question(
    question_id: str, update: QuestionAnswerUpdate
) -> PantryDecisionQuestion:
    try:
        return workflow_discovery_service.answer_question(question_id, update)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
