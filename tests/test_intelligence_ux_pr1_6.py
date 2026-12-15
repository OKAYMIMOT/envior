"""Unit and live Control Plane API tests for PR 1.6 — Phase 6 Intelligence & UX."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

_CP_DIR = str(Path(__file__).resolve().parents[1] / "apps" / "control-plane")
if _CP_DIR not in sys.path:
    sys.path.insert(0, _CP_DIR)

from app.main import app  # noqa: E402
from workers.intelligence.harborlight_intelligence_ux import (  # noqa: E402
    ApprovalStatus,
    HarborlightIntelligenceEngine,
    WorkspaceRole,
)

client = TestClient(app)


def test_classify_donation_and_human_approval_guardrail() -> None:
    engine = HarborlightIntelligenceEngine()
    rec = engine.classify_donation(
        org_id="org-test-1",
        description="10 winter coats and 4 warm blankets",
        donor_name="Fictional Donor",
    )
    assert rec.payload["category"] == "clothing"
    assert rec.requires_human_approval is True
    assert rec.approval_status == ApprovalStatus.PENDING_HUMAN_APPROVAL.value
    assert rec.provenance.deterministic_fallback is True

    # AI/system cannot autonomously approve sensitive recommendations
    with pytest.raises(PermissionError):
        engine.record_human_decision(
            recommendation_id=rec.recommendation_id,
            actor="ai_engine",
            decision="APPROVED",
            rationale="auto",
        )

    # Authorized human can approve
    approved = engine.record_human_decision(
        recommendation_id=rec.recommendation_id,
        actor="staff:ops_lead",
        decision="APPROVED",
        rationale="Verified donation scope",
    )
    assert approved.approval_status == ApprovalStatus.APPROVED.value
    assert approved.approved_by == "staff:ops_lead"


def test_extract_items_and_duplicate_detection() -> None:
    engine = HarborlightIntelligenceEngine()
    engine.classify_donation(
        org_id="org-test-2",
        description="12 winter coats and 5 blankets",
        donor_name="Fictional Estate",
    )
    extracted = engine.extract_items("org-test-2", "12 winter coats, 5 new blankets")
    assert len(extracted.payload["items"]) == 2
    assert extracted.payload["items"][0]["quantity"] == 12
    assert extracted.payload["items"][1]["condition"] == "new"

    dup = engine.detect_duplicates(
        org_id="org-test-2",
        description="12 winter coats and 5 blankets",
        donor_name="Fictional Estate",
    )
    assert dup["is_potential_duplicate"] is True
    assert len(dup["matches"]) >= 1


def test_resource_matching_and_demand_forecasting() -> None:
    engine = HarborlightIntelligenceEngine()
    match_rec = engine.recommend_resource_match(
        org_id="org-test-3",
        need_category="hygiene_supplies",
        quantity_needed=30,
        available_lots=[
            {"lot_id": "lot-a", "category": "hygiene_supplies", "quantity_available": 20},
            {"lot_id": "lot-b", "category": "food", "quantity_available": 100},
        ],
    )
    assert match_rec.requires_human_approval is True
    assert len(match_rec.payload["candidates"]) == 1
    assert match_rec.payload["candidates"][0]["lot_id"] == "lot-a"

    forecast = engine.forecast_demand(
        org_id="org-test-3",
        category="hygiene_supplies",
        current_stock=20,
        weekly_burn_rate=25,
    )
    assert forecast["risk_level"] == "high"
    assert forecast["projected_shortfall"] > 0


def test_role_aware_command_center_filtering() -> None:
    engine = HarborlightIntelligenceEngine()
    engine.classify_donation("org-test-4", "canned food and pasta", "Fictional Pantry")

    admin_snap = engine.build_command_center_snapshot("org-test-4", WorkspaceRole.ADMIN)
    volunteer_snap = engine.build_command_center_snapshot("org-test-4", WorkspaceRole.VOLUNTEER)

    assert admin_snap["kpis"]["pending_ai_approvals"] == 1
    assert volunteer_snap["kpis"]["pending_ai_approvals"] == 0
    assert len(admin_snap["queues"]) > len(volunteer_snap["queues"])
    assert admin_snap["accessibility_audit"]["overall_status"] == "pass"


def test_live_control_plane_intelligence_ux_endpoints() -> None:
    # 1. Command center snapshot
    res = client.get(
        "/api/v1/intelligence-ux/command-center",
        params={"org_id": "org-api-test", "role": "operations_staff"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["role"] == "operations_staff"
    assert body["accessibility_audit"]["standard"] == "WCAG 2.1 AA"

    # 2. Classify donation
    cls_res = client.post(
        "/api/v1/intelligence-ux/classify-donation",
        json={
            "org_id": "org-api-test",
            "description": "3 laptops and 2 monitors for student program",
            "donor_name": "Fictional Tech Donor",
        },
    )
    assert cls_res.status_code == 200
    rec = cls_res.json()
    assert rec["payload"]["category"] == "electronics"
    rec_id = rec["recommendation_id"]

    # 3. Reject autonomous AI approval (403)
    auto_res = client.post(
        f"/api/v1/intelligence-ux/recommendations/{rec_id}/decision",
        json={"actor": "ai_engine", "decision": "APPROVED", "rationale": "auto"},
    )
    assert auto_res.status_code == 403

    # 4. Approve by human staff (200)
    human_res = client.post(
        f"/api/v1/intelligence-ux/recommendations/{rec_id}/decision",
        json={"actor": "staff:maria", "decision": "APPROVED", "rationale": "Confirmed electronics"},
    )
    assert human_res.status_code == 200
    assert human_res.json()["approval_status"] == "APPROVED"

    # 5. Staff Q&A
    qa_res = client.post(
        "/api/v1/intelligence-ux/staff-qa",
        json={"org_id": "org-api-test", "question": "Can AI approve eligibility?"},
    )
    assert qa_res.status_code == 200
    assert "authorized humans" in qa_res.json()["answer"].lower()
