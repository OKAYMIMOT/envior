from __future__ import annotations

from pydantic import BaseModel, Field


class ResearchArtifact(BaseModel):
    """Structured research output submitted for quality evaluation."""

    case_id: str
    required_topics: list[str] = Field(default_factory=list)
    covered_topics: list[str] = Field(default_factory=list)
    total_claims: int = Field(ge=0)
    traceable_claims: int = Field(ge=0)
    unsupported_claims: int = Field(ge=0)
    in_scope_claims: int = Field(ge=0)
    contradictions_detected: int = Field(default=0, ge=0)
    contradictions_resolved: int = Field(default=0, ge=0)


class EvaluationThresholds(BaseModel):
    """Thresholds used to accept or reject a research artifact."""

    min_overall_score: float = Field(default=0.70, ge=0.0, le=1.0)
    min_coverage: float = Field(default=0.60, ge=0.0, le=1.0)
    min_traceability: float = Field(default=0.70, ge=0.0, le=1.0)
    min_contradiction_handling: float = Field(default=0.50, ge=0.0, le=1.0)
    min_scope: float = Field(default=0.70, ge=0.0, le=1.0)
    min_unsupported_assertions_score: float = Field(default=0.75, ge=0.0, le=1.0)


class EvaluationResult(BaseModel):
    """Result of evaluating a single research artifact."""

    case_id: str
    overall_score: float
    dimension_scores: dict[str, float]
    accepted: bool
    rejection_reasons: list[str] = Field(default_factory=list)


class BenchmarkCase(BaseModel):
    """Labelled benchmark case for validating the evaluator."""

    artifact: ResearchArtifact
    expected_accepted: bool
    label: str = ""


class BenchmarkReport(BaseModel):
    """Aggregate report across labelled benchmark cases."""

    total_cases: int
    correct_predictions: int
    accuracy: float
    results: list[EvaluationResult]


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, round(value, 4)))


class ResearchQualityEvaluator:
    """Evaluates research quality across coverage, traceability, contradiction handling,
    scope, and unsupported assertions.
    """

    DEFAULT_WEIGHTS: dict[str, float] = {
        "coverage": 0.25,
        "traceability": 0.25,
        "contradiction_handling": 0.15,
        "scope": 0.15,
        "unsupported_assertions": 0.20,
    }

    def __init__(
        self,
        thresholds: EvaluationThresholds | None = None,
        weights: dict[str, float] | None = None,
    ) -> None:
        self.thresholds = thresholds or EvaluationThresholds()
        self.weights = weights or dict(self.DEFAULT_WEIGHTS)

    def _score_coverage(self, artifact: ResearchArtifact) -> float:
        if not artifact.required_topics:
            return 1.0
        required = {t.strip().lower() for t in artifact.required_topics if t.strip()}
        if not required:
            return 1.0
        covered = {t.strip().lower() for t in artifact.covered_topics if t.strip()}
        return _clamp(len(required & covered) / len(required))

    def _score_traceability(self, artifact: ResearchArtifact) -> float:
        if artifact.total_claims == 0:
            return 0.0
        return _clamp(min(artifact.traceable_claims, artifact.total_claims) / artifact.total_claims)

    def _score_contradiction_handling(self, artifact: ResearchArtifact) -> float:
        if artifact.contradictions_detected == 0:
            return 1.0
        resolved = min(artifact.contradictions_resolved, artifact.contradictions_detected)
        return _clamp(resolved / artifact.contradictions_detected)

    def _score_scope(self, artifact: ResearchArtifact) -> float:
        if artifact.total_claims == 0:
            return 0.0
        return _clamp(min(artifact.in_scope_claims, artifact.total_claims) / artifact.total_claims)

    def _score_unsupported_assertions(self, artifact: ResearchArtifact) -> float:
        if artifact.total_claims == 0:
            return 0.0
        unsupported = min(artifact.unsupported_claims, artifact.total_claims)
        return _clamp(1.0 - (unsupported / artifact.total_claims))

    def evaluate(self, artifact: ResearchArtifact) -> EvaluationResult:
        dimension_scores = {
            "coverage": self._score_coverage(artifact),
            "traceability": self._score_traceability(artifact),
            "contradiction_handling": self._score_contradiction_handling(artifact),
            "scope": self._score_scope(artifact),
            "unsupported_assertions": self._score_unsupported_assertions(artifact),
        }

        overall = _clamp(
            sum(dimension_scores[dim] * self.weights[dim] for dim in dimension_scores)
        )

        rejection_reasons: list[str] = []
        t = self.thresholds
        if overall < t.min_overall_score:
            rejection_reasons.append(
                f"overall_score {overall:.2f} below threshold {t.min_overall_score:.2f}"
            )
        if dimension_scores["coverage"] < t.min_coverage:
            rejection_reasons.append(
                f"coverage {dimension_scores['coverage']:.2f} below threshold {t.min_coverage:.2f}"
            )
        if dimension_scores["traceability"] < t.min_traceability:
            rejection_reasons.append(
                f"traceability {dimension_scores['traceability']:.2f} "
                f"below threshold {t.min_traceability:.2f}"
            )
        if dimension_scores["contradiction_handling"] < t.min_contradiction_handling:
            rejection_reasons.append(
                f"contradiction_handling {dimension_scores['contradiction_handling']:.2f} "
                f"below threshold {t.min_contradiction_handling:.2f}"
            )
        if dimension_scores["scope"] < t.min_scope:
            rejection_reasons.append(
                f"scope {dimension_scores['scope']:.2f} below threshold {t.min_scope:.2f}"
            )
        if dimension_scores["unsupported_assertions"] < t.min_unsupported_assertions_score:
            rejection_reasons.append(
                f"unsupported_assertions {dimension_scores['unsupported_assertions']:.2f} "
                f"below threshold {t.min_unsupported_assertions_score:.2f}"
            )

        return EvaluationResult(
            case_id=artifact.case_id,
            overall_score=overall,
            dimension_scores=dimension_scores,
            accepted=len(rejection_reasons) == 0,
            rejection_reasons=rejection_reasons,
        )

    def evaluate_benchmark(self, cases: list[BenchmarkCase]) -> BenchmarkReport:
        results = [self.evaluate(case.artifact) for case in cases]
        correct = sum(
            1
            for case, res in zip(cases, results, strict=True)
            if res.accepted == case.expected_accepted
        )
        accuracy = _clamp(correct / len(cases)) if cases else 1.0
        return BenchmarkReport(
            total_cases=len(cases),
            correct_predictions=correct,
            accuracy=accuracy,
            results=results,
        )
