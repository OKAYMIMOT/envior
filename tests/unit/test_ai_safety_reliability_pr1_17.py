"""Unit and API integration tests for PR 1.17 — AI Safety and Reliability."""

from __future__ import annotations

import pytest
from app.ai_safety_reliability_engine import (
    AiSafetyPolicyError,
    AiSafetyReliabilityEngine,
    validate_structured_output,
)
from fastapi.testclient import TestClient

from app.main import app


def test_allowed_action_records_provenance_and_completes() -> None:
    engine = AiSafetyReliabilityEngine()
    record = engine.evaluate(
        organization_id="org-test",
        action_type="classify",
        domain="donation_intake",
        input_text="10 winter coats",
        provider="ollama-local",
        model_id="qwen2.5-coder:14b",
        model_version="2026.1",
        raw_output={
            "summary": "Winter clothing donation",
            "category": "apparel",
            "confidence": 0.92,
        },
        latency_ms=95,
    )
    assert record.status == "COMPLETED"
    assert record.is_sensitive_decision is False
    assert record.fallback_used is False
    assert record.provenance_id.startswith("prov-")

    provenance = engine.list_provenance(organization_id="org-test")
    assert len(provenance) == 1
    assert provenance[0]["model_id"] == "qwen2.5-coder:14b"
    assert provenance[0]["validation_passed"] is True


def test_sensitive_domain_blocks_autonomous_execution_and_requires_human_approval() -> None:
    engine = AiSafetyReliabilityEngine()

    with pytest.raises(AiSafetyPolicyError, match="Autonomous execution is prohibited"):
        engine.evaluate(
            organization_id="org-test",
            action_type="recommend",
            domain="eligibility",
            input_text="Determine household eligibility",
            raw_output={
                "summary": "Eligible",
                "recommendation": "approve_household",
                "confidence": 0.88,
            },
            autonomous_execute_requested=True,
        )

    assert engine.get_summary()["metrics"]["blocked_autonomous_decisions"] == 1

    rec = engine.evaluate(
        organization_id="org-test",
        action_type="recommend",
        domain="allocation",
        input_text="Allocate 5 coats to Shelter A",
        raw_output={
            "summary": "Recommend allocating 5 coats to Shelter A",
            "recommendation": "allocate_5_coats",
            "confidence": 0.85,
        },
    )
    assert rec.status == "PENDING_HUMAN_APPROVAL"
    assert rec.is_sensitive_decision is True

    # AI actor cannot self-approve
    with pytest.raises(AiSafetyPolicyError, match="authorized human actor"):
        engine.approve_decision(
            evaluation_id=rec.evaluation_id,
            approver_id="ai-agent-1",
            approver_role="admin",
            actor_type="ai",
        )

    # Unauthorized human role cannot approve
    with pytest.raises(AiSafetyPolicyError, match="not authorized"):
        engine.approve_decision(
            evaluation_id=rec.evaluation_id,
            approver_id="volunteer-7",
            approver_role="volunteer",
            actor_type="human",
        )

    # Authorized human approver succeeds
    approved = engine.approve_decision(
        evaluation_id=rec.evaluation_id,
        approver_id="ops-lead-2",
        approver_role="ops_manager",
        actor_type="human",
        decision="APPROVED",
        reason="Verified inventory and need",
    )
    assert approved.status == "APPROVED"
    assert approved.human_approver_id == "ops-lead-2"


def test_invalid_structured_output_and_provider_failure_trigger_deterministic_fallback() -> None:
    errors = validate_structured_output("classify", {"summary": "", "confidence": 1.5})
    assert len(errors) >= 2

    engine = AiSafetyReliabilityEngine()

    # Invalid structured output -> deterministic fallback
    invalid_rec = engine.evaluate(
        organization_id="org-test",
        action_type="extract",
        domain="donation_intake",
        input_text="5 blankets",
        raw_output={"summary": "missing items list", "confidence": 0.7},
    )
    assert invalid_rec.fallback_used is True
    assert invalid_rec.structured_output["deterministic_fallback"] is True
    assert invalid_rec.structured_output["items"] == []

    # Provider failure -> deterministic fallback
    failed_rec = engine.evaluate(
        organization_id="org-test",
        action_type="recommend",
        domain="distribution",
        input_text="Distribute kits",
        provider_failed=True,
    )
    assert failed_rec.fallback_used is True
    assert failed_rec.status == "PENDING_HUMAN_APPROVAL"
    assert failed_rec.structured_output["recommendation"] == "hold_for_human_review"


def test_api_routes_mounted_in_live_control_plane() -> None:
    client = TestClient(app)

    summary_resp = client.get("/api/v1/ai-safety/summary")
    assert summary_resp.status_code == 200
    summary = summary_resp.json()
    assert summary["pr_code"] == "PR 1.17"
    assert "eligibility" in summary["sensitive_decision_domains"]

    eval_resp = client.post(
        "/api/v1/ai-safety/evaluate",
        json={
            "organization_id": "org-api-test",
            "action_type": "recommend",
            "domain": "acceptance",
            "input_text": "Accept 4 boxes of kitchenware",
            "raw_output": {
                "summary": "Recommend accepting 4 boxes of kitchenware",
                "recommendation": "accept_donation",
                "confidence": 0.9,
            },
        },
    )
    assert eval_resp.status_code == 201
    created = eval_resp.json()
    assert created["status"] == "PENDING_HUMAN_APPROVAL"

    approve_resp = client.post(
        f"/api/v1/ai-safety/evaluations/{created['evaluation_id']}/approve",
        json={
            "approver_id": "supervisor-1",
            "approver_role": "case_supervisor",
            "actor_type": "human",
            "decision": "APPROVED",
            "reason": "Checked condition photos",
        },
    )
    assert approve_resp.status_code == 200
    assert approve_resp.json()["status"] == "APPROVED"

    prov_resp = client.get("/api/v1/ai-safety/provenance?organization_id=org-api-test")
    assert prov_resp.status_code == 200
    assert len(prov_resp.json()) >= 1
