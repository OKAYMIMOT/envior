"""Problem Explorer backend models and service (PR 19.3)."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class ValidationState(str, Enum):
    UNVALIDATED = "unvalidated"
    PARTIALLY_VALIDATED = "partially_validated"
    VALIDATED = "validated"
    CONTESTED = "contested"
    REFUTED = "refuted"


class SeverityLevel(str, Enum):
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    CRITICAL = "critical"


class EvidenceStatus(str, Enum):
    OBSERVED = "observed"
    INFERRED = "inferred"
    UNVERIFIED = "unverified"


class AffectedGroup(BaseModel):
    group_id: str
    name: str
    description: str = ""
    estimated_size: Optional[int] = Field(default=None, ge=0)
    impact_severity: SeverityLevel = SeverityLevel.MODERATE
    evidence_status: EvidenceStatus = EvidenceStatus.UNVERIFIED
    geographic_scope: Optional[str] = None


class ExistingSolution(BaseModel):
    solution_id: str
    name: str
    description: str = ""
    provider: Optional[str] = None
    maturity_level: str = "unknown"
    effectiveness_score: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    limitations: list[str] = Field(default_factory=list)
    evidence_status: EvidenceStatus = EvidenceStatus.UNVERIFIED


class ProblemDossier(BaseModel):
    problem_id: str
    title: str
    summary: str
    domain: str
    validation_state: ValidationState = ValidationState.UNVALIDATED
    confidence_score: float = Field(default=0.0, ge=0.0, le=1.0)
    uncertainty_notes: list[str] = Field(default_factory=list)
    affected_groups: list[AffectedGroup] = Field(default_factory=list)
    existing_solutions: list[ExistingSolution] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ProblemExplorerService:
    """In-memory service for managing problem dossiers, affected groups, validation, and solutions."""

    def __init__(self) -> None:
        self._dossiers: dict[str, ProblemDossier] = {}

    def register_dossier(self, dossier: ProblemDossier) -> ProblemDossier:
        self._dossiers[dossier.problem_id] = dossier
        return dossier

    def get_dossier(self, problem_id: str) -> Optional[ProblemDossier]:
        return self._dossiers.get(problem_id)

    def list_dossiers(
        self,
        domain: Optional[str] = None,
        validation_state: Optional[ValidationState] = None,
    ) -> list[ProblemDossier]:
        results = list(self._dossiers.values())
        if domain is not None:
            results = [d for d in results if d.domain == domain]
        if validation_state is not None:
            results = [d for d in results if d.validation_state == validation_state]
        return results

    def add_affected_group(self, problem_id: str, group: AffectedGroup) -> ProblemDossier:
        dossier = self._require_dossier(problem_id)
        dossier.affected_groups.append(group)
        dossier.updated_at = datetime.now(timezone.utc)
        return dossier

    def add_existing_solution(self, problem_id: str, solution: ExistingSolution) -> ProblemDossier:
        dossier = self._require_dossier(problem_id)
        dossier.existing_solutions.append(solution)
        dossier.updated_at = datetime.now(timezone.utc)
        return dossier

    def update_validation_state(
        self,
        problem_id: str,
        validation_state: ValidationState,
        confidence_score: float,
        uncertainty_notes: Optional[list[str]] = None,
    ) -> ProblemDossier:
        if not (0.0 <= confidence_score <= 1.0):
            raise ValueError("confidence_score must be between 0.0 and 1.0")
        dossier = self._require_dossier(problem_id)
        dossier.validation_state = validation_state
        dossier.confidence_score = confidence_score
        if uncertainty_notes is not None:
            dossier.uncertainty_notes = list(uncertainty_notes)
        dossier.updated_at = datetime.now(timezone.utc)
        return dossier

    def summarize_dossier(self, problem_id: str) -> dict[str, object]:
        dossier = self._require_dossier(problem_id)
        return {
            "problem_id": dossier.problem_id,
            "title": dossier.title,
            "domain": dossier.domain,
            "validation_state": dossier.validation_state.value,
            "confidence_score": dossier.confidence_score,
            "has_evidence": len(dossier.evidence_refs) > 0,
            "affected_group_count": len(dossier.affected_groups),
            "existing_solution_count": len(dossier.existing_solutions),
            "uncertainty_count": len(dossier.uncertainty_notes),
        }

    def _require_dossier(self, problem_id: str) -> ProblemDossier:
        dossier = self._dossiers.get(problem_id)
        if dossier is None:
            raise KeyError(f"Unknown problem_id: {problem_id}")
        return dossier
