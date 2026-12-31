"""Unit and API tests for UI-18 — Discovery Workbench."""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
CONTROL_PLANE_DIR = REPO_ROOT / "apps" / "control-plane"
if str(CONTROL_PLANE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE_DIR))

from app.discovery_workbench_routes import (  # noqa: E402
    reset_discovery_workbench_engine,
)
from app.intelligence_environment_routes import (  # noqa: E402
    get_intelligence_engine,
    reset_intelligence_engine,
)
from app.project_brief_studio_routes import (  # noqa: E402
    get_brief_studio_engine,
    reset_brief_studio_engine,
)

from app.main import app  # noqa: E402
from packages.common_models.discovery_workbench import (  # noqa: E402
    AddClaimRequest,
    AddDiscoverySourceRequest,
    AddResearchQuestionRequest,
    AddUnknownRequest,
    BriefHandoffRequest,
    ClaimSupportState,
    CreateOpportunityRequest,
    FeasibilityStatus,
    HandoffReadinessStatus,
    MapEvidenceRequest,
    SourceCredibilityTier,
    SourceFreshness,
    UpdateFeasibilityRequest,
)
from packages.common_models.intelligence_environment import (  # noqa: E402
    DiscoverySourceMode,
    IntelligenceExperienceMode,
)
from packages.common_models.opportunity_validation import (  # noqa: E402
    EvidencePolarity,
    EvidenceType,
    FindingStatus,
)
from packages.foundry_ui.discovery_workbench import (  # noqa: E402
    L3_VERIFIED_CAPABILITIES,
    DiscoveryWorkbenchEngine,
    DiscoveryWorkbenchValidationError,
    render_discovery_workbench_html,
)
from packages.foundry_ui.intelligence_environment import (  # noqa: E402
    IntelligenceEnvironmentEngine,
)
from packages.foundry_ui.project_brief_studio import (  # noqa: E402
    ProjectBriefStudioEngine,
)

REQUIRED_L3_CAPABILITIES = {
    "instructor-container-blueprint",
    "instructor-data-models",
    "instructor-api-subsystem",
    "resend-python-container-blueprint",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
    "unleash-client-python-container-blueprint",
    "stripe-python-api-subsystem",
}


def test_l3_capabilities_reused_complete() -> None:
    assert REQUIRED_L3_CAPABILITIES.issubset(set(L3_VERIFIED_CAPABILITIES.keys()))
    for cap_id in REQUIRED_L3_CAPABILITIES:
        assert L3_VERIFIED_CAPABILITIES[cap_id]["maturity"] == "L3"


def test_live_sources_reject_placeholder_domains_and_missing_urls() -> None:
    engine = DiscoveryWorkbenchEngine()
    opp = engine.create_opportunity(
        CreateOpportunityRequest(
            title="Automated Compliance Evidence Collector",
            problem_statement="Engineering teams spend days assembling SOC2 evidence manually.",
        )
    )

    for bad_url in [
        "",
        "https://example.com/report",
        "http://localhost:8080/mock",
        "https://research.fake.test/article",
        "not-a-url",
    ]:
        with pytest.raises(DiscoveryWorkbenchValidationError):
            engine.add_source(
                opp.opportunity_id,
                AddDiscoverySourceRequest(
                    title="Invalid Live Source",
                    source_url=bad_url,
                    source_mode=DiscoverySourceMode.LIVE,
                ),
            )

    # Simulated sources are explicitly allowed to use fixture/empty URLs
    sim_src = engine.add_source(
        opp.opportunity_id,
        AddDiscoverySourceRequest(
            title="Simulated Interview Fixture",
            source_url="https://example.com/simulated-fixture",
            source_mode=DiscoverySourceMode.SIMULATED,
        ),
    )
    assert sim_src.source_mode == DiscoverySourceMode.SIMULATED
    updated = engine.get_opportunity(opp.opportunity_id)
    assert updated.contains_simulated_data is True
    assert updated.confidence is None
    assert updated.handoff_readiness == HandoffReadinessStatus.BLOCKED_SIMULATED_ONLY


def test_corroboration_contradictions_freshness_and_real_world_validation() -> None:
    engine = DiscoveryWorkbenchEngine()
    opp = engine.create_opportunity(
        CreateOpportunityRequest(
            title="CI Flaky Test Triage Workbench",
            problem_statement="Flaky integration tests block merges and waste developer compute.",
            project_id="proj-ci-triage",
        )
    )
    rq = engine.add_research_question(
        opp.opportunity_id,
        AddResearchQuestionRequest(
            question="Do engineering teams lose >4 hours/week to flaky CI triage?",
            hypothesis="Mid-size teams lose 4-8 engineer hours weekly on flaky test reruns.",
            falsification_criteria="<2 hours/week across 10+ interviewed teams.",
        ),
    )

    fresh_date = (datetime.now(UTC) - timedelta(days=5)).isoformat()
    stale_date = (datetime.now(UTC) - timedelta(days=240)).isoformat()

    src1 = engine.add_source(
        opp.opportunity_id,
        AddDiscoverySourceRequest(
            title="DORA DevOps Benchmark",
            source_url="https://dora.dev/research/2026/ci-reliability",
            publisher="DORA",
            source_mode=DiscoverySourceMode.LIVE,
            credibility_tier=SourceCredibilityTier.PRIMARY_EMPIRICAL,
            published_at=fresh_date,
        ),
    )
    src2 = engine.add_source(
        opp.opportunity_id,
        AddDiscoverySourceRequest(
            title="Customer Interview Batch #1",
            source_url="https://interviews.enviorlab.app/ci-triage-2026",
            publisher="ENVIOR Field Research",
            source_mode=DiscoverySourceMode.LIVE,
            credibility_tier=SourceCredibilityTier.PRIMARY_EMPIRICAL,
            published_at=stale_date,
        ),
    )
    assert src1.freshness == SourceFreshness.FRESH
    assert src2.freshness == SourceFreshness.STALE

    claim = engine.add_claim(
        opp.opportunity_id,
        AddClaimRequest(
            statement="Teams lose over 5 hours per week triaging flaky CI pipelines.",
            question_id=rq.question_id,
        ),
    )
    assert claim.support_state == ClaimSupportState.UNSUPPORTED

    # Single live desk source -> SINGLE_SOURCE
    claim = engine.map_evidence_to_claim(
        opp.opportunity_id,
        claim.claim_id,
        MapEvidenceRequest(
            source_id=src1.source_id,
            evidence_type=EvidenceType.DESK_RESEARCH,
            polarity=EvidencePolarity.SUPPORTING,
            excerpt="Survey of 420 engineering teams reported median 5.4 hours/week lost to flaky builds.",
            sample_size=420,
        ),
    )
    assert claim.support_state == ClaimSupportState.SINGLE_SOURCE
    assert claim.independent_live_sources == 1

    # Second distinct live domain with real-world interview -> CORROBORATED + VERIFIED_FINDING
    claim = engine.map_evidence_to_claim(
        opp.opportunity_id,
        claim.claim_id,
        MapEvidenceRequest(
            source_id=src2.source_id,
            evidence_type=EvidenceType.USER_INTERVIEW,
            polarity=EvidencePolarity.SUPPORTING,
            excerpt="9 of 12 interviewed staff engineers confirmed >5h/week spent on flaky test reruns.",
            sample_size=12,
        ),
    )
    assert claim.support_state == ClaimSupportState.CORROBORATED
    assert claim.independent_live_sources == 2
    assert claim.has_real_world_evidence is True
    opp_after = engine.get_opportunity(opp.opportunity_id)
    assert opp_after.status == FindingStatus.VERIFIED_FINDING
    assert opp_after.confidence is not None and opp_after.confidence >= 0.8
    assert opp_after.handoff_readiness == HandoffReadinessStatus.READY

    # Contradicting evidence flips claim to CONTESTED and blocks handoff
    claim = engine.map_evidence_to_claim(
        opp.opportunity_id,
        claim.claim_id,
        MapEvidenceRequest(
            source_id=src2.source_id,
            evidence_type=EvidenceType.EXPERIMENT,
            polarity=EvidencePolarity.CONTRADICTING,
            excerpt="Teams using deterministic ephemeral sandboxes reported <30 min/week flake overhead.",
            sample_size=6,
        ),
    )
    assert claim.support_state == ClaimSupportState.CONTESTED
    assert claim.contradicting_evidence_count == 1
    opp_contested = engine.get_opportunity(opp.opportunity_id)
    assert (
        opp_contested.handoff_readiness == HandoffReadinessStatus.BLOCKED_UNRESOLVED_CONTRADICTIONS
    )


def test_feasibility_requires_recorded_sources_and_report_exports_cleanly() -> None:
    engine = DiscoveryWorkbenchEngine()
    opp = engine.create_opportunity(
        CreateOpportunityRequest(
            title="Supply Chain SBOM Drift Monitor",
            problem_statement="Runtime containers drift from build-time SBOM manifests.",
        )
    )
    with pytest.raises(DiscoveryWorkbenchValidationError):
        engine.update_feasibility(
            opp.opportunity_id,
            UpdateFeasibilityRequest(
                market_status=FeasibilityStatus.SUPPORTED,
                market_summary="Synthetic $5B TAM claim without any source.",
            ),
        )

    src = engine.add_source(
        opp.opportunity_id,
        AddDiscoverySourceRequest(
            title="NIST SSDF Guidance",
            source_url="https://csrc.nist.gov/projects/ssdf",
            source_mode=DiscoverySourceMode.LIVE,
            credibility_tier=SourceCredibilityTier.OFFICIAL_DOCS,
        ),
    )
    updated = engine.update_feasibility(
        opp.opportunity_id,
        UpdateFeasibilityRequest(
            market_status=FeasibilityStatus.SUPPORTED,
            market_summary="Federal procurement mandates continuous SBOM provenance.",
            market_source_ids=[src.source_id],
            technical_status=FeasibilityStatus.CONSTRAINED,
            technical_summary="Requires container image digest access.",
            technical_source_ids=[src.source_id],
            reusable_capability_ids=["qdrant-client-data-models"],
        ),
    )
    assert updated.feasibility.market_status == FeasibilityStatus.SUPPORTED
    assert updated.feasibility.technical_status == FeasibilityStatus.CONSTRAINED

    engine.add_unknown(
        opp.opportunity_id,
        AddUnknownRequest(unknown="Enterprise willingness to pay for air-gapped SBOM diffing."),
    )
    report = engine.export_report(opp.opportunity_id)
    assert "# Discovery Workbench Report: Supply Chain SBOM Drift Monitor" in report.markdown
    assert "NIST SSDF Guidance" in report.markdown
    assert "Enterprise willingness to pay" in report.markdown
    assert report.structured["opportunity_id"] == opp.opportunity_id
    assert len(report.structured["history"]) >= 4


def test_handoff_to_project_brief_studio_and_intelligence_sync() -> None:
    wb = DiscoveryWorkbenchEngine()
    brief_engine = ProjectBriefStudioEngine()
    intel_engine = IntelligenceEnvironmentEngine()

    sim_opp = wb.create_opportunity(
        CreateOpportunityRequest(
            title="Simulated Opportunity",
            problem_statement="Fixture problem statement for simulation testing.",
        )
    )
    wb.add_source(
        sim_opp.opportunity_id,
        AddDiscoverySourceRequest(
            title="Simulated Fixture",
            source_mode=DiscoverySourceMode.SIMULATED,
        ),
    )

    # Blocked by default for simulated-only opportunities
    with pytest.raises(DiscoveryWorkbenchValidationError):
        wb.handoff_to_brief_studio(
            sim_opp.opportunity_id,
            BriefHandoffRequest(),
            brief_studio_engine=brief_engine,
            intelligence_engine=intel_engine,
        )

    # Live validated opportunity hands off cleanly
    live_opp = wb.create_opportunity(
        CreateOpportunityRequest(
            title="Incident Postmortem Synthesizer",
            problem_statement="On-call engineers spend 3+ hours drafting postmortem timelines.",
            target_segment="SRE and platform teams",
            project_id="proj-postmortem",
        )
    )
    src = wb.add_source(
        live_opp.opportunity_id,
        AddDiscoverySourceRequest(
            title="SRE Incident Survey",
            source_url="https://sre.google/workbook/postmortem-culture/",
            source_mode=DiscoverySourceMode.LIVE,
            credibility_tier=SourceCredibilityTier.OFFICIAL_DOCS,
        ),
    )
    claim = wb.add_claim(
        live_opp.opportunity_id,
        AddClaimRequest(
            statement="Automated timeline extraction cuts postmortem drafting time by half."
        ),
    )
    wb.map_evidence_to_claim(
        live_opp.opportunity_id,
        claim.claim_id,
        MapEvidenceRequest(
            source_id=src.source_id,
            evidence_type=EvidenceType.USER_INTERVIEW,
            polarity=EvidencePolarity.SUPPORTING,
            excerpt="Interviewed SRE leads reported 3.2 hours average drafting time.",
        ),
    )

    handoff = wb.handoff_to_brief_studio(
        live_opp.opportunity_id,
        BriefHandoffRequest(
            core_workflows=["Ingest incident timeline", "Draft blameless postmortem"],
        ),
        brief_studio_engine=brief_engine,
        intelligence_engine=intel_engine,
    )
    assert handoff.brief_id.startswith("brief-")
    assert handoff.synced_to_intelligence_environment is True
    assert handoff.warnings == []

    # Verify real brief exists in Project Brief Studio
    created_brief = brief_engine.get_brief(handoff.brief_id)
    assert created_brief.title == "Incident Postmortem Synthesizer"
    assert created_brief.project_id == "proj-postmortem"
    assert len(created_brief.inputs.attachments) == 1

    # Duplicate handoff is rejected
    with pytest.raises(DiscoveryWorkbenchValidationError):
        wb.handoff_to_brief_studio(
            live_opp.opportunity_id,
            BriefHandoffRequest(),
            brief_studio_engine=brief_engine,
            intelligence_engine=intel_engine,
        )


def test_html_renderer_escapes_untrusted_content_and_labels_simulated() -> None:
    wb = DiscoveryWorkbenchEngine()
    opp = wb.create_opportunity(
        CreateOpportunityRequest(
            title='<script>alert("xss")</script> Discovery Opp',
            problem_statement="Check <img src=x onerror=alert(1)> sanitization.",
        )
    )
    wb.add_source(
        opp.opportunity_id,
        AddDiscoverySourceRequest(
            title="<b>Simulated</b> Fixture",
            source_mode=DiscoverySourceMode.SIMULATED,
        ),
    )
    state = wb.get_state(mode=IntelligenceExperienceMode.EXPERT, include_simulated=True)
    html = render_discovery_workbench_html(state)
    assert "<script>alert" not in html
    assert "&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;" in html
    assert "SIMULATED RESEARCH PRESENT" in html
    assert '<a class="skip-link" href="#main-content">' in html
    assert "<header" in html and "<nav" in html and "<main" in html
    assert 'aria-current="page"' in html

    # Excluding simulated opportunities hides them cleanly
    filtered_state = wb.get_state(include_simulated=False)
    assert filtered_state.kpis.total_opportunities == 0
    assert filtered_state.opportunities == []


def test_fastapi_routes_end_to_end() -> None:
    reset_discovery_workbench_engine()
    reset_brief_studio_engine()
    reset_intelligence_engine()
    client = TestClient(app)

    l3_resp = client.get("/api/v1/ux/discovery-workbench/capabilities/l3")
    assert l3_resp.status_code == 200
    assert REQUIRED_L3_CAPABILITIES.issubset(set(l3_resp.json().keys()))

    create_resp = client.post(
        "/api/v1/ux/discovery-workbench/opportunities",
        json={
            "title": "API Schema Drift Detector",
            "problem_statement": "Downstream SDKs break silently when internal OpenAPI specs change.",
            "project_id": "proj-schema-drift",
        },
    )
    assert create_resp.status_code == 201
    opp_id = create_resp.json()["opportunity_id"]

    # Add research question
    rq_resp = client.post(
        f"/api/v1/ux/discovery-workbench/opportunities/{opp_id}/questions",
        json={
            "question": "How often do unannounced API changes break internal clients?",
            "hypothesis": "At least once per sprint in multi-service teams.",
        },
    )
    assert rq_resp.status_code == 201
    question_id = rq_resp.json()["question_id"]

    # Reject placeholder domain on live source
    bad_src = client.post(
        f"/api/v1/ux/discovery-workbench/opportunities/{opp_id}/sources",
        json={
            "title": "Fake Live Citation",
            "source_url": "https://example.com/fake",
            "source_mode": "live",
        },
    )
    assert bad_src.status_code == 400

    # Add two independent live sources
    s1 = client.post(
        f"/api/v1/ux/discovery-workbench/opportunities/{opp_id}/sources",
        json={
            "title": "Postman State of the API",
            "source_url": "https://www.postman.com/state-of-api/",
            "source_mode": "live",
            "credibility_tier": "secondary_report",
        },
    )
    s2 = client.post(
        f"/api/v1/ux/discovery-workbench/opportunities/{opp_id}/sources",
        json={
            "title": "OpenAPI Initiative Spec Notes",
            "source_url": "https://spec.openapis.org/oas/latest.html",
            "source_mode": "live",
            "credibility_tier": "official_docs",
        },
    )
    assert s1.status_code == 201 and s2.status_code == 201

    claim_resp = client.post(
        f"/api/v1/ux/discovery-workbench/opportunities/{opp_id}/claims",
        json={
            "statement": "Contract drift causes recurring integration failures across microservices.",
            "question_id": question_id,
        },
    )
    assert claim_resp.status_code == 201
    claim_id = claim_resp.json()["claim_id"]

    for sid in (s1.json()["source_id"], s2.json()["source_id"]):
        ev_resp = client.post(
            f"/api/v1/ux/discovery-workbench/opportunities/{opp_id}/claims/{claim_id}/evidence",
            json={
                "source_id": sid,
                "evidence_type": "desk_research",
                "polarity": "supporting",
                "excerpt": "Contract mismatches remain a top cause of breaking API regressions.",
            },
        )
        assert ev_resp.status_code == 201
    assert ev_resp.json()["support_state"] == "corroborated"

    feas_resp = client.patch(
        f"/api/v1/ux/discovery-workbench/opportunities/{opp_id}/feasibility",
        json={
            "technical_status": "supported",
            "technical_summary": "OpenAPI diffing can run deterministically in CI.",
            "technical_source_ids": [s2.json()["source_id"]],
        },
    )
    assert feas_resp.status_code == 200

    report_resp = client.get(f"/api/v1/ux/discovery-workbench/opportunities/{opp_id}/report")
    assert report_resp.status_code == 200
    assert "API Schema Drift Detector" in report_resp.json()["markdown"]

    handoff_resp = client.post(
        f"/api/v1/ux/discovery-workbench/opportunities/{opp_id}/handoff-brief",
        json={"core_workflows": ["Diff OpenAPI specs on PR"]},
    )
    assert handoff_resp.status_code == 201
    brief_id = handoff_resp.json()["brief_id"]
    assert get_brief_studio_engine().get_brief(brief_id).title == "API Schema Drift Detector"
    assert get_intelligence_engine().get_state().metrics.discoveries_live >= 1

    ui_resp = client.get(f"/api/v1/ux/discovery-workbench/ui?opportunity_id={opp_id}")
    assert ui_resp.status_code == 200
    assert "ENVIOR Discovery Workbench" in ui_resp.text
    assert "CORROBORATED" in ui_resp.text


def test_design_md_documents_ui18_tokens_and_layout() -> None:
    design_md = (REPO_ROOT / "DESIGN.md").read_text(encoding="utf-8")
    assert "Discovery Workbench (`UI-18`)" in design_md
    assert "/api/v1/ux/discovery-workbench/ui" in design_md
    assert "#0b0c0e" in design_md
    assert "#10b981" in design_md
    assert "#d97706" in design_md
    assert "Anti-Fabrication Guards" in design_md
