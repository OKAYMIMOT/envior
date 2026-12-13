"""Unit tests for PR 2.3 — Candidate problem identification."""

import pytest

from packages.discovery_contracts.models import ProblemStatus
from packages.dscvrysrch.problem_identification import (
    ProblemSignal,
    SignalKind,
    identify_candidate_problems,
)


def test_identify_candidate_problems_groups_signals_and_marks_provisional() -> None:
    signals = [
        ProblemSignal(
            signal_id="sig-1",
            signal_kind=SignalKind.REPEATED_SIGNAL,
            topic="Queue stall on retry",
            summary="Workers stall when retrying transient network errors.",
            domain="orchestration",
            affected_groups=["operators", "developers"],
            evidence_ids=["ev-1"],
            uncertainty_note="Observed only in staging.",
        ),
        ProblemSignal(
            signal_id="sig-2",
            signal_kind=SignalKind.OPERATIONAL_FAILURE,
            topic="  queue   stall on retry ",
            summary="Dead-letter queue fills up during peak load.",
            domain="orchestration",
            affected_groups=["operators"],
            evidence_ids=["ev-2", "ev-1"],
            uncertainty_note="Needs production telemetry.",
        ),
    ]

    candidates = identify_candidate_problems(signals)
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.status == ProblemStatus.CANDIDATE
    assert candidate.is_provisional is True
    assert candidate.evidence_ids == ["ev-1", "ev-2"]
    assert candidate.affected_groups == ["operators", "developers"]
    assert candidate.signal_ids == ["sig-1", "sig-2"]
    assert candidate.signal_kinds == [
        SignalKind.REPEATED_SIGNAL,
        SignalKind.OPERATIONAL_FAILURE,
    ]
    assert "Observed only in staging." in candidate.uncertainty_note
    assert "Needs production telemetry." in candidate.uncertainty_note
    assert 0.0 < candidate.confidence <= 0.85


def test_identify_candidate_problems_respects_min_signals() -> None:
    signals = [
        ProblemSignal(
            signal_id="sig-1",
            signal_kind=SignalKind.UNMET_NEED,
            topic="Missing audit export",
            summary="Users cannot export audit logs in CSV format.",
            evidence_ids=["ev-10"],
        ),
        ProblemSignal(
            signal_id="sig-2",
            signal_kind=SignalKind.REPORTED_FRICTION,
            topic="Slow search indexing",
            summary="Search indexing lags behind writes by 10 minutes.",
            evidence_ids=["ev-11"],
        ),
    ]

    assert identify_candidate_problems(signals, min_signals=2) == []
    assert len(identify_candidate_problems(signals, min_signals=1)) == 2


def test_identify_candidate_problems_rejects_invalid_min_signals() -> None:
    with pytest.raises(ValueError, match="min_signals must be >= 1"):
        identify_candidate_problems([], min_signals=0)
