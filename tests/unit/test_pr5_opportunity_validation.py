"""PR 5: Real-World Problem and Opportunity Validation tests."""

from __future__ import annotations

from packages.frontier.opportunity_validation import (
    EvidenceSourceInput,
    OpportunityCandidate,
    OpportunityValidator,
    RejectionReason,
    ValidationDecision,
)


def _strong_candidate(opportunity_id: str = "opp-strong-1") -> OpportunityCandidate:
    return OpportunityCandidate(
        opportunity_id=opportunity_id,
        title="Regional Cold-Chain Excursion Alerting",
        problem_statement="Food hubs lose 18% of perishable surplus due to unmonitored transit temps.",
        root_cause="Small hubs lack low-cost telemetry adapters and automated SMS/webhook alerting.",
        affected_stakeholders=["regional food banks", "smallholder farms"],
        sources=[
            EvidenceSourceInput(
                source_id="s1", origin="usda.gov", reliability=0.92, freshness_days=45
            ),
            EvidenceSourceInput(
                source_id="s2", origin="arxiv.org", reliability=0.85, freshness_days=90
            ),
            EvidenceSourceInput(
                source_id="s3", origin="github.com", reliability=0.78, freshness_days=30
            ),
        ],
        recurrence_score=0.88,
        existing_solution_coverage=0.30,
        technical_feasibility=0.85,
        estimated_build_cost_usd=10000.0,
        estimated_annual_benefit_usd=45000.0,
        estimated_time_saved_hours_per_month=120.0,
        counterevidence=["Rural cellular dead zones require local buffering"],
        uncertainty_notes=["Hardware sensor failure rate in sub-zero transit needs pilot data."],
    )


def test_strong_opportunity_is_accepted_and_duplicate_is_rejected() -> None:
    validator = OpportunityValidator()
    report = validator.evaluate(_strong_candidate())
    assert report.decision == ValidationDecision.ACCEPTED
    assert report.independent_source_count == 3
    assert report.roi_ratio >= 4.0

    dup = validator.evaluate(_strong_candidate(opportunity_id="opp-dup-2"))
    assert dup.decision == ValidationDecision.REJECTED
    assert RejectionReason.DUPLICATE_OPPORTUNITY in dup.rejection_reasons


def test_weak_already_solved_and_uneconomic_opportunities_are_rejected() -> None:
    validator = OpportunityValidator()
    weak = OpportunityCandidate(
        opportunity_id="opp-weak-1",
        title="Generic Todo List App",
        problem_statement="People want to write down tasks on a digital list.",
        root_cause="Many existing apps already solve this thoroughly.",
        affected_stakeholders=["consumers"],
        sources=[
            EvidenceSourceInput(
                source_id="s1", origin="blog.example", reliability=0.40, freshness_days=900
            )
        ],
        recurrence_score=0.20,
        existing_solution_coverage=0.95,
        technical_feasibility=0.90,
        estimated_build_cost_usd=20000.0,
        estimated_annual_benefit_usd=5000.0,
        estimated_time_saved_hours_per_month=2.0,
        uncertainty_notes=["No differentiated market demand."],
    )
    report = validator.evaluate(weak)
    assert report.decision == ValidationDecision.REJECTED
    assert RejectionReason.INSUFFICIENT_SOURCES in report.rejection_reasons
    assert RejectionReason.ALREADY_SOLVED in report.rejection_reasons
    assert RejectionReason.UNECONOMIC in report.rejection_reasons
