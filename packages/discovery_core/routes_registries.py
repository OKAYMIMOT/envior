"""FastAPI routes for problem, question, and hypothesis registries (PR 1.10)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field

from packages.discovery_core.registries import (
    HypothesisRecord,
    HypothesisStatus,
    InvalidTransitionError,
    ProblemQuestionHypothesisStore,
    ProblemRecord,
    ProblemStatus,
    QuestionStatus,
    RegistryNotFoundError,
    ResearchQuestionRecord,
)


class CreateProblemRequest(BaseModel):
    tenant_id: str = "default"
    title: str
    statement: str
    actor: str = "system"
    scope: str = ""
    assumptions: list[str] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)


class TransitionProblemRequest(BaseModel):
    to_status: ProblemStatus
    actor: str = "system"
    reason: str = ""
    evidence_refs: list[str] = Field(default_factory=list)


class CreateQuestionRequest(BaseModel):
    tenant_id: str = "default"
    problem_id: str
    question: str
    actor: str = "system"
    scope: str = ""
    assumptions: list[str] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)


class TransitionQuestionRequest(BaseModel):
    to_status: QuestionStatus
    actor: str = "system"
    reason: str = ""
    evidence_refs: list[str] = Field(default_factory=list)


class CreateHypothesisRequest(BaseModel):
    tenant_id: str = "default"
    question_id: str
    statement: str
    actor: str = "system"
    is_alternative: bool = False
    parent_hypothesis_id: str | None = None
    prediction: str = ""
    assumptions: list[str] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)


class TransitionHypothesisRequest(BaseModel):
    to_status: HypothesisStatus
    actor: str = "system"
    reason: str = ""
    evidence_refs: list[str] = Field(default_factory=list)


def build_registries_router(store: ProblemQuestionHypothesisStore) -> APIRouter:
    """Build API router for problem, research question, and hypothesis registries."""
    router = APIRouter(prefix="/api/v1", tags=["registries"])

    @router.post("/problems", response_model=ProblemRecord, status_code=status.HTTP_201_CREATED)
    def create_problem(payload: CreateProblemRequest) -> ProblemRecord:
        return store.create_problem(
            tenant_id=payload.tenant_id,
            title=payload.title,
            statement=payload.statement,
            actor=payload.actor,
            scope=payload.scope,
            assumptions=payload.assumptions,
            unknowns=payload.unknowns,
            evidence_refs=payload.evidence_refs,
        )

    @router.get("/problems", response_model=list[ProblemRecord])
    def list_problems(
        tenant_id: str | None = Query(default=None),
        problem_status: ProblemStatus | None = Query(default=None, alias="status"),
    ) -> list[ProblemRecord]:
        return store.list_problems(tenant_id=tenant_id, status=problem_status)

    @router.get("/problems/{problem_id}", response_model=ProblemRecord)
    def get_problem(problem_id: str) -> ProblemRecord:
        try:
            return store.get_problem(problem_id)
        except RegistryNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.post("/problems/{problem_id}/transition", response_model=ProblemRecord)
    def transition_problem(problem_id: str, payload: TransitionProblemRequest) -> ProblemRecord:
        try:
            return store.transition_problem(
                problem_id,
                to_status=payload.to_status,
                actor=payload.actor,
                reason=payload.reason,
                evidence_refs=payload.evidence_refs,
            )
        except RegistryNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except InvalidTransitionError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    @router.post(
        "/questions", response_model=ResearchQuestionRecord, status_code=status.HTTP_201_CREATED
    )
    def create_question(payload: CreateQuestionRequest) -> ResearchQuestionRecord:
        try:
            return store.create_question(
                tenant_id=payload.tenant_id,
                problem_id=payload.problem_id,
                question=payload.question,
                actor=payload.actor,
                scope=payload.scope,
                assumptions=payload.assumptions,
                unknowns=payload.unknowns,
                evidence_refs=payload.evidence_refs,
            )
        except RegistryNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.get("/questions", response_model=list[ResearchQuestionRecord])
    def list_questions(
        tenant_id: str | None = Query(default=None),
        problem_id: str | None = Query(default=None),
        question_status: QuestionStatus | None = Query(default=None, alias="status"),
    ) -> list[ResearchQuestionRecord]:
        return store.list_questions(
            tenant_id=tenant_id, problem_id=problem_id, status=question_status
        )

    @router.get("/questions/{question_id}", response_model=ResearchQuestionRecord)
    def get_question(question_id: str) -> ResearchQuestionRecord:
        try:
            return store.get_question(question_id)
        except RegistryNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.post("/questions/{question_id}/transition", response_model=ResearchQuestionRecord)
    def transition_question(
        question_id: str, payload: TransitionQuestionRequest
    ) -> ResearchQuestionRecord:
        try:
            return store.transition_question(
                question_id,
                to_status=payload.to_status,
                actor=payload.actor,
                reason=payload.reason,
                evidence_refs=payload.evidence_refs,
            )
        except RegistryNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except InvalidTransitionError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    @router.post(
        "/hypotheses", response_model=HypothesisRecord, status_code=status.HTTP_201_CREATED
    )
    def create_hypothesis(payload: CreateHypothesisRequest) -> HypothesisRecord:
        try:
            return store.create_hypothesis(
                tenant_id=payload.tenant_id,
                question_id=payload.question_id,
                statement=payload.statement,
                actor=payload.actor,
                is_alternative=payload.is_alternative,
                parent_hypothesis_id=payload.parent_hypothesis_id,
                prediction=payload.prediction,
                assumptions=payload.assumptions,
                unknowns=payload.unknowns,
                evidence_refs=payload.evidence_refs,
            )
        except RegistryNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.get("/hypotheses", response_model=list[HypothesisRecord])
    def list_hypotheses(
        tenant_id: str | None = Query(default=None),
        question_id: str | None = Query(default=None),
        problem_id: str | None = Query(default=None),
        is_alternative: bool | None = Query(default=None),
        hypothesis_status: HypothesisStatus | None = Query(default=None, alias="status"),
    ) -> list[HypothesisRecord]:
        return store.list_hypotheses(
            tenant_id=tenant_id,
            question_id=question_id,
            problem_id=problem_id,
            is_alternative=is_alternative,
            status=hypothesis_status,
        )

    @router.get("/hypotheses/{hypothesis_id}", response_model=HypothesisRecord)
    def get_hypothesis(hypothesis_id: str) -> HypothesisRecord:
        try:
            return store.get_hypothesis(hypothesis_id)
        except RegistryNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    @router.post("/hypotheses/{hypothesis_id}/transition", response_model=HypothesisRecord)
    def transition_hypothesis(
        hypothesis_id: str, payload: TransitionHypothesisRequest
    ) -> HypothesisRecord:
        try:
            return store.transition_hypothesis(
                hypothesis_id,
                to_status=payload.to_status,
                actor=payload.actor,
                reason=payload.reason,
                evidence_refs=payload.evidence_refs,
            )
        except RegistryNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except InvalidTransitionError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return router
