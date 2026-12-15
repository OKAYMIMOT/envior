"""FastAPI Control Plane API routes for P10-03 Software Supply-Chain Intelligence."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, status

from packages.common_models.supply_chain_intelligence import (
    L3_VERIFIED_CAPABILITIES,
    CatalogStatus,
    GenerateSBOMRequest,
    IngestVulnerabilityRequest,
    RecordLicenseChangeRequest,
    RecordMaintainerActivityRequest,
    RecordProvenanceRequest,
    RecordReleaseEventRequest,
    RecordReproducibleBuildRequest,
    RegisterCapabilityRequest,
    ResolveReviewRequest,
    ReviewStatus,
    SignalType,
)
from workers.intelligence.supply_chain_intelligence import (
    SupplyChainConflictError,
    SupplyChainIntelligenceEngine,
    SupplyChainNotFoundError,
    SupplyChainValidationError,
)

router = APIRouter(
    prefix="/api/v1/supply-chain",
    tags=["supply-chain-intelligence"],
)

_ENGINE = SupplyChainIntelligenceEngine()


def get_supply_chain_engine() -> SupplyChainIntelligenceEngine:
    """Return the active in-process SupplyChainIntelligenceEngine."""
    return _ENGINE


def reset_supply_chain_engine() -> SupplyChainIntelligenceEngine:
    """Reset the in-process SupplyChainIntelligenceEngine (used in tests)."""
    global _ENGINE
    _ENGINE = SupplyChainIntelligenceEngine()
    return _ENGINE


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P10-03."""
    return L3_VERIFIED_CAPABILITIES


@router.post("/capabilities", status_code=status.HTTP_201_CREATED)
def register_capability(request: RegisterCapabilityRequest) -> dict[str, Any]:
    """Enroll a catalog capability into continuous supply-chain monitoring."""
    try:
        cap = get_supply_chain_engine().register_capability(request)
    except SupplyChainConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return cap.model_dump(mode="json")


@router.get("/capabilities")
def list_capabilities(
    status_filter: CatalogStatus | None = Query(default=None, alias="status"),
) -> list[dict[str, Any]]:
    """List tracked capabilities with optional status filter."""
    caps = get_supply_chain_engine().list_capabilities(status_filter=status_filter)
    return [c.model_dump(mode="json") for c in caps]


@router.get("/capabilities/{capability_id}")
def get_capability(capability_id: str) -> dict[str, Any]:
    """Retrieve current supply-chain posture for a capability."""
    try:
        cap = get_supply_chain_engine().get_capability(capability_id)
    except SupplyChainNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return cap.model_dump(mode="json")


@router.post("/capabilities/{capability_id}/sbom", status_code=status.HTTP_201_CREATED)
def generate_capability_sbom(
    capability_id: str, request: GenerateSBOMRequest | None = None
) -> dict[str, Any]:
    """Generate a deterministic CycloneDX or SPDX SBOM for a capability."""
    try:
        sbom = get_supply_chain_engine().generate_sbom(capability_id, request)
    except SupplyChainNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return sbom.model_dump(mode="json")


@router.get("/capabilities/{capability_id}/sboms")
def list_capability_sboms(capability_id: str) -> list[dict[str, Any]]:
    """List generated SBOM documents for a capability."""
    try:
        sboms = get_supply_chain_engine().list_sboms(capability_id)
    except SupplyChainNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return [s.model_dump(mode="json") for s in sboms]


@router.post("/capabilities/{capability_id}/provenance")
def record_capability_provenance(
    capability_id: str, request: RecordProvenanceRequest
) -> dict[str, Any]:
    """Attach and verify a SLSA-style provenance attestation."""
    try:
        attestation, report = get_supply_chain_engine().record_provenance(capability_id, request)
    except SupplyChainNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return {
        "attestation": attestation.model_dump(mode="json"),
        "impact_report": report.model_dump(mode="json") if report is not None else None,
    }


@router.post("/capabilities/{capability_id}/reproducible-build")
def record_capability_reproducible_build(
    capability_id: str, request: RecordReproducibleBuildRequest
) -> dict[str, Any]:
    """Record reproducible build metadata for a capability."""
    try:
        metadata, report = get_supply_chain_engine().record_reproducible_build(
            capability_id, request
        )
    except SupplyChainNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return {
        "reproducible_build": metadata.model_dump(mode="json"),
        "impact_report": report.model_dump(mode="json") if report is not None else None,
    }


@router.post("/signals/vulnerability", status_code=status.HTTP_201_CREATED)
def ingest_vulnerability(request: IngestVulnerabilityRequest) -> dict[str, Any]:
    """Ingest a dependency vulnerability advisory and propagate catalog impact."""
    report = get_supply_chain_engine().ingest_vulnerability(request)
    return report.model_dump(mode="json")


@router.post("/signals/license-change", status_code=status.HTTP_201_CREATED)
def record_license_change(request: RecordLicenseChangeRequest) -> dict[str, Any]:
    """Record an upstream license change and propagate catalog impact."""
    report = get_supply_chain_engine().record_license_change(request)
    return report.model_dump(mode="json")


@router.post("/signals/release", status_code=status.HTTP_201_CREATED)
def record_release_event(request: RecordReleaseEventRequest) -> dict[str, Any]:
    """Record an upstream release, breaking change, suspicious release, or compromise."""
    report = get_supply_chain_engine().record_release_event(request)
    return report.model_dump(mode="json")


@router.post("/signals/maintainer-activity", status_code=status.HTTP_201_CREATED)
def record_maintainer_activity(request: RecordMaintainerActivityRequest) -> dict[str, Any]:
    """Record upstream maintainer activity and evaluate abandonment / bus-factor risks."""
    health, report = get_supply_chain_engine().record_maintainer_activity(request)
    return {
        "dependency_health": health.model_dump(mode="json"),
        "impact_report": report.model_dump(mode="json") if report is not None else None,
    }


@router.get("/signals")
def list_signals(
    package_name: str | None = Query(default=None),
    signal_type: SignalType | None = Query(default=None),
) -> list[dict[str, Any]]:
    """List recorded supply-chain signals."""
    signals = get_supply_chain_engine().list_signals(
        package_name=package_name, signal_type=signal_type
    )
    return [s.model_dump(mode="json") for s in signals]


@router.get("/dependencies/{package_name}/health")
def get_dependency_health(
    package_name: str,
    ecosystem: str = Query(default="pypi"),
) -> dict[str, Any]:
    """Compute dependency health score for an upstream package."""
    health = get_supply_chain_engine().get_dependency_health(package_name, ecosystem=ecosystem)
    return health.model_dump(mode="json")


@router.get("/reviews")
def list_reviews(
    capability_id: str | None = Query(default=None),
    review_status: ReviewStatus | None = Query(default=None, alias="status"),
) -> list[dict[str, Any]]:
    """List catalog review triggers."""
    reviews = get_supply_chain_engine().list_reviews(
        capability_id=capability_id, review_status=review_status
    )
    return [r.model_dump(mode="json") for r in reviews]


@router.post("/reviews/{review_id}/resolve")
def resolve_review(review_id: str, request: ResolveReviewRequest) -> dict[str, Any]:
    """Resolve or dismiss an open supply-chain review trigger."""
    try:
        review = get_supply_chain_engine().resolve_review(review_id, request)
    except SupplyChainNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except SupplyChainValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return review.model_dump(mode="json")


@router.get("/summary")
def get_supply_chain_summary() -> dict[str, Any]:
    """Return aggregate supply-chain posture metrics across the capability catalog."""
    return get_supply_chain_engine().get_summary()
