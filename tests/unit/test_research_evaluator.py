from packages.evidence.research_evaluator import (
    BenchmarkCase,
    ResearchArtifact,
    ResearchQualityEvaluator,
)


def test_accepts_high_quality_research() -> None:
    evaluator = ResearchQualityEvaluator()
    artifact = ResearchArtifact(
        case_id="high-1",
        required_topics=["market_size", "competitors", "risks"],
        covered_topics=["market_size", "competitors", "risks"],
        total_claims=10,
        traceable_claims=10,
        unsupported_claims=0,
        in_scope_claims=10,
        contradictions_detected=2,
        contradictions_resolved=2,
    )

    result = evaluator.evaluate(artifact)

    assert result.accepted is True
    assert result.overall_score == 1.0
    assert result.rejection_reasons == []
    assert result.dimension_scores == {
        "coverage": 1.0,
        "traceability": 1.0,
        "contradiction_handling": 1.0,
        "scope": 1.0,
        "unsupported_assertions": 1.0,
    }


def test_rejects_low_coverage_and_unsupported_assertions() -> None:
    evaluator = ResearchQualityEvaluator()
    artifact = ResearchArtifact(
        case_id="low-1",
        required_topics=["market_size", "competitors", "risks", "pricing"],
        covered_topics=["market_size"],
        total_claims=10,
        traceable_claims=8,
        unsupported_claims=5,
        in_scope_claims=9,
        contradictions_detected=0,
        contradictions_resolved=0,
    )

    result = evaluator.evaluate(artifact)

    assert result.accepted is False
    assert any("coverage" in r for r in result.rejection_reasons)
    assert any("unsupported_assertions" in r for r in result.rejection_reasons)


def test_rejects_unresolved_contradictions_and_out_of_scope() -> None:
    evaluator = ResearchQualityEvaluator()
    artifact = ResearchArtifact(
        case_id="low-2",
        required_topics=["a", "b"],
        covered_topics=["a", "b"],
        total_claims=10,
        traceable_claims=9,
        unsupported_claims=1,
        in_scope_claims=4,
        contradictions_detected=4,
        contradictions_resolved=1,
    )

    result = evaluator.evaluate(artifact)

    assert result.accepted is False
    assert any("contradiction_handling" in r for r in result.rejection_reasons)
    assert any("scope" in r for r in result.rejection_reasons)


def test_rejects_zero_claims_artifact() -> None:
    evaluator = ResearchQualityEvaluator()
    artifact = ResearchArtifact(
        case_id="empty-1",
        required_topics=["a"],
        covered_topics=["a"],
        total_claims=0,
        traceable_claims=0,
        unsupported_claims=0,
        in_scope_claims=0,
    )

    result = evaluator.evaluate(artifact)

    assert result.accepted is False
    assert result.dimension_scores["traceability"] == 0.0


def test_benchmark_against_labelled_examples() -> None:
    evaluator = ResearchQualityEvaluator()
    cases = [
        BenchmarkCase(
            label="solid-research",
            expected_accepted=True,
            artifact=ResearchArtifact(
                case_id="bench-1",
                required_topics=["t1", "t2"],
                covered_topics=["t1", "t2"],
                total_claims=8,
                traceable_claims=7,
                unsupported_claims=1,
                in_scope_claims=8,
                contradictions_detected=1,
                contradictions_resolved=1,
            ),
        ),
        BenchmarkCase(
            label="hallucinated-claims",
            expected_accepted=False,
            artifact=ResearchArtifact(
                case_id="bench-2",
                required_topics=["t1", "t2"],
                covered_topics=["t1", "t2"],
                total_claims=10,
                traceable_claims=3,
                unsupported_claims=6,
                in_scope_claims=10,
            ),
        ),
        BenchmarkCase(
            label="off-topic-incomplete",
            expected_accepted=False,
            artifact=ResearchArtifact(
                case_id="bench-3",
                required_topics=["t1", "t2", "t3"],
                covered_topics=["t1"],
                total_claims=10,
                traceable_claims=9,
                unsupported_claims=1,
                in_scope_claims=5,
            ),
        ),
    ]

    report = evaluator.evaluate_benchmark(cases)

    assert report.total_cases == 3
    assert report.correct_predictions == 3
    assert report.accuracy == 1.0
