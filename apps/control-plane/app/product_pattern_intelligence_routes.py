"""FastAPI Control Plane API routes for P10-04 — Product-Pattern Intelligence."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status

from packages.common_models.pattern_library import PatternCategory
from packages.common_models.product_pattern_intelligence import (
    L3_VERIFIED_CAPABILITIES,
    AdaptPatternRequest,
    ExtractPatternRequest,
    PatternRecommendationRequest,
    ScanAssumptionsRequest,
    VerifyAdaptationRequest,
)
from workers.intelligence.product_pattern_intelligence import (
    PatternConflictError,
    PatternIntelligenceError,
    PatternIsolationError,
    PatternNotFoundError,
    PatternVerificationError,
    get_product_pattern_intelligence_engine,
    reset_product_pattern_intelligence_engine,
)

router = APIRouter(
    prefix="/api/v1/pattern-intelligence",
    tags=["product-pattern-intelligence"],
)


def reset_pattern_intelligence_store() -> None:
    """Reset the in-process product-pattern intelligence engine (used in tests)."""
    reset_product_pattern_intelligence_engine()


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P10-04."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/patterns")
def list_domain_patterns(
    category: PatternCategory | None = Query(default=None),
    tag: str | None = Query(default=None),
    capability_id: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    """List verified domain patterns registered in the intelligence catalog."""
    engine = get_product_pattern_intelligence_engine()
    patterns = engine.list_patterns(
        category=category,
        tag=tag,
        capability_id=capability_id,
    )
    return [p.model_dump(mode="json") for p in patterns]


@router.post("/patterns/extract", status_code=status.HTTP_201_CREATED)
def extract_domain_pattern(payload: ExtractPatternRequest) -> dict[str, Any]:
    """Extract, sanitize, validate, and register a reusable domain pattern from a project."""
    engine = get_product_pattern_intelligence_engine()
    try:
        result = engine.extract_pattern_from_project(payload)
    except PatternIsolationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    except PatternConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return result.model_dump(mode="json")


@router.post("/patterns/{pattern_id}/scan-assumptions")
def scan_pattern_assumptions(
    pattern_id: str,
    payload: ScanAssumptionsRequest,
) -> dict[str, Any]:
    """Scan a registered pattern for hidden project-specific assumptions."""
    engine = get_product_pattern_intelligence_engine()
    try:
        report = engine.scan_pattern(
            pattern_id,
            version=payload.version,
            source_project_terms=payload.source_project_terms,
            parameters=payload.parameters,
        )
    except PatternNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return report.model_dump(mode="json")


@router.post("/recommend")
def recommend_domain_patterns(
    payload: PatternRecommendationRequest,
) -> list[dict[str, Any]]:
    """Recommend and rank verified domain patterns for a target project."""
    engine = get_product_pattern_intelligence_engine()
    recs = engine.recommend_patterns(payload)
    return [r.model_dump(mode="json") for r in recs]


@router.post("/patterns/{pattern_id}/adapt", status_code=status.HTTP_201_CREATED)
def adapt_domain_pattern(
    pattern_id: str,
    payload: AdaptPatternRequest,
) -> dict[str, Any]:
    """Adapt a verified pattern to a different target project with strict isolation."""
    engine = get_product_pattern_intelligence_engine()
    try:
        plan = engine.adapt_pattern_to_project(pattern_id, payload)
    except PatternNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PatternIsolationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    except PatternIntelligenceError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return plan.model_dump(mode="json")


@router.get("/adaptations/{adaptation_id}")
def get_pattern_adaptation(adaptation_id: str) -> dict[str, Any]:
    """Retrieve an adapted pattern plan and its verification status."""
    engine = get_product_pattern_intelligence_engine()
    try:
        plan = engine.get_adaptation(adaptation_id)
    except PatternNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return plan.model_dump(mode="json")


@router.post("/adaptations/{adaptation_id}/verify")
def verify_pattern_adaptation(
    adaptation_id: str,
    payload: VerifyAdaptationRequest,
) -> dict[str, Any]:
    """Submit mandatory target-project verification evidence for an adapted pattern."""
    engine = get_product_pattern_intelligence_engine()
    try:
        plan = engine.verify_adapted_pattern(adaptation_id, payload)
    except PatternNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PatternVerificationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return plan.model_dump(mode="json")


@router.get("/report")
def get_pattern_intelligence_report() -> dict[str, Any]:
    """Return aggregate product-pattern intelligence metrics across the catalog."""
    engine = get_product_pattern_intelligence_engine()
    return engine.get_intelligence_report().model_dump(mode="json")
