"""Reuse effectiveness measurement for ENVIOR Software Intelligence (PR 11.8).

Measures reuse success, integration effort, defects, and maintenance cost,
explicitly distinguishing attempted reuse from verified successful reuse.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Iterable


class ReuseOutcome(str, Enum):
    """Lifecycle outcome of a component reuse attempt."""

    ATTEMPTED = "attempted"
    VERIFIED_SUCCESS = "verified_success"
    FAILED = "failed"
    REVERTED = "reverted"


@dataclass(frozen=True)
class ReuseEvent:
    """Recorded reuse attempt or verified reuse outcome."""

    component_id: str
    target_project: str
    outcome: ReuseOutcome
    integration_effort_hours: float
    defects_found: int = 0
    maintenance_cost_hours: float = 0.0
    verified_evidence_id: str | None = None

    def __post_init__(self) -> None:
        if not self.component_id.strip():
            raise ValueError("component_id must be non-empty")
        if not self.target_project.strip():
            raise ValueError("target_project must be non-empty")
        if self.integration_effort_hours < 0:
            raise ValueError("integration_effort_hours must be >= 0")
        if self.defects_found < 0:
            raise ValueError("defects_found must be >= 0")
        if self.maintenance_cost_hours < 0:
            raise ValueError("maintenance_cost_hours must be >= 0")
        if (
            self.outcome == ReuseOutcome.VERIFIED_SUCCESS
            and not (self.verified_evidence_id and self.verified_evidence_id.strip())
        ):
            raise ValueError(
                "verified_evidence_id is required when outcome is VERIFIED_SUCCESS"
            )


@dataclass(frozen=True)
class ReuseEffectivenessReport:
    """Aggregated reuse effectiveness metrics."""

    total_attempts: int
    verified_successes: int
    failed_attempts: int
    reverted_attempts: int
    in_progress_attempts: int
    verified_success_rate: float
    avg_integration_effort_hours: float
    total_defects: int
    defect_rate_per_verified_reuse: float
    total_maintenance_cost_hours: float
    avg_maintenance_cost_hours: float


def compute_reuse_effectiveness(
    events: Iterable[ReuseEvent],
) -> ReuseEffectivenessReport:
    """Compute reuse effectiveness metrics from a collection of ReuseEvents."""
    items = list(events)
    total = len(items)
    if total == 0:
        return ReuseEffectivenessReport(
            total_attempts=0,
            verified_successes=0,
            failed_attempts=0,
            reverted_attempts=0,
            in_progress_attempts=0,
            verified_success_rate=0.0,
            avg_integration_effort_hours=0.0,
            total_defects=0,
            defect_rate_per_verified_reuse=0.0,
            total_maintenance_cost_hours=0.0,
            avg_maintenance_cost_hours=0.0,
        )

    verified = sum(1 for e in items if e.outcome == ReuseOutcome.VERIFIED_SUCCESS)
    failed = sum(1 for e in items if e.outcome == ReuseOutcome.FAILED)
    reverted = sum(1 for e in items if e.outcome == ReuseOutcome.REVERTED)
    in_progress = sum(1 for e in items if e.outcome == ReuseOutcome.ATTEMPTED)

    total_effort = sum(e.integration_effort_hours for e in items)
    total_defects = sum(e.defects_found for e in items)
    total_maint = sum(e.maintenance_cost_hours for e in items)

    return ReuseEffectivenessReport(
        total_attempts=total,
        verified_successes=verified,
        failed_attempts=failed,
        reverted_attempts=reverted,
        in_progress_attempts=in_progress,
        verified_success_rate=verified / total,
        avg_integration_effort_hours=total_effort / total,
        total_defects=total_defects,
        defect_rate_per_verified_reuse=(
            total_defects / verified if verified > 0 else 0.0
        ),
        total_maintenance_cost_hours=total_maint,
        avg_maintenance_cost_hours=total_maint / total,
    )


class ReuseEffectivenessTracker:
    """In-memory tracker for recording and measuring reuse effectiveness."""

    def __init__(self) -> None:
        self._events: list[ReuseEvent] = []

    def record(self, event: ReuseEvent) -> None:
        """Record a reuse event."""
        self._events.append(event)

    def measure(
        self,
        component_id: str | None = None,
        target_project: str | None = None,
    ) -> ReuseEffectivenessReport:
        """Compute reuse effectiveness, optionally filtered by component or project."""
        filtered = [
            e
            for e in self._events
            if (component_id is None or e.component_id == component_id)
            and (target_project is None or e.target_project == target_project)
        ]
        return compute_reuse_effectiveness(filtered)

    def component_breakdown(self) -> dict[str, ReuseEffectivenessReport]:
        """Return reuse effectiveness metrics grouped by component_id."""
        by_component: dict[str, list[ReuseEvent]] = {}
        for event in self._events:
            by_component.setdefault(event.component_id, []).append(event)
        return {
            comp_id: compute_reuse_effectiveness(evts)
            for comp_id, evts in sorted(by_component.items())
        }
