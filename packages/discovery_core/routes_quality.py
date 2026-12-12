"""API routes for data quality and source assessment (PR 1.6)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

from packages.discovery_core.data_quality import (
    AuthorityLevel,
    CoverageLimitation,
    DataQualityAssessment,
    DataQualityAssessor,
    DataQualityStore,
)


class AssessDataQualityRequest(BaseModel):
    source_id: str
    records: list[dict[str, Any]]
    required_fields: list[str] = Field(default_factory=list)
    max_age_hours: float | None = 24.0
    timestamp_field: str | None = None
    unique_key: str | None = None
    numeric_bounds: dict[str, tuple[float | None, float | None]] | None = None
    source_authority: AuthorityLevel = "secondary"
    question_context: str = "general"
    coverage_limitations: list[CoverageLimitation] = Field(default_factory=list)
    artifact_id: str | None = None


def build_quality_router() -> APIRouter:
    """Create the /api/v1/quality router."""
    router = APIRouter(prefix="/api/v1/quality", tags=["data-quality"])
    assessor = DataQualityAssessor()

    @router.post(
        "/assess",
        response_model=DataQualityAssessment,
        status_code=status.HTTP_201_CREATED,
    )
    def assess_data_quality(
        payload: AssessDataQualityRequest, request: Request
    ) -> DataQualityAssessment:
        store: DataQualityStore = request.app.state.data_quality_store
        assessment = assessor.assess(
            source_id=payload.source_id,
            records=payload.records,
            required_fields=payload.required_fields,
            max_age_hours=payload.max_age_hours,
            timestamp_field=payload.timestamp_field,
            unique_key=payload.unique_key,
            numeric_bounds=payload.numeric_bounds,
            source_authority=payload.source_authority,
            question_context=payload.question_context,
            coverage_limitations=payload.coverage_limitations,
            artifact_id=payload.artifact_id,
        )
        return store.save(assessment)

    @router.get("/assessments/{assessment_id}", response_model=DataQualityAssessment)
    def get_assessment(assessment_id: str, request: Request) -> DataQualityAssessment:
        store: DataQualityStore = request.app.state.data_quality_store
        assessment = store.get(assessment_id)
        if assessment is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Assessment '{assessment_id}' not found.",
            )
        return assessment

    @router.get(
        "/sources/{source_id}/assessments",
        response_model=list[DataQualityAssessment],
    )
    def list_source_assessments(
        source_id: str, request: Request
    ) -> list[DataQualityAssessment]:
        store: DataQualityStore = request.app.state.data_quality_store
        return store.list_for_source(source_id)

    return router
