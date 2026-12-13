"""Bottleneck and rework analysis for GHOST (Project 8 — PR 8.4).

Analyzes a ``ReconstructedProcess`` to identify waiting-time bottlenecks
(by stage/state and by role-to-role handoff) as well as rework loops
(revisited states within process instances).
"""

from __future__ import annotations

from collections import defaultdict

from pydantic import BaseModel, Field

from packages.ghost.reconstruction import ReconstructedInstance, ReconstructedProcess


class StageBottleneck(BaseModel):
    """Aggregated waiting-time metrics for a single workflow state/stage."""

    state: str = Field(..., min_length=1)
    step_count: int = Field(..., ge=1)
    total_waiting_seconds: float = Field(default=0.0, ge=0.0)
    avg_waiting_seconds: float = Field(default=0.0, ge=0.0)
    max_waiting_seconds: float = Field(default=0.0, ge=0.0)
    share_of_total_wait: float = Field(default=0.0, ge=0.0, le=1.0)
    is_bottleneck: bool = False


class HandoffBottleneck(BaseModel):
    """Aggregated waiting-time metrics for a role-to-role handoff."""

    from_role: str = Field(..., min_length=1)
    to_role: str = Field(..., min_length=1)
    at_state: str = Field(..., min_length=1)
    handoff_count: int = Field(..., ge=1)
    total_waiting_seconds: float = Field(default=0.0, ge=0.0)
    avg_waiting_seconds: float = Field(default=0.0, ge=0.0)
    max_waiting_seconds: float = Field(default=0.0, ge=0.0)


class ReworkLoop(BaseModel):
    """A state that was revisited within one or more process instances."""

    state: str = Field(..., min_length=1)
    occurrence_count: int = Field(..., ge=1)
    affected_instance_ids: list[str] = Field(default_factory=list)
    avg_extra_waiting_seconds: float = Field(default=0.0, ge=0.0)


class InstanceReworkSummary(BaseModel):
    """Rework summary for a single reconstructed process instance."""

    instance_id: str = Field(..., min_length=1)
    revisited_states: list[str] = Field(default_factory=list)
    rework_step_count: int = Field(default=0, ge=0)
    rework_ratio: float = Field(default=0.0, ge=0.0, le=1.0)


class BottleneckReworkReport(BaseModel):
    """Full bottleneck and rework analysis report for a reconstructed process."""

    log_id: str = Field(..., min_length=1)
    total_instances: int = Field(default=0, ge=0)
    instances_with_rework: int = Field(default=0, ge=0)
    rework_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    total_waiting_seconds: float = Field(default=0.0, ge=0.0)
    stage_bottlenecks: list[StageBottleneck] = Field(default_factory=list)
    handoff_bottlenecks: list[HandoffBottleneck] = Field(default_factory=list)
    rework_loops: list[ReworkLoop] = Field(default_factory=list)
    instance_rework: list[InstanceReworkSummary] = Field(default_factory=list)


def _analyze_instance_rework(
    instance: ReconstructedInstance,
) -> tuple[InstanceReworkSummary, dict[str, list[float]]]:
    """Detect revisited states in a single instance and return extra wait times."""
    seen_states: set[str] = set()
    revisited_order: list[str] = []
    rework_waits: dict[str, list[float]] = defaultdict(list)
    rework_step_count = 0

    for step in instance.steps:
        if step.state_to in seen_states:
            rework_step_count += 1
            rework_waits[step.state_to].append(step.waiting_seconds)
            if step.state_to not in revisited_order:
                revisited_order.append(step.state_to)
        else:
            seen_states.add(step.state_to)

    total_steps = len(instance.steps)
    rework_ratio = (rework_step_count / total_steps) if total_steps > 0 else 0.0
    summary = InstanceReworkSummary(
        instance_id=instance.instance_id,
        revisited_states=revisited_order,
        rework_step_count=rework_step_count,
        rework_ratio=rework_ratio,
    )
    return summary, rework_waits


def analyze_bottlenecks_and_rework(
    reconstructed: ReconstructedProcess,
    *,
    bottleneck_share_threshold: float = 0.25,
) -> BottleneckReworkReport:
    """Analyze waiting-time bottlenecks and rework loops in a ``ReconstructedProcess``."""
    stage_waits: dict[str, list[float]] = defaultdict(list)
    handoff_waits: dict[tuple[str, str, str], list[float]] = defaultdict(list)
    rework_state_waits: dict[str, list[float]] = defaultdict(list)
    rework_state_instances: dict[str, list[str]] = defaultdict(list)
    instance_rework: list[InstanceReworkSummary] = []

    total_waiting_seconds = 0.0

    for instance in reconstructed.instances:
        for step in instance.steps:
            stage_waits[step.state_to].append(step.waiting_seconds)
            total_waiting_seconds += step.waiting_seconds

        for handoff in instance.handoffs:
            key = (handoff.from_role, handoff.to_role, handoff.at_state)
            handoff_waits[key].append(handoff.waiting_seconds)

        summary, inst_rework_waits = _analyze_instance_rework(instance)
        instance_rework.append(summary)
        for state, waits in inst_rework_waits.items():
            rework_state_waits[state].extend(waits)
            if instance.instance_id not in rework_state_instances[state]:
                rework_state_instances[state].append(instance.instance_id)

    stage_bottlenecks: list[StageBottleneck] = []
    for state, waits in stage_waits.items():
        state_total = sum(waits)
        share = (state_total / total_waiting_seconds) if total_waiting_seconds > 0.0 else 0.0
        stage_bottlenecks.append(
            StageBottleneck(
                state=state,
                step_count=len(waits),
                total_waiting_seconds=state_total,
                avg_waiting_seconds=state_total / len(waits),
                max_waiting_seconds=max(waits),
                share_of_total_wait=share,
                is_bottleneck=total_waiting_seconds > 0.0 and share >= bottleneck_share_threshold,
            )
        )
    stage_bottlenecks.sort(key=lambda s: (-s.total_waiting_seconds, s.state))

    handoff_bottlenecks: list[HandoffBottleneck] = []
    for (from_role, to_role, at_state), waits in handoff_waits.items():
        handoff_total = sum(waits)
        handoff_bottlenecks.append(
            HandoffBottleneck(
                from_role=from_role,
                to_role=to_role,
                at_state=at_state,
                handoff_count=len(waits),
                total_waiting_seconds=handoff_total,
                avg_waiting_seconds=handoff_total / len(waits),
                max_waiting_seconds=max(waits),
            )
        )
    handoff_bottlenecks.sort(
        key=lambda h: (-h.total_waiting_seconds, h.from_role, h.to_role, h.at_state)
    )

    rework_loops: list[ReworkLoop] = []
    for state, waits in rework_state_waits.items():
        rework_loops.append(
            ReworkLoop(
                state=state,
                occurrence_count=len(waits),
                affected_instance_ids=rework_state_instances[state],
                avg_extra_waiting_seconds=sum(waits) / len(waits),
            )
        )
    rework_loops.sort(key=lambda r: (-r.occurrence_count, r.state))

    total_instances = len(reconstructed.instances)
    instances_with_rework = sum(1 for item in instance_rework if item.rework_step_count > 0)
    rework_rate = (instances_with_rework / total_instances) if total_instances > 0 else 0.0

    return BottleneckReworkReport(
        log_id=reconstructed.log_id,
        total_instances=total_instances,
        instances_with_rework=instances_with_rework,
        rework_rate=rework_rate,
        total_waiting_seconds=total_waiting_seconds,
        stage_bottlenecks=stage_bottlenecks,
        handoff_bottlenecks=handoff_bottlenecks,
        rework_loops=rework_loops,
        instance_rework=instance_rework,
    )
