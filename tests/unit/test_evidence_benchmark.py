"""Unit tests for EVIDENCE benchmark (PR 3.8)."""

from packages.evidence import (
    BenchmarkCase,
    BenchmarkPrediction,
    FailureCategory,
    compare_against_baseline,
    evaluate_case,
    publish_benchmark_report,
    run_benchmark,
)


def test_evaluate_case_perfect_match() -> None:
    case = BenchmarkCase(
        case_id="case-1",
        topic="mRNA stability",
        expected_source_ids=("src-1", "src-2"),
        expected_citations=("cit-1", "cit-2"),
        expected_contradictions=("contra-1",),
        expected_synthesis_terms=("lipid", "stability"),
    )
    pred = BenchmarkPrediction(
        case_id="case-1",
        retrieved_source_ids=("src-1", "src-2", "src-3"),
        predicted_citations=("cit-1", "cit-2"),
        supported_claim_count=4,
        total_claim_count=4,
        detected_contradictions=("contra-1",),
        synthesis_text="Lipid nanoparticles improve mRNA stability.",
    )
    ev = evaluate_case(case, pred)
    assert ev.source_recall == 1.0
    assert ev.citation_precision == 1.0
    assert ev.claim_support == 1.0
    assert ev.contradiction_f1 == 1.0
    assert ev.synthesis_quality == 1.0
    assert ev.failures == ()


def test_evaluate_case_records_failures() -> None:
    case = BenchmarkCase(
        case_id="case-2",
        topic="Battery degradation",
        expected_source_ids=("src-1", "src-2"),
        expected_citations=("cit-1",),
        expected_contradictions=("contra-1",),
        expected_synthesis_terms=("temperature", "cycle", "fade"),
    )
    pred = BenchmarkPrediction(
        case_id="case-2",
        retrieved_source_ids=("src-1",),
        predicted_citations=("cit-1", "cit-bad"),
        supported_claim_count=1,
        total_claim_count=2,
        detected_contradictions=("contra-false",),
        synthesis_text="Only temperature was discussed.",
    )
    ev = evaluate_case(case, pred)
    assert ev.source_recall == 0.5
    assert ev.citation_precision == 0.5
    assert ev.claim_support == 0.5
    assert ev.contradiction_f1 == 0.0
    assert ev.synthesis_quality < 0.7

    categories = {f.category for f in ev.failures}
    assert categories == {
        FailureCategory.MISSED_SOURCE,
        FailureCategory.IMPRECISE_CITATION,
        FailureCategory.UNSUPPORTED_CLAIM,
        FailureCategory.MISSED_CONTRADICTION,
        FailureCategory.FALSE_CONTRADICTION,
        FailureCategory.LOW_SYNTHESIS_QUALITY,
    }


def test_run_benchmark_and_baseline_comparison() -> None:
    cases = [
        BenchmarkCase(
            case_id="c1",
            topic="Topic A",
            expected_source_ids=("s1", "s2"),
            expected_citations=("c1",),
            expected_contradictions=(),
            expected_synthesis_terms=("alpha",),
        ),
        BenchmarkCase(
            case_id="c2",
            topic="Topic B",
            expected_source_ids=("s3",),
            expected_citations=("c2",),
            expected_contradictions=("x1",),
            expected_synthesis_terms=("beta",),
        ),
    ]
    baseline_preds = [
        BenchmarkPrediction(
            case_id="c1",
            retrieved_source_ids=("s1",),
            predicted_citations=("c1",),
            supported_claim_count=1,
            total_claim_count=2,
            synthesis_text="alpha",
        ),
        BenchmarkPrediction(
            case_id="c2",
            retrieved_source_ids=("s3",),
            predicted_citations=("c2",),
            supported_claim_count=1,
            total_claim_count=1,
            detected_contradictions=(),
            synthesis_text="beta",
        ),
    ]
    candidate_preds = [
        BenchmarkPrediction(
            case_id="c1",
            retrieved_source_ids=("s1", "s2"),
            predicted_citations=("c1",),
            supported_claim_count=2,
            total_claim_count=2,
            synthesis_text="alpha",
        ),
        BenchmarkPrediction(
            case_id="c2",
            retrieved_source_ids=("s3",),
            predicted_citations=("c2",),
            supported_claim_count=1,
            total_claim_count=1,
            detected_contradictions=("x1",),
            synthesis_text="beta",
        ),
    ]

    baseline = run_benchmark(cases, baseline_preds, system_name="baseline")
    candidate = run_benchmark(cases, candidate_preds, system_name="evidence-v1")
    comparison = compare_against_baseline(baseline, candidate)

    assert comparison.source_recall_delta > 0
    assert comparison.claim_support_delta > 0
    assert comparison.contradiction_f1_delta > 0
    assert "source_recall" in comparison.improved_metrics
    assert comparison.regressed_metrics == ()

    report = publish_benchmark_report(comparison)
    assert "# EVIDENCE Benchmark Report: evidence-v1 vs baseline" in report
    assert "| Source Recall |" in report
    assert "No failures recorded." in report


def test_claim_extraction_and_unsupported_rejection_metrics() -> None:
    from packages.evidence.benchmark import build_default_evidence_benchmark_cases

    cases = build_default_evidence_benchmark_cases()
    assert len(cases) == 3

    perfect_preds = [
        BenchmarkPrediction(
            case_id="ev-claim-extraction-01",
            retrieved_source_ids=("src-1", "src-2"),
            predicted_citations=("src-1#p1", "src-2#p3"),
            supported_claim_count=2,
            total_claim_count=2,
            extracted_claims=("claim-latency-improved", "claim-cost-reduced"),
            synthesis_text="latency improved and cost reduced",
        ),
        BenchmarkPrediction(
            case_id="ev-contradiction-02",
            retrieved_source_ids=("src-3", "src-4"),
            predicted_citations=("src-3#p2", "src-4#p5"),
            supported_claim_count=2,
            total_claim_count=2,
            detected_contradictions=("contradiction-throughput-vs-memory",),
            extracted_claims=("claim-throughput-up", "claim-memory-up"),
            synthesis_text="throughput up while memory up",
        ),
        BenchmarkPrediction(
            case_id="ev-unsupported-rejection-03",
            retrieved_source_ids=("src-5",),
            predicted_citations=("src-5#p1",),
            supported_claim_count=1,
            total_claim_count=1,
            extracted_claims=("claim-grounded-metric",),
            rejected_unsupported_claims=("claim-hallucinated-benchmark",),
            synthesis_text="grounded metric",
        ),
    ]
    summary = run_benchmark(cases, perfect_preds, system_name="evidence-pr22-3")
    assert summary.total_cases == 3
    assert summary.failure_counts == {}
    for ev in summary.case_evaluations:
        assert ev.claim_extraction_f1 == 1.0
        assert ev.unsupported_claim_rejection_rate == 1.0


def test_claim_extraction_and_rejection_failures_recorded() -> None:
    case = BenchmarkCase(
        case_id="ev-fail-01",
        topic="Failure tracking",
        expected_source_ids=("s1",),
        expected_citations=("s1#p1",),
        expected_claims=("c1", "c2"),
        expected_unsupported_claims=("u1",),
        expected_synthesis_terms=("term",),
    )
    pred = BenchmarkPrediction(
        case_id="ev-fail-01",
        retrieved_source_ids=("s1",),
        predicted_citations=("s1#p1",),
        supported_claim_count=1,
        total_claim_count=1,
        extracted_claims=("c1",),
        rejected_unsupported_claims=(),
        synthesis_text="term",
    )
    ev = evaluate_case(case, pred)
    assert ev.claim_extraction_f1 < 1.0
    assert ev.unsupported_claim_rejection_rate == 0.0
    categories = {f.category for f in ev.failures}
    assert FailureCategory.MISSED_CLAIM in categories
    assert FailureCategory.UNREJECTED_UNSUPPORTED_CLAIM in categories


def test_run_benchmark_empty() -> None:
    summary = run_benchmark([], [], system_name="empty")
    assert summary.total_cases == 0
    assert summary.mean_source_recall == 0.0
