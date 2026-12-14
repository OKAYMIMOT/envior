"""Unit tests for FRONTIER research area and investigation intake (PR 2.2)."""

from packages.frontier import (
    FrontierInvestigationInput,
    FrontierService,
    InvestigationIntakePlanner,
    InvestigationPlan,
)


def test_bounded_request_produces_complete_plan_without_clarification() -> None:
    service = FrontierService()
    intake = FrontierInvestigationInput(
        domain="rural healthcare",
        geography="Appalachia, US",
        population="elderly patients",
        timeframe="2022-2026",
        constraints=["exclude proprietary EHR datasets", "public sources only"],
    )

    plan = service.plan_investigation(intake)

    assert isinstance(plan, InvestigationPlan)
    assert plan.investigation_id == intake.investigation_id
    assert plan.needs_clarification is False
    assert plan.clarifications_needed == []
    assert plan.scope.domain == "rural healthcare"
    assert plan.scope.geography == "Appalachia, US"
    assert plan.scope.population == "elderly patients"
    assert plan.scope.timeframe == "2022-2026"
    assert len(plan.source_strategy.primary_sources) >= 1
    assert len(plan.source_strategy.search_queries) >= 1
    assert any("exclude proprietary EHR datasets" in ex for ex in plan.exclusions)
    assert any("public sources only" in ex for ex in plan.exclusions)


def test_partially_unspecified_request_bounds_defaults_without_unnecessary_clarification() -> None:
    planner = InvestigationIntakePlanner()
    intake = FrontierInvestigationInput(
        domain="open-source scientific reproducibility",
        geography="unspecified",
        population="academic researchers",
        timeframe="unspecified",
    )

    plan = planner.plan(intake)

    assert plan.needs_clarification is False
    assert "global" in plan.scope.geography.lower()
    assert "2021-2026" in plan.scope.timeframe
    assert any("global bound" in ex.lower() for ex in plan.exclusions)


def test_missing_material_variables_trigger_targeted_clarifications() -> None:
    planner = InvestigationIntakePlanner()

    housing_intake = FrontierInvestigationInput(
        domain="housing", geography="unspecified", population="renters"
    )
    housing_plan = planner.plan(housing_intake)
    assert housing_plan.needs_clarification is True
    assert any(c.variable == "geography" for c in housing_plan.clarifications_needed)

    cyber_intake = FrontierInvestigationInput(
        domain="cybersecurity", geography="US", timeframe="unspecified"
    )
    cyber_plan = planner.plan(cyber_intake)
    assert cyber_plan.needs_clarification is True
    assert any(c.variable == "timeframe" for c in cyber_plan.clarifications_needed)

    generic_intake = FrontierInvestigationInput(
        domain="general", geography="US", population="adults"
    )
    generic_plan = planner.plan(generic_intake)
    assert generic_plan.needs_clarification is True
    assert any(c.variable == "domain" for c in generic_plan.clarifications_needed)
