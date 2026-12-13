"""PR 19.1 — Discovery Home: active investigations, candidate problems, and evidence quality."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional


class InvestigationStatus(str, Enum):
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"
    ARCHIVED = "archived"


class ProblemStatus(str, Enum):
    CANDIDATE = "candidate"
    VALIDATED = "validated"
    REJECTED = "rejected"
    HANDED_OFF = "handed_off"


class EvidenceQuality(str, Enum):
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    VERIFIED = "verified"


_QUALITY_SCORE: Dict[EvidenceQuality, float] = {
    EvidenceQuality.LOW: 0.25,
    EvidenceQuality.MODERATE: 0.50,
    EvidenceQuality.HIGH: 0.75,
    EvidenceQuality.VERIFIED: 1.00,
}


@dataclass(frozen=True)
class InvestigationSummary:
    investigation_id: str
    title: str
    status: InvestigationStatus = InvestigationStatus.ACTIVE
    domain: str = ""
    lead_agent: str = ""


@dataclass(frozen=True)
class CandidateProblem:
    problem_id: str
    investigation_id: str
    title: str
    status: ProblemStatus = ProblemStatus.CANDIDATE
    severity_score: float = 0.0
    affected_group: str = ""


@dataclass(frozen=True)
class EvidenceItem:
    evidence_id: str
    investigation_id: str
    claim: str
    quality: EvidenceQuality = EvidenceQuality.MODERATE
    corroborated: bool = False
    source_count: int = 1


@dataclass(frozen=True)
class DiscoveryHomeSnapshot:
    investigations: List[InvestigationSummary] = field(default_factory=list)
    candidate_problems: List[CandidateProblem] = field(default_factory=list)
    evidence_items: List[EvidenceItem] = field(default_factory=list)
    total_investigations: int = 0
    active_investigations_count: int = 0
    candidate_problems_count: int = 0
    validated_problems_count: int = 0
    high_quality_evidence_count: int = 0
    average_evidence_quality_score: float = 0.0


class DiscoveryHomeService:
    """In-memory service aggregating active investigations, candidate problems, and evidence quality."""

    def __init__(self) -> None:
        self._investigations: Dict[str, InvestigationSummary] = {}
        self._problems: Dict[str, CandidateProblem] = {}
        self._evidence: Dict[str, EvidenceItem] = {}

    def upsert_investigation(self, investigation: InvestigationSummary) -> None:
        self._investigations[investigation.investigation_id] = investigation

    def upsert_problem(self, problem: CandidateProblem) -> None:
        self._problems[problem.problem_id] = problem

    def upsert_evidence(self, evidence: EvidenceItem) -> None:
        self._evidence[evidence.evidence_id] = evidence

    def get_overview(self, investigation_id: Optional[str] = None) -> DiscoveryHomeSnapshot:
        investigations = [
            inv
            for inv in self._investigations.values()
            if investigation_id is None or inv.investigation_id == investigation_id
        ]
        problems = [
            prob
            for prob in self._problems.values()
            if investigation_id is None or prob.investigation_id == investigation_id
        ]
        evidence_items = [
            ev
            for ev in self._evidence.values()
            if investigation_id is None or ev.investigation_id == investigation_id
        ]

        active_investigations_count = sum(
            1 for inv in investigations if inv.status == InvestigationStatus.ACTIVE
        )
        candidate_problems_count = sum(
            1 for prob in problems if prob.status == ProblemStatus.CANDIDATE
        )
        validated_problems_count = sum(
            1 for prob in problems if prob.status == ProblemStatus.VALIDATED
        )
        high_quality_evidence_count = sum(
            1
            for ev in evidence_items
            if ev.quality in (EvidenceQuality.HIGH, EvidenceQuality.VERIFIED)
        )
        avg_quality = (
            round(
                sum(_QUALITY_SCORE[ev.quality] for ev in evidence_items) / len(evidence_items),
                4,
            )
            if evidence_items
            else 0.0
        )

        return DiscoveryHomeSnapshot(
            investigations=investigations,
            candidate_problems=problems,
            evidence_items=evidence_items,
            total_investigations=len(investigations),
            active_investigations_count=active_investigations_count,
            candidate_problems_count=candidate_problems_count,
            validated_problems_count=validated_problems_count,
            high_quality_evidence_count=high_quality_evidence_count,
            average_evidence_quality_score=avg_quality,
        )
