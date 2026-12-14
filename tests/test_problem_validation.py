"""Unit tests for problem validation (PR 2.4)."""

from packages.discovery_contracts.candidate_problems import (
    CandidateProblemRecord,
    SignalCategory,
)
from packages.discovery_contracts.models import ProblemCandidate, ProblemStatus
from packages.discovery_contracts.problem_validation import (
    FrequencyLevel,
    ScaleLevel,
    SeverityLevel,
    ValidationDecision,
    apply_validation_to_candidate,
    validate_problem_candidate,
)


def _make_record(
    *,
    affected_groups: list[str] | None = None,
    confidence: float = 0.75,
    signal_count: int = 3,
    evidence_links: list[str] | None = None,
    categories: list[SignalCategory] | None = None,
    uncertainty: str = "provisional synthesis pending validation",
) -> CandidateProblemRecord:
    candidate = ProblemCandidate(
        title="Clinic scheduling delays",
        domain="healthcare",
        description="Patients experience multi-week delays in scheduling follow-up appointments.",
        affected_groups=affected_groups
        if affected_groups is not None
        else ["outpatients", "clinic_staff"],
        evidence_ids=["ev-1", "ev-2"],
    )
    return CandidateProblemRecord(
        candidate=candidate,
        signal_categories=categories
        or [SignalCategory.REPEATED_SIGNAL, SignalCategory.REPORTED_FRICTION],
        evidence_links=evidence_links or ["src-1", "src-2", "sig-1"],
        uncertainty=uncertainty,
        confidence=confidence,
        signal_count=signal_count,
    )


def test_validate_strong_candidate_succeeds() -> None:
    record = _make_record()
    assessment = validate_problem_candidate(record)

    assert assessment.decision == ValidationDecision.VALIDATED
    assert assessment.resulting_status == ProblemStatus.VALIDATED
    assert assessment.affected_groups == ["outpatients", "clinic_staff"]
    assert assessment.frequency == FrequencyLevel.FREQUENT
    assert assessment.severity == SeverityLevel.MODERATE
    assert assessment.scale == ScaleLevel.REGIONAL
    assert assessment.evidence_quality >= 0.45
    assert assessment.missing_evidence == []
    assert assessment.rejection_reasons == []

    updated = apply_validation_to_candidate(record, assessment)
    assert updated.candidate.status == ProblemStatus.VALIDATED
    assert updated.provisional is False


def test_reject_weak_candidate_single_signal_and_missing_groups() -> None:
    record = _make_record(
        affected_groups=[],
        confidence=0.35,
        signal_count=1,
        evidence_links=["sig-1"],
        uncertainty="single-signal observation; missing affected-population scope",
    )
    assessment = validate_problem_candidate(record)

    assert assessment.decision == ValidationDecision.REJECTED
    assert assessment.resulting_status == ProblemStatus.REJECTED
    assert "insufficient signal count" in assessment.rejection_reasons
    assert "missing affected groups" in assessment.rejection_reasons
    assert any("corroborating signals" in item for item in assessment.missing_evidence)
    assert "identified affected groups" in assessment.missing_evidence
    assert "single-signal observation" in assessment.known_limitations

    updated = apply_validation_to_candidate(record, assessment)
    assert updated.candidate.status == ProblemStatus.REJECTED
    assert updated.provisional is True


def test_reject_low_evidence_quality_candidate() -> None:
    record = _make_record(confidence=0.2, signal_count=2, evidence_links=["sig-1"])
    assessment = validate_problem_candidate(record, min_evidence_quality=0.6)

    assert assessment.decision == ValidationDecision.REJECTED
    assert "evidence quality below validation threshold" in assessment.rejection_reasons
    assert any("higher-quality evidence" in item for item in assessment.missing_evidence)


def test_explicit_overrides_and_additional_limitations() -> None:
    record = _make_record(categories=[SignalCategory.OPERATIONAL_FAILURE])
    assessment = validate_problem_candidate(
        record,
        context="Rural clinics in Region 4",
        frequency=FrequencyLevel.PERSISTENT,
        severity=SeverityLevel.CRITICAL,
        scale=ScaleLevel.SYSTEMIC,
        additional_limitations=["self-reported survey data"],
    )

    assert assessment.context == "Rural clinics in Region 4"
    assert assessment.frequency == FrequencyLevel.PERSISTENT
    assert assessment.severity == SeverityLevel.CRITICAL
    assert assessment.scale == ScaleLevel.SYSTEMIC
    assert "self-reported survey data" in assessment.known_limitations
