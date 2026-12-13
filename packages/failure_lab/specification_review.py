"""Independent specification review (PR 10.7).

Re-evaluates specification requirements against raw specification artifacts
independently of the original author, records the review path and inputs,
and discloses independence limitations.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import uuid4

from packages.failure_lab.research_review import (
    IndependenceLimitation,
    ReviewPathStep,
)
from packages.failure_lab.review_service import (
    IndependentReviewError,
    ReviewerIdentity,
)


@dataclass(frozen=True)
class SpecificationRequirement:
    """A single requirement in a specification under review."""

    requirement_id: str
    title: str
    description: str
    acceptance_criteria: tuple[str, ...] = ()
    priority: str = "must"


@dataclass(frozen=True)
class SpecificationArtifact:
    """An artifact (contract, data model, test plan, etc.) evaluated against a spec."""

    artifact_id: str
    artifact_type: str
    content: str
    provenance_ref: str = ""


@dataclass(frozen=True)
class RequirementCheck:
    """Result of evaluating a single specification requirement against artifacts."""

    requirement_id: str
    status: str  # "satisfied" | "partial" | "missing" | "conflicting"
    matched_artifact_ids: tuple[str, ...] = ()
    gaps: tuple[str, ...] = ()
    rationale: str = ""


@dataclass(frozen=True)
class SpecificationReviewReport:
    """Complete report of an independent specification review (PR 10.7)."""

    review_id: str
    spec_id: str
    reviewer: ReviewerIdentity
    producer_id: str
    recorded_inputs: dict[str, tuple[str, ...]]
    review_path: tuple[ReviewPathStep, ...]
    requirement_checks: tuple[RequirementCheck, ...]
    independence_limitations: tuple[IndependenceLimitation, ...]
    overall_status: str  # "approved" | "needs_revision" | "rejected"
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))


def _tokenize(text: str) -> set[str]:
    return {
        token.strip(".,;:!?()[]{}\"'").lower()
        for token in text.split()
        if len(token.strip(".,;:!?()[]{}\"'")) >= 3
    }


def _has_negation_conflict(req_text: str, artifact_text: str) -> bool:
    negations = ("not ", "never ", "no ", "forbidden ", "deprecated ", "removed ")
    req_neg = any(neg in req_text.lower() for neg in negations)
    art_neg = any(neg in artifact_text.lower() for neg in negations)
    return req_neg != art_neg


class IndependentSpecificationReviewer:
    """Evaluates specification requirements against raw artifacts independently."""

    def review(
        self,
        *,
        spec_id: str,
        reviewer: ReviewerIdentity,
        producer_id: str,
        requirements: Sequence[SpecificationRequirement],
        artifacts: Sequence[SpecificationArtifact] = (),
        declared_limitations: Sequence[IndependenceLimitation] = (),
    ) -> SpecificationReviewReport:
        if not spec_id.strip():
            raise IndependentReviewError("spec_id must not be empty")
        if not requirements:
            raise IndependentReviewError("requirements must not be empty")
        if reviewer.reviewer_id == producer_id or not reviewer.reviewer_id.strip():
            raise IndependentReviewError(
                "Specification review requires an independent reviewer distinct from producer_id"
            )

        review_path: list[ReviewPathStep] = [
            ReviewPathStep(
                step_index=1,
                action="validate_independence",
                input_ids=(reviewer.reviewer_id, producer_id),
                notes="Verified reviewer is independent of specification producer.",
            ),
            ReviewPathStep(
                step_index=2,
                action="collect_inputs",
                input_ids=tuple(a.artifact_id for a in artifacts),
                notes=f"Collected {len(requirements)} requirements and {len(artifacts)} artifacts.",
            ),
        ]

        checks: list[RequirementCheck] = []
        for req in requirements:
            checks.append(self._check_requirement(req, artifacts))

        review_path.append(
            ReviewPathStep(
                step_index=3,
                action="evaluate_requirements",
                input_ids=tuple(r.requirement_id for r in requirements),
                notes=f"Evaluated {len(checks)} requirements against artifacts.",
            )
        )

        overall_status = self._compute_overall_status(requirements, checks)
        review_path.append(
            ReviewPathStep(
                step_index=4,
                action="compute_verdict",
                input_ids=tuple(c.requirement_id for c in checks),
                notes=f"Overall specification review status: {overall_status}",
            )
        )

        limitations = list(declared_limitations)
        if not artifacts:
            limitations.append(
                IndependenceLimitation(
                    limitation_type="missing_artifacts",
                    description=(
                        "No specification artifacts were provided for independent verification."
                    ),
                    severity="high",
                )
            )

        return SpecificationReviewReport(
            review_id=f"spec-rev-{uuid4().hex[:12]}",
            spec_id=spec_id,
            reviewer=reviewer,
            producer_id=producer_id,
            recorded_inputs={
                "requirements": tuple(r.requirement_id for r in requirements),
                "artifacts": tuple(a.artifact_id for a in artifacts),
            },
            review_path=tuple(review_path),
            requirement_checks=tuple(checks),
            independence_limitations=tuple(limitations),
            overall_status=overall_status,
        )

    def _check_requirement(
        self,
        req: SpecificationRequirement,
        artifacts: Sequence[SpecificationArtifact],
    ) -> RequirementCheck:
        req_tokens = _tokenize(f"{req.title} {req.description}")
        matched_ids: list[str] = []
        conflicting = False

        for art in artifacts:
            art_tokens = _tokenize(art.content)
            overlap = req_tokens & art_tokens
            if len(overlap) >= 2 or (req_tokens and len(overlap) / len(req_tokens) >= 0.4):
                matched_ids.append(art.artifact_id)
                if _has_negation_conflict(req.description, art.content):
                    conflicting = True

        if conflicting:
            return RequirementCheck(
                requirement_id=req.requirement_id,
                status="conflicting",
                matched_artifact_ids=tuple(matched_ids),
                gaps=("Artifact content conflicts with requirement polarity.",),
                rationale="Detected negation/polarity conflict in matching artifacts.",
            )

        if not matched_ids:
            return RequirementCheck(
                requirement_id=req.requirement_id,
                status="missing",
                matched_artifact_ids=(),
                gaps=("No matching specification artifact found.",),
                rationale="Requirement has no supporting artifact coverage.",
            )

        # Check acceptance criteria coverage across matched artifacts
        matched_text = " ".join(
            a.content for a in artifacts if a.artifact_id in matched_ids
        )
        matched_tokens = _tokenize(matched_text)
        unmet_criteria: list[str] = []
        for criterion in req.acceptance_criteria:
            crit_tokens = _tokenize(criterion)
            if crit_tokens and len(crit_tokens & matched_tokens) == 0:
                unmet_criteria.append(criterion)

        if unmet_criteria:
            return RequirementCheck(
                requirement_id=req.requirement_id,
                status="partial",
                matched_artifact_ids=tuple(matched_ids),
                gaps=tuple(f"Unverified criterion: {c}" for c in unmet_criteria),
                rationale=(
                    "Requirement is partially covered; some acceptance criteria lack evidence."
                ),
            )

        return RequirementCheck(
            requirement_id=req.requirement_id,
            status="satisfied",
            matched_artifact_ids=tuple(matched_ids),
            gaps=(),
            rationale="Requirement and acceptance criteria are supported by artifacts.",
        )

    @staticmethod
    def _compute_overall_status(
        requirements: Sequence[SpecificationRequirement],
        checks: Sequence[RequirementCheck],
    ) -> str:
        priority_by_id = {r.requirement_id: r.priority for r in requirements}
        for check in checks:
            if check.status == "conflicting":
                return "rejected"
            if check.status == "missing" and priority_by_id.get(check.requirement_id) == "must":
                return "rejected"
        if any(c.status in ("partial", "missing") for c in checks):
            return "needs_revision"
        return "approved"
