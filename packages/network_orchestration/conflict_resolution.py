"""Conflict and disagreement resolution for Discovery Network orchestration (PR 10.4).

Preserves competing findings, requests additional evidence or independent review,
and explicitly forbids forcing consensus by majority vote so contradictory outputs
remain visible with evidence and resolution status.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from packages.network_orchestration.task_router import TaskProvenance, TaskResult


class ResolutionStatus(StrEnum):
    """Lifecycle status of a recorded conflict or disagreement."""

    OPEN = "open"
    EVIDENCE_REQUESTED = "evidence_requested"
    INDEPENDENT_REVIEW_REQUESTED = "independent_review_requested"
    RESOLVED_WITH_EVIDENCE = "resolved_with_evidence"
    UNRESOLVED_DISAGREEMENT = "unresolved_disagreement"


class ReviewRequestType(StrEnum):
    """Type of follow-up action requested to address a conflict."""

    ADDITIONAL_EVIDENCE = "additional_evidence"
    INDEPENDENT_REVIEW = "independent_review"


class ResolutionMethod(StrEnum):
    """Permitted evidence-backed resolution methods (never majority vote)."""

    EVIDENCE_SYNTHESIS = "evidence_synthesis"
    INDEPENDENT_REVIEW = "independent_review"
    EXPERIMENT_VERIFICATION = "experiment_verification"
    DEFERRED_DISAGREEMENT = "deferred_disagreement"


class ConflictNotFoundError(KeyError):
    """Raised when a conflict_id or follow-up request_id is not found."""


class MajorityVoteForbiddenError(ValueError):
    """Raised when an attempt is made to force consensus by majority vote."""


_FORBIDDEN_VOTE_TERMS = frozenset(
    {"majority_vote", "majority", "vote", "voting", "plurality", "forced_consensus"}
)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True)
class EvidenceItem:
    """Evidence supporting a finding or submitted during conflict follow-up."""

    source: str
    summary: str
    confidence: float = 0.5
    evidence_id: str = field(default_factory=lambda: f"ev-{uuid4().hex[:12]}")
    provenance: TaskProvenance | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    recorded_at: str = field(default_factory=_utc_now)

    def __post_init__(self) -> None:
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError(f"confidence must be between 0.0 and 1.0, got {self.confidence}")


@dataclass(frozen=True)
class CompetingFinding:
    """A preserved finding from a system participating in a disagreement."""

    system_id: str
    claim: str
    stance: str
    evidence: tuple[EvidenceItem, ...] = field(default_factory=tuple)
    confidence: float = 0.5
    finding_id: str = field(default_factory=lambda: f"find-{uuid4().hex[:12]}")
    provenance: TaskProvenance | None = None
    task_id: str | None = None
    recorded_at: str = field(default_factory=_utc_now)

    def __post_init__(self) -> None:
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError(f"confidence must be between 0.0 and 1.0, got {self.confidence}")


@dataclass
class FollowUpRequest:
    """Request for additional evidence or independent review on a conflict."""

    conflict_id: str
    request_type: ReviewRequestType
    reason: str
    requested_questions: list[str] = field(default_factory=list)
    target_system_id: str | None = None
    request_id: str = field(default_factory=lambda: f"req-{uuid4().hex[:12]}")
    fulfilled: bool = False
    response_evidence: list[EvidenceItem] = field(default_factory=list)
    created_at: str = field(default_factory=_utc_now)
    fulfilled_at: str | None = None


@dataclass
class ConflictRecord:
    """Full record of a conflict with all competing findings preserved."""

    topic: str
    investigation_id: str
    findings: list[CompetingFinding]
    conflict_id: str = field(default_factory=lambda: f"conf-{uuid4().hex[:12]}")
    status: ResolutionStatus = ResolutionStatus.OPEN
    follow_up_requests: list[FollowUpRequest] = field(default_factory=list)
    resolution_summary: str | None = None
    resolution_method: ResolutionMethod | None = None
    supporting_evidence_ids: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=_utc_now)
    updated_at: str = field(default_factory=_utc_now)

    @property
    def distinct_stances(self) -> set[str]:
        """Return the set of distinct stances across all preserved findings."""
        return {f.stance for f in self.findings}

    @property
    def has_contradiction(self) -> bool:
        """Return True when competing findings hold at least two distinct stances."""
        return len(self.distinct_stances) > 1


class ConflictResolver:
    """Manages conflicting findings without erasing dissent or forcing majority vote."""

    def __init__(self) -> None:
        self._conflicts: dict[str, ConflictRecord] = {}

    def register_conflict(
        self,
        topic: str,
        investigation_id: str,
        findings: list[CompetingFinding],
        conflict_id: str | None = None,
    ) -> ConflictRecord:
        """Register a conflict while preserving every competing finding."""
        if len(findings) < 2:
            raise ValueError("A conflict requires at least two competing findings.")

        record = ConflictRecord(
            topic=topic,
            investigation_id=investigation_id,
            findings=list(findings),
            conflict_id=conflict_id or f"conf-{uuid4().hex[:12]}",
        )
        self._conflicts[record.conflict_id] = record
        return record

    def detect_and_register_from_results(
        self,
        topic: str,
        results: list[TaskResult],
        *,
        claim_key: str = "claim",
        stance_key: str = "stance",
        confidence_key: str = "confidence",
        evidence_key: str = "evidence",
    ) -> ConflictRecord | None:
        """Detect contradictory TaskResult outputs and register a ConflictRecord.

        Returns None if all results agree on stance (fewer than 2 distinct stances).
        """
        if len(results) < 2:
            return None

        findings: list[CompetingFinding] = []
        for result in results:
            stance = str(result.output.get(stance_key, "unspecified"))
            claim = str(result.output.get(claim_key, topic))
            confidence = float(result.output.get(confidence_key, 0.5))
            raw_evidence = result.output.get(evidence_key, [])
            evidence_items: list[EvidenceItem] = []
            for item in raw_evidence:
                if isinstance(item, EvidenceItem):
                    evidence_items.append(item)
                elif isinstance(item, dict):
                    evidence_items.append(
                        EvidenceItem(
                            source=str(item.get("source", result.system_id)),
                            summary=str(item.get("summary", "")),
                            confidence=float(item.get("confidence", confidence)),
                            provenance=result.provenance,
                            metadata={
                                k: v
                                for k, v in item.items()
                                if k not in {"source", "summary", "confidence"}
                            },
                        )
                    )
                else:
                    evidence_items.append(
                        EvidenceItem(
                            source=result.system_id,
                            summary=str(item),
                            confidence=confidence,
                            provenance=result.provenance,
                        )
                    )

            findings.append(
                CompetingFinding(
                    system_id=result.system_id,
                    claim=claim,
                    stance=stance,
                    evidence=tuple(evidence_items),
                    confidence=confidence,
                    provenance=result.provenance,
                    task_id=result.task_id,
                )
            )

        distinct_stances = {f.stance for f in findings}
        if len(distinct_stances) < 2:
            return None

        investigation_id = results[0].provenance.investigation_id
        return self.register_conflict(
            topic=topic,
            investigation_id=investigation_id,
            findings=findings,
        )

    def add_finding(self, conflict_id: str, finding: CompetingFinding) -> ConflictRecord:
        """Append a new competing finding without removing or mutating prior findings."""
        record = self.get_conflict(conflict_id)
        record.findings.append(finding)
        record.updated_at = _utc_now()
        return record

    def request_additional_evidence(
        self,
        conflict_id: str,
        reason: str,
        requested_questions: list[str] | None = None,
        target_system_id: str | None = None,
    ) -> FollowUpRequest:
        """Request additional evidence to clarify a conflict."""
        record = self.get_conflict(conflict_id)
        req = FollowUpRequest(
            conflict_id=conflict_id,
            request_type=ReviewRequestType.ADDITIONAL_EVIDENCE,
            reason=reason,
            requested_questions=list(requested_questions or []),
            target_system_id=target_system_id,
        )
        record.follow_up_requests.append(req)
        record.status = ResolutionStatus.EVIDENCE_REQUESTED
        record.updated_at = _utc_now()
        return req

    def request_independent_review(
        self,
        conflict_id: str,
        reason: str,
        reviewer_system_id: str | None = None,
        requested_questions: list[str] | None = None,
    ) -> FollowUpRequest:
        """Request an independent review for a conflict."""
        record = self.get_conflict(conflict_id)
        req = FollowUpRequest(
            conflict_id=conflict_id,
            request_type=ReviewRequestType.INDEPENDENT_REVIEW,
            reason=reason,
            requested_questions=list(requested_questions or []),
            target_system_id=reviewer_system_id,
        )
        record.follow_up_requests.append(req)
        record.status = ResolutionStatus.INDEPENDENT_REVIEW_REQUESTED
        record.updated_at = _utc_now()
        return req

    def submit_follow_up_evidence(
        self,
        conflict_id: str,
        request_id: str,
        evidence: list[EvidenceItem],
    ) -> FollowUpRequest:
        """Attach evidence to an open follow-up request."""
        if not evidence:
            raise ValueError(
                "At least one EvidenceItem is required to fulfill a follow-up request."
            )

        record = self.get_conflict(conflict_id)
        for req in record.follow_up_requests:
            if req.request_id == request_id:
                req.response_evidence.extend(evidence)
                req.fulfilled = True
                req.fulfilled_at = _utc_now()
                record.updated_at = _utc_now()
                return req
        raise ConflictNotFoundError(
            f"Follow-up request '{request_id}' not found in '{conflict_id}'"
        )

    def resolve_conflict(
        self,
        conflict_id: str,
        method: ResolutionMethod | str,
        resolution_summary: str,
        supporting_evidence_ids: list[str] | None = None,
    ) -> ConflictRecord:
        """Resolve or defer a conflict while preserving all competing findings.

        Forcing consensus by majority vote is strictly forbidden.
        """
        raw_method = (
            method.value
            if isinstance(method, ResolutionMethod)
            else str(method).strip().lower()
        )
        if raw_method in _FORBIDDEN_VOTE_TERMS or "vote" in raw_method:
            raise MajorityVoteForbiddenError(
                "Forcing consensus by majority vote is forbidden; use evidence synthesis, "
                "independent review, experiment verification, or defer disagreement."
            )

        try:
            resolved_method = ResolutionMethod(raw_method)
        except ValueError as exc:
            raise ValueError(f"Unsupported resolution method: {method!r}") from exc

        record = self.get_conflict(conflict_id)
        evidence_ids = list(supporting_evidence_ids or [])

        if resolved_method == ResolutionMethod.DEFERRED_DISAGREEMENT:
            record.status = ResolutionStatus.UNRESOLVED_DISAGREEMENT
        else:
            known_evidence_ids = self._collect_evidence_ids(record)
            if not evidence_ids:
                raise ValueError(
                    "Evidence-backed resolution requires at least one supporting_evidence_id."
                )
            unknown_ids = [eid for eid in evidence_ids if eid not in known_evidence_ids]
            if unknown_ids:
                raise ValueError(f"Unknown supporting_evidence_ids: {unknown_ids}")
            record.status = ResolutionStatus.RESOLVED_WITH_EVIDENCE

        record.resolution_method = resolved_method
        record.resolution_summary = resolution_summary
        record.supporting_evidence_ids = evidence_ids
        record.updated_at = _utc_now()
        return record

    def get_conflict(self, conflict_id: str) -> ConflictRecord:
        """Return a ConflictRecord by ID."""
        if conflict_id not in self._conflicts:
            raise ConflictNotFoundError(f"Conflict '{conflict_id}' not found")
        return self._conflicts[conflict_id]

    def list_conflicts(
        self,
        *,
        investigation_id: str | None = None,
        status: ResolutionStatus | None = None,
    ) -> list[ConflictRecord]:
        """List conflicts filtered optionally by investigation_id and/or status."""
        results = list(self._conflicts.values())
        if investigation_id is not None:
            results = [c for c in results if c.investigation_id == investigation_id]
        if status is not None:
            results = [c for c in results if c.status == status]
        return results

    def get_visible_report(self, conflict_id: str) -> dict[str, Any]:
        """Return a transparent report keeping all contradictory outputs visible."""
        record = self.get_conflict(conflict_id)
        return {
            "conflict_id": record.conflict_id,
            "topic": record.topic,
            "investigation_id": record.investigation_id,
            "status": record.status.value,
            "has_contradiction": record.has_contradiction,
            "distinct_stances": sorted(record.distinct_stances),
            "competing_findings": [
                {
                    "finding_id": f.finding_id,
                    "system_id": f.system_id,
                    "claim": f.claim,
                    "stance": f.stance,
                    "confidence": f.confidence,
                    "task_id": f.task_id,
                    "evidence": [
                        {
                            "evidence_id": e.evidence_id,
                            "source": e.source,
                            "summary": e.summary,
                            "confidence": e.confidence,
                        }
                        for e in f.evidence
                    ],
                }
                for f in record.findings
            ],
            "follow_up_requests": [
                {
                    "request_id": r.request_id,
                    "request_type": r.request_type.value,
                    "reason": r.reason,
                    "target_system_id": r.target_system_id,
                    "fulfilled": r.fulfilled,
                    "response_evidence_ids": [e.evidence_id for e in r.response_evidence],
                }
                for r in record.follow_up_requests
            ],
            "resolution_method": (
                record.resolution_method.value if record.resolution_method else None
            ),
            "resolution_summary": record.resolution_summary,
            "supporting_evidence_ids": list(record.supporting_evidence_ids),
        }

    @staticmethod
    def _collect_evidence_ids(record: ConflictRecord) -> set[str]:
        ids: set[str] = set()
        for finding in record.findings:
            for item in finding.evidence:
                ids.add(item.evidence_id)
        for req in record.follow_up_requests:
            for item in req.response_evidence:
                ids.add(item.evidence_id)
        return ids
