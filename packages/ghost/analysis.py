"""Bottleneck and rework analysis for GHOST (Project 8 — PR 8.4).

Analyzes a ``ReconstructedProcess`` to identify waiting-time bottlenecks
(by stage/state and by role-to-role handoff) as well as rework loops
(revisited states within process instances).
"""

from __future__ import annotations

from collections import defaultdict
from enum import StrEnum

from pydantic import BaseModel, Field

from packages.ghost.reconstruction import (
    ReconstructedInstance,
    ReconstructedProcess,
    StepOrigin,
)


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


class OverheadCategory(StrEnum):
    """Overhead and bottleneck categories for PR 4.3."""

    WAIT_STATE = "wait_state"
    DUPLICATE_WORK = "duplicate_work"
    RE_ENTRY = "re_entry"
    MANUAL_RECONCILIATION = "manual_reconciliation"
    REWORK = "rework"
    FAILURE_POINT = "failure_point"


class FindingEpistemicStatus(StrEnum):
    """Distinguishes directly observed facts from inferred friction."""

    OBSERVED_FACT = "observed_fact"
    INFERRED_FRICTION = "inferred_friction"


class OverheadFinding(BaseModel):
    """A single bottleneck or overhead finding with epistemic provenance."""

    category: OverheadCategory
    epistemic_status: FindingEpistemicStatus
    state: str = Field(..., min_length=1)
    instance_ids: list[str] = Field(default_factory=list)
    event_ids: list[str] = Field(default_factory=list)
    occurrence_count: int = Field(default=1, ge=1)
    total_waiting_seconds: float = Field(default=0.0, ge=0.0)
    evidence: str = Field(..., min_length=1)


class OverheadAnalysisReport(BaseModel):
    """PR 4.3 bottleneck and overhead report separating observed facts from inferred friction."""

    log_id: str = Field(..., min_length=1)
    total_instances: int = Field(default=0, ge=0)
    observed_facts: list[OverheadFinding] = Field(default_factory=list)
    inferred_friction: list[OverheadFinding] = Field(default_factory=list)
    counts_by_category: dict[str, int] = Field(default_factory=dict)


_FAILURE_KEYWORDS = ("fail", "error", "reject", "abort", "timeout", "exception")
_MANUAL_KEYWORDS = ("manual", "reconcil", "override", "spreadsheet", "workaround")


def _record_finding(
    buckets: dict[tuple[OverheadCategory, FindingEpistemicStatus, str], dict[str, object]],
    *,
    category: OverheadCategory,
    status: FindingEpistemicStatus,
    state: str,
    instance_id: str,
    event_id: str | None,
    waiting_seconds: float,
    evidence: str,
) -> None:
    key = (category, status, state)
    entry = buckets.get(key)
    if entry is None:
        buckets[key] = {
            "instance_ids": [instance_id],
            "event_ids": [event_id] if event_id is not None else [],
            "occurrence_count": 1,
            "total_waiting_seconds": waiting_seconds,
            "evidence": evidence,
        }
        return
    inst_ids: list[str] = entry["instance_ids"]  # type: ignore[assignment]
    if instance_id not in inst_ids:
        inst_ids.append(instance_id)
    ev_ids: list[str] = entry["event_ids"]  # type: ignore[assignment]
    if event_id is not None and event_id not in ev_ids:
        ev_ids.append(event_id)
    entry["occurrence_count"] = int(entry["occurrence_count"]) + 1  # type: ignore[call-overload]
    entry["total_waiting_seconds"] = float(entry["total_waiting_seconds"]) + waiting_seconds  # type: ignore[arg-type]


def analyze_overhead_and_bottlenecks(
    reconstructed: ReconstructedProcess,
    *,
    wait_threshold_seconds: float = 60.0,
) -> OverheadAnalysisReport:
    """Identify wait states, duplicate work, re-entry, manual reconciliation, rework, and failures.

    Explicitly separates directly observed facts from inferred friction.
    """
    buckets: dict[tuple[OverheadCategory, FindingEpistemicStatus, str], dict[str, object]] = {}

    for instance in reconstructed.instances:
        seen_states: set[str] = set()
        seen_work: set[tuple[str, str, str]] = set()

        for step in instance.steps:
            is_observed = step.origin == StepOrigin.OBSERVED
            epistemic = (
                FindingEpistemicStatus.OBSERVED_FACT
                if is_observed
                else FindingEpistemicStatus.INFERRED_FRICTION
            )
            state_lower = step.state_to.lower()
            event_lower = step.event_type.lower()

            if step.waiting_seconds >= wait_threshold_seconds:
                _record_finding(
                    buckets,
                    category=OverheadCategory.WAIT_STATE,
                    status=epistemic,
                    state=step.state_to,
                    instance_id=instance.instance_id,
                    event_id=step.event_id,
                    waiting_seconds=step.waiting_seconds,
                    evidence=(
                        f"wait_seconds={step.waiting_seconds:.1f} >= {wait_threshold_seconds:.1f}"
                    ),
                )

            work_key = (step.state_to, step.event_type, step.actor_role)
            if work_key in seen_work:
                _record_finding(
                    buckets,
                    category=OverheadCategory.DUPLICATE_WORK,
                    status=FindingEpistemicStatus.INFERRED_FRICTION,
                    state=step.state_to,
                    instance_id=instance.instance_id,
                    event_id=step.event_id,
                    waiting_seconds=step.waiting_seconds,
                    evidence=f"repeated ({step.state_to}, {step.event_type}, {step.actor_role})",
                )
            else:
                seen_work.add(work_key)

            if step.state_to in seen_states:
                _record_finding(
                    buckets,
                    category=OverheadCategory.RE_ENTRY,
                    status=epistemic,
                    state=step.state_to,
                    instance_id=instance.instance_id,
                    event_id=step.event_id,
                    waiting_seconds=step.waiting_seconds,
                    evidence=f"re-entered state '{step.state_to}'",
                )
                _record_finding(
                    buckets,
                    category=OverheadCategory.REWORK,
                    status=FindingEpistemicStatus.INFERRED_FRICTION,
                    state=step.state_to,
                    instance_id=instance.instance_id,
                    event_id=step.event_id,
                    waiting_seconds=step.waiting_seconds,
                    evidence=f"inferred rework loop at '{step.state_to}'",
                )
            else:
                seen_states.add(step.state_to)

            if any(kw in state_lower or kw in event_lower for kw in _MANUAL_KEYWORDS):
                manual_status = (
                    FindingEpistemicStatus.OBSERVED_FACT
                    if is_observed and event_lower == "manual_reconciliation"
                    else FindingEpistemicStatus.INFERRED_FRICTION
                )
                _record_finding(
                    buckets,
                    category=OverheadCategory.MANUAL_RECONCILIATION,
                    status=manual_status,
                    state=step.state_to,
                    instance_id=instance.instance_id,
                    event_id=step.event_id,
                    waiting_seconds=step.waiting_seconds,
                    evidence=(
                        f"manual reconciliation signal in ({step.event_type}, {step.state_to})"
                    ),
                )

            if any(kw in state_lower or kw in event_lower for kw in _FAILURE_KEYWORDS):
                _record_finding(
                    buckets,
                    category=OverheadCategory.FAILURE_POINT,
                    status=epistemic,
                    state=step.state_to,
                    instance_id=instance.instance_id,
                    event_id=step.event_id,
                    waiting_seconds=step.waiting_seconds,
                    evidence=f"failure signal in ({step.event_type}, {step.state_to})",
                )

    observed_facts: list[OverheadFinding] = []
    inferred_friction: list[OverheadFinding] = []
    counts_by_category: dict[str, int] = defaultdict(int)

    for (category, status, state), data in sorted(
        buckets.items(), key=lambda item: (item[0][0].value, item[0][2])
    ):
        finding = OverheadFinding(
            category=category,
            epistemic_status=status,
            state=state,
            instance_ids=data["instance_ids"],  # type: ignore[arg-type]
            event_ids=data["event_ids"],  # type: ignore[arg-type]
            occurrence_count=data["occurrence_count"],  # type: ignore[arg-type]
            total_waiting_seconds=data["total_waiting_seconds"],  # type: ignore[arg-type]
            evidence=data["evidence"],  # type: ignore[arg-type]
        )
        counts_by_category[category.value] += finding.occurrence_count
        if status == FindingEpistemicStatus.OBSERVED_FACT:
            observed_facts.append(finding)
        else:
            inferred_friction.append(finding)

    return OverheadAnalysisReport(
        log_id=reconstructed.log_id,
        total_instances=len(reconstructed.instances),
        observed_facts=observed_facts,
        inferred_friction=inferred_friction,
        counts_by_category=dict(counts_by_category),
    )
