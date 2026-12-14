"""Problem validation for candidate problems (PR 2.4)."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from uuid import uuid4

from pydantic import BaseModel, Field

from packages.discovery_contracts.candidate_problems import (
    CandidateProblemRecord,
    SignalCategory,
)
from packages.discovery_contracts.models import ProblemStatus


def _new_id() -> str:
    return str(uuid4())


class ValidationDecision(StrEnum):
    """Outcome of validating a candidate problem."""

    VALIDATED = "validated"
    REJECTED = "rejected"
    NEEDS_EVIDENCE = "needs_evidence"


class SeverityLevel(StrEnum):
    """Assessed severity of a problem."""

    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    CRITICAL = "critical"


class FrequencyLevel(StrEnum):
    """Assessed frequency of a problem."""

    RARE = "rare"
    OCCASIONAL = "occasional"
    FREQUENT = "frequent"
    PERSISTENT = "persistent"


class ScaleLevel(StrEnum):
    """Assessed scale of a problem."""

    LOCAL = "local"
    REGIONAL = "regional"
    NATIONAL = "national"
    SYSTEMIC = "systemic"


class ProblemValidationAssessment(BaseModel):
    """Structured validation assessment for a candidate problem."""

    assessment_id: str = Field(default_factory=_new_id)
    candidate_id: str = Field(min_length=1)
    decision: ValidationDecision
    resulting_status: ProblemStatus
    affected_groups: list[str] = Field(default_factory=list)
    context: str = ""
    frequency: FrequencyLevel
    severity: SeverityLevel
    scale: ScaleLevel
    evidence_quality: float = Field(ge=0.0, le=1.0)
    known_limitations: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    rejection_reasons: list[str] = Field(default_factory=list)
    validated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


def _infer_frequency(signal_count: int) -> FrequencyLevel:
    if signal_count >= 5:
        return FrequencyLevel.PERSISTENT
    if signal_count >= 3:
        return FrequencyLevel.FREQUENT
    if signal_count == 2:
        return FrequencyLevel.OCCASIONAL
    return FrequencyLevel.RARE


def _infer_severity(categories: list[SignalCategory]) -> SeverityLevel:
    if SignalCategory.OPERATIONAL_FAILURE in categories:
        return SeverityLevel.HIGH
    if SignalCategory.UNMET_NEED in categories or SignalCategory.REPEATED_SIGNAL in categories:
        return SeverityLevel.MODERATE
    return SeverityLevel.LOW


def _infer_scale(affected_groups: list[str]) -> ScaleLevel:
    if len(affected_groups) >= 3:
        return ScaleLevel.SYSTEMIC
    if len(affected_groups) == 2:
        return ScaleLevel.REGIONAL
    return ScaleLevel.LOCAL


def _compute_evidence_quality(record: CandidateProblemRecord) -> float:
    link_bonus = min(0.15, 0.05 * len(record.evidence_links))
    signal_bonus = min(0.15, 0.03 * max(0, record.signal_count - 1))
    quality = record.confidence * 0.75 + link_bonus + signal_bonus
    return round(max(0.0, min(1.0, quality)), 3)


def validate_problem_candidate(
    record: CandidateProblemRecord,
    *,
    context: str = "",
    min_evidence_quality: float = 0.45,
    min_signals: int = 2,
    require_affected_groups: bool = True,
    frequency: FrequencyLevel | None = None,
    severity: SeverityLevel | None = None,
    scale: ScaleLevel | None = None,
    additional_limitations: list[str] | None = None,
) -> ProblemValidationAssessment:
    """Validate a candidate problem, rejecting weak candidates with missing-evidence explanations."""
    affected_groups = list(record.candidate.affected_groups)
    resolved_context = (
        context.strip() or f"{record.candidate.domain}: {record.candidate.description}"
    )
    resolved_frequency = frequency or _infer_frequency(record.signal_count)
    resolved_severity = severity or _infer_severity(record.signal_categories)
    resolved_scale = scale or _infer_scale(affected_groups)
    evidence_quality = _compute_evidence_quality(record)

    known_limitations = [item.strip() for item in record.uncertainty.split(";") if item.strip()]
    if additional_limitations:
        known_limitations.extend(item.strip() for item in additional_limitations if item.strip())

    missing_evidence: list[str] = []
    rejection_reasons: list[str] = []

    if record.signal_count < min_signals:
        missing_evidence.append(
            f"corroborating signals (at least {min_signals} required, got {record.signal_count})"
        )
        rejection_reasons.append("insufficient signal count")

    if require_affected_groups and not affected_groups:
        missing_evidence.append("identified affected groups")
        rejection_reasons.append("missing affected groups")

    if not record.evidence_links:
        missing_evidence.append("evidence links")
        rejection_reasons.append("no evidence links")

    if evidence_quality < min_evidence_quality:
        missing_evidence.append(
            f"higher-quality evidence (score {evidence_quality:.2f} < {min_evidence_quality:.2f})"
        )
        rejection_reasons.append("evidence quality below validation threshold")

    if rejection_reasons:
        decision = ValidationDecision.REJECTED
        resulting_status = ProblemStatus.REJECTED
    else:
        decision = ValidationDecision.VALIDATED
        resulting_status = ProblemStatus.VALIDATED

    return ProblemValidationAssessment(
        candidate_id=record.candidate_id,
        decision=decision,
        resulting_status=resulting_status,
        affected_groups=affected_groups,
        context=resolved_context,
        frequency=resolved_frequency,
        severity=resolved_severity,
        scale=resolved_scale,
        evidence_quality=evidence_quality,
        known_limitations=known_limitations,
        missing_evidence=missing_evidence,
        rejection_reasons=rejection_reasons,
    )


def apply_validation_to_candidate(
    record: CandidateProblemRecord,
    assessment: ProblemValidationAssessment,
) -> CandidateProblemRecord:
    """Return an updated CandidateProblemRecord reflecting the validation assessment."""
    updated_candidate = record.candidate.model_copy(update={"status": assessment.resulting_status})
    return record.model_copy(
        update={
            "candidate": updated_candidate,
            "provisional": assessment.decision != ValidationDecision.VALIDATED,
        }
    )
