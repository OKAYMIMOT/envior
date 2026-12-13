"""Unit tests for FRONTIER problem dossier and review workflow (PR 2.9)."""

from __future__ import annotations

import pytest

from packages.frontier.dossier import (
    DossierAlternative,
    DossierCitation,
    DossierGap,
    DossierInput,
    ExpertReviewRecord,
    ReviewStatus,
)
from packages.frontier.service import FrontierService


def _sample_dossier_input() -> DossierInput:
    return DossierInput(
        dossier_id="dos-001",
        problem_id="prob-001",
        title="Grid-scale battery degradation under fast cycling",
        summary="High-rate cycling accelerates capacity fade in LFP cells above 40C.",
        ai_claims=[
            "Fast cycling above 40C increases SEI growth rate by 2.1x.",
            "Thermal throttling mitigates fade but reduces peak dispatch capacity.",
        ],
        citations=[
            DossierCitation(
                source_id="src-101",
                title="Thermal Aging in LFP Cells",
                locator="Section 3.2, Table 2",
                claim_supported="Fast cycling above 40C increases SEI growth rate by 2.1x.",
            )
        ],
        gaps=[
            DossierGap(
                gap_id="gap-01",
                description="Limited 5-year field telemetry for utility-scale deployments.",
                severity="high",
                needed_evidence="Multi-year field degradation logs from >=3 operators.",
            )
        ],
        alternatives=[
            DossierAlternative(
                alternative_id="alt-01",
                title="Liquid-cooled pack redesign",
                summary="Add active thermal management instead of software throttling.",
                tradeoffs=["Higher upfront capex", "Added parasitic load"],
            )
        ],
        recommended_next_steps=[
            "Collect 12-month field telemetry from partner substation.",
            "Run independent thermal-cycling validation in Failure Lab.",
        ],
    )


def test_build_dossier_contains_structured_sections() -> None:
    service = FrontierService()
    dossier = service.build_dossier(_sample_dossier_input())

    assert dossier.dossier_id == "dos-001"
    assert len(dossier.citations) == 1
    assert len(dossier.gaps) == 1
    assert len(dossier.alternatives) == 1
    assert len(dossier.recommended_next_steps) == 2
    assert dossier.review_records == []


def test_submit_review_stores_separate_record_without_mutating_ai_claims() -> None:
    service = FrontierService()
    dossier = service.build_dossier(_sample_dossier_input())
    original_claims = list(dossier.ai_claims)

    review = ExpertReviewRecord(
        review_id="rev-001",
        dossier_id="dos-001",
        reviewer_id="expert-42",
        reviewer_role="battery_electrochemist",
        status=ReviewStatus.CHANGES_REQUESTED,
        corrections=["2.1x figure only applies to 2C+ charge rates, not 1C."],
        notes="Clarify C-rate boundary in claim 1.",
        evidence_refs=["src-205"],
    )

    reviewed = service.submit_dossier_review(dossier, review)

    assert reviewed.ai_claims == original_claims
    assert len(reviewed.review_records) == 1
    assert reviewed.review_records[0].review_id == "rev-001"
    assert reviewed.review_records[0].status == ReviewStatus.CHANGES_REQUESTED
    assert dossier.review_records == []


def test_submit_review_rejects_mismatched_dossier_id() -> None:
    service = FrontierService()
    dossier = service.build_dossier(_sample_dossier_input())

    bad_review = ExpertReviewRecord(
        review_id="rev-002",
        dossier_id="dos-999",
        reviewer_id="expert-42",
        status=ReviewStatus.APPROVED,
    )

    with pytest.raises(ValueError, match="does not match"):
        service.submit_dossier_review(dossier, bad_review)


def test_problem_dossier_generator_is_reproducible() -> None:
    from packages.frontier.dossier import (
        DossierClaim,
        DossierContradiction,
        DossierGeneratorInput,
        ProblemDossierGenerator,
        ValidationStatus,
    )

    payload = DossierGeneratorInput(
        problem_id="prob-206",
        title="Grid interconnection queue delays",
        problem_definition="Utility-scale solar and storage projects face multi-year interconnection delays.",
        claims=[
            DossierClaim(
                claim_id="clm-1",
                statement="Median interconnection wait time exceeded 4 years in 2024.",
                evidence_refs=["src-lbnl"],
            )
        ],
        citations=[
            DossierCitation(
                source_id="src-lbnl",
                title="Queued Up 2024",
                locator="p. 12",
                claim_supported="Median wait time exceeded 4 years.",
            )
        ],
        contradictions=[
            DossierContradiction(
                contradiction_id="con-1",
                description="Regional ISO estimates differ on active vs withdrawn capacity.",
                conflicting_source_ids=["src-lbnl", "src-iso"],
            )
        ],
        scope="US FERC-jurisdictional transmission queues",
        affected_groups=["renewable developers", "load-serving entities"],
        existing_responses=["FERC Order 2023 cluster study reform"],
        uncertainty=["Impact of Order 2023 compliance filings remains unmeasured."],
        validation_status=ValidationStatus.VALIDATED,
    )

    generator = ProblemDossierGenerator()
    first = generator.generate(payload)
    second = generator.generate(payload)

    assert first == second
    assert first.dossier_id == second.dossier_id
    assert first.content_hash == second.content_hash
    assert first.validation_status == ValidationStatus.VALIDATED
    assert len(first.claims) == 1
    assert first.claims[0].evidence_refs == ["src-lbnl"]


def test_problem_dossier_generator_requires_evidence_provenance() -> None:
    from packages.frontier.dossier import (
        DossierClaim,
        DossierGeneratorInput,
        ProblemDossierGenerator,
    )

    payload = DossierGeneratorInput(
        problem_id="prob-207",
        title="Missing provenance test",
        problem_definition="Every factual claim must reference a known citation.",
        claims=[
            DossierClaim(
                claim_id="clm-missing",
                statement="Unsupported claim without matching citation.",
                evidence_refs=["src-unknown"],
            )
        ],
        citations=[
            DossierCitation(
                source_id="src-known",
                title="Known Source",
                locator="sec 1",
                claim_supported="Known claim.",
            )
        ],
        scope="Unit test scope",
        affected_groups=["testers"],
    )

    generator = ProblemDossierGenerator()
    with pytest.raises(ValueError, match="unknown evidence sources"):
        generator.generate(payload)
