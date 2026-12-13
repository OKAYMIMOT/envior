"""PR 4.4 — Workflow comparison.

Compare workflows across organizations or domains with scope and context controls.
Comparisons do not treat superficially similar labels as equivalent processes.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field

from packages.workflow.modeling import (
    TransitionKind,
    WorkflowModel,
    WorkflowState,
)


class EquivalenceStatus(StrEnum):
    """Classification of a state-level comparison between two workflows."""

    EQUIVALENT = "equivalent"
    SUPERFICIAL_LABEL_MATCH = "superficial_label_match"
    STRUCTURAL_DIVERGENCE = "structural_divergence"
    UNMATCHED = "unmatched"


class WorkflowContext(BaseModel):
    """Organizational and domain context for a workflow."""

    organization: str = Field(..., min_length=1)
    domain: str = Field(..., min_length=1)
    environment: str | None = None
    regulatory_regime: str | None = None
    scale_tier: str | None = None
    constraints: list[str] = Field(default_factory=list)


class ScopedWorkflow(BaseModel):
    """A modeled workflow paired with its execution context."""

    workflow: WorkflowModel
    context: WorkflowContext


class ComparisonScope(BaseModel):
    """Controls governing how two workflows may be compared."""

    require_same_domain: bool = False
    require_same_organization: bool = False
    required_constraints: list[str] = Field(default_factory=list)
    ignore_label_only_matches: bool = True


class StepAlignment(BaseModel):
    """Comparison outcome for a pair of states across two workflows."""

    left_state_id: str
    right_state_id: str
    left_name: str
    right_name: str
    label_similar: bool
    structurally_equivalent: bool
    equivalence_status: EquivalenceStatus
    reasons: list[str] = Field(default_factory=list)


class WorkflowComparisonResult(BaseModel):
    """Structured result of comparing two scoped workflows."""

    left_workflow_id: str
    right_workflow_id: str
    scope_compatible: bool
    context_differences: list[str] = Field(default_factory=list)
    alignments: list[StepAlignment] = Field(default_factory=list)
    superficial_matches_rejected: int = 0
    equivalent_count: int = 0
    unmatched_left_states: list[str] = Field(default_factory=list)
    unmatched_right_states: list[str] = Field(default_factory=list)
    similarity_score: float = Field(default=0.0, ge=0.0, le=1.0)


def _normalize_label(label: str) -> str:
    return " ".join(label.lower().strip().split())


def _labels_similar(left_name: str, right_name: str) -> bool:
    left_norm = _normalize_label(left_name)
    right_norm = _normalize_label(right_name)
    if left_norm == right_norm:
        return True
    left_tokens = set(left_norm.split())
    right_tokens = set(right_norm.split())
    if not left_tokens or not right_tokens:
        return False
    overlap = len(left_tokens & right_tokens)
    union = len(left_tokens | right_tokens)
    return (overlap / union) >= 0.5


def _transition_profile(
    workflow: WorkflowModel, state_id: str
) -> tuple[set[TransitionKind], set[TransitionKind]]:
    incoming = {
        t.kind for t in workflow.transitions if t.to_state == state_id
    }
    outgoing = {
        t.kind for t in workflow.transitions if t.from_state == state_id
    }
    return incoming, outgoing


def _check_structural_equivalence(
    left_wf: WorkflowModel,
    left_state: WorkflowState,
    right_wf: WorkflowModel,
    right_state: WorkflowState,
) -> tuple[bool, list[str]]:
    reasons: list[str] = []

    if left_state.kind != right_state.kind:
        reasons.append(
            f"StateKind mismatch: {left_state.kind.value} vs {right_state.kind.value}"
        )

    if left_state.is_blocking != right_state.is_blocking:
        reasons.append(
            f"Blocking mismatch: {left_state.is_blocking} vs {right_state.is_blocking}"
        )

    left_in, left_out = _transition_profile(left_wf, left_state.state_id)
    right_in, right_out = _transition_profile(right_wf, right_state.state_id)

    if left_in != right_in:
        l_in = sorted(k.value for k in left_in)
        r_in = sorted(k.value for k in right_in)
        reasons.append(f"Incoming transition kinds differ: {l_in} vs {r_in}")
    if left_out != right_out:
        l_out = sorted(k.value for k in left_out)
        r_out = sorted(k.value for k in right_out)
        reasons.append(f"Outgoing transition kinds differ: {l_out} vs {r_out}")

    if (
        left_state.owner_id is not None
        and right_state.owner_id is not None
        and left_state.owner_id != right_state.owner_id
    ):
        left_owner = next(
            (o.role for o in left_wf.owners if o.owner_id == left_state.owner_id),
            left_state.owner_id,
        )
        right_owner = next(
            (o.role for o in right_wf.owners if o.owner_id == right_state.owner_id),
            right_state.owner_id,
        )
        if _normalize_label(left_owner) != _normalize_label(right_owner):
            reasons.append(
                f"Owner role mismatch: {left_owner} vs {right_owner}"
            )

    return len(reasons) == 0, reasons


def _evaluate_context(
    left_ctx: WorkflowContext,
    right_ctx: WorkflowContext,
    scope: ComparisonScope,
) -> tuple[bool, list[str]]:
    differences: list[str] = []
    compatible = True

    if left_ctx.organization != right_ctx.organization:
        differences.append(
            f"organization: {left_ctx.organization} vs {right_ctx.organization}"
        )
        if scope.require_same_organization:
            compatible = False

    if left_ctx.domain != right_ctx.domain:
        differences.append(f"domain: {left_ctx.domain} vs {right_ctx.domain}")
        if scope.require_same_domain:
            compatible = False

    if left_ctx.environment != right_ctx.environment:
        differences.append(
            f"environment: {left_ctx.environment} vs {right_ctx.environment}"
        )

    if left_ctx.regulatory_regime != right_ctx.regulatory_regime:
        differences.append(
            f"regulatory_regime: {left_ctx.regulatory_regime} vs {right_ctx.regulatory_regime}"
        )

    if left_ctx.scale_tier != right_ctx.scale_tier:
        differences.append(
            f"scale_tier: {left_ctx.scale_tier} vs {right_ctx.scale_tier}"
        )

    left_constraints = set(left_ctx.constraints)
    right_constraints = set(right_ctx.constraints)
    if left_constraints != right_constraints:
        differences.append(
            f"constraints: {sorted(left_constraints)} vs {sorted(right_constraints)}"
        )

    for req in scope.required_constraints:
        if req not in left_constraints or req not in right_constraints:
            compatible = False
            differences.append(f"missing_required_constraint: {req}")

    return compatible, differences


def compare_workflows(
    left: ScopedWorkflow,
    right: ScopedWorkflow,
    scope: ComparisonScope | None = None,
) -> WorkflowComparisonResult:
    """Compare two scoped workflows with structural and context controls."""
    active_scope = scope or ComparisonScope()
    scope_compatible, context_differences = _evaluate_context(
        left.context, right.context, active_scope
    )

    alignments: list[StepAlignment] = []
    matched_left: set[str] = set()
    matched_right: set[str] = set()
    superficial_rejected = 0
    equivalent_count = 0

    for l_state in left.workflow.states:
        for r_state in right.workflow.states:
            if r_state.state_id in matched_right:
                continue
            label_sim = _labels_similar(l_state.name, r_state.name)
            if not label_sim:
                continue

            struct_eq, reasons = _check_structural_equivalence(
                left.workflow, l_state, right.workflow, r_state
            )

            if struct_eq:
                status = EquivalenceStatus.EQUIVALENT
                equivalent_count += 1
                matched_left.add(l_state.state_id)
                matched_right.add(r_state.state_id)
            else:
                status = EquivalenceStatus.SUPERFICIAL_LABEL_MATCH
                if active_scope.ignore_label_only_matches:
                    superficial_rejected += 1
                matched_left.add(l_state.state_id)
                matched_right.add(r_state.state_id)

            alignments.append(
                StepAlignment(
                    left_state_id=l_state.state_id,
                    right_state_id=r_state.state_id,
                    left_name=l_state.name,
                    right_name=r_state.name,
                    label_similar=label_sim,
                    structurally_equivalent=struct_eq,
                    equivalence_status=status,
                    reasons=reasons,
                )
            )
            break

    unmatched_left = [
        s.state_id for s in left.workflow.states if s.state_id not in matched_left
    ]
    unmatched_right = [
        s.state_id for s in right.workflow.states if s.state_id not in matched_right
    ]

    total_states = max(len(left.workflow.states), len(right.workflow.states), 1)
    similarity_score = round(equivalent_count / total_states, 4)

    return WorkflowComparisonResult(
        left_workflow_id=left.workflow.workflow_id,
        right_workflow_id=right.workflow.workflow_id,
        scope_compatible=scope_compatible,
        context_differences=context_differences,
        alignments=alignments,
        superficial_matches_rejected=superficial_rejected,
        equivalent_count=equivalent_count,
        unmatched_left_states=unmatched_left,
        unmatched_right_states=unmatched_right,
        similarity_score=similarity_score,
    )
