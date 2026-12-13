"""Unit tests for PR 22.8 — Cross-domain repeatability."""

from __future__ import annotations

from packages.benchmarks.autonomous_challenge import (
    DEFAULT_REUSABLE_CAPABILITIES,
    ChallengeStatus,
)
from packages.benchmarks.cross_domain_repeatability import (
    CROSS_DOMAIN_FIXTURES,
    run_cross_domain_repeatability,
)
from packages.benchmarks.models import BenchmarkFixture


def test_cross_domain_repeatability_all_verified() -> None:
    report = run_cross_domain_repeatability()

    assert report.domains_evaluated == ["healthcare", "logistics", "education"]
    assert len(report.results) == 3
    assert report.all_domains_verified is True
    assert report.release_claim_supported is True
    assert report.failed_or_inconclusive_domains == []
    assert report.mean_quality == 1.0
    assert report.mean_reliability == 1.0
    assert report.mean_cost_usd > 0.0
    assert report.cost_spread_usd > 0.0

    reused_all = {cap for r in report.results for cap in r.reused_capabilities}
    assert reused_all == set(DEFAULT_REUSABLE_CAPABILITIES)


def test_cross_domain_repeatability_is_reproducible() -> None:
    first = run_cross_domain_repeatability()
    second = run_cross_domain_repeatability()

    assert first.mean_quality == second.mean_quality
    assert first.mean_cost_usd == second.mean_cost_usd
    assert first.mean_reliability == second.mean_reliability
    assert first.quality_spread == second.quality_spread
    assert first.cost_spread_usd == second.cost_spread_usd
    assert first.reliability_spread == second.reliability_spread


def test_failed_and_inconclusive_domains_remain_visible() -> None:
    failing_fixture = BenchmarkFixture(
        fixture_id="repeat-retail-failed",
        name="Synthetic Retail Inventory",
        domain="retail",
        input_data={
            "data_classification": "public_synthetic",
            "required_capabilities": ["instructor-data-models"],
            "simulated_test_total": 5,
            "simulated_test_passed": 3,
            "build_succeeds": False,
            "estimated_cost_usd": 0.60,
            "repeat_runs_total": 3,
            "repeat_runs_passed": 1,
        },
        expected_output={"status": "failed"},
        deterministic_seed=228,
    )
    inconclusive_fixture = BenchmarkFixture(
        fixture_id="repeat-energy-inconclusive",
        name="Synthetic Energy Grid",
        domain="energy",
        input_data={
            "data_classification": "public_synthetic",
            "required_capabilities": ["qdrant-client-data-models"],
            "simulated_test_total": 0,
            "simulated_test_passed": 0,
            "build_succeeds": True,
            "estimated_cost_usd": 0.25,
            "repeat_runs_total": 1,
            "repeat_runs_passed": 0,
        },
        expected_output={"status": "inconclusive"},
        deterministic_seed=228,
    )

    report = run_cross_domain_repeatability(
        fixtures=[CROSS_DOMAIN_FIXTURES[0], failing_fixture, inconclusive_fixture]
    )

    assert report.all_domains_verified is False
    assert report.release_claim_supported is False
    assert report.failed_or_inconclusive_domains == ["retail", "energy"]
    statuses = {r.domain: r.status for r in report.results}
    assert statuses["healthcare"] == ChallengeStatus.VERIFIED
    assert statuses["retail"] == ChallengeStatus.FAILED
    assert statuses["energy"] == ChallengeStatus.INCONCLUSIVE
    assert all(r.failed_or_inconclusive_visible for r in report.results)
