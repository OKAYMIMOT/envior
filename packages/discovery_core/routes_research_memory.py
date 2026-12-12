"""FastAPI routes for research memory and learning records (PR 1.14)."""

from __future__ import annotations

from fastapi import APIRouter, Header, Query, status
from pydantic import BaseModel

from packages.discovery_core.research_memory import (
    CreateLearningRecordRequest,
    LearningRecord,
    MemoryKind,
    OutcomeStatus,
    ResearchMemoryStore,
    SupersedeLearningRecordRequest,
)


class SupersedeResponse(BaseModel):
    superseded_record: LearningRecord
    new_record: LearningRecord


def build_research_memory_router(store: ResearchMemoryStore) -> APIRouter:
    router = APIRouter(prefix="/api/v1/research-memory", tags=["research-memory"])

    @router.post(
        "/records",
        response_model=LearningRecord,
        status_code=status.HTTP_201_CREATED,
    )
    def create_learning_record(
        payload: CreateLearningRecordRequest,
        x_tenant_id: str = Header(default="default", alias="X-Tenant-Id"),
        x_actor_id: str = Header(default="system", alias="X-Actor-Id"),
    ) -> LearningRecord:
        return store.create_record(x_tenant_id, x_actor_id, payload)

    @router.get("/records", response_model=list[LearningRecord])
    def list_learning_records(
        kind: MemoryKind | None = Query(default=None),
        outcome_status: OutcomeStatus | None = Query(default=None),
        validated_only: bool = Query(default=False),
        include_superseded: bool = Query(default=True),
        tag: str | None = Query(default=None),
        q: str | None = Query(default=None),
        x_tenant_id: str = Header(default="default", alias="X-Tenant-Id"),
    ) -> list[LearningRecord]:
        return store.list_records(
            tenant_id=x_tenant_id,
            kind=kind,
            outcome_status=outcome_status,
            validated_only=validated_only,
            include_superseded=include_superseded,
            tag=tag,
            query=q,
        )

    @router.get("/records/{record_id}", response_model=LearningRecord)
    def get_learning_record(
        record_id: str,
        x_tenant_id: str = Header(default="default", alias="X-Tenant-Id"),
    ) -> LearningRecord:
        return store.get_record(x_tenant_id, record_id)

    @router.post(
        "/records/{record_id}/supersede",
        response_model=SupersedeResponse,
    )
    def supersede_learning_record(
        record_id: str,
        payload: SupersedeLearningRecordRequest,
        x_tenant_id: str = Header(default="default", alias="X-Tenant-Id"),
        x_actor_id: str = Header(default="system", alias="X-Actor-Id"),
    ) -> SupersedeResponse:
        superseded, created = store.supersede_record(
            x_tenant_id, x_actor_id, record_id, payload
        )
        return SupersedeResponse(superseded_record=superseded, new_record=created)

    return router
