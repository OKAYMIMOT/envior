"""PR 6: 12-Document Architecture & Implementation Specification Generator tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from packages.frontier.opportunity_validation import (
    EvidenceSourceInput,
    OpportunityCandidate,
    OpportunityValidator,
)
from workers.foundry.spec_generator import (
    REQUIRED_SPEC_DOCUMENTS,
    EngineeringSpecGenerator,
)


def test_spec_generator_produces_all_12_consistent_documents(tmp_path: Path) -> None:
    validator = OpportunityValidator()
    candidate = OpportunityCandidate(
        opportunity_id="opp-spec-001",
        title="Automated Cold-Chain Excursion Alerting",
        problem_statement="Food hubs lose 18% of perishable surplus due to unmonitored transit temps.",
        root_cause="Lack of low-cost telemetry adapters and automated excursion alerts.",
        affected_stakeholders=["regional food banks", "smallholder farms"],
        sources=[
            EvidenceSourceInput(
                source_id="s1", origin="usda.gov", reliability=0.91, freshness_days=20
            ),
            EvidenceSourceInput(
                source_id="s2", origin="arxiv.org", reliability=0.84, freshness_days=60
            ),
        ],
        recurrence_score=0.85,
        existing_solution_coverage=0.25,
        technical_feasibility=0.88,
        estimated_build_cost_usd=8000.0,
        estimated_annual_benefit_usd=36000.0,
        estimated_time_saved_hours_per_month=95.0,
        uncertainty_notes=["Sub-zero battery life requires field verification."],
    )
    report = validator.evaluate(candidate)
    gen = EngineeringSpecGenerator()
    pkg = gen.generate(candidate, report)

    assert tuple(pkg.documents.keys()) == REQUIRED_SPEC_DOCUMENTS
    assert len(pkg.documents) == 12
    for name, content in pkg.documents.items():
        assert candidate.title in content, f"{name} missing opportunity title"

    written = pkg.write_to_directory(tmp_path / "specs")
    assert len(written) == 12
    assert all(p.exists() for p in written)


def test_spec_generator_refuses_rejected_opportunity() -> None:
    validator = OpportunityValidator()
    weak = OpportunityCandidate(
        opportunity_id="opp-rej-1",
        title="Already Solved App",
        problem_statement="A problem that is already completely solved by existing tools.",
        root_cause="Saturated market with high existing coverage.",
        affected_stakeholders=["users"],
        sources=[
            EvidenceSourceInput(
                source_id="s1", origin="blog.example", reliability=0.4, freshness_days=800
            )
        ],
        recurrence_score=0.2,
        existing_solution_coverage=0.95,
        technical_feasibility=0.9,
        estimated_build_cost_usd=10000.0,
        estimated_annual_benefit_usd=1000.0,
        estimated_time_saved_hours_per_month=1.0,
        uncertainty_notes=["No demand."],
    )
    report = validator.evaluate(weak)
    with pytest.raises(ValueError, match="rejected opportunity"):
        EngineeringSpecGenerator().generate(weak, report)
