"""PR 14: Continuous Discovery and Portfolio Evolution tests."""

from __future__ import annotations

from pathlib import Path

from packages.network_orchestration.portfolio_evolution import (
    PortfolioEvolutionEngine,
    PortfolioProject,
)


def test_portfolio_evolution_deduplicates_questions_and_generates_improvement_prs(
    tmp_path: Path,
) -> None:
    db = tmp_path / "portfolio.db"
    engine = PortfolioEvolutionEngine(db)

    q = "How can regional food hubs reduce cold-chain spoilage?"
    assert engine.should_investigate(q) is True
    assert engine.record_investigation(q) == 1

    # Already investigated -> skip unless new evidence emerges
    assert engine.should_investigate(q) is False
    assert engine.should_investigate(q, new_evidence_available=True) is True
    assert engine.record_investigation(q) == 2

    # Register two independent projects in the portfolio
    engine.register_project(
        PortfolioProject(
            project_slug="coldchain-live",
            research_question=q,
            target_metric="alert_latency_seconds < 60",
        )
    )
    engine.register_project(
        PortfolioProject(
            project_slug="grid-outage-monitor",
            research_question="How to detect feeder packet dropouts?",
            target_metric="detection_rate >= 0.99",
        )
    )

    updated = engine.record_dependency_or_security_update(
        "coldchain-live", "Upgrade fastapi to patch CVE-2026-0001"
    )
    assert len(updated.improvement_prs) == 1
    assert updated.health_status == "needs_update"

    measured = engine.record_outcome_measurement(
        "grid-outage-monitor", measured_metric=0.995, target_achieved=True
    )
    assert measured.target_achieved is True

    # Survives restart without corrupting or duplicating previous projects
    restarted = PortfolioEvolutionEngine(db)
    summary = restarted.portfolio_summary()
    assert summary["total_projects"] == 2
    assert summary["targets_achieved"] == 1
    assert summary["pending_improvement_prs"] == 1
