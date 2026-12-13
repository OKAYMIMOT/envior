"""Architecture selection for Software Foundry (PR 12.3).

Evaluates architecture alternatives against requirements and policy, records
selection rationale, and enforces human approval where policy requires it.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field

_RISK_SCORE_BONUS = {
    "low": 3.0,
    "medium": 2.0,
    "high": 1.0,
    "critical": 0.0,
}

_COST_SCORE_BONUS = {
    "low": 2.0,
    "medium": 1.0,
    "high": 0.0,
}


class ArchitectureAlternative(BaseModel):
    """Candidate architecture option to evaluate."""

    alternative_id: str
    name: str
    description: str = ""
    capabilities: list[str] = Field(default_factory=list)
    satisfies_requirements: list[str] = Field(default_factory=list)
    estimated_cost_tier: str = "medium"
    risk_level: str = "low"
    policy_flags: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class SelectionPolicy(BaseModel):
    """Policy governing eligibility and human-approval gates."""

    require_approval_for_risk_levels: list[str] = Field(
        default_factory=lambda: ["high", "critical"]
    )
    require_approval_for_flags: list[str] = Field(
        default_factory=lambda: [
            "billable_cloud",
            "security_boundary_change",
            "destructive_migration",
        ]
    )
    require_approval_for_cost_tiers: list[str] = Field(default_factory=lambda: ["high"])
    min_requirement_coverage: float = 1.0
    blocked_capabilities: list[str] = Field(default_factory=list)


class AlternativeEvaluation(BaseModel):
    """Evaluation outcome for a single architecture alternative."""

    alternative_id: str
    name: str
    eligible: bool
    requirement_coverage: float
    missing_requirements: list[str] = Field(default_factory=list)
    policy_violations: list[str] = Field(default_factory=list)
    approval_reasons: list[str] = Field(default_factory=list)
    score: float
    rationale: str


class ArchitectureSelectionResult(BaseModel):
    """Recorded architecture selection decision and rationale."""

    selected_alternative_id: str | None = None
    selected_name: str | None = None
    rationale: str
    requires_human_approval: bool
    approval_reasons: list[str] = Field(default_factory=list)
    approval_status: str
    evaluations: list[AlternativeEvaluation] = Field(default_factory=list)
    recorded_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


def _evaluate_alternative(
    alt: ArchitectureAlternative,
    requirements: list[str],
    policy: SelectionPolicy,
) -> AlternativeEvaluation:
    req_set = set(requirements)
    satisfied = set(alt.satisfies_requirements)
    missing = sorted(req_set - satisfied)
    coverage = 1.0 if not req_set else (len(req_set) - len(missing)) / len(req_set)

    violations: list[str] = []
    if coverage < policy.min_requirement_coverage:
        violations.append(
            f"requirement coverage {coverage:.2f} below minimum {policy.min_requirement_coverage:.2f}"
        )

    blocked = sorted(set(alt.capabilities) & set(policy.blocked_capabilities))
    if blocked:
        violations.append(f"uses blocked capabilities: {', '.join(blocked)}")

    approval_reasons: list[str] = []
    if alt.risk_level in policy.require_approval_for_risk_levels:
        approval_reasons.append(f"risk_level={alt.risk_level}")
    if alt.estimated_cost_tier in policy.require_approval_for_cost_tiers:
        approval_reasons.append(f"cost_tier={alt.estimated_cost_tier}")
    matched_flags = sorted(set(alt.policy_flags) & set(policy.require_approval_for_flags))
    for flag in matched_flags:
        approval_reasons.append(f"policy_flag={flag}")

    eligible = len(violations) == 0
    score = (
        coverage * 100.0
        + len(alt.capabilities) * 1.5
        + _RISK_SCORE_BONUS.get(alt.risk_level, 0.0)
        + _COST_SCORE_BONUS.get(alt.estimated_cost_tier, 0.0)
        - len(approval_reasons) * 0.5
    )
    if not eligible:
        score = -1.0

    rationale_parts = [
        f"coverage={coverage:.0%}",
        f"capabilities={len(alt.capabilities)}",
        f"risk={alt.risk_level}",
        f"cost={alt.estimated_cost_tier}",
    ]
    if violations:
        rationale_parts.append(f"violations=[{'; '.join(violations)}]")
    if approval_reasons:
        rationale_parts.append(f"approval_triggers=[{', '.join(approval_reasons)}]")

    return AlternativeEvaluation(
        alternative_id=alt.alternative_id,
        name=alt.name,
        eligible=eligible,
        requirement_coverage=coverage,
        missing_requirements=missing,
        policy_violations=violations,
        approval_reasons=approval_reasons,
        score=round(score, 3),
        rationale="; ".join(rationale_parts),
    )


def select_architecture(
    requirements: list[str],
    alternatives: list[ArchitectureAlternative],
    policy: SelectionPolicy | None = None,
    human_approved: bool | None = None,
) -> ArchitectureSelectionResult:
    """Evaluate architecture alternatives against requirements and policy."""
    active_policy = policy or SelectionPolicy()
    evaluations = [
        _evaluate_alternative(alt, requirements, active_policy)
        for alt in alternatives
    ]

    eligible_evals = [ev for ev in evaluations if ev.eligible]
    if not eligible_evals:
        return ArchitectureSelectionResult(
            selected_alternative_id=None,
            selected_name=None,
            rationale="No eligible architecture alternative satisfied requirements and policy.",
            requires_human_approval=False,
            approval_reasons=[],
            approval_status="no_eligible_alternative",
            evaluations=evaluations,
        )

    best = max(eligible_evals, key=lambda ev: (ev.score, ev.alternative_id))
    requires_approval = len(best.approval_reasons) > 0

    if not requires_approval:
        approval_status = "not_required"
    elif human_approved is True:
        approval_status = "approved"
    elif human_approved is False:
        approval_status = "rejected"
    else:
        approval_status = "pending_approval"

    rationale = (
        f"Selected '{best.name}' ({best.alternative_id}) with score {best.score}: "
        f"{best.rationale}."
    )
    if requires_approval:
        rationale += (
            f" Human approval required ({approval_status}) due to: "
            f"{', '.join(best.approval_reasons)}."
        )

    return ArchitectureSelectionResult(
        selected_alternative_id=best.alternative_id,
        selected_name=best.name,
        rationale=rationale,
        requires_human_approval=requires_approval,
        approval_reasons=best.approval_reasons,
        approval_status=approval_status,
        evaluations=evaluations,
    )
