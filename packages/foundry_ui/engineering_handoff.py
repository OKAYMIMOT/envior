"""Engineering Handoff service for Discovery Network / Foundry UI (PR 19.12).

Supports reviewing and approving EngineeringRequests, and inspecting ENVIOR
execution progress and artifacts while surfacing evidence and uncertainty caveats.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional


class HandoffReviewStatus(str, Enum):
    PENDING = "pending"
    UNDER_REVIEW = "under_review"
    APPROVED = "approved"
    CHANGES_REQUESTED = "changes_requested"
    REJECTED = "rejected"


class ArtifactKind(str, Enum):
    SPEC = "spec"
    DIFF = "diff"
    TEST_REPORT = "test_report"
    BUILD_LOG = "build_log"
    SECURITY_SCAN = "security_scan"
    BENCHMARK = "benchmark"


@dataclass
class EnviorArtifact:
    artifact_id: str
    kind: ArtifactKind
    title: str
    uri: str
    verified: bool = False
    evidence_summary: Optional[str] = None
    uncertainty_note: str = (
        "Artifact is unverified until reproducible test or scan evidence is attached."
    )


@dataclass
class EnviorProgressSnapshot:
    request_id: str
    stage: str
    completion_pct: float
    artifacts: List[EnviorArtifact] = field(default_factory=list)
    blockers: List[str] = field(default_factory=list)
    uncertainty_caveats: List[str] = field(
        default_factory=lambda: [
            "Progress estimates are observational and not predictive of final verification."
        ]
    )

    def __post_init__(self) -> None:
        self.completion_pct = max(0.0, min(100.0, float(self.completion_pct)))


@dataclass
class EngineeringRequestReview:
    request_id: str
    title: str
    problem_statement: str
    status: HandoffReviewStatus = HandoffReviewStatus.PENDING
    reviewer: Optional[str] = None
    rationale: str = ""
    evidence_refs: List[str] = field(default_factory=list)
    uncertainty_caveat: str = (
        "Approval does not imply production readiness without verified ENVIOR artifacts."
    )
    progress: Optional[EnviorProgressSnapshot] = None


class EngineeringHandoffService:
    """Manages EngineeringRequest reviews, approvals, and ENVIOR progress inspection."""

    def __init__(self) -> None:
        self._requests: Dict[str, EngineeringRequestReview] = {}

    def submit_request(
        self,
        request_id: str,
        title: str,
        problem_statement: str,
        evidence_refs: Optional[List[str]] = None,
    ) -> EngineeringRequestReview:
        if request_id in self._requests:
            raise ValueError(f"EngineeringRequest '{request_id}' already exists.")
        review = EngineeringRequestReview(
            request_id=request_id,
            title=title,
            problem_statement=problem_statement,
            evidence_refs=list(evidence_refs or []),
        )
        self._requests[request_id] = review
        return review

    def get_request(self, request_id: str) -> EngineeringRequestReview:
        if request_id not in self._requests:
            raise KeyError(f"EngineeringRequest '{request_id}' not found.")
        return self._requests[request_id]

    def review_request(
        self,
        request_id: str,
        status: HandoffReviewStatus,
        reviewer: str,
        rationale: str = "",
    ) -> EngineeringRequestReview:
        if not reviewer or not reviewer.strip():
            raise ValueError("Reviewer must be a non-empty string.")
        review = self.get_request(request_id)
        review.status = status
        review.reviewer = reviewer.strip()
        review.rationale = rationale
        return review

    def approve_request(
        self,
        request_id: str,
        reviewer: str,
        rationale: str = "",
    ) -> EngineeringRequestReview:
        return self.review_request(
            request_id=request_id,
            status=HandoffReviewStatus.APPROVED,
            reviewer=reviewer,
            rationale=rationale,
        )

    def update_progress(
        self,
        request_id: str,
        stage: str,
        completion_pct: float,
        artifacts: Optional[List[EnviorArtifact]] = None,
        blockers: Optional[List[str]] = None,
        uncertainty_caveats: Optional[List[str]] = None,
    ) -> EnviorProgressSnapshot:
        review = self.get_request(request_id)
        snapshot = EnviorProgressSnapshot(
            request_id=request_id,
            stage=stage,
            completion_pct=completion_pct,
            artifacts=list(artifacts or []),
            blockers=list(blockers or []),
        )
        if uncertainty_caveats is not None:
            snapshot.uncertainty_caveats = list(uncertainty_caveats)
        review.progress = snapshot
        return snapshot

    def inspect_progress(self, request_id: str) -> Optional[EnviorProgressSnapshot]:
        return self.get_request(request_id).progress

    def list_artifacts(
        self, request_id: str, verified_only: bool = False
    ) -> List[EnviorArtifact]:
        progress = self.inspect_progress(request_id)
        if progress is None:
            return []
        if verified_only:
            return [a for a in progress.artifacts if a.verified]
        return list(progress.artifacts)

    def list_requests(
        self, status: Optional[HandoffReviewStatus] = None
    ) -> List[EngineeringRequestReview]:
        items = list(self._requests.values())
        if status is not None:
            items = [r for r in items if r.status == status]
        return items

    def summary(self) -> Dict[str, object]:
        by_status: Dict[str, int] = {s.value: 0 for s in HandoffReviewStatus}
        total_artifacts = 0
        verified_artifacts = 0
        for req in self._requests.values():
            by_status[req.status.value] += 1
            if req.progress is not None:
                total_artifacts += len(req.progress.artifacts)
                verified_artifacts += sum(1 for a in req.progress.artifacts if a.verified)
        return {
            "total_requests": len(self._requests),
            "by_status": by_status,
            "total_artifacts": total_artifacts,
            "verified_artifacts": verified_artifacts,
            "uncertainty_caveat": (
                "Handoff status reflects review state only; unverified artifacts do not "
                "constitute production readiness."
            ),
        }
