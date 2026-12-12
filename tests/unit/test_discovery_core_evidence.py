"""Unit tests for PR 1.7 — Evidence ledger."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from packages.discovery_core.app import create_app
from packages.discovery_core.evidence_ledger import (
    CitationLocator,
    ClaimStatus,
    EvidenceLedgerStore,
    EvidenceStance,
)


def test_claim_multiple_evidence_and_contradiction_preservation() -> None:
    store = EvidenceLedgerStore()
    claim = store.create_claim(
        project_id="proj_1",
        statement="Cold-chain failure rate exceeds 12% in rural clinics.",
        created_by="researcher_a",
    )
    assert claim.status == ClaimStatus.PROPOSED
    assert len(claim.audit_history) == 1
    assert claim.audit_history[0].to_status == ClaimStatus.PROPOSED

    ev1 = store.add_evidence(
        claim_id=claim.claim_id,
        source_id="src_who_2025",
        source_version="v1.0",
        stance=EvidenceStance.SUPPORTING,
        summary="WHO 2025 audit reports 14.2% failure rate in rural clinics.",
        locator=CitationLocator(
            source_id="src_who_2025",
            source_version="v1.0",
            page=42,
            section="3.2",
            table="Table 4",
            row=7,
            quote="Rural clinic cold-chain excursions reached 14.2%.",
        ),
        recorded_by="researcher_a",
        confidence=0.9,
        ingestion_job_id="job_101",
        artifact_hash="sha256:abc123",
    )

    ev2 = store.add_evidence(
        claim_id=claim.claim_id,
        source_id="src_ministry_2025",
        source_version="v2.1",
        stance=EvidenceStance.CONTRADICTING,
        summary="Ministry Q4 report measures 6.1% failure rate after solar upgrades.",
        locator=CitationLocator(
            source_id="src_ministry_2025",
            source_version="v2.1",
            page=11,
            section="Executive Summary",
        ),
        recorded_by="reviewer_b",
        confidence=0.75,
    )

    all_evidence = store.list_evidence_for_claim(claim.claim_id)
    assert len(all_evidence) == 2
    assert {e.evidence_id for e in all_evidence} == {ev1.evidence_id, ev2.evidence_id}

    supporting = store.list_evidence_for_claim(claim.claim_id, stance=EvidenceStance.SUPPORTING)
    contradicting = store.list_evidence_for_claim(
        claim.claim_id, stance=EvidenceStance.CONTRADICTING
    )
    assert len(supporting) == 1
    assert len(contradicting) == 1
    assert supporting[0].locator.page == 42
    assert supporting[0].provenance.artifact_hash == "sha256:abc123"


def test_multiple_claims_per_source_and_traceability() -> None:
    store = EvidenceLedgerStore()
    c1 = store.create_claim(
        project_id="proj_1",
        statement="Claim A from shared source",
        created_by="analyst_1",
    )
    c2 = store.create_claim(
        project_id="proj_1",
        statement="Claim B from shared source",
        created_by="analyst_1",
    )

    for idx, claim in enumerate([c1, c2], start=1):
        store.add_evidence(
            claim_id=claim.claim_id,
            source_id="src_shared",
            source_version="v3",
            stance=EvidenceStance.SUPPORTING,
            summary=f"Supporting excerpt {idx}",
            locator=CitationLocator(
                source_id="src_shared",
                source_version="v3",
                page=idx * 5,
            ),
            recorded_by="analyst_1",
        )

    claims_for_src = store.list_claims_for_source("src_shared", source_version="v3")
    assert {c.claim_id for c in claims_for_src} == {c1.claim_id, c2.claim_id}

    trace = store.get_claim_traceability(c1.claim_id)
    assert trace["evidence_count"] == 1
    assert trace["supporting_count"] == 1
    assert trace["contradicting_count"] == 0
    assert trace["evidence_items"][0]["locator"]["source_version"] == "v3"
    assert trace["evidence_items"][0]["locator"]["page"] == 5


def test_claim_status_transitions_and_audit_history() -> None:
    store = EvidenceLedgerStore()
    claim = store.create_claim(
        project_id="proj_1",
        statement="Test claim",
        created_by="lead_1",
    )

    store.transition_claim_status(
        claim_id=claim.claim_id,
        to_status=ClaimStatus.SUPPORTED,
        actor="reviewer_1",
        reason="Two independent sources confirm.",
    )
    store.transition_claim_status(
        claim_id=claim.claim_id,
        to_status=ClaimStatus.CONTESTED,
        actor="failure_lab",
        reason="Counterexample found in 2026 dataset.",
    )
    store.transition_claim_status(
        claim_id=claim.claim_id,
        to_status=ClaimStatus.ARCHIVED,
        actor="lead_1",
        reason="Superseded by new study.",
    )

    updated = store.get_claim(claim.claim_id)
    assert updated.status == ClaimStatus.ARCHIVED
    assert len(updated.audit_history) == 4
    assert [r.to_status for r in updated.audit_history] == [
        ClaimStatus.PROPOSED,
        ClaimStatus.SUPPORTED,
        ClaimStatus.CONTESTED,
        ClaimStatus.ARCHIVED,
    ]

    with pytest.raises(ValueError, match="Invalid claim status transition"):
        store.transition_claim_status(
            claim_id=claim.claim_id,
            to_status=ClaimStatus.SUPPORTED,
            actor="lead_1",
            reason="Cannot unarchive",
        )


def test_evidence_ledger_api_routes() -> None:
    client = TestClient(create_app())

    create_resp = client.post(
        "/api/v1/evidence/claims",
        json={
            "project_id": "proj_api",
            "statement": "API-backed claim",
            "created_by": "api_user",
        },
    )
    assert create_resp.status_code == 201
    claim_id = create_resp.json()["claim_id"]

    ev_resp = client.post(
        f"/api/v1/evidence/claims/{claim_id}/evidence",
        json={
            "source_id": "src_api_1",
            "source_version": "v1",
            "stance": "supporting",
            "summary": "Direct table match",
            "locator": {
                "source_id": "src_api_1",
                "source_version": "v1",
                "page": 3,
                "table": "T1",
                "row": 2,
            },
            "recorded_by": "api_user",
        },
    )
    assert ev_resp.status_code == 201

    trans_resp = client.post(
        f"/api/v1/evidence/claims/{claim_id}/transition",
        json={
            "to_status": "supported",
            "actor": "reviewer_api",
            "reason": "Verified against source v1",
        },
    )
    assert trans_resp.status_code == 200
    assert trans_resp.json()["status"] == "supported"

    trace_resp = client.get(f"/api/v1/evidence/claims/{claim_id}/traceability")
    assert trace_resp.status_code == 200
    body = trace_resp.json()
    assert body["evidence_count"] == 1
    assert len(body["audit_history"]) == 2

    src_resp = client.get("/api/v1/evidence/sources/src_api_1/claims")
    assert src_resp.status_code == 200
    assert len(src_resp.json()) == 1
