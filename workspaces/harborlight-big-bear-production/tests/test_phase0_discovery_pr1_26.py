"""Unit and API tests for PR 1.26 — Phase 0 Baseline, discovery, and CI."""

from __future__ import annotations

from app.phase0_discovery import (
    CapabilityState,
    DiscoveryAnswerRequest,
    DiscoveryApprovalRequest,
    DiscoveryStatus,
    Phase0DiscoveryService,
)
from fastapi.testclient import TestClient

from app.main import create_app


def test_phase0_summary_and_ci_gate_integration() -> None:
    app = create_app()
    client = TestClient(app)

    resp = client.get("/api/v1/phase0/summary")
    assert resp.status_code == 200
    data = resp.json()
    assert data["pr"] == "PR 1.26"
    assert data["ci_security_gate_pass"] is True
    assert data["total_workflows"] >= 10
    assert data["verified_workflows"] >= 10
    assert data["test_layers_defined"] == 6
    assert data["unresolved_questions"] >= 1


def test_phase0_workflow_mapping_filtering_and_lookup() -> None:
    app = create_app()
    client = TestClient(app)

    all_resp = client.get("/api/v1/phase0/workflows")
    assert all_resp.status_code == 200
    workflows = all_resp.json()
    assert len(workflows) >= 10

    partial_resp = client.get("/api/v1/phase0/workflows", params={"status": "partial"})
    assert partial_resp.status_code == 200
    assert all(w["status"] == "partial" for w in partial_resp.json())

    search_resp = client.get("/api/v1/phase0/workflows", params={"q": "inventory"})
    assert search_resp.status_code == 200
    assert any(w["workflow_id"] == "wf-inventory-ledger" for w in search_resp.json())

    one_resp = client.get("/api/v1/phase0/workflows/wf-ci-security")
    assert one_resp.status_code == 200
    assert one_resp.json()["status"] == CapabilityState.VERIFIED.value

    missing_resp = client.get("/api/v1/phase0/workflows/wf-does-not-exist")
    assert missing_resp.status_code == 404


def test_discovery_question_lifecycle_never_invents_decisions() -> None:
    svc = Phase0DiscoveryService()
    questions = svc.list_questions()
    assert len(questions) >= 5
    # All pantry-dependent decisions start unresolved with no invented answer
    assert all(q.status == DiscoveryStatus.UNRESOLVED for q in questions)
    assert all(q.answer is None for q in questions)

    # Approving before an answer is recorded must fail
    try:
        svc.approve_question("dq-01", DiscoveryApprovalRequest(approved_by="Director"))
        raise AssertionError("Expected ValueError when approving unanswered question")
    except ValueError:
        pass

    answered = svc.record_answer(
        "dq-01",
        DiscoveryAnswerRequest(
            answer="Hybrid: scheduled appointments in morning, walk-ins in afternoon.",
            answered_by="Big Bear Pantry Director",
        ),
    )
    assert answered.status == DiscoveryStatus.PENDING_APPROVAL
    assert answered.answer is not None

    approved = svc.approve_question(
        "dq-01",
        DiscoveryApprovalRequest(approved_by="Big Bear Board Chair"),
    )
    assert approved.status == DiscoveryStatus.APPROVED
    assert approved.approved_by == "Big Bear Board Chair"
    assert approved.approved_at is not None


def test_discovery_question_api_endpoints() -> None:
    app = create_app()
    client = TestClient(app)

    # Cannot approve unanswered question via API
    bad_approve = client.post(
        "/api/v1/phase0/questions/dq-02/approve",
        json={"approved_by": "Director"},
    )
    assert bad_approve.status_code == 422

    # Answer then approve
    ans = client.post(
        "/api/v1/phase0/questions/dq-02/answer",
        json={
            "answer": "Collect household size, zip code, and optional dietary preferences only.",
            "answered_by": "Pantry Director",
        },
    )
    assert ans.status_code == 200
    assert ans.json()["status"] == "pending_approval"

    appr = client.post(
        "/api/v1/phase0/questions/dq-02/approve",
        json={"approved_by": "Pantry Director"},
    )
    assert appr.status_code == 200
    assert appr.json()["status"] == "approved"


def test_test_layers_and_deterministic_fictional_seed() -> None:
    app = create_app()
    client = TestClient(app)

    layers_resp = client.get("/api/v1/phase0/test-layers")
    assert layers_resp.status_code == 200
    layer_names = {item["layer"] for item in layers_resp.json()}
    assert {
        "unit",
        "service",
        "api_integration",
        "db_persistence",
        "browser_e2e",
        "security",
    }.issubset(layer_names)

    seed_a = client.get("/api/v1/phase0/fixtures/fictional-seed", params={"seed": 42}).json()
    seed_b = client.get("/api/v1/phase0/fixtures/fictional-seed", params={"seed": 42}).json()
    assert seed_a == seed_b
    assert seed_a["is_fictional"] is True
    assert "FABRICATED_TEST_DATA_ONLY" in seed_a["pii_notice"]
    assert all(h["is_fictional"] is True for h in seed_a["households"])
    assert all(
        item["on_hand"] - item["reserved"] == item["available"]
        for item in seed_a["inventory"]
    )


def test_phase0_discovery_ui_renders_cleanly() -> None:
    app = create_app()
    client = TestClient(app)

    resp = client.get("/ui/phase0-discovery")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    body = resp.text
    assert "Phase 0 Baseline, Discovery" in body
    assert "Big Bear Workflow Mapping" in body
    assert "Pantry Leadership Discovery Questions" in body
    assert "Test Architecture" in body
