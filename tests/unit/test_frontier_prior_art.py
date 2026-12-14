"""Unit tests for FRONTIER existing solution and prior-art investigation (PR 2.6)."""

from __future__ import annotations

from packages.discovery_contracts.models import EvidenceItem, ProblemCandidate
from packages.frontier import (
    DimensionScore,
    EffectivenessLevel,
    FrontierService,
    PriorArtRecord,
    ProblemDossier,
    RankingDimension,
    ResearchStage,
    SearchCoverageStatus,
    SolutionCategory,
)


def _sample_catalog() -> list[PriorArtRecord]:
    return [
        PriorArtRecord(
            solution_id="sol-1",
            title="Municipal Food Recovery Network",
            category=SolutionCategory.PROGRAM,
            summary="Coordinates surplus food redistribution from grocers to shelters.",
            source_url="https://example.org/food-recovery",
            source_title="City Food Recovery Report 2025",
            effectiveness=EffectivenessLevel.MODERATE,
            effectiveness_evidence=["Reduced commercial food waste by 18% in pilot districts"],
            limitations=["Limited cold-chain transport capacity"],
            access_barriers=["Requires municipal permit and refrigerated fleet"],
            tags=["food", "redistribution", "surplus", "recovery"],
        ),
        PriorArtRecord(
            solution_id="sol-2",
            title="ColdChain Sensor Kit",
            category=SolutionCategory.PRODUCT,
            summary="Low-cost temperature telemetry for perishable food recovery.",
            source_url="https://example.org/coldchain-kit",
            source_title="Hardware Telemetry Catalog",
            effectiveness=EffectivenessLevel.HIGH,
            effectiveness_evidence=["Cut spoilage during transit by 31%"],
            limitations=["Battery life degrades below -10C"],
            access_barriers=["Upfront hardware cost for small nonprofits"],
            tags=["cold-chain", "telemetry", "food", "spoilage"],
        ),
        PriorArtRecord(
            solution_id="sol-3",
            title="Peer-Reviewed Redistribution Logistics Study",
            category=SolutionCategory.RESEARCH,
            summary="Empirical study of last-mile food redistribution routing.",
            source_url="https://example.org/logistics-study",
            source_title="Journal of Resource Recovery",
            effectiveness=EffectivenessLevel.MIXED,
            effectiveness_evidence=["Improved route efficiency by 12% in urban cores"],
            limitations=["Rural routes showed no statistically significant gain"],
            access_barriers=["Paywalled dataset and optimization solver"],
            tags=["logistics", "routing", "food", "redistribution"],
        ),
        PriorArtRecord(
            solution_id="sol-4",
            title="Neighborhood Pantry Voucher Intervention",
            category=SolutionCategory.INTERVENTION,
            summary="Direct voucher intervention for household food access.",
            source_url="https://example.org/voucher",
            source_title="Community Nutrition Brief",
            effectiveness=EffectivenessLevel.MODERATE,
            effectiveness_evidence=["Increased fresh produce uptake by 22%"],
            limitations=["Does not address upstream commercial surplus"],
            access_barriers=["Eligibility verification delays"],
            tags=["voucher", "nutrition", "food"],
        ),
    ]


def test_prior_art_investigation_matches_and_compares_solutions() -> None:
    service = FrontierService()
    result = service.investigate_prior_art(
        problem_id="prob-1",
        problem_title="Urban food surplus redistribution bottlenecks",
        problem_description="Perishable food recovery faces cold-chain and routing limitations.",
        catalog=_sample_catalog(),
        sources_searched=["municipal_registry", "academic_index", "hardware_catalog"],
    )

    assert result.problem_id == "prob-1"
    assert len(result.matches) >= 3
    assert result.matches[0].relevance_score >= result.matches[-1].relevance_score
    assert len(result.effectiveness_comparison) == len(result.matches)
    assert any("Limitation:" in item for item in result.key_gaps_and_barriers)
    assert any("Access barrier:" in item for item in result.key_gaps_and_barriers)
    assert result.coverage_statement.coverage_status == SearchCoverageStatus.COMPREHENSIVE
    assert result.coverage_statement.total_records_inspected == 4
    assert result.coverage_statement.matches_found == len(result.matches)
    assert (
        "not found does not mean does not exist" in result.coverage_statement.epistemic_note.lower()
    )


def test_prior_art_not_found_never_equates_to_does_not_exist() -> None:
    service = FrontierService()
    result = service.investigate_prior_art(
        problem_id="prob-2",
        problem_title="Quantum cryogenic magnet recycling",
        problem_description="Specialized superconducting magnet recovery in rural clinics.",
        catalog=_sample_catalog(),
        sources_searched=["municipal_registry"],
    )

    assert result.matches == []
    assert result.coverage_statement.matches_found == 0
    assert result.coverage_statement.total_records_inspected == 4
    assert result.claims_novelty is False
    assert result.unresolved_questions
    assert (
        "not found does not mean does not exist" in result.coverage_statement.epistemic_note.lower()
    )


def test_prior_art_distinguishes_known_partial_gaps_and_unresolved_questions() -> None:
    service = FrontierService()
    catalog = [
        PriorArtRecord(
            solution_id="sol-known",
            title="Municipal Food Policy Mandate",
            category=SolutionCategory.POLICY,
            summary="City-wide food surplus donation policy.",
            effectiveness=EffectivenessLevel.HIGH,
            effectiveness_evidence=["Reduced commercial food waste by 40%"],
            tags=["food", "surplus"],
        ),
        PriorArtRecord(
            solution_id="sol-partial",
            title="Volunteer Cooling Workaround",
            category=SolutionCategory.WORKAROUND,
            summary="Ad-hoc insulated coolers for food surplus.",
            effectiveness=EffectivenessLevel.UNKNOWN,
            limitations=["Limited to small batches"],
            tags=["food", "surplus"],
        ),
    ]
    result = service.investigate_prior_art(
        problem_id="prob-25",
        problem_title="Food surplus spoilage",
        problem_description="Reducing food surplus spoilage in transit.",
        catalog=catalog,
        sources_searched=["policy_db"],
    )

    assert len(result.known_solutions) == 1
    assert result.known_solutions[0].record.solution_id == "sol-known"
    assert len(result.partial_solutions) == 1
    assert result.partial_solutions[0].record.solution_id == "sol-partial"
    assert any("Limited to small batches" in g for g in result.key_gaps_and_barriers)
    assert any("unverified" in q.lower() for q in result.unresolved_questions)
    assert result.claims_novelty is False


def test_problem_dossier_accepts_prior_art_section() -> None:
    service = FrontierService()
    prior_art = service.investigate_prior_art(
        problem_id="prob-3",
        problem_title="Food recovery cold-chain",
        problem_description="Spoilage during surplus food redistribution.",
        catalog=_sample_catalog(),
        sources_searched=["municipal_registry"],
        categories=[SolutionCategory.PROGRAM, SolutionCategory.PRODUCT],
    )

    dossier = ProblemDossier(
        investigation_id="inv-1",
        problem=ProblemCandidate(
            title="Food recovery cold-chain",
            description="Spoilage during surplus food redistribution.",
            domain="resource_recovery",
            evidence_ids=["ev-1"],
        ),
        stages_completed=[ResearchStage.PRIOR_ART],
        dimension_scores=[
            DimensionScore(
                dimension=RankingDimension.FEASIBILITY,
                score=0.7,
                confidence=0.8,
                rationale="Existing programs and telemetry products demonstrate partial feasibility.",
                uncertainty_note="Limited rural deployment data.",
            )
        ],
        uncertainty_summary="Moderate uncertainty due to limited rural data.",
        evidence_items=[
            EvidenceItem(
                source_id="src-1",
                excerpt="Reduced commercial food waste by 18% in pilot districts",
                citation_locator="p. 12",
                quality_score=0.8,
            )
        ],
        prior_art=prior_art,
    )

    assert dossier.prior_art is not None
    assert dossier.prior_art.coverage_statement.coverage_status == SearchCoverageStatus.PARTIAL
    assert "category:research" in dossier.prior_art.coverage_statement.unsearched_areas
