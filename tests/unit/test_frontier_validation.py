"""Unit tests for FRONTIER problem validation engine (PR 2.5)."""

from packages.discovery_contracts.models import EvidenceItem
from packages.frontier import (
    FrontierService,
    ProblemValidationInput,
    ValidationState,
)


def _ev(idx: int, source_url: str, title: str, excerpt: str) -> EvidenceItem:
    return EvidenceItem(
        id=f"ev-{idx}",
        source_id=f"src-{idx}",
        source_url=source_url,
        title=title,
        excerpt=excerpt,
        citation_locator=f"section-{idx}",
        quality_score=0.85,
    )


def test_seeded_unsupported_claims_never_validated() -> None:
    service = FrontierService()

    no_evidence = ProblemValidationInput(
        problem_id="p-unsupported-0",
        title="Unsupported claim with zero evidence",
        description="Claimed widespread outage without any sources.",
    )
    single_source = ProblemValidationInput(
        problem_id="p-unsupported-1",
        title="Single-source claim",
        description="Only one blog post mentions this issue.",
        evidence=[
            _ev(1, "https://example.org/post-1", "Blog post", "Severe daily failures reported."),
        ],
        affected_groups=["clinics"],
        geography="US",
        timeframe="2025",
    )

    res_zero = service.validate_problem(no_evidence)
    res_single = service.validate_problem(single_source)

    assert res_zero.validation_state == ValidationState.INSUFFICIENT_EVIDENCE
    assert res_zero.validation_state != ValidationState.VALIDATED
    assert len(res_zero.cannot_be_established) == 7

    assert res_single.validation_state in {
        ValidationState.INSUFFICIENT_EVIDENCE,
        ValidationState.CANDIDATE,
    }
    assert res_single.validation_state != ValidationState.VALIDATED
    assert any("Data coverage insufficient" in gap for gap in res_single.cannot_be_established)


def test_scoped_validation_identifies_what_cannot_be_established() -> None:
    service = FrontierService()
    problem = ProblemValidationInput(
        problem_id="p-scoped",
        title="Rural clinic power interruptions",
        description="Clinics experience frequent outages.",
        evidence=[
            _ev(
                1,
                "https://gov.example/report-1",
                "Regional audit",
                "Daily outages affect 40% of clinics.",
            ),
            _ev(
                2,
                "https://ngo.example/survey-2",
                "NGO survey",
                "Critical cold-chain loss reported.",
            ),
        ],
        affected_groups=["rural clinics"],
        geography="East Africa",
    )

    res = service.validate_problem(problem)

    assert res.validation_state == ValidationState.SCOPED_VALIDATED
    assert set(res.assessments.keys()) == {
        "existence",
        "frequency",
        "severity",
        "affected_groups",
        "geography",
        "timeframe",
        "data_coverage",
    }
    assert res.assessments["timeframe"].established is False
    assert any("Timeframe" in gap for gap in res.cannot_be_established)
    assert any("East Africa" in note for note in res.scoped_notes)


def test_fully_supported_problem_is_validated() -> None:
    service = FrontierService()
    problem = ProblemValidationInput(
        problem_id="p-valid",
        title="Cold-chain vaccine spoilage",
        description="Verified spoilage due to grid instability.",
        evidence=[
            _ev(1, "https://who.int/report", "WHO Audit", "Annual incidence of 18% spoilage."),
            _ev(2, "https://health.gov/data", "Ministry Data", "Severe cost and vaccine loss."),
        ],
        affected_groups=["rural health centers"],
        geography="Sub-Saharan Africa",
        timeframe="2023-2025",
        frequency_claim="18% annual incidence",
        severity_claim="High cost and immunization loss",
    )

    results = service.validate_problems([problem])
    assert len(results) == 1
    res = results[0]
    assert res.validation_state == ValidationState.VALIDATED
    assert res.rejected is False
    assert res.cannot_be_established == []
    assert all(a.established for a in res.assessments.values())


def test_rejected_weak_candidate_explains_missing_evidence_and_limitations() -> None:
    service = FrontierService()
    problem = ProblemValidationInput(
        problem_id="p-weak",
        title="Unverified clinic wait time spike",
        description="Single anecdotal report without corroboration.",
        evidence=[],
        scale="local",
        known_limitations=["No baseline wait-time dataset available"],
    )

    res = service.validate_problems([problem])[0]
    assert res.validation_state == ValidationState.INSUFFICIENT_EVIDENCE
    assert res.rejected is True
    assert len(res.cannot_be_established) >= 1
    assert res.known_limitations == ["No baseline wait-time dataset available"]
