"""Unit tests for PR 17.2 — Specialist selection."""

from __future__ import annotations

import pytest

from packages.network_orchestration.specialist_selection import (
    SelectionCriteria,
    SpecialistProfile,
    SpecialistSelector,
)
from packages.network_orchestration.task_router import TaskType


def _sample_specialists() -> list[SpecialistProfile]:
    return [
        SpecialistProfile(
            specialist_id="spec-evidence-pro",
            name="Evidence Pro",
            supported_task_types=(TaskType.EVIDENCE_REVIEW, TaskType.WORKFLOW_ANALYSIS),
            capabilities=("citation_check", "provenance_audit"),
            cost_per_unit=2.0,
            evidence_score=0.95,
        ),
        SpecialistProfile(
            specialist_id="spec-evidence-lite",
            name="Evidence Lite",
            supported_task_types=(TaskType.EVIDENCE_REVIEW,),
            capabilities=("citation_check",),
            cost_per_unit=0.2,
            evidence_score=0.70,
        ),
        SpecialistProfile(
            specialist_id="spec-pattern",
            name="Pattern Finder",
            supported_task_types=(TaskType.PATTERN_SEARCH,),
            capabilities=("pattern_matching",),
            cost_per_unit=0.5,
            evidence_score=0.85,
        ),
        SpecialistProfile(
            specialist_id="spec-fallback",
            name="Generalist Fallback",
            supported_task_types=(),
            capabilities=(),
            cost_per_unit=1.0,
            evidence_score=0.50,
            is_fallback=True,
        ),
    ]


def test_selects_best_specialist_by_evidence_and_cost() -> None:
    selector = SpecialistSelector()
    criteria = SelectionCriteria(
        task_type=TaskType.EVIDENCE_REVIEW,
        required_capabilities=("citation_check",),
        evidence_weight=0.8,
        cost_weight=0.2,
    )

    result = selector.select(_sample_specialists(), criteria)

    assert result.selected is not None
    assert result.selected.specialist_id == "spec-evidence-pro"
    assert result.used_fallback is False
    assert "spec-evidence-pro" in result.explanation
    assert len(result.candidates) == 4


def test_respects_max_cost_and_required_capabilities() -> None:
    selector = SpecialistSelector()
    criteria = SelectionCriteria(
        task_type=TaskType.EVIDENCE_REVIEW,
        required_capabilities=("citation_check",),
        max_cost=1.0,
    )

    result = selector.select(_sample_specialists(), criteria)

    assert result.selected is not None
    assert result.selected.specialist_id == "spec-evidence-lite"
    pro_candidate = next(
        c for c in result.candidates if c.specialist_id == "spec-evidence-pro"
    )
    assert pro_candidate.eligible is False
    assert any("max_cost" in reason for reason in pro_candidate.reasons)


def test_falls_back_safely_when_no_primary_matches() -> None:
    selector = SpecialistSelector()
    criteria = SelectionCriteria(
        task_type=TaskType.SIMULATION,
        required_capabilities=("monte_carlo",),
        allow_fallback=True,
    )

    result = selector.select(_sample_specialists(), criteria)

    assert result.selected is not None
    assert result.selected.specialist_id == "spec-fallback"
    assert result.used_fallback is True
    assert "fell back safely" in result.explanation


def test_returns_none_when_fallback_disabled_or_unavailable() -> None:
    selector = SpecialistSelector()
    criteria = SelectionCriteria(
        task_type=TaskType.SIMULATION,
        allow_fallback=False,
    )

    result = selector.select(_sample_specialists(), criteria)

    assert result.selected is None
    assert result.used_fallback is False
    assert "No eligible specialist" in result.explanation


def test_skips_unavailable_specialists() -> None:
    selector = SpecialistSelector()
    specialists = [
        SpecialistProfile(
            specialist_id="spec-offline",
            name="Offline",
            supported_task_types=(TaskType.ENGINEERING_REQUEST,),
            capabilities=("codegen",),
            cost_per_unit=0.1,
            evidence_score=0.99,
            available=False,
        ),
        SpecialistProfile(
            specialist_id="spec-online",
            name="Online",
            supported_task_types=(TaskType.ENGINEERING_REQUEST,),
            capabilities=("codegen",),
            cost_per_unit=0.5,
            evidence_score=0.80,
            available=True,
        ),
    ]

    result = selector.select(
        specialists,
        SelectionCriteria(task_type=TaskType.ENGINEERING_REQUEST),
    )

    assert result.selected is not None
    assert result.selected.specialist_id == "spec-online"


def test_profile_and_criteria_validation() -> None:
    with pytest.raises(ValueError, match="cost_per_unit"):
        SpecialistProfile(specialist_id="bad", name="Bad", cost_per_unit=-1.0)

    with pytest.raises(ValueError, match="evidence_score"):
        SpecialistProfile(specialist_id="bad", name="Bad", evidence_score=1.5)

    with pytest.raises(ValueError, match="max_cost"):
        SelectionCriteria(task_type=TaskType.PATTERN_SEARCH, max_cost=-0.1)
