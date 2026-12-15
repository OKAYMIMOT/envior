"""FastAPI Control Plane API routes for P9-01 Runtime Isolation & Adversarial Hardening."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status

from packages.common_models.runtime_isolation import (
    L3_VERIFIED_CAPABILITIES,
    AgentEscalationCheckRequest,
    ContentScanRequest,
    CrossProjectAccessRequest,
    EgressCheckRequest,
    HardeningAssessmentRequest,
    HardeningDomain,
)
from workers.security.runtime_isolation_hardening import (
    AdversarialContentGuard,
    EgressController,
    RuntimeIsolationRegistry,
    TenantAndAgentIsolationGuard,
)

router = APIRouter(
    prefix="/api/v1/security/runtime-isolation",
    tags=["runtime-isolation"],
)

_REGISTRY = RuntimeIsolationRegistry()


def get_runtime_isolation_registry() -> RuntimeIsolationRegistry:
    """Return the active in-process RuntimeIsolationRegistry."""
    return _REGISTRY


def reset_runtime_isolation_registry() -> None:
    """Reset the in-process RuntimeIsolationRegistry (used in tests)."""
    global _REGISTRY
    _REGISTRY = RuntimeIsolationRegistry()


@router.get("/capabilities/l3")
def list_l3_capabilities() -> dict[str, dict[str, str]]:
    """List L3-verified ENVIOR capabilities reused by P9-01."""
    return L3_VERIFIED_CAPABILITIES


@router.get("/domains")
def list_hardening_domains() -> list[str]:
    """List all nine P9-01 runtime isolation and adversarial hardening domains."""
    return [domain.value for domain in HardeningDomain]


@router.post("/egress/check")
def check_network_egress(request: EgressCheckRequest) -> dict[str, Any]:
    """Evaluate an outbound network destination against an enforced EgressPolicy."""
    decision = EgressController(request.policy).evaluate(request.host, request.port)
    return decision.model_dump(mode="json")


@router.post("/content/scan")
def scan_untrusted_content(request: ContentScanRequest) -> dict[str, Any]:
    """Scan repository instructions or tool output for prompt injection and hostile directives."""
    guard = AdversarialContentGuard()
    if request.surface == "repo_instructions":
        result = guard.scan_repo_instructions(request.content, source=request.source)
    else:
        result = guard.scan_tool_output(request.content, source=request.source)
    return result.model_dump(mode="json")


@router.post("/access/check-cross-project")
def check_cross_project_access(request: CrossProjectAccessRequest) -> dict[str, Any]:
    """Evaluate cross-project isolation for an actor and target project."""
    decision = TenantAndAgentIsolationGuard().check_cross_project_access(
        actor_id=request.actor_id,
        actor_role=request.actor_role,
        actor_project_id=request.actor_project_id,
        target_project_id=request.target_project_id,
        resource_type=request.resource_type,
    )
    return decision.model_dump(mode="json")


@router.post("/access/check-agent-escalation")
def check_agent_escalation(request: AgentEscalationCheckRequest) -> dict[str, Any]:
    """Evaluate an agent action for RBAC escalation, role spoofing, or self-certification."""
    decision = TenantAndAgentIsolationGuard().check_agent_permission(
        agent_id=request.agent_id,
        agent_role=request.agent_role,
        requested_permission=request.requested_permission,
        is_project_member=request.is_project_member,
        claimed_role_header=request.claimed_role_header,
        self_certifying=request.self_certifying,
    )
    return decision.model_dump(mode="json")


@router.post("/assessments", status_code=status.HTTP_201_CREATED)
def run_isolation_assessment(request: HardeningAssessmentRequest) -> dict[str, Any]:
    """Run active runtime isolation & adversarial hardening probes and store the report."""
    assessment = get_runtime_isolation_registry().run_and_store(request)
    return assessment.model_dump(mode="json")


@router.get("/assessments")
def list_isolation_assessments() -> list[dict[str, Any]]:
    """List stored P9-01 runtime isolation assessments."""
    return get_runtime_isolation_registry().list_all()


@router.get("/assessments/{assessment_id}")
def get_isolation_assessment(assessment_id: str) -> dict[str, Any]:
    """Retrieve a full P9-01 runtime isolation assessment by ID."""
    assessment = get_runtime_isolation_registry().get(assessment_id)
    if assessment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Runtime isolation assessment '{assessment_id}' not found.",
        )
    return assessment.model_dump(mode="json")
