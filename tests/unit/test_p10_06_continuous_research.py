"""Unit and FastAPI route tests for P10-06 Continuous Engineering Research."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from packages.common_models.continuous_research import (
    L3_VERIFIED_CAPABILITIES,
    AdoptionDecisionStatus,
    CatalogUpdateAction,
    IngestTechnicalChangeRequest,
    RecordAdoptionDecisionRequest,
    RegisterTrackedCapabilityRequest,
    ResearchDomain,
    SourceEvidence,
)
from packages.common_models.live_source_adapters import SourceClass
from packages.common_models.research_quality import AuthorityTier, FreshnessLabel
from packages.common_models.security_verification import SeverityLevel
from workers.intelligence.continuous_research import (
    ContinuousResearchConflictError,
    ContinuousResearchEngine,
    ContinuousResearchNotFoundError,
    ContinuousResearchValidationError,
)

# Ensure apps/control-plane is importable as `app`
_CONTROL_PLANE_DIR = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
if _CONTROL_PLANE_DIR not in sys.path:
    sys.path.insert(0, _CONTROL_PLANE_DIR)

from app.continuous_research_routes import reset_continuous_research_engine  # noqa: E402

from app.main import app  # noqa: E402


def _make_evidence(
    url: str = "https://docs.pydantic.dev/latest/changelog/",
    title: str = "Pydantic 2.11 Release Notes",
    excerpt: str = "Fixes memory regression and introduces stricter validation defaults.",
    authority: AuthorityTier = AuthorityTier.OFFICIAL_DOCS,
    freshness: FreshnessLabel = FreshnessLabel.CURRENT,
) -> SourceEvidence:
    return SourceEvidence(
        title=title,
        url=url,
        source_class=SourceClass.OFFICIAL_DOCS,
        authority_tier=authority,
        excerpt=excerpt,
        freshness=freshness,
    )


def _register_sample_capability(
    engine: ContinuousResearchEngine,
    capability_id: str = "instructor-api-subsystem",
) -> None:
    engine.register_capability(
        RegisterTrackedCapabilityRequest(
            capability_id=capability_id,
            name="Instructor API Subsystem",
            version="1.2.0",
            dependencies=["pydantic==2.9.0", "httpx"],
            frameworks=["fastapi"],
            standards=["OpenAPI-3.1", "SLSA-v1"],
            security_controls=["OWASP-ASVS", "tls-1.3"],
            tags=["structured-output"],
            owner="alice@envior.dev",
        )
    )


# ----------------------------------------------------------------------
# L3 Capability Reuse Verification
# ----------------------------------------------------------------------


def test_l3_verified_capabilities_inventory_is_complete() -> None:
    expected = {
        "instructor-container-blueprint",
        "instructor-data-models",
        "instructor-api-subsystem",
        "resend-python-container-blueprint",
        "openai-swarm-data-models",
        "qdrant-client-data-models",
        "unleash-client-python-container-blueprint",
        "stripe-python-api-subsystem",
    }
    assert set(L3_VERIFIED_CAPABILITIES.keys()) == expected
    for meta in L3_VERIFIED_CAPABILITIES.values():
        assert meta["maturity"] == "L3"
        assert meta["role"]


# ----------------------------------------------------------------------
# Engine Unit Tests — All 4 Domains + Acceptance Criteria
# ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("domain", "subject", "expected_action"),
    [
        (ResearchDomain.DEPENDENCY, "pydantic", CatalogUpdateAction.UPGRADE_DEPENDENCY),
        (ResearchDomain.FRAMEWORK, "fastapi", CatalogUpdateAction.UPGRADE_FRAMEWORK),
        (ResearchDomain.STANDARD, "OpenAPI-3.1", CatalogUpdateAction.ADOPT_STANDARD),
        (
            ResearchDomain.SECURITY_GUIDANCE,
            "OWASP-ASVS",
            CatalogUpdateAction.UPDATE_SECURITY_CONTROL,
        ),
    ],
)
def test_tracks_all_four_domains_and_generates_evidenced_proposals(
    domain: ResearchDomain,
    subject: str,
    expected_action: CatalogUpdateAction,
) -> None:
    engine = ContinuousResearchEngine()
    _register_sample_capability(engine)

    change, proposals = engine.ingest_technical_change(
        IngestTechnicalChangeRequest(
            domain=domain,
            subject=subject,
            title=f"{subject} material update",
            summary=f"Upstream update to {subject} with migration guidance.",
            from_version="1.0",
            to_version="2.0",
            severity=SeverityLevel.HIGH,
            breaking=False,
            evidence=[_make_evidence()],
        )
    )

    assert change.domain == domain
    assert len(proposals) == 1
    proposal = proposals[0]

    # Acceptance criterion 1: source evidence present and traceable
    assert len(proposal.source_evidence) == 1
    assert proposal.source_evidence[0].url.startswith("https://")
    assert len(proposal.source_evidence[0].content_sha256) == 64

    # Acceptance criterion 2: relevance explanation present and grounded
    exp = proposal.relevance_explanation
    assert exp.capability_id == "instructor-api-subsystem"
    assert exp.matched_domain == domain
    assert len(exp.matched_subjects) >= 1
    assert 0.0 < exp.relevance_score <= 1.0
    assert subject.lower() in exp.impact_summary.lower()
    assert exp.recommended_action == expected_action
    assert exp.evidence_source_ids == [proposal.source_evidence[0].source_id]

    # Acceptance criterion 3: human-controlled adoption (never auto-adopted)
    assert proposal.adoption_status == AdoptionDecisionStatus.PENDING_HUMAN_REVIEW
    assert proposal.adoption_decision is None
    assert proposal.applied_to_catalog is False


def test_human_controlled_adoption_lifecycle_and_catalog_apply() -> None:
    engine = ContinuousResearchEngine()
    _register_sample_capability(engine)

    _, proposals = engine.ingest_technical_change(
        IngestTechnicalChangeRequest(
            domain=ResearchDomain.DEPENDENCY,
            subject="pydantic",
            title="Pydantic 2.11 security & perf release",
            summary="Recommended upgrade to 2.11.0.",
            from_version="2.9.0",
            to_version="2.11.0",
            severity=SeverityLevel.HIGH,
            evidence=[_make_evidence()],
        )
    )
    prop = proposals[0]

    # First defer, then approve — verifying append-only decision history
    engine.record_adoption_decision(
        prop.proposal_id,
        RecordAdoptionDecisionRequest(
            status=AdoptionDecisionStatus.DEFERRED,
            decided_by="alice@envior.dev",
            rationale="Waiting for sprint freeze to lift.",
        ),
    )
    approved = engine.record_adoption_decision(
        prop.proposal_id,
        RecordAdoptionDecisionRequest(
            status=AdoptionDecisionStatus.APPROVED,
            decided_by="bob@envior.dev",
            rationale="Verified against staging test suite.",
            target_version="1.3.0",
        ),
    )
    assert approved.adoption_status == AdoptionDecisionStatus.APPROVED
    assert len(approved.decision_history) == 2
    assert approved.applied_to_catalog is False

    # Explicit human apply updates the catalog profile
    applied = engine.apply_approved_proposal(prop.proposal_id, applied_by="bob@envior.dev")
    assert applied.applied_to_catalog is True
    assert applied.applied_by == "bob@envior.dev"
    assert engine.get_capability("instructor-api-subsystem").version == "1.3.0"

    # Re-applying raises conflict
    with pytest.raises(ContinuousResearchConflictError):
        engine.apply_approved_proposal(prop.proposal_id, applied_by="bob@envior.dev")


def test_stale_evidence_reduces_relevance_score_compared_to_current() -> None:
    engine = ContinuousResearchEngine()
    _register_sample_capability(engine)

    _, current_props = engine.ingest_technical_change(
        IngestTechnicalChangeRequest(
            domain=ResearchDomain.FRAMEWORK,
            subject="fastapi",
            title="FastAPI 0.116",
            summary="Current official release.",
            severity=SeverityLevel.MEDIUM,
            evidence=[_make_evidence(freshness=FreshnessLabel.CURRENT)],
        )
    )
    _, stale_props = engine.ingest_technical_change(
        IngestTechnicalChangeRequest(
            domain=ResearchDomain.FRAMEWORK,
            subject="fastapi",
            title="FastAPI legacy advisory",
            summary="Older advisory.",
            severity=SeverityLevel.MEDIUM,
            evidence=[_make_evidence(freshness=FreshnessLabel.STALE)],
        )
    )

    assert (
        current_props[0].relevance_explanation.relevance_score
        > stale_props[0].relevance_explanation.relevance_score
    )


# ----------------------------------------------------------------------
# Negative Tests (Evidence, URL, Automated Actor, Unapproved Apply)
# ----------------------------------------------------------------------


def test_negative_missing_evidence_and_broken_source_url_rejected() -> None:
    with pytest.raises(ValidationError):
        IngestTechnicalChangeRequest(
            domain=ResearchDomain.DEPENDENCY,
            subject="pydantic",
            title="No evidence change",
            summary="Should fail validation.",
            evidence=[],
        )

    for bad_url in ("ftp://example.com/advisory", "not-a-url", "javascript:alert(1)", "https://"):
        with pytest.raises(ValidationError):
            SourceEvidence(
                title="Bad URL",
                url=bad_url,
                excerpt="Invalid source URL",
            )


@pytest.mark.parametrize("actor", ["auto", "system", "bot", "agent", "agent:qwen", "bot:ci"])
def test_negative_automated_actor_cannot_make_adoption_decision(actor: str) -> None:
    engine = ContinuousResearchEngine()
    _register_sample_capability(engine)

    _, proposals = engine.ingest_technical_change(
        IngestTechnicalChangeRequest(
            domain=ResearchDomain.SECURITY_GUIDANCE,
            subject="tls-1.3",
            title="TLS 1.3 cipher update",
            summary="Disable weak fallback ciphers.",
            severity=SeverityLevel.HIGH,
            evidence=[_make_evidence()],
        )
    )
    prop = proposals[0]

    with pytest.raises(ContinuousResearchValidationError):
        engine.record_adoption_decision(
            prop.proposal_id,
            RecordAdoptionDecisionRequest(
                status=AdoptionDecisionStatus.APPROVED,
                decided_by=actor,
                rationale="Automated approval attempt.",
            ),
        )


def test_negative_cannot_apply_unapproved_or_rejected_proposal() -> None:
    engine = ContinuousResearchEngine()
    _register_sample_capability(engine)

    _, proposals = engine.ingest_technical_change(
        IngestTechnicalChangeRequest(
            domain=ResearchDomain.STANDARD,
            subject="SLSA-v1",
            title="SLSA v1.1 provenance update",
            summary="Adds buildType requirement.",
            to_version="1.1",
            severity=SeverityLevel.MEDIUM,
            evidence=[_make_evidence()],
        )
    )
    prop = proposals[0]

    # Pending proposal cannot be applied
    with pytest.raises(ContinuousResearchValidationError):
        engine.apply_approved_proposal(prop.proposal_id, applied_by="alice@envior.dev")

    # Rejected proposal cannot be applied
    engine.record_adoption_decision(
        prop.proposal_id,
        RecordAdoptionDecisionRequest(
            status=AdoptionDecisionStatus.REJECTED,
            decided_by="alice@envior.dev",
            rationale="Not applicable to current build pipeline.",
        ),
    )
    with pytest.raises(ContinuousResearchValidationError):
        engine.apply_approved_proposal(prop.proposal_id, applied_by="alice@envior.dev")


def test_negative_duplicate_and_not_found_errors() -> None:
    engine = ContinuousResearchEngine()
    _register_sample_capability(engine)

    with pytest.raises(ContinuousResearchConflictError):
        _register_sample_capability(engine)

    with pytest.raises(ContinuousResearchNotFoundError):
        engine.get_capability("missing-cap")

    with pytest.raises(ContinuousResearchNotFoundError):
        engine.get_change("chg_missing")

    with pytest.raises(ContinuousResearchNotFoundError):
        engine.get_proposal("prop_missing")


# ----------------------------------------------------------------------
# FastAPI Control Plane Route Integration Tests
# ----------------------------------------------------------------------


def test_control_plane_api_end_to_end_continuous_research_flow() -> None:
    reset_continuous_research_engine()
    client = TestClient(app)

    # 1. Verify L3 capabilities endpoint
    l3_resp = client.get("/api/v1/continuous-research/capabilities/l3")
    assert l3_resp.status_code == 200
    assert "instructor-api-subsystem" in l3_resp.json()
    assert len(l3_resp.json()) == 8

    # 2. Register capability
    cap_payload = {
        "capability_id": "stripe-python-api-subsystem",
        "name": "Stripe Python API Subsystem",
        "version": "2.0.0",
        "dependencies": ["httpx", "pydantic"],
        "frameworks": ["fastapi"],
        "standards": ["PCI-DSS-4.0"],
        "security_controls": ["webhook-hmac"],
        "owner": "sec-eng@envior.dev",
    }
    reg_resp = client.post("/api/v1/continuous-research/capabilities", json=cap_payload)
    assert reg_resp.status_code == 201
    assert reg_resp.json()["capability_id"] == "stripe-python-api-subsystem"

    # Duplicate registration -> 409
    dup_resp = client.post("/api/v1/continuous-research/capabilities", json=cap_payload)
    assert dup_resp.status_code == 409

    # 3. Ingest technical change with evidence
    change_resp = client.post(
        "/api/v1/continuous-research/changes",
        json={
            "domain": "security_guidance",
            "subject": "webhook-hmac",
            "title": "Stripe Webhook Signature Tolerance Guidance",
            "summary": "Tighten webhook replay tolerance window to 300s.",
            "to_version": "v2",
            "severity": "HIGH",
            "breaking": False,
            "evidence": [
                {
                    "title": "Stripe Security Advisory",
                    "url": "https://docs.stripe.com/webhooks/signatures",
                    "source_class": "official_docs",
                    "authority_tier": "official_docs",
                    "excerpt": "Verify timestamp tolerance to mitigate replay attacks.",
                }
            ],
        },
    )
    assert change_resp.status_code == 201
    body = change_resp.json()
    assert len(body["proposals"]) == 1
    proposal_id = body["proposals"][0]["proposal_id"]
    assert body["proposals"][0]["adoption_status"] == "pending_human_review"

    # 4. Automated actor rejected via API (422)
    bad_dec = client.post(
        f"/api/v1/continuous-research/proposals/{proposal_id}/decision",
        json={
            "status": "approved",
            "decided_by": "system",
            "rationale": "Auto approve",
        },
    )
    assert bad_dec.status_code == 422

    # 5. Unapproved apply rejected via API (422)
    unapproved_apply = client.post(
        f"/api/v1/continuous-research/proposals/{proposal_id}/apply",
        json={"applied_by": "sec-eng@envior.dev"},
    )
    assert unapproved_apply.status_code == 422

    # 6. Human approves and applies
    ok_dec = client.post(
        f"/api/v1/continuous-research/proposals/{proposal_id}/decision",
        json={
            "status": "approved",
            "decided_by": "sec-eng@envior.dev",
            "rationale": "Matches PCI-DSS replay protection requirements.",
        },
    )
    assert ok_dec.status_code == 200
    assert ok_dec.json()["adoption_status"] == "approved"

    apply_resp = client.post(
        f"/api/v1/continuous-research/proposals/{proposal_id}/apply",
        json={"applied_by": "sec-eng@envior.dev"},
    )
    assert apply_resp.status_code == 200
    assert apply_resp.json()["applied_to_catalog"] is True

    # 7. Check summary digest
    summary_resp = client.get("/api/v1/continuous-research/summary")
    assert summary_resp.status_code == 200
    summary = summary_resp.json()
    assert summary["tracked_capabilities"] == 1
    assert summary["total_changes"] == 1
    assert summary["total_proposals"] == 1
    assert summary["pending_human_reviews"] == 0
    assert summary["applied_updates"] == 1
    assert summary["l3_capabilities_reused"] == 8
