"""Unit tests for PR 2.1 — FRONTIER service and methodology contract."""

from packages.discovery_contracts.models import ProblemCandidate, ProblemStatus
from packages.frontier import (
    FrontierInvestigationInput,
    FrontierMethodologyContract,
    FrontierRole,
    FrontierService,
    ProblemDossier,
    RankingDimension,
    ResearchStage,
    is_valid_candidate_problem,
)


def test_methodology_contract_defines_stages_roles_and_dimensions() -> None:
    contract = FrontierMethodologyContract()
    assert ResearchStage.INTAKE in contract.stages
    assert ResearchStage.DOSSIER_SYNTHESIS in contract.stages
    assert FrontierRole.SIGNAL_MINER in contract.roles
    assert FrontierRole.HUMAN_REVIEWER in contract.roles
    assert set(contract.ranking_dimensions) == set(RankingDimension)
    assert contract.uncertainty_policy.forbid_opaque_composite_score is True
    assert contract.uncertainty_policy.require_explicit_uncertainty_note is True


def test_candidate_problem_criteria_validation() -> None:
    valid = ProblemCandidate(
        title="Cold-chain spoilage in regional food recovery",
        domain="resource-recovery",
        description="Perishable surplus food spoils before reaching regional distribution hubs.",
        affected_groups=["regional food banks", "smallholder farms"],
        evidence_ids=["ev-1"],
    )
    assert is_valid_candidate_problem(valid) is True

    missing_groups = ProblemCandidate(
        title="Unattributed issue",
        domain="resource-recovery",
        description="A problem description that is long enough to pass length check.",
        affected_groups=[],
        evidence_ids=["ev-1"],
    )
    assert is_valid_candidate_problem(missing_groups) is False


def test_frontier_service_runs_on_fixtures_and_produces_schema_valid_dossiers() -> None:
    service = FrontierService()
    investigation = FrontierInvestigationInput(
        domain="resource-recovery",
        geography="Pacific Northwest",
        population="Community food hubs",
        timeframe="2025-2026",
    )
    fixtures = [
        {
            "title": "Surplus produce spoilage during weekend transit",
            "description": "Refrigerated transport capacity drops on weekends, causing spoilage.",
            "affected_groups": ["food hubs", "local growers"],
            "evidence": [
                {
                    "source_id": "src-1",
                    "excerpt": (
                        "22% of weekend donations were discarded due to temperature excursion."
                    ),
                    "citation_locator": "report:p4",
                    "quality_score": 0.85,
                },
                {
                    "source_id": "src-2",
                    "excerpt": "Three hubs reported no weekend cold-storage intake.",
                    "citation_locator": "survey:q7",
                    "quality_score": 0.75,
                },
            ],
            "dimension_scores": {"scale": 0.7, "severity": 0.8, "feasibility": 0.65},
        },
        {
            # Should be skipped: no evidence
            "title": "Unsupported claim",
            "description": "No evidence provided for this fixture.",
            "affected_groups": ["unknown"],
            "evidence": [],
        },
    ]

    dossiers = service.run_on_fixture(investigation, fixtures)
    assert len(dossiers) == 1
    dossier = dossiers[0]
    assert isinstance(dossier, ProblemDossier)
    assert dossier.problem.status == ProblemStatus.CANDIDATE
    assert len(dossier.dimension_scores) == len(RankingDimension)
    assert len(dossier.evidence_items) == 2
    assert "insufficient-evidence" not in dossier.uncertainty_summary
