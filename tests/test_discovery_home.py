"""Unit tests for PR 19.1 — Discovery Home."""

from packages.discovery_ui import (
    CandidateProblem,
    DiscoveryHomeService,
    EvidenceItem,
    EvidenceQuality,
    InvestigationStatus,
    InvestigationSummary,
    ProblemStatus,
)


def test_discovery_home_empty_overview():
    service = DiscoveryHomeService()
    snapshot = service.get_overview()

    assert snapshot.total_investigations == 0
    assert snapshot.active_investigations_count == 0
    assert snapshot.candidate_problems_count == 0
    assert snapshot.validated_problems_count == 0
    assert snapshot.high_quality_evidence_count == 0
    assert snapshot.average_evidence_quality_score == 0.0


def test_discovery_home_aggregates_investigations_problems_and_evidence():
    service = DiscoveryHomeService()

    service.upsert_investigation(
        InvestigationSummary(
            investigation_id="inv-1",
            title="Rural Clinic Triage Bottlenecks",
            status=InvestigationStatus.ACTIVE,
            domain="healthcare",
            lead_agent="research-1",
        )
    )
    service.upsert_investigation(
        InvestigationSummary(
            investigation_id="inv-2",
            title="Cold Chain Spoilage",
            status=InvestigationStatus.PAUSED,
            domain="logistics",
        )
    )

    service.upsert_problem(
        CandidateProblem(
            problem_id="prob-1",
            investigation_id="inv-1",
            title="Manual intake forms delay triage",
            status=ProblemStatus.CANDIDATE,
            severity_score=0.85,
            affected_group="rural-nurses",
        )
    )
    service.upsert_problem(
        CandidateProblem(
            problem_id="prob-2",
            investigation_id="inv-1",
            title="No offline patient lookup",
            status=ProblemStatus.VALIDATED,
            severity_score=0.9,
            affected_group="rural-clinics",
        )
    )

    service.upsert_evidence(
        EvidenceItem(
            evidence_id="ev-1",
            investigation_id="inv-1",
            claim="Intake takes 14 minutes on average",
            quality=EvidenceQuality.VERIFIED,
            corroborated=True,
            source_count=4,
        )
    )
    service.upsert_evidence(
        EvidenceItem(
            evidence_id="ev-2",
            investigation_id="inv-2",
            claim="Temperature logs are incomplete",
            quality=EvidenceQuality.LOW,
            corroborated=False,
            source_count=1,
        )
    )

    snapshot = service.get_overview()
    assert snapshot.total_investigations == 2
    assert snapshot.active_investigations_count == 1
    assert snapshot.candidate_problems_count == 1
    assert snapshot.validated_problems_count == 1
    assert snapshot.high_quality_evidence_count == 1
    assert snapshot.average_evidence_quality_score == 0.625


def test_discovery_home_filters_by_investigation_id():
    service = DiscoveryHomeService()

    service.upsert_investigation(
        InvestigationSummary(
            investigation_id="inv-1",
            title="Investigation 1",
            status=InvestigationStatus.ACTIVE,
        )
    )
    service.upsert_investigation(
        InvestigationSummary(
            investigation_id="inv-2",
            title="Investigation 2",
            status=InvestigationStatus.ACTIVE,
        )
    )
    service.upsert_problem(
        CandidateProblem(
            problem_id="prob-1",
            investigation_id="inv-1",
            title="Problem 1",
            status=ProblemStatus.CANDIDATE,
        )
    )
    service.upsert_problem(
        CandidateProblem(
            problem_id="prob-2",
            investigation_id="inv-2",
            title="Problem 2",
            status=ProblemStatus.VALIDATED,
        )
    )
    service.upsert_evidence(
        EvidenceItem(
            evidence_id="ev-1",
            investigation_id="inv-1",
            claim="Claim 1",
            quality=EvidenceQuality.HIGH,
        )
    )

    filtered = service.get_overview(investigation_id="inv-1")
    assert filtered.total_investigations == 1
    assert filtered.candidate_problems_count == 1
    assert filtered.validated_problems_count == 0
    assert filtered.high_quality_evidence_count == 1
    assert filtered.average_evidence_quality_score == 0.75
