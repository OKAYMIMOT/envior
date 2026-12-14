"""Problem validation engine for FRONTIER (PR 2.5)."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field

from packages.discovery_contracts.models import EvidenceItem

_FREQUENCY_KEYWORDS = (
    "frequent",
    "frequency",
    "rate",
    "daily",
    "weekly",
    "monthly",
    "annual",
    "prevalence",
    "incidence",
    "%",
    "percent",
)
_SEVERITY_KEYWORDS = (
    "severe",
    "severity",
    "critical",
    "fatal",
    "mortality",
    "cost",
    "loss",
    "harm",
    "impact",
    "outage",
    "failure",
)


class ValidationState(StrEnum):
    """Scoped validation state for a candidate problem."""

    VALIDATED = "validated"
    SCOPED_VALIDATED = "scoped_validated"
    CANDIDATE = "candidate"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    UNSUPPORTED = "unsupported"


class ValidationDimensionAssessment(BaseModel):
    """Assessment of a single validation dimension."""

    dimension: str
    established: bool
    summary: str
    confidence: float = Field(ge=0.0, le=1.0)
    supporting_evidence_ids: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)


class ProblemValidationInput(BaseModel):
    """Input payload for validating a candidate problem."""

    problem_id: str
    title: str
    description: str
    evidence: list[EvidenceItem] = Field(default_factory=list)
    affected_groups: list[str] = Field(default_factory=list)
    geography: str | None = None
    timeframe: str | None = None
    frequency_claim: str | None = None
    severity_claim: str | None = None
    scale: str | None = None
    known_limitations: list[str] = Field(default_factory=list)
    expected_source_count: int = Field(default=2, ge=1)


class ProblemValidationResult(BaseModel):
    """Structured validation outcome with explicit gaps and scoped state."""

    problem_id: str
    title: str
    validation_state: ValidationState
    scoped_notes: list[str] = Field(default_factory=list)
    assessments: dict[str, ValidationDimensionAssessment] = Field(default_factory=dict)
    cannot_be_established: list[str] = Field(default_factory=list)
    known_limitations: list[str] = Field(default_factory=list)
    rejected: bool = False
    evidence_count: int = 0
    distinct_source_count: int = 0


class ProblemValidationEngine:
    """Assess problem dimensions, identify gaps, and assign scoped validation states."""

    def validate(self, problem: ProblemValidationInput) -> ProblemValidationResult:
        """Validate a single candidate problem against its evidence."""
        evidence = problem.evidence
        evidence_ids = [item.id for item in evidence]
        distinct_sources = {
            (item.source_id or item.id).strip()
            for item in evidence
            if (item.source_id or item.id).strip()
        }
        distinct_source_count = len(distinct_sources)
        combined_text = " ".join(
            f"{item.excerpt} {item.citation_locator}".lower() for item in evidence
        )

        assessments: dict[str, ValidationDimensionAssessment] = {}
        cannot_be_established: list[str] = []

        # 1. Existence
        existence_ok = len(evidence) >= 1 and any(
            bool((item.source_id or item.excerpt or item.citation_locator).strip())
            for item in evidence
        )
        assessments["existence"] = ValidationDimensionAssessment(
            dimension="existence",
            established=existence_ok,
            summary=(
                f"Supported by {len(evidence)} evidence item(s)."
                if existence_ok
                else "No supporting evidence items provided."
            ),
            confidence=min(1.0, 0.4 + 0.3 * len(evidence)) if existence_ok else 0.0,
            supporting_evidence_ids=evidence_ids if existence_ok else [],
            gaps=[]
            if existence_ok
            else ["Problem existence cannot be established without sourced evidence."],
        )

        # 2. Frequency
        freq_ok = bool(evidence) and (
            bool(problem.frequency_claim and problem.frequency_claim.strip())
            or any(kw in combined_text for kw in _FREQUENCY_KEYWORDS)
        )
        assessments["frequency"] = ValidationDimensionAssessment(
            dimension="frequency",
            established=freq_ok,
            summary=(
                problem.frequency_claim.strip()
                if problem.frequency_claim and freq_ok
                else (
                    "Frequency indicators found in evidence."
                    if freq_ok
                    else "Frequency not established."
                )
            ),
            confidence=0.75 if freq_ok else 0.0,
            supporting_evidence_ids=evidence_ids if freq_ok else [],
            gaps=[]
            if freq_ok
            else ["Frequency or incidence rate cannot be established from current evidence."],
        )

        # 3. Severity
        sev_ok = bool(evidence) and (
            bool(problem.severity_claim and problem.severity_claim.strip())
            or any(kw in combined_text for kw in _SEVERITY_KEYWORDS)
        )
        assessments["severity"] = ValidationDimensionAssessment(
            dimension="severity",
            established=sev_ok,
            summary=(
                problem.severity_claim.strip()
                if problem.severity_claim and sev_ok
                else (
                    "Severity indicators found in evidence."
                    if sev_ok
                    else "Severity not established."
                )
            ),
            confidence=0.75 if sev_ok else 0.0,
            supporting_evidence_ids=evidence_ids if sev_ok else [],
            gaps=[]
            if sev_ok
            else ["Severity or harm magnitude cannot be established from current evidence."],
        )

        # 4. Affected groups
        groups_ok = bool(evidence) and len(problem.affected_groups) > 0
        assessments["affected_groups"] = ValidationDimensionAssessment(
            dimension="affected_groups",
            established=groups_ok,
            summary=(
                f"Affected groups: {', '.join(problem.affected_groups)}."
                if groups_ok
                else "Affected groups not established."
            ),
            confidence=0.8 if groups_ok else 0.0,
            supporting_evidence_ids=evidence_ids if groups_ok else [],
            gaps=[] if groups_ok else ["Affected groups cannot be established."],
        )

        # 5. Geography
        geo_ok = bool(evidence) and bool(problem.geography and problem.geography.strip())
        assessments["geography"] = ValidationDimensionAssessment(
            dimension="geography",
            established=geo_ok,
            summary=f"Geography: {problem.geography}." if geo_ok else "Geography not established.",
            confidence=0.8 if geo_ok else 0.0,
            supporting_evidence_ids=evidence_ids if geo_ok else [],
            gaps=[] if geo_ok else ["Geographic scope cannot be established."],
        )

        # 6. Timeframe
        time_ok = bool(evidence) and bool(problem.timeframe and problem.timeframe.strip())
        assessments["timeframe"] = ValidationDimensionAssessment(
            dimension="timeframe",
            established=time_ok,
            summary=f"Timeframe: {problem.timeframe}." if time_ok else "Timeframe not established.",
            confidence=0.8 if time_ok else 0.0,
            supporting_evidence_ids=evidence_ids if time_ok else [],
            gaps=[] if time_ok else ["Timeframe cannot be established."],
        )

        # 7. Data coverage
        coverage_ok = (
            len(evidence) >= problem.expected_source_count
            and distinct_source_count >= problem.expected_source_count
        )
        assessments["data_coverage"] = ValidationDimensionAssessment(
            dimension="data_coverage",
            established=coverage_ok,
            summary=(
                f"Covered by {distinct_source_count} distinct source(s) "
                f"(expected >= {problem.expected_source_count})."
            ),
            confidence=min(1.0, distinct_source_count / max(1, problem.expected_source_count)),
            supporting_evidence_ids=evidence_ids if coverage_ok else [],
            gaps=(
                []
                if coverage_ok
                else [
                    f"Data coverage insufficient: {distinct_source_count} distinct source(s) "
                    f"vs {problem.expected_source_count} expected."
                ]
            ),
        )

        for assessment in assessments.values():
            cannot_be_established.extend(assessment.gaps)

        established_count = sum(1 for a in assessments.values() if a.established)
        scoped_notes: list[str] = []

        if len(evidence) == 0:
            state = ValidationState.INSUFFICIENT_EVIDENCE
            scoped_notes.append("No evidence items supplied; remains insufficient_evidence.")
        elif not existence_ok or not coverage_ok:
            if len(evidence) < 2:
                state = ValidationState.INSUFFICIENT_EVIDENCE
                scoped_notes.append("Single or missing source; insufficient_evidence.")
            else:
                state = ValidationState.CANDIDATE
                scoped_notes.append("Corroboration below expected source count; remains candidate.")
        elif established_count == len(assessments):
            state = ValidationState.VALIDATED
            scoped_notes.append("All validation dimensions established.")
        elif existence_ok and coverage_ok and established_count >= 4:
            state = ValidationState.SCOPED_VALIDATED
            if geo_ok:
                scoped_notes.append(f"Scoped to geography: {problem.geography}.")
            if time_ok:
                scoped_notes.append(f"Scoped to timeframe: {problem.timeframe}.")
        else:
            state = ValidationState.CANDIDATE
            scoped_notes.append("Insufficient dimensions established; remains candidate.")

        return ProblemValidationResult(
            problem_id=problem.problem_id,
            title=problem.title,
            validation_state=state,
            scoped_notes=scoped_notes,
            assessments=assessments,
            cannot_be_established=cannot_be_established,
            known_limitations=list(problem.known_limitations),
            rejected=state in (ValidationState.INSUFFICIENT_EVIDENCE, ValidationState.UNSUPPORTED),
            evidence_count=len(evidence),
            distinct_source_count=distinct_source_count,
        )

    def validate_batch(
        self,
        problems: list[ProblemValidationInput],
    ) -> list[ProblemValidationResult]:
        """Validate a batch of candidate problems."""
        return [self.validate(problem) for problem in problems]
