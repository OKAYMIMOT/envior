"""PR 2.3 — Candidate problem identification.

Generates explicitly provisional candidate problems from repeated signals,
reported friction, unmet needs, and operational failures, reusing
``discovery_contracts.models.ProblemCandidate``.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from enum import StrEnum

from pydantic import Field

from packages.discovery_contracts.models import (
    ProblemCandidate,
    ProblemStatus,
    VersionedResearchModel,
)


class SignalKind(StrEnum):
    REPEATED_SIGNAL = "repeated_signal"
    REPORTED_FRICTION = "reported_friction"
    UNMET_NEED = "unmet_need"
    OPERATIONAL_FAILURE = "operational_failure"


class ProblemSignal(VersionedResearchModel):
    """Input signal used to surface a provisional candidate problem."""

    signal_id: str = Field(min_length=1)
    signal_kind: SignalKind
    topic: str = Field(min_length=3)
    summary: str = Field(min_length=10)
    domain: str = Field(default="resource-recovery", min_length=2)
    affected_groups: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(min_length=1)
    uncertainty_note: str = Field(
        default="Provisional signal; requires validation against independent evidence.",
        min_length=3,
    )


class IdentifiedProblemCandidate(ProblemCandidate):
    """Provisional candidate problem with explicit uncertainty and signal provenance."""

    is_provisional: bool = True
    signal_ids: list[str] = Field(min_length=1)
    signal_kinds: list[SignalKind] = Field(min_length=1)
    uncertainty_note: str = Field(min_length=3)
    confidence: float = Field(ge=0.0, le=1.0)


def _normalize_topic(topic: str) -> str:
    return " ".join(topic.strip().lower().split())


def identify_candidate_problems(
    signals: Iterable[ProblemSignal],
    *,
    min_signals: int = 1,
) -> list[IdentifiedProblemCandidate]:
    """Group signals into provisional candidate problems with evidence links and uncertainty."""
    if min_signals < 1:
        raise ValueError("min_signals must be >= 1")

    grouped: dict[tuple[str, str], list[ProblemSignal]] = defaultdict(list)
    for signal in signals:
        key = (signal.domain.strip().lower(), _normalize_topic(signal.topic))
        grouped[key].append(signal)

    candidates: list[IdentifiedProblemCandidate] = []
    for (_, _), group in grouped.items():
        if len(group) < min_signals:
            continue

        evidence_ids = list(dict.fromkeys(eid for s in group for eid in s.evidence_ids))
        affected_groups = list(dict.fromkeys(g for s in group for g in s.affected_groups))
        signal_ids = [s.signal_id for s in group]
        signal_kinds = list(dict.fromkeys(s.signal_kind for s in group))
        uncertainty_notes = list(dict.fromkeys(s.uncertainty_note for s in group))

        # Provisional confidence scales conservatively with independent signal count.
        confidence = min(0.85, round(0.35 + 0.1 * len(group), 2))

        candidates.append(
            IdentifiedProblemCandidate(
                title=group[0].topic.strip(),
                domain=group[0].domain,
                description=" | ".join(s.summary for s in group),
                affected_groups=affected_groups,
                evidence_ids=evidence_ids,
                status=ProblemStatus.CANDIDATE,
                is_provisional=True,
                signal_ids=signal_ids,
                signal_kinds=signal_kinds,
                uncertainty_note="; ".join(uncertainty_notes),
                confidence=confidence,
            )
        )

    return candidates
