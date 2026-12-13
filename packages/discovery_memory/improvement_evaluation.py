"""PR 16.7 — Continuous improvement evaluation.

Compares performance before and after memory use, requiring benchmark evidence
and explicitly accounting for regressions before any improvement claim is accepted.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Sequence


class EvaluationVerdict(str, Enum):
    """Outcome of comparing before- and after-memory benchmark performance."""

    IMPROVED = "improved"
    REGRESSED = "regressed"
    MIXED = "mixed"
    NO_SIGNIFICANT_CHANGE = "no_significant_change"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


@dataclass(frozen=True)
class BenchmarkMetric:
    """A single benchmark metric measured before and after memory use."""

    name: str
    before_value: float
    after_value: float
    higher_is_better: bool = True
    unit: str = ""
    min_improvement_threshold: float = 0.0
    max_regression_tolerance: float = 0.0

    @property
    def raw_delta(self) -> float:
        return self.after_value - self.before_value

    @property
    def signed_improvement(self) -> float:
        """Positive means better, negative means worse."""
        return self.raw_delta if self.higher_is_better else -self.raw_delta

    @property
    def is_improved(self) -> bool:
        return self.signed_improvement > self.min_improvement_threshold

    @property
    def is_regressed(self) -> bool:
        return self.signed_improvement < -self.max_regression_tolerance


@dataclass(frozen=True)
class BenchmarkEvidence:
    """Reproducible benchmark evidence comparing before and after memory use."""

    benchmark_id: str
    suite_name: str
    before_run_id: str
    after_run_id: str
    sample_size: int
    metrics: tuple[BenchmarkMetric, ...]
    confounders: tuple[str, ...] = ()

    def validate(self) -> None:
        if not self.benchmark_id.strip():
            raise ValueError("benchmark_id must be non-empty")
        if not self.suite_name.strip():
            raise ValueError("suite_name must be non-empty")
        if not self.before_run_id.strip() or not self.after_run_id.strip():
            raise ValueError("before_run_id and after_run_id must be non-empty")
        if self.sample_size <= 0:
            raise ValueError("sample_size must be greater than 0")
        if not self.metrics:
            raise ValueError("BenchmarkEvidence must include at least one metric")


@dataclass(frozen=True)
class ImprovementClaim:
    """Evaluated comparison of performance before and after memory use."""

    claim_id: str
    memory_ids_used: tuple[str, ...]
    verdict: EvaluationVerdict
    improved_metrics: tuple[str, ...]
    regressed_metrics: tuple[str, ...]
    unchanged_metrics: tuple[str, ...]
    evidence: BenchmarkEvidence
    regression_accounted: bool
    evaluated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class ContinuousImprovementEvaluator:
    """Evaluates whether memory use produced genuine improvement without hidden regressions."""

    def __init__(self) -> None:
        self._evaluations: list[ImprovementClaim] = []

    def evaluate(
        self,
        claim_id: str,
        memory_ids_used: Sequence[str],
        evidence: BenchmarkEvidence,
    ) -> ImprovementClaim:
        if not claim_id.strip():
            raise ValueError("claim_id must be non-empty")
        evidence.validate()

        improved: list[str] = []
        regressed: list[str] = []
        unchanged: list[str] = []

        for metric in evidence.metrics:
            if metric.is_regressed:
                regressed.append(metric.name)
            elif metric.is_improved:
                improved.append(metric.name)
            else:
                unchanged.append(metric.name)

        if regressed and improved:
            verdict = EvaluationVerdict.MIXED
        elif regressed:
            verdict = EvaluationVerdict.REGRESSED
        elif improved:
            verdict = EvaluationVerdict.IMPROVED
        else:
            verdict = EvaluationVerdict.NO_SIGNIFICANT_CHANGE

        claim = ImprovementClaim(
            claim_id=claim_id,
            memory_ids_used=tuple(memory_ids_used),
            verdict=verdict,
            improved_metrics=tuple(improved),
            regressed_metrics=tuple(regressed),
            unchanged_metrics=tuple(unchanged),
            evidence=evidence,
            regression_accounted=True,
        )
        self._evaluations.append(claim)
        return claim

    def require_valid_improvement_claim(self, claim: ImprovementClaim) -> bool:
        """Verify that an improvement claim has benchmark evidence and zero regressions."""
        claim.evidence.validate()
        if not claim.regression_accounted:
            raise ValueError("Improvement claim must explicitly account for regressions")
        if claim.verdict != EvaluationVerdict.IMPROVED:
            raise ValueError(
                f"Claim {claim.claim_id} is not an accepted improvement (verdict={claim.verdict.value})"
            )
        if claim.regressed_metrics:
            raise ValueError(
                f"Claim {claim.claim_id} has regressed metrics: {claim.regressed_metrics}"
            )
        if not claim.improved_metrics:
            raise ValueError(f"Claim {claim.claim_id} has no improved metrics")
        return True

    def list_evaluations(self) -> list[ImprovementClaim]:
        return list(self._evaluations)
