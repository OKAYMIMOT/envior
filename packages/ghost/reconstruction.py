"""Process reconstruction for GHOST (Project 8 — PR 8.3).

Infers process paths, variants, waiting times, and handoffs from a
``WorkflowEventLog`` while explicitly distinguishing observed events from
inferred steps.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from packages.ghost.event_model import ProcessInstance, WorkflowEvent, WorkflowEventLog


class StepOrigin(StrEnum):
    """Whether a reconstructed step came from an observed event or inference."""

    OBSERVED = "observed"
    INFERRED = "inferred"


class ReconstructedStep(BaseModel):
    """A single step in a reconstructed process instance."""

    step_index: int = Field(..., ge=0)
    event_id: str | None = None
    event_type: str = Field(..., min_length=1)
    state_from: str | None = None
    state_to: str = Field(..., min_length=1)
    actor_role: str = Field(..., min_length=1)
    timestamp: datetime | None = None
    origin: StepOrigin
    waiting_seconds: float = Field(default=0.0, ge=0.0)
    inference_reason: str | None = None


class Handoff(BaseModel):
    """A role-to-role handoff between consecutive events in an instance."""

    process_instance_id: str = Field(..., min_length=1)
    from_role: str = Field(..., min_length=1)
    to_role: str = Field(..., min_length=1)
    at_state: str = Field(..., min_length=1)
    waiting_seconds: float = Field(default=0.0, ge=0.0)
    origin: StepOrigin


class ProcessVariant(BaseModel):
    """A distinct end-to-end state path observed across process instances."""

    variant_id: str = Field(..., min_length=1)
    path: tuple[str, ...]
    instance_ids: list[str] = Field(default_factory=list)
    frequency: int = Field(..., ge=1)
    avg_duration_seconds: float = Field(default=0.0, ge=0.0)


class ProcessPathEdge(BaseModel):
    """An aggregated transition edge between two states."""

    state_from: str = Field(..., min_length=1)
    state_to: str = Field(..., min_length=1)
    count: int = Field(..., ge=1)
    observed_count: int = Field(default=0, ge=0)
    inferred_count: int = Field(default=0, ge=0)
    avg_waiting_seconds: float = Field(default=0.0, ge=0.0)


class ReconstructedInstance(BaseModel):
    """Reconstructed trace for a single process instance."""

    instance_id: str = Field(..., min_length=1)
    workflow_name: str = Field(..., min_length=1)
    steps: list[ReconstructedStep] = Field(default_factory=list)
    handoffs: list[Handoff] = Field(default_factory=list)
    state_path: tuple[str, ...] = ()
    total_duration_seconds: float = Field(default=0.0, ge=0.0)
    observed_step_count: int = Field(default=0, ge=0)
    inferred_step_count: int = Field(default=0, ge=0)


class ReconstructedProcess(BaseModel):
    """Full process reconstruction across all instances in an event log."""

    log_id: str = Field(..., min_length=1)
    instances: list[ReconstructedInstance] = Field(default_factory=list)
    variants: list[ProcessVariant] = Field(default_factory=list)
    edges: list[ProcessPathEdge] = Field(default_factory=list)
    handoff_counts: dict[str, int] = Field(default_factory=dict)
    total_observed_steps: int = Field(default=0, ge=0)
    total_inferred_steps: int = Field(default=0, ge=0)
    avg_waiting_seconds: float = Field(default=0.0, ge=0.0)


def _reconstruct_instance(
    instance_id: str,
    workflow_name: str,
    ordered_events: list[WorkflowEvent],
) -> ReconstructedInstance:
    steps: list[ReconstructedStep] = []
    handoffs: list[Handoff] = []
    prev_event: WorkflowEvent | None = None

    for event in ordered_events:
        if (
            prev_event is not None
            and event.state_from is not None
            and prev_event.state_to != event.state_from
        ):
            steps.append(
                ReconstructedStep(
                    step_index=len(steps),
                    event_id=None,
                    event_type="inferred_transition",
                    state_from=prev_event.state_to,
                    state_to=event.state_from,
                    actor_role="inferred",
                    timestamp=None,
                    origin=StepOrigin.INFERRED,
                    waiting_seconds=0.0,
                    inference_reason="state_gap_bridge",
                )
            )

        waiting_seconds = (
            max(0.0, (event.timestamp - prev_event.timestamp).total_seconds())
            if prev_event is not None
            else 0.0
        )
        origin = StepOrigin.OBSERVED if event.observed else StepOrigin.INFERRED
        inference_reason = None if event.observed else "non_observed_event"

        steps.append(
            ReconstructedStep(
                step_index=len(steps),
                event_id=event.event_id,
                event_type=event.event_type,
                state_from=event.state_from,
                state_to=event.state_to,
                actor_role=event.actor_role,
                timestamp=event.timestamp,
                origin=origin,
                waiting_seconds=waiting_seconds,
                inference_reason=inference_reason,
            )
        )

        if prev_event is not None and prev_event.actor_role != event.actor_role:
            handoff_origin = (
                StepOrigin.OBSERVED
                if (prev_event.observed and event.observed)
                else StepOrigin.INFERRED
            )
            handoffs.append(
                Handoff(
                    process_instance_id=instance_id,
                    from_role=prev_event.actor_role,
                    to_role=event.actor_role,
                    at_state=event.state_from or prev_event.state_to,
                    waiting_seconds=waiting_seconds,
                    origin=handoff_origin,
                )
            )

        prev_event = event

    state_list: list[str] = []
    if steps:
        if steps[0].state_from is not None:
            state_list.append(steps[0].state_from)
        for step in steps:
            state_list.append(step.state_to)

    total_duration = (
        max(0.0, (ordered_events[-1].timestamp - ordered_events[0].timestamp).total_seconds())
        if len(ordered_events) >= 2
        else 0.0
    )
    observed_count = sum(1 for s in steps if s.origin == StepOrigin.OBSERVED)
    inferred_count = sum(1 for s in steps if s.origin == StepOrigin.INFERRED)

    return ReconstructedInstance(
        instance_id=instance_id,
        workflow_name=workflow_name,
        steps=steps,
        handoffs=handoffs,
        state_path=tuple(state_list),
        total_duration_seconds=total_duration,
        observed_step_count=observed_count,
        inferred_step_count=inferred_count,
    )


def reconstruct_process(event_log: WorkflowEventLog) -> ReconstructedProcess:
    """Reconstruct process paths, variants, waiting times, and handoffs."""
    instance_meta: dict[str, ProcessInstance] = {
        inst.instance_id: inst for inst in event_log.process_instances
    }
    ordered_ids: list[str] = [inst.instance_id for inst in event_log.process_instances]
    for event in event_log.events:
        if event.process_instance_id not in instance_meta:
            ordered_ids.append(event.process_instance_id)
            instance_meta[event.process_instance_id] = ProcessInstance(
                instance_id=event.process_instance_id,
                workflow_name="unknown",
            )

    reconstructed_instances: list[ReconstructedInstance] = []
    variant_groups: dict[tuple[str, ...], list[ReconstructedInstance]] = defaultdict(list)
    edge_steps: dict[tuple[str, str], list[ReconstructedStep]] = defaultdict(list)
    handoff_counts: dict[str, int] = defaultdict(int)
    all_waiting: list[float] = []

    for instance_id in ordered_ids:
        ordered_events = event_log.events_for_instance(instance_id)
        inst = _reconstruct_instance(
            instance_id=instance_id,
            workflow_name=instance_meta[instance_id].workflow_name,
            ordered_events=ordered_events,
        )
        reconstructed_instances.append(inst)
        if inst.state_path:
            variant_groups[inst.state_path].append(inst)
        for step in inst.steps:
            if step.state_from is not None:
                edge_steps[(step.state_from, step.state_to)].append(step)
            if step.step_index > 0:
                all_waiting.append(step.waiting_seconds)
        for handoff in inst.handoffs:
            key = f"{handoff.from_role} -> {handoff.to_role}"
            handoff_counts[key] += 1

    sorted_variants = sorted(
        variant_groups.items(),
        key=lambda item: (-len(item[1]), item[0]),
    )
    variants = [
        ProcessVariant(
            variant_id=f"variant_{idx}",
            path=path,
            instance_ids=[inst.instance_id for inst in group],
            frequency=len(group),
            avg_duration_seconds=sum(inst.total_duration_seconds for inst in group) / len(group),
        )
        for idx, (path, group) in enumerate(sorted_variants, start=1)
    ]

    edges = [
        ProcessPathEdge(
            state_from=state_from,
            state_to=state_to,
            count=len(steps),
            observed_count=sum(1 for s in steps if s.origin == StepOrigin.OBSERVED),
            inferred_count=sum(1 for s in steps if s.origin == StepOrigin.INFERRED),
            avg_waiting_seconds=sum(s.waiting_seconds for s in steps) / len(steps),
        )
        for (state_from, state_to), steps in sorted(edge_steps.items())
    ]

    total_observed = sum(inst.observed_step_count for inst in reconstructed_instances)
    total_inferred = sum(inst.inferred_step_count for inst in reconstructed_instances)
    avg_waiting = sum(all_waiting) / len(all_waiting) if all_waiting else 0.0

    return ReconstructedProcess(
        log_id=event_log.log_id,
        instances=reconstructed_instances,
        variants=variants,
        edges=edges,
        handoff_counts=dict(sorted(handoff_counts.items())),
        total_observed_steps=total_observed,
        total_inferred_steps=total_inferred,
        avg_waiting_seconds=avg_waiting,
    )
