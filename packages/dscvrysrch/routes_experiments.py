"""FastAPI routes for experiment registry and protocol model (PR 1.11)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field

from packages.dscvrysrch.experiments import (
    ExperimentNotFoundError,
    ExperimentProtocolRecord,
    ExperimentRecord,
    ExperimentRegistryStore,
    ExperimentStatus,
    ExperimentValidationError,
    InvalidExperimentTransitionError,
    ProtocolMeasure,
    ProtocolNotFoundError,
    ProtocolStatus,
    ProtocolVariable,
    SuccessCriterion,
)


class RegisterProtocolRequest(BaseModel):
    tenant_id: str = "default"
    title: str
    hypothesis_id: str | None = None
    dataset_version: str = ""
    baseline: str = ""
    variables: list[ProtocolVariable] = Field(default_factory=list)
    measures: list[ProtocolMeasure] = Field(default_factory=list)
    success_criteria: list[SuccessCriterion] = Field(default_factory=list)
    scope: str = ""
    approval_metadata: dict[str, Any] = Field(default_factory=dict)
    status: ProtocolStatus = ProtocolStatus.REGISTERED
    created_by: str = "system"


class CreateProtocolVersionRequest(BaseModel):
    title: str | None = None
    hypothesis_id: str | None = None
    dataset_version: str | None = None
    baseline: str | None = None
    variables: list[ProtocolVariable] | None = None
    measures: list[ProtocolMeasure] | None = None
    success_criteria: list[SuccessCriterion] | None = None
    scope: str | None = None
    approval_metadata: dict[str, Any] | None = None
    status: ProtocolStatus | None = None
    created_by: str = "system"


class CreateExperimentRequest(BaseModel):
    tenant_id: str = "default"
    title: str
    protocol_id: str
    protocol_version: int | None = None
    scope: str = ""
    approval_metadata: dict[str, Any] = Field(default_factory=dict)
    created_by: str = "system"


class StartExperimentRequest(BaseModel):
    actor: str = "system"


class CompleteExperimentRequest(BaseModel):
    to_status: ExperimentStatus = ExperimentStatus.COMPLETED
    actor: str = "system"
    reason: str = ""


def build_experiments_router(store: ExperimentRegistryStore) -> APIRouter:
    """Build FastAPI router for experiment protocols and experiment runs."""
    router = APIRouter(prefix="/api/v1", tags=["experiments"])

    @router.post(
        "/protocols", response_model=ExperimentProtocolRecord, status_code=status.HTTP_201_CREATED
    )
    def register_protocol(req: RegisterProtocolRequest) -> ExperimentProtocolRecord:
        return store.register_protocol(
            tenant_id=req.tenant_id,
            title=req.title,
            hypothesis_id=req.hypothesis_id,
            dataset_version=req.dataset_version,
            baseline=req.baseline,
            variables=req.variables,
            measures=req.measures,
            success_criteria=req.success_criteria,
            scope=req.scope,
            approval_metadata=req.approval_metadata,
            status=req.status,
            created_by=req.created_by,
        )

    @router.post(
        "/protocols/{protocol_id}/versions",
        response_model=ExperimentProtocolRecord,
        status_code=status.HTTP_201_CREATED,
    )
    def create_protocol_version(
        protocol_id: str,
        req: CreateProtocolVersionRequest,
    ) -> ExperimentProtocolRecord:
        try:
            return store.create_protocol_version(
                protocol_id,
                title=req.title,
                hypothesis_id=req.hypothesis_id,
                dataset_version=req.dataset_version,
                baseline=req.baseline,
                variables=req.variables,
                measures=req.measures,
                success_criteria=req.success_criteria,
                scope=req.scope,
                approval_metadata=req.approval_metadata,
                status=req.status,
                created_by=req.created_by,
            )
        except ProtocolNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.get("/protocols/{protocol_id}", response_model=ExperimentProtocolRecord)
    def get_protocol(
        protocol_id: str,
        version: int | None = Query(default=None),
    ) -> ExperimentProtocolRecord:
        try:
            return store.get_protocol(protocol_id, version=version)
        except ProtocolNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.get("/protocols/{protocol_id}/versions", response_model=list[ExperimentProtocolRecord])
    def list_protocol_versions(protocol_id: str) -> list[ExperimentProtocolRecord]:
        try:
            return store.list_protocol_versions(protocol_id)
        except ProtocolNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.get("/protocols", response_model=list[ExperimentProtocolRecord])
    def list_protocols(
        tenant_id: str | None = Query(default=None),
    ) -> list[ExperimentProtocolRecord]:
        return store.list_protocols(tenant_id=tenant_id)

    @router.post(
        "/experiments", response_model=ExperimentRecord, status_code=status.HTTP_201_CREATED
    )
    def create_experiment(req: CreateExperimentRequest) -> ExperimentRecord:
        try:
            return store.create_experiment(
                tenant_id=req.tenant_id,
                title=req.title,
                protocol_id=req.protocol_id,
                protocol_version=req.protocol_version,
                scope=req.scope,
                approval_metadata=req.approval_metadata,
                created_by=req.created_by,
            )
        except ProtocolNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.post("/experiments/{experiment_id}/start", response_model=ExperimentRecord)
    def start_experiment(
        experiment_id: str,
        req: StartExperimentRequest | None = None,
    ) -> ExperimentRecord:
        actor = req.actor if req is not None else "system"
        try:
            return store.start_experiment(experiment_id, actor=actor)
        except ExperimentNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except (ExperimentValidationError, InvalidExperimentTransitionError) as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
            ) from exc

    @router.post("/experiments/{experiment_id}/complete", response_model=ExperimentRecord)
    def complete_experiment(
        experiment_id: str,
        req: CompleteExperimentRequest,
    ) -> ExperimentRecord:
        try:
            return store.complete_experiment(
                experiment_id,
                to_status=req.to_status,
                actor=req.actor,
                reason=req.reason,
            )
        except ExperimentNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except InvalidExperimentTransitionError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
            ) from exc

    @router.get("/experiments/{experiment_id}", response_model=ExperimentRecord)
    def get_experiment(experiment_id: str) -> ExperimentRecord:
        try:
            return store.get_experiment(experiment_id)
        except ExperimentNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.get("/experiments", response_model=list[ExperimentRecord])
    def list_experiments(
        tenant_id: str | None = Query(default=None),
        protocol_id: str | None = Query(default=None),
    ) -> list[ExperimentRecord]:
        return store.list_experiments(tenant_id=tenant_id, protocol_id=protocol_id)

    return router
