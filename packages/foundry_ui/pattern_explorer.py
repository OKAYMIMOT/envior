"""Pattern Explorer backend models and service (PR 19.6)."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class EvidenceStatus(str, Enum):
    OBSERVED = "observed"
    INFERRED = "inferred"
    UNVERIFIED = "unverified"


class TransferTestStatus(str, Enum):
    UNTESTED = "untested"
    IN_PROGRESS = "in_progress"
    PASSED = "passed"
    FAILED = "failed"
    INCONCLUSIVE = "inconclusive"


class Mechanism(BaseModel):
    mechanism_id: str
    name: str
    source_domain: str
    description: str = ""
    evidence_status: EvidenceStatus = EvidenceStatus.UNVERIFIED
    confidence_score: float = Field(default=0.0, ge=0.0, le=1.0)
    evidence_refs: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class TransferAssumption(BaseModel):
    assumption_id: str
    statement: str
    criticality: str = "medium"
    validated: bool = False
    evidence_status: EvidenceStatus = EvidenceStatus.UNVERIFIED


class TransferTest(BaseModel):
    test_id: str
    title: str
    hypothesis: str
    status: TransferTestStatus = TransferTestStatus.UNTESTED
    outcome_summary: str = ""
    evidence_refs: list[str] = Field(default_factory=list)


class CrossDomainMatch(BaseModel):
    match_id: str
    mechanism_id: str
    target_domain: str
    target_problem: str
    similarity_score: float = Field(default=0.0, ge=0.0, le=1.0)
    uncertainty_note: str = "Unverified transfer; requires domain-specific validation."
    assumptions: list[TransferAssumption] = Field(default_factory=list)
    tests: list[TransferTest] = Field(default_factory=list)
    evidence_status: EvidenceStatus = EvidenceStatus.UNVERIFIED
    is_predictive: bool = False


class PatternExplorerService:
    """In-memory service for exploring mechanisms, cross-domain matches, assumptions, and tests."""

    def __init__(self) -> None:
        self._mechanisms: dict[str, Mechanism] = {}
        self._matches: dict[str, CrossDomainMatch] = {}

    def register_mechanism(self, mechanism: Mechanism) -> Mechanism:
        self._mechanisms[mechanism.mechanism_id] = mechanism
        return mechanism

    def get_mechanism(self, mechanism_id: str) -> Optional[Mechanism]:
        return self._mechanisms.get(mechanism_id)

    def list_mechanisms(self, source_domain: Optional[str] = None) -> list[Mechanism]:
        items = list(self._mechanisms.values())
        if source_domain is not None:
            items = [m for m in items if m.source_domain == source_domain]
        return items

    def add_cross_domain_match(self, match: CrossDomainMatch) -> CrossDomainMatch:
        if match.mechanism_id not in self._mechanisms:
            raise ValueError(f"Unknown mechanism_id: {match.mechanism_id}")
        has_passed_test = any(t.status == TransferTestStatus.PASSED for t in match.tests)
        if match.is_predictive and not has_passed_test:
            raise ValueError("CrossDomainMatch cannot be marked predictive without a passed transfer test.")
        self._matches[match.match_id] = match
        return match

    def get_match(self, match_id: str) -> Optional[CrossDomainMatch]:
        return self._matches.get(match_id)

    def list_matches(
        self,
        mechanism_id: Optional[str] = None,
        target_domain: Optional[str] = None,
    ) -> list[CrossDomainMatch]:
        items = list(self._matches.values())
        if mechanism_id is not None:
            items = [m for m in items if m.mechanism_id == mechanism_id]
        if target_domain is not None:
            items = [m for m in items if m.target_domain == target_domain]
        return items

    def add_assumption(self, match_id: str, assumption: TransferAssumption) -> CrossDomainMatch:
        match = self._matches.get(match_id)
        if match is None:
            raise ValueError(f"Unknown match_id: {match_id}")
        match.assumptions.append(assumption)
        return match

    def record_test_result(self, match_id: str, test: TransferTest) -> CrossDomainMatch:
        match = self._matches.get(match_id)
        if match is None:
            raise ValueError(f"Unknown match_id: {match_id}")
        for idx, existing in enumerate(match.tests):
            if existing.test_id == test.test_id:
                match.tests[idx] = test
                break
        else:
            match.tests.append(test)
        if any(t.status == TransferTestStatus.PASSED for t in match.tests):
            match.evidence_status = EvidenceStatus.OBSERVED
        return match
