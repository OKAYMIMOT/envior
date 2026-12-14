"""Cross-domain repeatability benchmark: repeat challenge across unrelated domains (PR 22.8)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from packages.benchmarks.autonomous_challenge import (
    DEFAULT_REUSABLE_CAPABILITIES,
    ChallengeStatus,
    LearningRecord,
)
from packages.benchmarks.harness import BenchmarkHarness, BenchmarkSuite, RunHistoryStore
from packages.benchmarks.models import (
    BenchmarkFixture,
    ScoringDirection,
    ScoringRule,
)


class DomainChallengeResult(BaseModel):
    """Per-domain result comparing quality, cost, and reliability."""

    domain: str = Field(min_length=2)
    fixture_id: str = Field(min_length=2)
    status: ChallengeStatus
    quality_score: float = Field(ge=0.0, le=1.0)
    estimated_cost_usd: float = Field(ge=0.0)
    reliability_score: float = Field(ge=0.0, le=1.0)
    reused_capabilities: list[str] = Field(default_factory=list)
    failed_or_inconclusive_visible: bool = True
    learning_record: LearningRecord


class CrossDomainComparisonReport(BaseModel):
    """Aggregated cross-domain comparison report for release-claim verification."""

    report_id: str = Field(min_length=2)
    domains_evaluated: list[str] = Field(default_factory=list)
    results: list[DomainChallengeResult] = Field(default_factory=list)
    mean_quality: float = Field(ge=0.0, le=1.0)
    mean_cost_usd: float = Field(ge=0.0)
    mean_reliability: float = Field(ge=0.0, le=1.0)
    quality_spread: float = Field(ge=0.0, le=1.0)
    cost_spread_usd: float = Field(ge=0.0)
    reliability_spread: float = Field(ge=0.0, le=1.0)
    all_domains_verified: bool
    failed_or_inconclusive_domains: list[str] = Field(default_factory=list)
    release_claim_supported: bool
    provenance: dict[str, Any] = Field(default_factory=dict)
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


CROSS_DOMAIN_FIXTURES: list[BenchmarkFixture] = [
    BenchmarkFixture(
        fixture_id="repeat-healthcare-triage",
        name="Synthetic Healthcare Triage Router",
        domain="healthcare",
        input_data={
            "data_classification": "public_synthetic",
            "problem_statement": "Route synthetic patient intake forms with structured validation and vector lookup.",
            "required_capabilities": [
                "instructor-data-models",
                "instructor-api-subsystem",
                "qdrant-client-data-models",
            ],
            "simulated_test_total": 10,
            "simulated_test_passed": 10,
            "build_succeeds": True,
            "estimated_cost_usd": 0.42,
            "repeat_runs_total": 3,
            "repeat_runs_passed": 3,
        },
        expected_output={"status": "verified"},
        tags=["cross-domain", "public-synthetic"],
        deterministic_seed=228,
    ),
    BenchmarkFixture(
        fixture_id="repeat-logistics-dispatch",
        name="Synthetic Logistics Dispatch Coordinator",
        domain="logistics",
        input_data={
            "data_classification": "public_synthetic",
            "problem_statement": "Coordinate multi-agent shipment dispatch with feature flags and email alerts.",
            "required_capabilities": [
                "openai-swarm-data-models",
                "unleash-client-python-container-blueprint",
                "resend-python-container-blueprint",
            ],
            "simulated_test_total": 8,
            "simulated_test_passed": 8,
            "build_succeeds": True,
            "estimated_cost_usd": 0.55,
            "repeat_runs_total": 3,
            "repeat_runs_passed": 3,
        },
        expected_output={"status": "verified"},
        tags=["cross-domain", "public-synthetic"],
        deterministic_seed=228,
    ),
    BenchmarkFixture(
        fixture_id="repeat-education-enrollment",
        name="Synthetic Education Course Enrollment",
        domain="education",
        input_data={
            "data_classification": "public_synthetic",
            "problem_statement": "Handle synthetic course enrollment billing and containerized API deployment.",
            "required_capabilities": [
                "instructor-container-blueprint",
                "stripe-python-api-subsystem",
            ],
            "simulated_test_total": 6,
            "simulated_test_passed": 6,
            "build_succeeds": True,
            "estimated_cost_usd": 0.38,
            "repeat_runs_total": 3,
            "repeat_runs_passed": 3,
        },
        expected_output={"status": "verified"},
        tags=["cross-domain", "public-synthetic"],
        deterministic_seed=228,
    ),
]

CROSS_DOMAIN_SCORING_RULES: list[ScoringRule] = [
    ScoringRule(
        metric_id="quality_score",
        name="Quality Score",
        direction=ScoringDirection.HIGHER_IS_BETTER,
        threshold=0.8,
        weight=1.0,
    ),
    ScoringRule(
        metric_id="reliability_score",
        name="Reliability Score",
        direction=ScoringDirection.HIGHER_IS_BETTER,
        threshold=0.8,
        weight=1.0,
    ),
]


def _evaluate_domain_fixture(
    fixture: BenchmarkFixture,
    available_capabilities: set[str],
) -> tuple[dict[str, float], DomainChallengeResult]:
    data = fixture.input_data
    required = list(data.get("required_capabilities", []))
    reused = [cap for cap in required if cap in available_capabilities]
    reuse_ratio = len(reused) / len(required) if required else 1.0

    test_total = int(data.get("simulated_test_total", 0))
    test_passed = int(data.get("simulated_test_passed", 0))
    test_pass_rate = (test_passed / test_total) if test_total > 0 else 0.0
    build_succeeds = bool(data.get("build_succeeds", False))

    repeat_total = int(data.get("repeat_runs_total", 1))
    repeat_passed = int(data.get("repeat_runs_passed", 0))
    reliability_score = (repeat_passed / repeat_total) if repeat_total > 0 else 0.0
    estimated_cost_usd = float(data.get("estimated_cost_usd", 0.0))

    if test_total == 0:
        status = ChallengeStatus.INCONCLUSIVE
    elif (
        build_succeeds and test_pass_rate == 1.0 and reuse_ratio >= 0.8 and reliability_score >= 0.8
    ):
        status = ChallengeStatus.VERIFIED
    else:
        status = ChallengeStatus.FAILED

    quality_score = round((test_pass_rate + reuse_ratio) / 2.0, 4)

    learning_record = LearningRecord(
        record_id=f"lr-{fixture.fixture_id}",
        challenge_id=fixture.fixture_id,
        domain=fixture.domain,
        data_classification=str(data.get("data_classification", "public_synthetic")),
        discovered_requirements=required,
        reused_capabilities=reused,
        build_verified=build_succeeds,
        test_pass_rate=test_pass_rate,
        status=status,
        provenance={
            "fixture_id": fixture.fixture_id,
            "deterministic_seed": fixture.deterministic_seed,
            "reused_capabilities": reused,
        },
        limitations=[] if status == ChallengeStatus.VERIFIED else [f"status={status.value}"],
    )

    domain_result = DomainChallengeResult(
        domain=fixture.domain,
        fixture_id=fixture.fixture_id,
        status=status,
        quality_score=quality_score,
        estimated_cost_usd=estimated_cost_usd,
        reliability_score=round(reliability_score, 4),
        reused_capabilities=reused,
        failed_or_inconclusive_visible=True,
        learning_record=learning_record,
    )

    metrics = {
        "quality_score": quality_score,
        "reliability_score": round(reliability_score, 4),
    }
    return metrics, domain_result


def run_cross_domain_repeatability(
    fixtures: list[BenchmarkFixture] | None = None,
    available_capabilities: tuple[str, ...] = DEFAULT_REUSABLE_CAPABILITIES,
    history_store: RunHistoryStore | None = None,
) -> CrossDomainComparisonReport:
    """Execute the autonomous challenge across unrelated domains and compare quality, cost, and reliability."""
    active_fixtures = fixtures if fixtures is not None else CROSS_DOMAIN_FIXTURES
    cap_set = set(available_capabilities)
    results_by_fixture: dict[str, DomainChallengeResult] = {}

    def evaluator(
        fixture: BenchmarkFixture, _repeat_idx: int = 0
    ) -> tuple[dict[str, float], dict[str, Any] | None]:
        metrics, domain_result = _evaluate_domain_fixture(fixture, cap_set)
        results_by_fixture[fixture.fixture_id] = domain_result
        return metrics, None

    suite = BenchmarkSuite(
        suite_id="cross-domain-repeatability-v1",
        name="Cross-Domain Repeatability Benchmark (PR 22.8)",
        fixtures=active_fixtures,
        scoring_rules=CROSS_DOMAIN_SCORING_RULES,
        evaluator=evaluator,
    )
    harness = BenchmarkHarness(history_store=history_store)
    benchmark_run = harness.run_suite(suite)

    domain_results = [
        results_by_fixture.get(f.fixture_id) or _evaluate_domain_fixture(f, cap_set)[1]
        for f in active_fixtures
    ]
    qualities = [r.quality_score for r in domain_results]
    costs = [r.estimated_cost_usd for r in domain_results]
    reliabilities = [r.reliability_score for r in domain_results]

    failed_or_inconclusive = [
        r.domain for r in domain_results if r.status != ChallengeStatus.VERIFIED
    ]
    all_verified = len(domain_results) > 0 and len(failed_or_inconclusive) == 0

    return CrossDomainComparisonReport(
        report_id=f"cdr-{benchmark_run.run_id}",
        domains_evaluated=[r.domain for r in domain_results],
        results=domain_results,
        mean_quality=round(sum(qualities) / len(qualities), 4) if qualities else 0.0,
        mean_cost_usd=round(sum(costs) / len(costs), 4) if costs else 0.0,
        mean_reliability=round(sum(reliabilities) / len(reliabilities), 4)
        if reliabilities
        else 0.0,
        quality_spread=round(max(qualities) - min(qualities), 4) if qualities else 0.0,
        cost_spread_usd=round(max(costs) - min(costs), 4) if costs else 0.0,
        reliability_spread=round(max(reliabilities) - min(reliabilities), 4)
        if reliabilities
        else 0.0,
        all_domains_verified=all_verified,
        failed_or_inconclusive_domains=failed_or_inconclusive,
        release_claim_supported=all_verified,
        provenance={
            "benchmark_run_id": benchmark_run.run_id,
            "suite_id": suite.suite_id,
            "deterministic_seeds": [f.deterministic_seed for f in active_fixtures],
        },
    )
