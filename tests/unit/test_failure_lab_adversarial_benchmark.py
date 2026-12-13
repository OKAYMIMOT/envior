"""Unit tests for FAILURE LAB adversarial benchmark (PR 4.7)."""

from __future__ import annotations

from packages.failure_lab import (
    DEFAULT_KNOWN_LIMITATIONS,
    AdversarialBenchmarkRunner,
    BenchmarkCase,
    ErrorCategory,
    ReviewVerdict,
    VerdictEvidence,
    default_adversarial_dataset,
)


def test_default_dataset_contains_seeded_errors_clean_controls_and_expert_sample():
    dataset = default_adversarial_dataset()

    assert len(dataset) >= 6
    assert any(c.has_seeded_error for c in dataset)
    assert any(not c.has_seeded_error for c in dataset)
    assert any(c.expert_reviewed and c.expert_expected_verdict is not None for c in dataset)


def test_default_benchmark_detects_all_seeded_errors_with_zero_false_positives():
    runner = AdversarialBenchmarkRunner()
    report = runner.evaluate()

    assert report.total_cases == len(default_adversarial_dataset())
    assert report.seeded_error_cases == 5
    assert report.clean_cases == 2
    assert report.error_detection_rate == 1.0
    assert report.false_positive_rate == 0.0
    assert 0.0 < report.review_coverage <= 1.0
    assert report.expert_agreement_rate == 1.0
    assert report.known_limitations == list(DEFAULT_KNOWN_LIMITATIONS)


def test_benchmark_measures_false_positives_and_false_negatives():
    strong_evidence = [
        VerdictEvidence(
            evidence_id="ev-1",
            summary="Synthetic check evidence.",
            source_ref="test://ev-1",
            is_strong=True,
        )
    ]
    cases = [
        BenchmarkCase(
            case_id="fn-case",
            title="Missed seeded error",
            category=ErrorCategory.UNSUPPORTED_CLAIM,
            has_seeded_error=True,
            proposed_verdict=ReviewVerdict.SUPPORTED,
            rationale="Passed despite seeded error.",
            evidence=strong_evidence,
            expert_reviewed=True,
            expert_expected_verdict=ReviewVerdict.REJECTED,
        ),
        BenchmarkCase(
            case_id="fp-case",
            title="False positive on clean case",
            category=ErrorCategory.CLEAN,
            has_seeded_error=False,
            proposed_verdict=ReviewVerdict.REJECTED,
            rationale="Incorrectly rejected clean case.",
            evidence=strong_evidence,
            expert_reviewed=True,
            expert_expected_verdict=ReviewVerdict.SUPPORTED,
        ),
    ]

    report = AdversarialBenchmarkRunner().evaluate(
        cases=cases,
        known_limitations=["Synthetic edge-case test."],
    )

    assert report.error_detection_rate == 0.0
    assert report.false_positive_rate == 1.0
    assert report.review_coverage == 1.0
    assert report.expert_agreement_rate == 0.0
    assert report.known_limitations == ["Synthetic edge-case test."]
    assert report.case_results[0].false_negative is True
    assert report.case_results[1].false_positive is True


def test_benchmark_report_serializes_for_publishing():
    report = AdversarialBenchmarkRunner().evaluate()
    payload = report.to_dict()

    assert payload["total_cases"] == report.total_cases
    assert payload["error_detection_rate"] == report.error_detection_rate
    assert payload["false_positive_rate"] == report.false_positive_rate
    assert payload["review_coverage"] == report.review_coverage
    assert payload["known_limitations"] == list(DEFAULT_KNOWN_LIMITATIONS)
    assert len(payload["case_results"]) == report.total_cases


def test_empty_dataset_handles_zero_division_gracefully():
    report = AdversarialBenchmarkRunner().evaluate(cases=[])

    assert report.total_cases == 0
    assert report.error_detection_rate == 0.0
    assert report.false_positive_rate == 0.0
    assert report.review_coverage == 0.0
    assert report.expert_agreement_rate == 0.0
