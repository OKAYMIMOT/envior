"""Specialist selection for autonomous operating system orchestration (PR 17.2).

Selects specialists based on task type, capability, evidence, and cost,
producing explainable selection results with safe fallback behavior.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from packages.network_orchestration.task_router import TaskType


@dataclass(frozen=True)
class SpecialistProfile:
    """Profile describing a specialist's capabilities, evidence, and cost."""

    specialist_id: str
    name: str
    supported_task_types: tuple[TaskType | str, ...] = ()
    capabilities: tuple[str, ...] = ()
    cost_per_unit: float = 0.0
    evidence_score: float = 0.0
    available: bool = True
    is_fallback: bool = False

    def __post_init__(self) -> None:
        if self.cost_per_unit < 0:
            raise ValueError("cost_per_unit must be non-negative")
        if not 0.0 <= self.evidence_score <= 1.0:
            raise ValueError("evidence_score must be between 0.0 and 1.0")


@dataclass(frozen=True)
class SelectionCriteria:
    """Criteria and weighting used to select a specialist for a task."""

    task_type: TaskType | str
    required_capabilities: tuple[str, ...] = ()
    min_evidence_score: float = 0.0
    max_cost: float | None = None
    evidence_weight: float = 0.6
    cost_weight: float = 0.4
    allow_fallback: bool = True

    def __post_init__(self) -> None:
        if not 0.0 <= self.min_evidence_score <= 1.0:
            raise ValueError("min_evidence_score must be between 0.0 and 1.0")
        if self.max_cost is not None and self.max_cost < 0:
            raise ValueError("max_cost must be non-negative")
        if self.evidence_weight < 0 or self.cost_weight < 0:
            raise ValueError("weights must be non-negative")


@dataclass(frozen=True)
class SelectionCandidate:
    """Evaluation record for a single specialist candidate."""

    specialist_id: str
    eligible: bool
    score: float
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class SelectionResult:
    """Explainable result of specialist selection."""

    selected: SpecialistProfile | None
    used_fallback: bool
    explanation: str
    candidates: tuple[SelectionCandidate, ...] = field(default_factory=tuple)


class SpecialistSelector:
    """Selects the best specialist for a task with explainability and safe fallback."""

    def select(
        self,
        specialists: Sequence[SpecialistProfile],
        criteria: SelectionCriteria,
    ) -> SelectionResult:
        """Select a specialist matching criteria, or fall back safely if none qualify."""
        task_type_value = (
            criteria.task_type.value
            if isinstance(criteria.task_type, TaskType)
            else str(criteria.task_type)
        )
        candidates: list[SelectionCandidate] = []
        eligible_pairs: list[tuple[SpecialistProfile, float]] = []

        for specialist in specialists:
            reasons: list[str] = []
            eligible = True

            if not specialist.available:
                eligible = False
                reasons.append("unavailable")

            supported = {
                t.value if isinstance(t, TaskType) else str(t)
                for t in specialist.supported_task_types
            }
            if task_type_value not in supported:
                eligible = False
                reasons.append(f"unsupported task_type '{task_type_value}'")

            missing_caps = [
                cap
                for cap in criteria.required_capabilities
                if cap not in specialist.capabilities
            ]
            if missing_caps:
                eligible = False
                reasons.append(f"missing capabilities: {', '.join(missing_caps)}")

            if specialist.evidence_score < criteria.min_evidence_score:
                eligible = False
                reasons.append(
                    f"evidence_score {specialist.evidence_score:.2f} < min {criteria.min_evidence_score:.2f}"
                )

            if criteria.max_cost is not None and specialist.cost_per_unit > criteria.max_cost:
                eligible = False
                reasons.append(
                    f"cost {specialist.cost_per_unit:.2f} > max_cost {criteria.max_cost:.2f}"
                )

            score = 0.0
            if eligible:
                evidence_part = specialist.evidence_score * criteria.evidence_weight
                cost_part = (1.0 / (1.0 + specialist.cost_per_unit)) * criteria.cost_weight
                score = round(evidence_part + cost_part, 6)
                reasons.append(
                    f"eligible (evidence={specialist.evidence_score:.2f}, "
                    f"cost={specialist.cost_per_unit:.2f}, score={score:.4f})"
                )
                eligible_pairs.append((specialist, score))

            candidates.append(
                SelectionCandidate(
                    specialist_id=specialist.specialist_id,
                    eligible=eligible,
                    score=score,
                    reasons=tuple(reasons),
                )
            )

        if eligible_pairs:
            eligible_pairs.sort(
                key=lambda item: (
                    -item[1],
                    -item[0].evidence_score,
                    item[0].cost_per_unit,
                    item[0].specialist_id,
                )
            )
            winner, winning_score = eligible_pairs[0]
            return SelectionResult(
                selected=winner,
                used_fallback=False,
                explanation=(
                    f"Selected '{winner.specialist_id}' for task_type '{task_type_value}' "
                    f"with score {winning_score:.4f} "
                    f"(evidence={winner.evidence_score:.2f}, cost={winner.cost_per_unit:.2f})."
                ),
                candidates=tuple(candidates),
            )

        if criteria.allow_fallback:
            fallbacks = [s for s in specialists if s.available and s.is_fallback]
            if fallbacks:
                fallbacks.sort(
                    key=lambda s: (-s.evidence_score, s.cost_per_unit, s.specialist_id)
                )
                fallback = fallbacks[0]
                return SelectionResult(
                    selected=fallback,
                    used_fallback=True,
                    explanation=(
                        f"No primary specialist met criteria for '{task_type_value}'; "
                        f"fell back safely to '{fallback.specialist_id}'."
                    ),
                    candidates=tuple(candidates),
                )

        return SelectionResult(
            selected=None,
            used_fallback=False,
            explanation=(
                f"No eligible specialist or available fallback found for '{task_type_value}'."
            ),
            candidates=tuple(candidates),
        )
