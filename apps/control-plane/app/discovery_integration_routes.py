"""FastAPI Control Plane API routes for P5-05 Discovery-to-ENVIOR Integration Contract."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Response, status

from packages.common_models.discovery_envior_integration import (
    CatalogProposalValidationRequest,
    CatalogWriteProposal,
    DiscoveryHandoffSubmission,
    IntegrationFailureRecord,
    IntegrationMode,
)
from workers.intelligence.discovery_envior_integration import (
    L3_VERIFIED_CAPABILITIES,
    EnviorIntegrationGateway,
    IntegrationContractError,
)

router = APIRouter(
    prefix="/api/v1/discovery/integration",
    tags=["discovery-envior-integration"],
)

_GATEWAY = EnviorIntegrationGateway(mode=IntegrationMode.LIVE)


def get_integration_gateway() -> EnviorIntegrationGateway:
    """Return the active in-process EnviorIntegrationGateway."""
    return _GATEWAY


def reset_integration_gateway(
    gateway: EnviorIntegrationGateway | None = None,
) -> None:
    """Reset the in-process EnviorIntegrationGateway (used in tests)."""
    global _GATEWAY
    _GATEWAY = gateway or EnviorIntegrationGateway(mode=IntegrationMode.LIVE)


def _raise_http(exc: IntegrationContractError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_code,
        detail={
            "error_code": exc.error_code,
            "message": str(exc),
            "retryable": exc.retryable,
        },
    )


@router.get("/health")
def integration_health(response: Response) -> dict[str, Any]:
    """Return explicit live/simulated/disconnected integration health status."""
    health = get_integration_gateway().health_status()
    response.headers["X-Integration-Mode"] = health.mode.value
    return health.model_dump(mode="json")


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P5-05."""
    return L3_VERIFIED_CAPABILITIES


@router.post("/handoffs", status_code=status.HTTP_201_CREATED)
def submit_handoff(
    payload: DiscoveryHandoffSubmission,
    response: Response,
) -> dict[str, Any]:
    """Accept a versioned Discovery ProjectRequirementEvidencePackage handoff."""
    try:
        receipt = get_integration_gateway().accept_handoff(payload)
    except IntegrationContractError as exc:
        raise _raise_http(exc) from exc
    if receipt.replayed:
        response.status_code = status.HTTP_200_OK
    response.headers["X-Trace-Id"] = receipt.trace.trace_id
    response.headers["X-Correlation-Id"] = receipt.trace.correlation_id
    response.headers["X-Integration-Mode"] = receipt.integration_mode.value
    return receipt.model_dump(mode="json")


@router.get("/handoffs/{handoff_id}")
def get_handoff(handoff_id: str) -> dict[str, Any]:
    """Retrieve a handoff receipt and its compiled ENVIOR ProjectContract."""
    found = get_integration_gateway().get_handoff(handoff_id)
    if found is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error_code": "handoff_not_found",
                "message": f"Handoff {handoff_id!r} not found.",
                "retryable": False,
            },
        )
    receipt, contract = found
    return {
        "receipt": receipt.model_dump(mode="json"),
        "project_contract": contract.model_dump(mode="json"),
    }


@router.post("/catalog-proposals", status_code=status.HTTP_202_ACCEPTED)
def submit_catalog_proposal(
    payload: CatalogWriteProposal,
    response: Response,
) -> dict[str, Any]:
    """Stage a Discovery catalog proposal into quarantine; rejects direct verified writes."""
    try:
        decision = get_integration_gateway().submit_catalog_proposal(payload)
    except IntegrationContractError as exc:
        raise _raise_http(exc) from exc
    response.headers["X-Trace-Id"] = decision.trace.trace_id
    response.headers["X-Correlation-Id"] = decision.trace.correlation_id
    response.headers["X-Integration-Mode"] = decision.integration_mode.value
    return decision.model_dump(mode="json")


@router.post("/catalog-proposals/{proposal_id}/validate")
def validate_catalog_proposal(
    proposal_id: str,
    payload: CatalogProposalValidationRequest,
    response: Response,
) -> dict[str, Any]:
    """Independent validation gate to approve or reject a staged catalog proposal."""
    try:
        decision = get_integration_gateway().validate_catalog_proposal(proposal_id, payload)
    except IntegrationContractError as exc:
        raise _raise_http(exc) from exc
    response.headers["X-Trace-Id"] = decision.trace.trace_id
    response.headers["X-Correlation-Id"] = decision.trace.correlation_id
    response.headers["X-Integration-Mode"] = decision.integration_mode.value
    return decision.model_dump(mode="json")


@router.get("/traces/{trace_id}")
def get_trace_timeline(trace_id: str) -> dict[str, Any]:
    """Return correlated handoffs, catalog decisions, events, and failures for trace_id."""
    return get_integration_gateway().get_trace_timeline(trace_id)


@router.get("/events")
def list_events(trace_id: str | None = Query(default=None)) -> list[dict[str, Any]]:
    """List versioned cross-system integration events."""
    return [
        e.model_dump(mode="json") for e in get_integration_gateway().list_events(trace_id=trace_id)
    ]


@router.post("/failures", status_code=status.HTTP_201_CREATED)
def record_failure(payload: IntegrationFailureRecord) -> dict[str, Any]:
    """Record a client-side dead-lettered or failed integration delivery."""
    recorded = get_integration_gateway().record_failure(payload)
    return recorded.model_dump(mode="json")


@router.get("/failures")
def list_failures(trace_id: str | None = Query(default=None)) -> list[dict[str, Any]]:
    """List recorded integration failure / dead-letter records."""
    return [
        f.model_dump(mode="json")
        for f in get_integration_gateway().list_failures(trace_id=trace_id)
    ]
