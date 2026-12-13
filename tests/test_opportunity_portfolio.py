import pytest

from packages.foundry_ui.opportunity_portfolio import (
    DecisionStatus,
    EvidenceQuality,
    OpportunityAlternative,
    OpportunityPortfolioItem,
    OpportunityPortfolioService,
    RiskItem,
)


def _sample_service() -> OpportunityPortfolioService:
    svc = OpportunityPortfolioService()
    alt_a = OpportunityAlternative(
        id="alt-1",
        title="Incremental API Rollout",
        description="Roll out to 10% of traffic first.",
        expected_impact=8.0,
        effort_score=2.0,
        confidence=0.85,
        evidence_quality=EvidenceQuality.HIGH,
        evidence_refs=["ev-101", "ev-102"],
        risks=[
            RiskItem(
                id="risk-1",
                description="Latency spike under load",
                severity="medium",
                likelihood="low",
                mitigation="Auto-rollback threshold",
            )
        ],
    )
    alt_b = OpportunityAlternative(
        id="alt-2",
        title="Full Rewrite",
        description="Replace legacy pipeline at once.",
        expected_impact=9.0,
        effort_score=9.0,
        confidence=0.4,
        evidence_quality=EvidenceQuality.LOW,
    )
    svc.add_opportunity(
        OpportunityPortfolioItem(
            id="opp-1",
            title="Reduce Onboarding Friction",
            problem_statement="New users drop off during workspace setup.",
            priority_score=85.0,
            alternatives=[alt_b, alt_a],
            evidence_quality=EvidenceQuality.HIGH,
        )
    )
    svc.add_opportunity(
        OpportunityPortfolioItem(
            id="opp-2",
            title="Automate Billing Alerts",
            problem_statement="Late notifications cause unexpected overages.",
            priority_score=90.0,
            alternatives=[],
            evidence_quality=EvidenceQuality.MEDIUM,
        )
    )
    return svc


def test_compare_alternatives_ranks_and_surfaces_uncertainty() -> None:
    svc = _sample_service()
    comparison = svc.compare_alternatives("opp-1")

    assert comparison["opportunity_id"] == "opp-1"
    assert comparison["evidence_quality"] == "high"
    assert "not predictive" in str(comparison["uncertainty_caveat"]).lower()

    alts = comparison["alternatives"]
    assert len(alts) == 2
    assert alts[0]["id"] == "alt-1"
    assert alts[0]["value_effort_ratio"] == 4.0
    assert alts[0]["evidence_count"] == 2
    assert alts[0]["risk_count"] == 1
    assert alts[1]["id"] == "alt-2"


def test_prioritize_opportunities_orders_by_score_and_evidence() -> None:
    svc = _sample_service()
    svc.add_opportunity(
        OpportunityPortfolioItem(
            id="opp-3",
            title="Same Score High Evidence",
            problem_statement="Test tie-break.",
            priority_score=90.0,
            evidence_quality=EvidenceQuality.HIGH,
        )
    )
    prioritized = svc.prioritize_opportunities()
    assert [o.id for o in prioritized] == ["opp-3", "opp-2", "opp-1"]


def test_record_decision_and_validation() -> None:
    svc = _sample_service()
    decision = svc.record_decision(
        opportunity_id="opp-1",
        chosen_alternative_id="alt-1",
        status=DecisionStatus.APPROVED,
        rationale="Strongest value/effort ratio with high evidence.",
        decided_by="product-lead",
        evidence_refs=["ev-101"],
    )
    assert decision.status == DecisionStatus.APPROVED
    assert svc.get_opportunity("opp-1").decision is decision

    with pytest.raises(KeyError):
        svc.record_decision("missing", None, DecisionStatus.DEFERRED, "n/a", "lead")

    with pytest.raises(ValueError):
        svc.record_decision("opp-1", "bad-alt", DecisionStatus.APPROVED, "n/a", "lead")


def test_portfolio_summary() -> None:
    svc = _sample_service()
    svc.record_decision(
        opportunity_id="opp-1",
        chosen_alternative_id="alt-1",
        status=DecisionStatus.APPROVED,
        rationale="Approved",
        decided_by="lead",
    )
    summary = svc.get_portfolio_summary()
    assert summary["total_opportunities"] == 2
    assert summary["decision_status_counts"]["approved"] == 1
    assert summary["decision_status_counts"]["proposed"] == 1
    assert summary["evidence_quality_counts"]["high"] == 1
    assert summary["evidence_quality_counts"]["medium"] == 1
    assert len(summary["top_priorities"]) == 2
