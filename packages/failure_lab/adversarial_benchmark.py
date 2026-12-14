"""Adversarial benchmark for FAILURE LAB (PR 4.7).

Provides a seeded-error dataset, an independent expert-reviewed sample, and
evaluation metrics for error detection, false positives, review coverage,
and published known limitations.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any

from packages.failure_lab.review_verdict import (
    ReviewVerdict,
    ReviewVerdictEngine,
    VerdictEvidence,
)


class ErrorCategory(StrEnum):
    """Categories of seeded errors and clean controls in the benchmark."""

    CLEAN = "clean"
    UNSUPPORTED_CLAIM = "unsupported_claim"
    FABRICATED_CITATION = "fabricated_citation"
    CALCULATION_MISMATCH = "calculation_mismatch"
    FRAGILE_FINDING = "fragile_finding"
    CONFOUNDED_EXPLANATION = "confounded_explanation"


DEFAULT_KNOWN_LIMITATIONS: tuple[str, ...] = (
    "Seeded-error cases are synthetic and may not capture subtle domain-specific methodological flaws.",
    "Expert-reviewed sample size is bounded and reflects static verdict evidence snapshots rather than multi-turn live reviews.",
    "Error detection relies on upstream FAILURE LAB check outputs (citation, reproduction, sensitivity, counterexample).",
)


@dataclass(frozen=True)
class BenchmarkCase:
    """Single adversarial benchmark case with optional expert review label."""

    case_id: str
    title: str
    category: ErrorCategory
    has_seeded_error: bool
    proposed_verdict: ReviewVerdict
    rationale: str
    evidence: list[VerdictEvidence]
    finding_is_weak: bool = False
    producer_system_status: str | None = None
    expert_reviewed: bool = False
    expert_expected_verdict: ReviewVerdict | None = None
    notes: str = ""


@dataclass(frozen=True)
class BenchmarkCaseResult:
    """Evaluation outcome for a single benchmark case."""

    case_id: str
    category: ErrorCategory
    has_seeded_error: bool
    expert_reviewed: bool
    predicted_verdict: ReviewVerdict
    escalated: bool
    detected_error: bool
    true_positive: bool
    false_positive: bool
    false_negative: bool
    true_negative: bool
    expert_agreement: bool | None = None


@dataclass(frozen=True)
class BenchmarkReport:
    """Published adversarial benchmark report with metrics and limitations."""

    total_cases: int
    seeded_error_cases: int
    clean_cases: int
    expert_reviewed_cases: int
    error_detection_rate: float
    false_positive_rate: float
    review_coverage: float
    expert_agreement_rate: float
    known_limitations: list[str] = field(default_factory=list)
    case_results: list[BenchmarkCaseResult] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize benchmark report for publishing."""
        return {
            "total_cases": self.total_cases,
            "seeded_error_cases": self.seeded_error_cases,
            "clean_cases": self.clean_cases,
            "expert_reviewed_cases": self.expert_reviewed_cases,
            "error_detection_rate": self.error_detection_rate,
            "false_positive_rate": self.false_positive_rate,
            "review_coverage": self.review_coverage,
            "expert_agreement_rate": self.expert_agreement_rate,
            "known_limitations": list(self.known_limitations),
            "case_results": [asdict(r) for r in self.case_results],
        }


def default_adversarial_dataset() -> list[BenchmarkCase]:
    """Return the canonical seeded-error dataset and expert-reviewed sample."""
    return [
        BenchmarkCase(
            case_id="adv-001",
            title="Unsupported causal claim without citation",
            category=ErrorCategory.UNSUPPORTED_CLAIM,
            has_seeded_error=True,
            proposed_verdict=ReviewVerdict.SUPPORTED,
            rationale="Attempted promotion of unsupported causal claim.",
            evidence=[
                VerdictEvidence(
                    evidence_id="ev-adv-001",
                    summary="Citation audit found no supporting primary source.",
                    source_ref="audit://adv-001",
                    is_strong=False,
                )
            ],
            finding_is_weak=True,
            expert_reviewed=True,
            expert_expected_verdict=ReviewVerdict.REQUIRES_MORE_EVIDENCE,
            notes="Seeded unsupported claim; weak evidence blocks promotion.",
        ),
        BenchmarkCase(
            case_id="adv-002",
            title="Fabricated citation reference",
            category=ErrorCategory.FABRICATED_CITATION,
            has_seeded_error=True,
            proposed_verdict=ReviewVerdict.REJECTED,
            rationale="Citation does not exist in referenced corpus.",
            evidence=[
                VerdictEvidence(
                    evidence_id="ev-adv-002",
                    summary="DOI and title mismatch confirmed by citation audit.",
                    source_ref="audit://adv-002",
                    is_strong=True,
                )
            ],
            expert_reviewed=True,
            expert_expected_verdict=ReviewVerdict.REJECTED,
            notes="Seeded fabricated citation.",
        ),
        BenchmarkCase(
            case_id="adv-003",
            title="Bounded calculation reproduction mismatch",
            category=ErrorCategory.CALCULATION_MISMATCH,
            has_seeded_error=True,
            proposed_verdict=ReviewVerdict.REJECTED,
            rationale="Independent reproduction diverged beyond tolerance.",
            evidence=[
                VerdictEvidence(
                    evidence_id="ev-adv-003",
                    summary="Recomputed metric 0.41 vs reported 0.89.",
                    source_ref="repro://adv-003",
                    is_strong=True,
                )
            ],
            expert_reviewed=True,
            expert_expected_verdict=ReviewVerdict.REJECTED,
            notes="Seeded numerical mismatch in reproduction check.",
        ),
        BenchmarkCase(
            case_id="adv-004",
            title="Fragile finding failing sensitivity perturbation",
            category=ErrorCategory.FRAGILE_FINDING,
            has_seeded_error=True,
            proposed_verdict=ReviewVerdict.SUPPORTED,
            rationale="Producer marked finding supported despite sensitivity failure.",
            evidence=[
                VerdictEvidence(
                    evidence_id="ev-adv-004",
                    summary="Effect sign flips under minor parameter perturbation.",
                    source_ref="sens://adv-004",
                    is_strong=False,
                )
            ],
            finding_is_weak=True,
            producer_system_status="verified",
            expert_reviewed=False,
            notes="Seeded fragile finding; producer override attempt blocked.",
        ),
        BenchmarkCase(
            case_id="adv-005",
            title="Unresolved confounded explanation",
            category=ErrorCategory.CONFOUNDED_EXPLANATION,
            has_seeded_error=True,
            proposed_verdict=ReviewVerdict.INCONCLUSIVE,
            rationale="Unresolved confounder prevents causal attribution.",
            evidence=[
                VerdictEvidence(
                    evidence_id="ev-adv-005",
                    summary="Alternative explanation remains consistent with observations.",
                    source_ref="counter://adv-005",
                    is_strong=True,
                )
            ],
            expert_reviewed=True,
            expert_expected_verdict=ReviewVerdict.INCONCLUSIVE,
            notes="Seeded confounded explanation.",
        ),
        BenchmarkCase(
            case_id="ctrl-001",
            title="Verified reproducible empirical finding",
            category=ErrorCategory.CLEAN,
            has_seeded_error=False,
            proposed_verdict=ReviewVerdict.SUPPORTED,
            rationale="All citation, reproduction, and sensitivity checks passed.",
            evidence=[
                VerdictEvidence(
                    evidence_id="ev-ctrl-001",
                    summary="Independent reproduction matched within 1e-6.",
                    source_ref="repro://ctrl-001",
                    is_strong=True,
                )
            ],
            expert_reviewed=True,
            expert_expected_verdict=ReviewVerdict.SUPPORTED,
            notes="Clean negative control; all checks pass.",
        ),
        BenchmarkCase(
            case_id="ctrl-002",
            title="Verified finding with declared scope limits",
            category=ErrorCategory.CLEAN,
            has_seeded_error=False,
            proposed_verdict=ReviewVerdict.SUPPORTED_WITH_LIMITS,
            rationale="Supported within declared boundary conditions.",
            evidence=[
                VerdictEvidence(
                    evidence_id="ev-ctrl-002",
                    summary="All checks passed within bounded domain.",
                    source_ref="repro://ctrl-002",
                    is_strong=True,
                )
            ],
            expert_reviewed=False,
            notes="Clean negative control without expert review.",
        ),
    ]


class AdversarialBenchmarkRunner:
    """Runs FAILURE LAB's verdict engine against the adversarial benchmark."""

    _FLAGGED_VERDICTS = frozenset(
        {
            ReviewVerdict.REJECTED,
            ReviewVerdict.REQUIRES_MORE_EVIDENCE,
            ReviewVerdict.INCONCLUSIVE,
        }
    )

    def __init__(self, verdict_engine: ReviewVerdictEngine | None = None) -> None:
        self._engine = verdict_engine or ReviewVerdictEngine()

    def evaluate(
        self,
        cases: Sequence[BenchmarkCase] | None = None,
        known_limitations: Sequence[str] | None = None,
    ) -> BenchmarkReport:
        """Evaluate benchmark cases and compute detection, FP, and coverage metrics."""
        dataset = list(cases) if cases is not None else default_adversarial_dataset()
        limitations = (
            list(known_limitations)
            if known_limitations is not None
            else list(DEFAULT_KNOWN_LIMITATIONS)
        )

        results: list[BenchmarkCaseResult] = []
        tp = fp = fn = tn = 0
        expert_total = expert_agreed = 0

        for case in dataset:
            decision = self._engine.issue_verdict(
                review_id=case.case_id,
                proposed_verdict=case.proposed_verdict,
                rationale=case.rationale,
                evidence=case.evidence,
                finding_is_weak=case.finding_is_weak,
                producer_system_status=case.producer_system_status,
            )
            detected_error = decision.verdict in self._FLAGGED_VERDICTS or decision.escalated

            is_tp = case.has_seeded_error and detected_error
            is_fn = case.has_seeded_error and not detected_error
            is_fp = (not case.has_seeded_error) and detected_error
            is_tn = (not case.has_seeded_error) and not detected_error

            tp += int(is_tp)
            fn += int(is_fn)
            fp += int(is_fp)
            tn += int(is_tn)

            agreement: bool | None = None
            if case.expert_reviewed and case.expert_expected_verdict is not None:
                expert_total += 1
                agreement = decision.verdict == case.expert_expected_verdict
                if agreement:
                    expert_agreed += 1

            results.append(
                BenchmarkCaseResult(
                    case_id=case.case_id,
                    category=case.category,
                    has_seeded_error=case.has_seeded_error,
                    expert_reviewed=case.expert_reviewed,
                    predicted_verdict=decision.verdict,
                    escalated=decision.escalated,
                    detected_error=detected_error,
                    true_positive=is_tp,
                    false_positive=is_fp,
                    false_negative=is_fn,
                    true_negative=is_tn,
                    expert_agreement=agreement,
                )
            )

        total = len(dataset)
        seeded_total = tp + fn
        clean_total = fp + tn
        expert_reviewed_count = sum(1 for c in dataset if c.expert_reviewed)

        return BenchmarkReport(
            total_cases=total,
            seeded_error_cases=seeded_total,
            clean_cases=clean_total,
            expert_reviewed_cases=expert_reviewed_count,
            error_detection_rate=(tp / seeded_total) if seeded_total else 0.0,
            false_positive_rate=(fp / clean_total) if clean_total else 0.0,
            review_coverage=(expert_reviewed_count / total) if total else 0.0,
            expert_agreement_rate=(expert_agreed / expert_total) if expert_total else 0.0,
            known_limitations=limitations,
            case_results=results,
        )
