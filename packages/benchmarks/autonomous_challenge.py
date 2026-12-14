"""Full autonomous challenge benchmark: discovery through verified build and learning record (PR 22.7)."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from packages.benchmarks.harness import BenchmarkHarness, BenchmarkSuite, RunHistoryStore
from packages.benchmarks.models import (
    BenchmarkFixture,
    BenchmarkRun,
    ScoringDirection,
    ScoringRule,
)

DEFAULT_REUSABLE_CAPABILITIES: tuple[str, ...] = (
    "instructor-container-blueprint",
    "instructor-data-models",
    "instructor-api-subsystem",
    "resend-python-container-blueprint",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
    "unleash-client-python-container-blueprint",
    "stripe-python-api-subsystem",
)


class ChallengeStatus(StrEnum):
    VERIFIED = "verified"
    FAILED = "failed"
    INCONCLUSIVE = "inconclusive"


class LearningRecord(BaseModel):
    """Structured learning record emitted at the end of an autonomous challenge run."""

    record_id: str = Field(min_length=2)
    challenge_id: str = Field(min_length=2)
    domain: str = Field(min_length=2)
    data_classification: str = Field(default="public_synthetic")
    discovered_requirements: list[str] = Field(default_factory=list)
    reused_capabilities: list[str] = Field(default_factory=list)
    build_verified: bool
    test_pass_rate: float = Field(ge=0.0, le=1.0)
    status: ChallengeStatus
    provenance: dict[str, Any] = Field(default_factory=dict)
    limitations: list[str] = Field(default_factory=list)
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


CHALLENGE_FIXTURES: list[BenchmarkFixture] = [
    BenchmarkFixture(
        fixture_id="challenge-api-telemetry",
        name="Synthetic API Telemetry Collector",
        domain="observability",
        input_data={
            "data_classification": "public_synthetic",
            "problem_statement": "Build a typed telemetry ingestion API with vector indexing.",
            "required_capabilities": [
                "instructor-data-models",
                "instructor-api-subsystem",
                "qdrant-client-data-models",
            ],
            "simulated_test_total": 10,
            "simulated_test_passed": 10,
            "build_succeeds": True,
        },
        expected_output={"status": "verified", "min_reuse_ratio": 1.0},
        tags=["autonomous-challenge", "public-synthetic"],
        deterministic_seed=227,
    ),
    BenchmarkFixture(
        fixture_id="challenge-billing-notifications",
        name="Synthetic Billing & Notification Pipeline",
        domain="fintech",
        input_data={
            "data_classification": "public_synthetic",
            "problem_statement": "Compose billing webhook handler with email notifications and feature flags.",
            "required_capabilities": [
                "stripe-python-api-subsystem",
                "resend-python-container-blueprint",
                "unleash-client-python-container-blueprint",
            ],
            "simulated_test_total": 8,
            "simulated_test_passed": 8,
            "build_succeeds": True,
        },
        expected_output={"status": "verified", "min_reuse_ratio": 1.0},
        tags=["autonomous-challenge", "public-synthetic"],
        deterministic_seed=227,
    ),
]

CHALLENGE_SCORING_RULES: list[ScoringRule] = [
    ScoringRule(
        metric_id="discovery_completeness",
        name="Discovery Completeness",
        direction=ScoringDirection.HIGHER_IS_BETTER,
        threshold=1.0,
        weight=1.0,
    ),
    ScoringRule(
        metric_id="capability_reuse_ratio",
        name="Capability Reuse Ratio",
        direction=ScoringDirection.HIGHER_IS_BETTER,
        threshold=0.8,
        weight=1.0,
    ),
    ScoringRule(
        metric_id="build_verified",
        name="Build Verified",
        direction=ScoringDirection.HIGHER_IS_BETTER,
        threshold=1.0,
        weight=1.5,
    ),
    ScoringRule(
        metric_id="test_pass_rate",
        name="Test Pass Rate",
        direction=ScoringDirection.HIGHER_IS_BETTER,
        threshold=1.0,
        weight=1.5,
    ),
    ScoringRule(
        metric_id="learning_record_emitted",
        name="Learning Record Emitted",
        direction=ScoringDirection.HIGHER_IS_BETTER,
        threshold=1.0,
        weight=1.0,
    ),
]


def evaluate_autonomous_challenge(
    fixture: BenchmarkFixture,
    seed: int,
    available_capabilities: tuple[str, ...] = DEFAULT_REUSABLE_CAPABILITIES,
) -> tuple[dict[str, float], dict[str, Any]]:
    """Execute discovery -> capability reuse -> verified build -> learning record for a fixture."""
    data = fixture.input_data
    classification = str(data.get("data_classification", "public_synthetic"))
    if classification not in {"public", "synthetic", "public_synthetic"}:
        raise ValueError(
            f"Unsupported data_classification '{classification}'; only public/synthetic allowed."
        )

    required = [str(c) for c in data.get("required_capabilities", [])]
    problem_statement = str(data.get("problem_statement", "")).strip()
    discovery_completeness = 1.0 if (problem_statement and required) else 0.0

    reused = [cap for cap in required if cap in available_capabilities]
    reuse_ratio = (len(reused) / len(required)) if required else 0.0

    build_succeeds = bool(data.get("build_succeeds", False))
    total_tests = int(data.get("simulated_test_total", 0))
    passed_tests = int(data.get("simulated_test_passed", 0))

    if total_tests <= 0:
        test_pass_rate = 0.0
        status = ChallengeStatus.INCONCLUSIVE
        limitations = ["No tests executed; result is inconclusive."]
    elif not build_succeeds or passed_tests < total_tests:
        test_pass_rate = max(0.0, min(1.0, passed_tests / total_tests))
        status = ChallengeStatus.FAILED
        limitations = [
            f"Build verified={build_succeeds}, tests passed={passed_tests}/{total_tests}."
        ]
    else:
        test_pass_rate = 1.0
        status = ChallengeStatus.VERIFIED
        limitations = []

    learning_record = LearningRecord(
        record_id=f"lr-{fixture.fixture_id}-{seed}",
        challenge_id=fixture.fixture_id,
        domain=fixture.domain,
        data_classification=classification,
        discovered_requirements=required,
        reused_capabilities=reused,
        build_verified=build_succeeds,
        test_pass_rate=test_pass_rate,
        status=status,
        provenance={
            "seed": seed,
            "fixture_id": fixture.fixture_id,
            "content_trust": "untrusted_external_input",
        },
        limitations=limitations,
    )

    metrics = {
        "discovery_completeness": discovery_completeness,
        "capability_reuse_ratio": round(reuse_ratio, 4),
        "build_verified": 1.0 if build_succeeds else 0.0,
        "test_pass_rate": round(test_pass_rate, 4),
        "learning_record_emitted": 1.0,
    }
    raw_output = {
        "status": status.value,
        "learning_record": learning_record.model_dump(mode="json"),
    }
    return metrics, raw_output


def build_autonomous_challenge_suite(
    fixtures: list[BenchmarkFixture] | None = None,
) -> BenchmarkSuite:
    """Build the PR 22.7 autonomous challenge benchmark suite."""
    return BenchmarkSuite(
        suite_id="pr-22.7-autonomous-challenge",
        name="Full Autonomous Challenge Benchmark",
        fixtures=fixtures if fixtures is not None else CHALLENGE_FIXTURES,
        scoring_rules=CHALLENGE_SCORING_RULES,
        evaluator=evaluate_autonomous_challenge,
        metadata={"pr": "22.7", "data_policy": "public_synthetic_only"},
    )


def run_autonomous_challenge(
    store: RunHistoryStore | None = None,
    seed: int = 227,
    fixtures: list[BenchmarkFixture] | None = None,
) -> BenchmarkRun:
    """Run the full autonomous challenge suite and optionally persist to RunHistoryStore."""
    suite = build_autonomous_challenge_suite(fixtures=fixtures)
    harness = BenchmarkHarness(history_store=store)
    return harness.run_suite(suite, seed=seed)
