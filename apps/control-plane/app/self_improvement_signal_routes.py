"""FastAPI Control Plane API routes for P8-01 Self-Improvement Signal Detector."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status

from packages.common_models.self_improvement_signals import (
    L3_VERIFIED_CAPABILITIES,
    DetectionRequest,
    SignalCategory,
)
from workers.intelligence.self_improvement_signal_detector import (
    SignalDetectorRegistry,
)

router = APIRouter(
    prefix="/api/v1/self-improvement/signals",
    tags=["self-improvement-signals"],
)

_REGISTRY = SignalDetectorRegistry()


def get_signal_detector_registry() -> SignalDetectorRegistry:
    """Return the active in-process SignalDetectorRegistry."""
    return _REGISTRY


def reset_signal_detector_registry() -> None:
    """Reset the in-process SignalDetectorRegistry (used in tests)."""
    global _REGISTRY
    _REGISTRY = SignalDetectorRegistry()


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P8-01."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/categories")
def list_signal_categories() -> list[str]:
    """List all supported P8-01 weakness signal categories."""
    return [category.value for category in SignalCategory]


@router.post("/detect", status_code=status.HTTP_201_CREATED)
def detect_self_improvement_signals(request: DetectionRequest) -> dict[str, Any]:
    """Run read-only evidence-backed weakness detection and proposal clustering."""
    report = get_signal_detector_registry().detect_and_store(request)
    return report.model_dump(mode="json")


@router.get("/reports")
def list_detection_reports() -> list[dict[str, Any]]:
    """List all stored P8-01 detection reports."""
    return get_signal_detector_registry().list_reports()


@router.get("/reports/{report_id}")
def get_detection_report(report_id: str) -> dict[str, Any]:
    """Retrieve a full P8-01 detection report by ID."""
    report = get_signal_detector_registry().get_report(report_id)
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Detection report '{report_id}' not found.",
        )
    return report.model_dump(mode="json")


@router.get("/reports/{report_id}/clusters")
def get_report_clusters(report_id: str) -> list[dict[str, Any]]:
    """Retrieve clustered duplicate improvement proposals for a report."""
    report = get_signal_detector_registry().get_report(report_id)
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Detection report '{report_id}' not found.",
        )
    return [cluster.model_dump(mode="json") for cluster in report.clusters]
