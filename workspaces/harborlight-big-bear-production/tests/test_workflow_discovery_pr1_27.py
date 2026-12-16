"""Unit, API, and UI tests for PR 1.27 — PR 00 Current-state inventory & Big Bear workflow discovery."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.workflow_discovery import (
    DiscoveryStatus,
    QuestionAnswerUpdate,
    QuestionCreate,
    QuestionStatus,
    WorkflowDiscoveryService,
    WorkflowStatusUpdate,
)


@pytest.fixture()
def client() -> TestClient:
    app = create_app()
    return TestClient(app)


def test_discovery_summary_and_no_invented_decisions(client: TestClient) -> None:
    resp = client.get("/api/v1/discovery/summary")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_workflows"] >= 15
    assert data["by_status"]["verified"] >= 1
    assert data["by_status"]["partial"] >= 1
    assert data["open_questions"] >= 1
    assert data["pantry_decisions_invented"] is False


def test_live_inventory_introspects_mounted_routes(client: TestClient) -> None:
    resp = client.get("/api/v1/discovery/inventory")
    assert resp.status_code == 200
    inv = resp.json()
    assert inv["api_route_count"] > 10
    assert inv["ui_route_count"] > 5
    assert "/api/v1/discovery/summary" in inv["api_routes"]
    assert "/ui/discovery" in inv["ui_routes"]


def test_list_and_filter_workflows(client: TestClient) -> None:
    all_resp = client.get("/api/v1/discovery/workflows")
    assert all_resp.status_code == 200
    all_items = all_resp.json()
    assert len(all_items) >= 15

    partial_resp = client.get("/api/v1/discovery/workflows", params={"status": "partial"})
    assert partial_resp.status_code == 200
    partial_items = partial_resp.json()
    assert len(partial_items) >= 1
    assert all(item["status"] == "partial" for item in partial_items)

    search_resp = client.get("/api/v1/discovery/workflows", params={"q": "Inventory"})
    assert search_resp.status_code == 200
    assert any("Inventory" in item["name"] for item in search_resp.json())


def test_get_workflow_not_found(client: TestClient) -> None:
    resp = client.get("/api/v1/discovery/workflows/WF-999")
    assert resp.status_code == 404


def test_evidence_gate_rejects_verified_without_concrete_test_evidence() -> None:
    svc = WorkflowDiscoveryService()
    # Clear evidence on a partial workflow and attempt to mark verified with disallowed evidence
    with pytest.raises(ValueError, match="Disallowed evidence claim"):
        svc.update_workflow_status(
            "WF-03",
            WorkflowStatusUpdate(
                status=DiscoveryStatus.VERIFIED,
                test_evidence=["README says it works"],
            ),
        )

    # Reject empty evidence when workflow has no prior evidence
    wf = svc.get_workflow("WF-03")
    assert wf is not None
    svc._workflows["WF-03"] = wf.model_copy(update={"test_evidence": []})
    with pytest.raises(ValueError, match="without concrete test or CI evidence"):
        svc.update_workflow_status(
            "WF-03",
            WorkflowStatusUpdate(status=DiscoveryStatus.VERIFIED, test_evidence=[]),
        )


def test_workflow_status_update_via_api_enforces_evidence_gate(client: TestClient) -> None:
    bad_resp = client.post(
        "/api/v1/discovery/workflows/WF-03/status",
        json={
            "status": "verified",
            "test_evidence": ["model only: Household table exists"],
        },
    )
    assert bad_resp.status_code == 422

    ok_resp = client.post(
        "/api/v1/discovery/workflows/WF-03/status",
        json={
            "status": "verified",
            "test_evidence": ["tests/test_household_intake_pr1_4.py"],
            "gap_notes": "Verified with unit and API tests.",
        },
    )
    assert ok_resp.status_code == 200
    assert ok_resp.json()["status"] == "verified"


def test_pantry_decision_questions_require_explicit_approver() -> None:
    svc = WorkflowDiscoveryService()
    created = svc.add_question(
        QuestionCreate(
            question_id="DQ-099",
            topic="Holiday Closures",
            question="Which winter holidays close the Big Bear distribution site?",
            owner="Big Bear Pantry Director",
            blocking_workflows=["WF-08"],
        )
    )
    assert created.status == QuestionStatus.OPEN

    with pytest.raises(ValueError, match="approved_by"):
        svc.answer_question(
            "DQ-099",
            QuestionAnswerUpdate(
                status=QuestionStatus.APPROVED,
                answer="Closed Thanksgiving and Christmas Day.",
                approved_by="",
            ),
        )

    approved = svc.answer_question(
        "DQ-099",
        QuestionAnswerUpdate(
            status=QuestionStatus.APPROVED,
            answer="Closed Thanksgiving and Christmas Day.",
            approved_by="Jane Doe (Big Bear Director)",
        ),
    )
    assert approved.status == QuestionStatus.APPROVED
    assert approved.approved_by == "Jane Doe (Big Bear Director)"
    assert approved.approved_at is not None


def test_questions_api_create_answer_and_reject_unapproved(client: TestClient) -> None:
    resp = client.get("/api/v1/discovery/questions", params={"status": "open"})
    assert resp.status_code == 200
    assert len(resp.json()) >= 1

    bad_approve = client.post(
        "/api/v1/discovery/questions/DQ-001/answer",
        json={
            "status": "approved",
            "answer": "Name and zip code only.",
        },
    )
    assert bad_approve.status_code == 422

    answered = client.post(
        "/api/v1/discovery/questions/DQ-001/answer",
        json={
            "status": "answered",
            "answer": "Draft response pending board sign-off.",
        },
    )
    assert answered.status_code == 200
    assert answered.json()["status"] == "answered"


def test_discovery_ui_renders_cleanly(client: TestClient) -> None:
    resp = client.get("/ui/discovery")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    body = resp.text
    assert "Current-State Inventory" in body
    assert "Workflow-to-Stack Mapping" in body
    assert "Big Bear Pantry Leadership Discovery Questions" in body
    assert "WF-00" in body


def test_required_pr00_docs_exist() -> None:
    root = Path(__file__).resolve().parents[1]
    for rel in (
        "docs/CAPABILITY_MATRIX.md",
        "docs/KNOWN_LIMITATIONS.md",
        "docs/BIG_BEAR_WORKFLOW_DISCOVERY.md",
        "docs/END_TO_END_TEST_CATALOG.md",
        "DESIGN.md",
    ):
        path = root / rel
        assert path.exists(), f"Missing required PR 00 doc: {rel}"
        assert path.read_text(encoding="utf-8").strip(), f"Empty doc: {rel}"
