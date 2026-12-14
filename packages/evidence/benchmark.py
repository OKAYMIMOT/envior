"""EVIDENCE benchmark and baseline evaluation (PR 3.8).

Evaluates source recall, citation precision, claim support, contradiction
detection, and synthesis quality, and publishes baseline comparisons and
failure analysis.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class FailureCategory(StrEnum):
    """Categories of benchmark evaluation failures."""

    MISSED_SOURCE = "missed_source"
    IMPRECISE_CITATION = "imprecise_citation"
    UNSUPPORTED_CLAIM = "unsupported_claim"
    MISSED_CONTRADICTION = "missed_contradiction"
    FALSE_CONTRADICTION = "false_contradiction"
    LOW_SYNTHESIS_QUALITY = "low_synthesis_quality"
    MISSED_CLAIM = "missed_claim"
    UNREJECTED_UNSUPPORTED_CLAIM = "unrejected_unsupported_claim"


@dataclass(frozen=True)
class BenchmarkCase:
    """Ground-truth benchmark case for EVIDENCE evaluation."""

    case_id: str
    topic: str
    expected_source_ids: tuple[str, ...]
    expected_citations: tuple[str, ...] = ()
    expected_contradictions: tuple[str, ...] = ()
    expected_synthesis_terms: tuple[str, ...] = ()
    expected_claims: tuple[str, ...] = ()
    expected_unsupported_claims: tuple[str, ...] = ()


@dataclass(frozen=True)
class BenchmarkPrediction:
    """System output for a single benchmark case."""

    case_id: str
    retrieved_source_ids: tuple[str, ...]
    predicted_citations: tuple[str, ...] = ()
    supported_claim_count: int = 0
    total_claim_count: int = 0
    detected_contradictions: tuple[str, ...] = ()
    synthesis_text: str = ""
    synthesis_quality_override: float | None = None
    extracted_claims: tuple[str, ...] = ()
    rejected_unsupported_claims: tuple[str, ...] = ()


@dataclass(frozen=True)
class FailureAnalysisEntry:
    """Structured failure record for a benchmark case."""

    case_id: str
    category: FailureCategory
    detail: str


@dataclass(frozen=True)
class CaseEvaluation:
    """Evaluation metrics and failures for a single benchmark case."""

    case_id: str
    source_recall: float
    citation_precision: float
    claim_support: float
    contradiction_f1: float
    synthesis_quality: float
    failures: tuple[FailureAnalysisEntry, ...] = ()
    claim_extraction_f1: float = 1.0
    unsupported_claim_rejection_rate: float = 1.0


@dataclass(frozen=True)
class BenchmarkSummary:
    """Aggregated benchmark metrics across all evaluated cases."""

    system_name: str
    total_cases: int
    mean_source_recall: float
    mean_citation_precision: float
    mean_claim_support: float
    mean_contradiction_f1: float
    mean_synthesis_quality: float
    case_evaluations: tuple[CaseEvaluation, ...] = ()
    failure_counts: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class BaselineComparison:
    """Comparison between a baseline system and a candidate system."""

    baseline: BenchmarkSummary
    candidate: BenchmarkSummary
    source_recall_delta: float
    citation_precision_delta: float
    claim_support_delta: float
    contradiction_f1_delta: float
    synthesis_quality_delta: float
    improved_metrics: tuple[str, ...]
    regressed_metrics: tuple[str, ...]


def _safe_div(numerator: float, denominator: float, default: float = 1.0) -> float:
    if denominator <= 0:
        return default
    return numerator / denominator


def _compute_f1(expected: set[str], predicted: set[str]) -> float:
    if not expected and not predicted:
        return 1.0
    if not expected or not predicted:
        return 0.0
    tp = len(expected & predicted)
    if tp == 0:
        return 0.0
    precision = tp / len(predicted)
    recall = tp / len(expected)
    return 2 * precision * recall / (precision + recall)


def evaluate_case(case: BenchmarkCase, prediction: BenchmarkPrediction) -> CaseEvaluation:
    """Evaluate a single benchmark case against ground truth."""
    failures: list[FailureAnalysisEntry] = []

    expected_sources = set(case.expected_source_ids)
    retrieved_sources = set(prediction.retrieved_source_ids)
    missed_sources = sorted(expected_sources - retrieved_sources)
    source_recall = _safe_div(len(expected_sources & retrieved_sources), len(expected_sources))
    if missed_sources:
        failures.append(
            FailureAnalysisEntry(
                case_id=case.case_id,
                category=FailureCategory.MISSED_SOURCE,
                detail=f"Missed expected sources: {', '.join(missed_sources)}",
            )
        )

    expected_citations = set(case.expected_citations)
    predicted_citations = set(prediction.predicted_citations)
    if predicted_citations:
        valid_citations = (
            len(predicted_citations & expected_citations)
            if expected_citations
            else len(predicted_citations)
        )
        citation_precision = valid_citations / len(predicted_citations)
        extra_citations = (
            sorted(predicted_citations - expected_citations) if expected_citations else []
        )
        if extra_citations:
            failures.append(
                FailureAnalysisEntry(
                    case_id=case.case_id,
                    category=FailureCategory.IMPRECISE_CITATION,
                    detail=f"Imprecise citations: {', '.join(extra_citations)}",
                )
            )
    else:
        citation_precision = 1.0 if not expected_citations else 0.0

    claim_support = _safe_div(prediction.supported_claim_count, prediction.total_claim_count)
    if (
        prediction.total_claim_count > 0
        and prediction.supported_claim_count < prediction.total_claim_count
    ):
        unsupported = prediction.total_claim_count - prediction.supported_claim_count
        failures.append(
            FailureAnalysisEntry(
                case_id=case.case_id,
                category=FailureCategory.UNSUPPORTED_CLAIM,
                detail=f"{unsupported} of {prediction.total_claim_count} claims lacked support",
            )
        )

    expected_contradictions = set(case.expected_contradictions)
    detected_contradictions = set(prediction.detected_contradictions)
    contradiction_f1 = _compute_f1(expected_contradictions, detected_contradictions)
    missed_contradictions = sorted(expected_contradictions - detected_contradictions)
    false_contradictions = sorted(detected_contradictions - expected_contradictions)
    if missed_contradictions:
        failures.append(
            FailureAnalysisEntry(
                case_id=case.case_id,
                category=FailureCategory.MISSED_CONTRADICTION,
                detail=f"Missed contradictions: {', '.join(missed_contradictions)}",
            )
        )
    if false_contradictions:
        failures.append(
            FailureAnalysisEntry(
                case_id=case.case_id,
                category=FailureCategory.FALSE_CONTRADICTION,
                detail=f"False contradictions: {', '.join(false_contradictions)}",
            )
        )

    if prediction.synthesis_quality_override is not None:
        synthesis_quality = max(0.0, min(1.0, prediction.synthesis_quality_override))
    elif case.expected_synthesis_terms:
        lowered = prediction.synthesis_text.lower()
        matched = sum(1 for term in case.expected_synthesis_terms if term.lower() in lowered)
        synthesis_quality = matched / len(case.expected_synthesis_terms)
    else:
        synthesis_quality = 1.0 if prediction.synthesis_text.strip() else 0.0

    if synthesis_quality < 0.7:
        failures.append(
            FailureAnalysisEntry(
                case_id=case.case_id,
                category=FailureCategory.LOW_SYNTHESIS_QUALITY,
                detail=f"Synthesis quality {synthesis_quality:.2f} below 0.70 threshold",
            )
        )

    expected_claims = set(case.expected_claims)
    extracted_claims = set(prediction.extracted_claims)
    claim_extraction_f1 = _compute_f1(expected_claims, extracted_claims)
    missed_claims = sorted(expected_claims - extracted_claims)
    if missed_claims:
        failures.append(
            FailureAnalysisEntry(
                case_id=case.case_id,
                category=FailureCategory.MISSED_CLAIM,
                detail=f"Missed expected claims: {', '.join(missed_claims)}",
            )
        )

    expected_unsupported = set(case.expected_unsupported_claims)
    rejected_unsupported = set(prediction.rejected_unsupported_claims)
    unsupported_claim_rejection_rate = _safe_div(
        len(expected_unsupported & rejected_unsupported),
        len(expected_unsupported),
        default=1.0,
    )
    unrejected_claims = sorted(expected_unsupported - rejected_unsupported)
    if unrejected_claims:
        failures.append(
            FailureAnalysisEntry(
                case_id=case.case_id,
                category=FailureCategory.UNREJECTED_UNSUPPORTED_CLAIM,
                detail=f"Unrejected unsupported claims: {', '.join(unrejected_claims)}",
            )
        )

    return CaseEvaluation(
        case_id=case.case_id,
        source_recall=round(source_recall, 4),
        citation_precision=round(citation_precision, 4),
        claim_support=round(claim_support, 4),
        contradiction_f1=round(contradiction_f1, 4),
        synthesis_quality=round(synthesis_quality, 4),
        failures=tuple(failures),
        claim_extraction_f1=round(claim_extraction_f1, 4),
        unsupported_claim_rejection_rate=round(unsupported_claim_rejection_rate, 4),
    )


def run_benchmark(
    cases: list[BenchmarkCase],
    predictions: list[BenchmarkPrediction],
    system_name: str = "evidence",
) -> BenchmarkSummary:
    """Run EVIDENCE benchmark across all cases and aggregate metrics."""
    pred_by_id = {pred.case_id: pred for pred in predictions}
    evaluations: list[CaseEvaluation] = []
    failure_counts: dict[str, int] = {}

    for case in cases:
        pred = pred_by_id.get(
            case.case_id,
            BenchmarkPrediction(case_id=case.case_id, retrieved_source_ids=()),
        )
        ev = evaluate_case(case, pred)
        evaluations.append(ev)
        for failure in ev.failures:
            key = failure.category.value
            failure_counts[key] = failure_counts.get(key, 0) + 1

    n = len(evaluations)
    if n == 0:
        return BenchmarkSummary(
            system_name=system_name,
            total_cases=0,
            mean_source_recall=0.0,
            mean_citation_precision=0.0,
            mean_claim_support=0.0,
            mean_contradiction_f1=0.0,
            mean_synthesis_quality=0.0,
            case_evaluations=(),
            failure_counts={},
        )

    return BenchmarkSummary(
        system_name=system_name,
        total_cases=n,
        mean_source_recall=round(sum(e.source_recall for e in evaluations) / n, 4),
        mean_citation_precision=round(sum(e.citation_precision for e in evaluations) / n, 4),
        mean_claim_support=round(sum(e.claim_support for e in evaluations) / n, 4),
        mean_contradiction_f1=round(sum(e.contradiction_f1 for e in evaluations) / n, 4),
        mean_synthesis_quality=round(sum(e.synthesis_quality for e in evaluations) / n, 4),
        case_evaluations=tuple(evaluations),
        failure_counts=failure_counts,
    )


def compare_against_baseline(
    baseline: BenchmarkSummary,
    candidate: BenchmarkSummary,
) -> BaselineComparison:
    """Compare candidate benchmark summary against a baseline."""
    deltas = {
        "source_recall": round(candidate.mean_source_recall - baseline.mean_source_recall, 4),
        "citation_precision": round(
            candidate.mean_citation_precision - baseline.mean_citation_precision, 4
        ),
        "claim_support": round(candidate.mean_claim_support - baseline.mean_claim_support, 4),
        "contradiction_f1": round(
            candidate.mean_contradiction_f1 - baseline.mean_contradiction_f1, 4
        ),
        "synthesis_quality": round(
            candidate.mean_synthesis_quality - baseline.mean_synthesis_quality, 4
        ),
    }
    improved = tuple(k for k, v in deltas.items() if v > 0)
    regressed = tuple(k for k, v in deltas.items() if v < 0)

    return BaselineComparison(
        baseline=baseline,
        candidate=candidate,
        source_recall_delta=deltas["source_recall"],
        citation_precision_delta=deltas["citation_precision"],
        claim_support_delta=deltas["claim_support"],
        contradiction_f1_delta=deltas["contradiction_f1"],
        synthesis_quality_delta=deltas["synthesis_quality"],
        improved_metrics=improved,
        regressed_metrics=regressed,
    )


def publish_benchmark_report(comparison: BaselineComparison) -> str:
    """Render a markdown benchmark report with baseline comparison and failure analysis."""
    b = comparison.baseline
    c = comparison.candidate
    lines = [
        f"# EVIDENCE Benchmark Report: {c.system_name} vs {b.system_name}",
        "",
        "## Baseline Comparison",
        "",
        f"| Metric | {b.system_name} | {c.system_name} | Delta |",
        "| --- | ---: | ---: | ---: |",
        f"| Source Recall | {b.mean_source_recall:.4f} | {c.mean_source_recall:.4f} | {comparison.source_recall_delta:+.4f} |",
        f"| Citation Precision | {b.mean_citation_precision:.4f} | {c.mean_citation_precision:.4f} | {comparison.citation_precision_delta:+.4f} |",
        f"| Claim Support | {b.mean_claim_support:.4f} | {c.mean_claim_support:.4f} | {comparison.claim_support_delta:+.4f} |",
        f"| Contradiction F1 | {b.mean_contradiction_f1:.4f} | {c.mean_contradiction_f1:.4f} | {comparison.contradiction_f1_delta:+.4f} |",
        f"| Synthesis Quality | {b.mean_synthesis_quality:.4f} | {c.mean_synthesis_quality:.4f} | {comparison.synthesis_quality_delta:+.4f} |",
        "",
        "## Failure Analysis",
        "",
    ]
    if not c.failure_counts:
        lines.append("No failures recorded.")
    else:
        for category, count in sorted(c.failure_counts.items()):
            lines.append(f"- **{category}**: {count}")
    return "\n".join(lines)


def build_default_evidence_benchmark_cases() -> tuple[BenchmarkCase, ...]:
    """Return canonical PR 22.3 Evidence benchmark cases.

    Covers claim extraction, citations, contradiction handling,
    and unsupported-claim rejection.
    """
    return (
        BenchmarkCase(
            case_id="ev-claim-extraction-01",
            topic="Claim extraction and citation precision",
            expected_source_ids=("src-1", "src-2"),
            expected_citations=("src-1#p1", "src-2#p3"),
            expected_claims=("claim-latency-improved", "claim-cost-reduced"),
            expected_synthesis_terms=("latency", "cost"),
        ),
        BenchmarkCase(
            case_id="ev-contradiction-02",
            topic="Contradiction handling across conflicting sources",
            expected_source_ids=("src-3", "src-4"),
            expected_citations=("src-3#p2", "src-4#p5"),
            expected_contradictions=("contradiction-throughput-vs-memory",),
            expected_claims=("claim-throughput-up", "claim-memory-up"),
            expected_synthesis_terms=("throughput", "memory"),
        ),
        BenchmarkCase(
            case_id="ev-unsupported-rejection-03",
            topic="Unsupported-claim rejection",
            expected_source_ids=("src-5",),
            expected_citations=("src-5#p1",),
            expected_claims=("claim-grounded-metric",),
            expected_unsupported_claims=("claim-hallucinated-benchmark",),
            expected_synthesis_terms=("grounded",),
        ),
    )
