"""Unit tests for PR 5.6 — PATTERN benchmark."""

import pytest

from packages.pattern import (
    BenchmarkCase,
    Constraint,
    ConstraintType,
    CrossDomainRetriever,
    FeedbackLoop,
    FeedbackPolarity,
    MechanismRepresentation,
    PatternBenchmarkRunner,
    ProcessStep,
    TransferClassification,
    TransferSimulationResult,
)


def _make_mechanism(
    mechanism_id: str,
    domain: str,
    title: str,
    summary: str,
    *,
    with_capacity_and_balancing: bool = True,
) -> MechanismRepresentation:
    constraints = (
        [
            Constraint(
                constraint_id=f"{mechanism_id}-c1",
                constraint_type=ConstraintType.RESOURCE,
                name="Bounded throughput capacity",
                rule="Arrival rate <= service capacity",
            )
        ]
        if with_capacity_and_balancing
        else []
    )
    loops = (
        [
            FeedbackLoop(
                loop_id=f"{mechanism_id}-l1",
                name="Backpressure loop",
                polarity=FeedbackPolarity.BALANCING,
                description="Backpressure regulates arrival rate",
                variables=["queue_depth", "intake_rate"],
            )
        ]
        if with_capacity_and_balancing
        else []
    )
    return MechanismRepresentation(
        mechanism_id=mechanism_id,
        domain=domain,
        name=title,
        summary=summary,
        processes=[
            ProcessStep(
                step_id=f"{mechanism_id}-s1", name="Intake", description="Receive incoming load"
            ),
            ProcessStep(
                step_id=f"{mechanism_id}-s2", name="Throttle", description="Regulate queue"
            ),
        ],
        constraints=constraints,
        feedback_loops=loops,
    )


def _make_sim_result(
    sim_id: str, classification: TransferClassification
) -> TransferSimulationResult:
    return TransferSimulationResult(
        simulation_id=sim_id,
        hypothesis_id=f"hyp-{sim_id}",
        classification=classification,
        is_demonstrated=classification == TransferClassification.DEMONSTRATED_TRANSFER,
        passed_test_count=1
        if classification == TransferClassification.DEMONSTRATED_TRANSFER
        else 0,
        total_test_count=1,
        summary=f"Simulation {sim_id} classified as {classification.value}",
    )


def test_pattern_benchmark_compares_baselines_and_publishes_rates() -> None:
    query = _make_mechanism(
        "m-query",
        "hospital_ed",
        "Emergency Triage Queue",
        "Patients arrive and wait when beds are full.",
        with_capacity_and_balancing=True,
    )
    true_match = _make_mechanism(
        "m-logistics",
        "logistics",
        "Dock Scheduling Buffer",
        "Trucks stage in yard slots under berth limits.",
        with_capacity_and_balancing=True,
    )
    surface_distractor = _make_mechanism(
        "m-distractor",
        "retail",
        "Emergency Triage Queue Display",
        "Patients arrive and wait when beds are full in a retail clinic.",
        with_capacity_and_balancing=False,
    )

    corpus = [query, true_match, surface_distractor]
    retriever = CrossDomainRetriever(corpus)
    runner = PatternBenchmarkRunner(retriever, corpus)

    cases = [
        BenchmarkCase(
            case_id="case-1",
            query=query,
            expected_mechanism_ids={"m-logistics"},
            simulation_results=[
                _make_sim_result("s1", TransferClassification.DEMONSTRATED_TRANSFER),
                _make_sim_result("s2", TransferClassification.CONCEPTUAL_ANALOGY),
                _make_sim_result("s3", TransferClassification.REFUTED_TRANSFER),
                _make_sim_result("s4", TransferClassification.DEMONSTRATED_TRANSFER),
            ],
        )
    ]

    report = runner.run(cases, benchmark_id="bench-5-6", top_k=1)

    assert report.benchmark_id == "bench-5-6"
    assert report.total_cases == 1
    assert report.pattern_retrieval.precision_at_k == 1.0
    assert report.pattern_retrieval.recall_at_k == 1.0
    assert report.keyword_baseline.precision_at_k == 0.0
    assert 0.0 <= report.embedding_baseline.precision_at_k <= 1.0
    assert report.outperforms_keyword_baseline is True
    assert report.outperforms_embedding_baseline is True
    assert report.transfer_test_success_rate == 0.5
    assert report.false_analogy_rate == 0.5
    assert "PATTERN P@1=1.00" in report.summary


def test_pattern_benchmark_empty_cases_and_invalid_top_k() -> None:
    retriever = CrossDomainRetriever([])
    runner = PatternBenchmarkRunner(retriever, [])

    empty_report = runner.run([])
    assert empty_report.total_cases == 0
    assert empty_report.pattern_retrieval.precision_at_k == 0.0
    assert empty_report.transfer_test_success_rate == 0.0
    assert empty_report.false_analogy_rate == 0.0

    with pytest.raises(ValueError, match="top_k must be >= 1"):
        runner.run([], top_k=0)
