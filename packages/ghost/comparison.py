"""Intended-vs-observed workflow comparison for GHOST (Project 8 — PR 8.5).

Compares documented (intended) workflows against reconstructed (observed)
process traces, making deviations and inference-driven uncertainty explicit.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field

from packages.ghost.reconstruction import (
    ReconstructedInstance,
    ReconstructedProcess,
    ReconstructedStep,
    StepOrigin,
)


class DeviationType(StrEnum):
    """Classification of a deviation between intended and observed workflows."""

    SKIPPED_STEP = "skipped_step"
    UNEXPECTED_STEP = "unexpected_step"
    OUT_OF_ORDER = "out_of_order"
    ROLE_MISMATCH = "role_mismatch"


class IntendedWorkflowStep(BaseModel):
    """A documented step in an intended workflow."""

    state: str = Field(..., min_length=1)
    expected_role: str | None = None
    required: bool = True


class IntendedWorkflow(BaseModel):
    """Documented (intended) workflow specification."""

    workflow_name: str = Field(..., min_length=1)
    expected_path: tuple[str, ...] = Field(..., min_length=1)
    allowed_transitions: list[tuple[str, str]] = Field(default_factory=list)
    steps: list[IntendedWorkflowStep] = Field(default_factory=list)


class WorkflowDeviation(BaseModel):
    """A single explicit deviation with uncertainty metadata."""

    process_instance_id: str = Field(..., min_length=1)
    deviation_type: DeviationType
    state: str | None = None
    from_state: str | None = None
    to_state: str | None = None
    expected: str | None = None
    observed: str | None = None
    has_inferred_evidence: bool = False
    uncertainty_reason: str | None = None
    description: str = Field(..., min_length=1)


class InstanceComparison(BaseModel):
    """Comparison result for a single process instance."""

    instance_id: str = Field(..., min_length=1)
    workflow_name: str = Field(..., min_length=1)
    conforms: bool
    deviations: list[WorkflowDeviation] = Field(default_factory=list)
    inferred_step_count: int = Field(default=0, ge=0)
    observed_step_count: int = Field(default=0, ge=0)
    uncertainty_ratio: float = Field(default=0.0, ge=0.0, le=1.0)


class WorkflowComparisonReport(BaseModel):
    """Aggregated intended-vs-observed comparison report."""

    workflow_name: str = Field(..., min_length=1)
    intended_path: tuple[str, ...]
    total_instances: int = Field(default=0, ge=0)
    conforming_instances: int = Field(default=0, ge=0)
    non_conforming_instances: int = Field(default=0, ge=0)
    conformance_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    deviations: list[WorkflowDeviation] = Field(default_factory=list)
    instance_comparisons: list[InstanceComparison] = Field(default_factory=list)
    uncertain_deviations_count: int = Field(default=0, ge=0)
    overall_uncertainty_ratio: float = Field(default=0.0, ge=0.0, le=1.0)


def _build_allowed_transitions(intended: IntendedWorkflow) -> set[tuple[str, str]]:
    """Build the set of valid state transitions from the intended workflow."""
    transitions: set[tuple[str, str]] = set()
    for idx in range(len(intended.expected_path) - 1):
        transitions.add((intended.expected_path[idx], intended.expected_path[idx + 1]))
    transitions.update(intended.allowed_transitions)
    return transitions


def _compare_instance(
    intended: IntendedWorkflow,
    instance: ReconstructedInstance,
    allowed_transitions: set[tuple[str, str]],
    intended_states: set[str],
    required_states: list[str],
    expected_roles: dict[str, str],
) -> InstanceComparison:
    """Compare a single reconstructed instance against the intended workflow."""
    deviations: list[WorkflowDeviation] = []
    observed_states = set(instance.state_path)

    for req_state in required_states:
        if req_state not in observed_states:
            deviations.append(
                WorkflowDeviation(
                    process_instance_id=instance.instance_id,
                    deviation_type=DeviationType.SKIPPED_STEP,
                    state=req_state,
                    expected=req_state,
                    observed=None,
                    has_inferred_evidence=False,
                    description=f"Required state '{req_state}' was not observed.",
                )
            )

    step_by_index: dict[int, ReconstructedStep] = {s.step_index: s for s in instance.steps}
    for step in instance.steps:
        is_inferred = step.origin == StepOrigin.INFERRED
        if step.state_to not in intended_states:
            deviations.append(
                WorkflowDeviation(
                    process_instance_id=instance.instance_id,
                    deviation_type=DeviationType.UNEXPECTED_STEP,
                    state=step.state_to,
                    expected=None,
                    observed=step.state_to,
                    has_inferred_evidence=is_inferred,
                    uncertainty_reason=step.inference_reason if is_inferred else None,
                    description=f"Unexpected state '{step.state_to}' observed.",
                )
            )
        expected_role = expected_roles.get(step.state_to)
        if expected_role is not None and step.actor_role != expected_role:
            deviations.append(
                WorkflowDeviation(
                    process_instance_id=instance.instance_id,
                    deviation_type=DeviationType.ROLE_MISMATCH,
                    state=step.state_to,
                    expected=expected_role,
                    observed=step.actor_role,
                    has_inferred_evidence=is_inferred,
                    uncertainty_reason=step.inference_reason if is_inferred else None,
                    description=(
                        f"State '{step.state_to}' executed by '{step.actor_role}' "
                        f"instead of '{expected_role}'."
                    ),
                )
            )

    for idx in range(len(instance.state_path) - 1):
        s_from = instance.state_path[idx]
        s_to = instance.state_path[idx + 1]
        if (s_from, s_to) not in allowed_transitions:
            s1 = step_by_index.get(idx)
            s2 = step_by_index.get(idx + 1)
            inferred = (s1 is not None and s1.origin == StepOrigin.INFERRED) or (
                s2 is not None and s2.origin == StepOrigin.INFERRED
            )
            reason = None
            if inferred:
                reasons = [
                    r
                    for r in (
                        s1.inference_reason if s1 else None,
                        s2.inference_reason if s2 else None,
                    )
                    if r
                ]
                reason = "; ".join(reasons) if reasons else "involves inferred step"
            deviations.append(
                WorkflowDeviation(
                    process_instance_id=instance.instance_id,
                    deviation_type=DeviationType.OUT_OF_ORDER,
                    from_state=s_from,
                    to_state=s_to,
                    expected=f"valid transition from '{s_from}'",
                    observed=f"{s_from} -> {s_to}",
                    has_inferred_evidence=inferred,
                    uncertainty_reason=reason,
                    description=f"Transition '{s_from} -> {s_to}' is not in intended workflow.",
                )
            )

    inferred_count = sum(1 for s in instance.steps if s.origin == StepOrigin.INFERRED)
    observed_count = sum(1 for s in instance.steps if s.origin == StepOrigin.OBSERVED)
    total_steps = len(instance.steps)
    uncertainty_ratio = (inferred_count / total_steps) if total_steps > 0 else 0.0

    return InstanceComparison(
        instance_id=instance.instance_id,
        workflow_name=instance.workflow_name,
        conforms=len(deviations) == 0,
        deviations=deviations,
        inferred_step_count=inferred_count,
        observed_step_count=observed_count,
        uncertainty_ratio=uncertainty_ratio,
    )


def compare_intended_vs_observed(
    intended: IntendedWorkflow,
    observed: ReconstructedProcess,
) -> WorkflowComparisonReport:
    """Compare an intended workflow specification against a reconstructed process."""
    allowed_transitions = _build_allowed_transitions(intended)
    intended_states = set(intended.expected_path) | {s.state for s in intended.steps}
    required_states = (
        [s.state for s in intended.steps if s.required]
        if intended.steps
        else list(intended.expected_path)
    )
    expected_roles = {
        s.state: s.expected_role for s in intended.steps if s.expected_role is not None
    }

    instance_comparisons = [
        _compare_instance(
            intended=intended,
            instance=inst,
            allowed_transitions=allowed_transitions,
            intended_states=intended_states,
            required_states=required_states,
            expected_roles=expected_roles,
        )
        for inst in observed.instances
    ]

    all_deviations = [d for ic in instance_comparisons for d in ic.deviations]
    total_instances = len(instance_comparisons)
    conforming = sum(1 for ic in instance_comparisons if ic.conforms)
    non_conforming = total_instances - conforming
    conformance_rate = (conforming / total_instances) if total_instances > 0 else 0.0

    total_inferred = sum(ic.inferred_step_count for ic in instance_comparisons)
    total_observed = sum(ic.observed_step_count for ic in instance_comparisons)
    total_steps = total_inferred + total_observed
    overall_uncertainty = (total_inferred / total_steps) if total_steps > 0 else 0.0
    uncertain_deviations = sum(1 for d in all_deviations if d.has_inferred_evidence)

    return WorkflowComparisonReport(
        workflow_name=intended.workflow_name,
        intended_path=intended.expected_path,
        total_instances=total_instances,
        conforming_instances=conforming,
        non_conforming_instances=non_conforming,
        conformance_rate=conformance_rate,
        deviations=all_deviations,
        instance_comparisons=instance_comparisons,
        uncertain_deviations_count=uncertain_deviations,
        overall_uncertainty_ratio=overall_uncertainty,
    )
