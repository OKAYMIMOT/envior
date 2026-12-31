"""Unit and API tests for P6-06 — Agent Observatory and Workflow Timeline."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from packages.foundry_ui.agent_observatory import (
    L3_VERIFIED_CAPABILITIES,
    REDACTED_PLACEHOLDER,
    AgentAssignment,
    AgentDecision,
    AgentObservatoryService,
    ApprovalState,
    AssignmentStatus,
    BudgetConsumption,
    EvidenceArtifact,
    HumanApprovalRequest,
    ObservatoryControlError,
    RetryFailureState,
    TimelineEventType,
    ToolCallRecord,
    ToolCallStatus,
    redact_sensitive_payload,
    redact_sensitive_text,
)

CONTROL_PLANE_DIR = Path(__file__).resolve().parents[2] / "apps" / "control-plane"
if str(CONTROL_PLANE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE_DIR))

from app.agent_observatory_routes import reset_agent_observatory_service  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_observatory() -> None:
    reset_agent_observatory_service()


def test_real_telemetry_only_and_l3_capability_reuse() -> None:
    service = AgentObservatoryService()
    snapshot = service.get_snapshot()

    assert snapshot.telemetry_source == "real_workflow_telemetry"
    assert snapshot.simulated_telemetry is False
    assert snapshot.total_assignments == 0
    assert snapshot.timeline == []
    assert snapshot.pending_approvals == []
    assert snapshot.total_cost_usd == 0.0
    assert snapshot.total_elapsed_seconds == 0.0

    for cap in (
        "instructor-container-blueprint",
        "instructor-data-models",
        "instructor-api-subsystem",
        "resend-python-container-blueprint",
        "openai-swarm-data-models",
        "qdrant-client-data-models",
        "unleash-client-python-container-blueprint",
        "stripe-python-api-subsystem",
    ):
        assert cap in L3_VERIFIED_CAPABILITIES
        assert L3_VERIFIED_CAPABILITIES[cap]["maturity"] == "L3"


def test_secret_and_sensitive_payload_redaction() -> None:
    raw = (
        "curl -H 'Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
        "eyJzdWIiOiIxMjM0NTY3ODkwIn0.abc123def456ghi789' "
        "stripe=sk_live_1234567890abcdef gh=ghp_1234567890abcdef123456 "
        "aws=AKIAIOSFODNN7EXAMPLE "
        "db=postgres://admin:SuperSecretPass!@db.internal:5432/envior "
        "api_key=my_secret_api_key_99 password=hunter2"
    )
    redacted, changed = redact_sensitive_text(raw)
    assert changed is True
    for leaked in (
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9",
        "sk_live_1234567890abcdef",
        "ghp_1234567890abcdef123456",
        "AKIAIOSFODNN7EXAMPLE",
        "SuperSecretPass!",
        "my_secret_api_key_99",
        "hunter2",
    ):
        assert leaked not in redacted
    assert REDACTED_PLACEHOLDER in redacted

    nested = {
        "api_key": "raw-secret-key",
        "safe_label": "ok",
        "nested": {"authorization": "Bearer secret-token-123456", "count": 3},
        "items": ["password=topsecret", "normal-item"],
    }
    redacted_payload, payload_changed = redact_sensitive_payload(nested)
    assert payload_changed is True
    assert redacted_payload["api_key"] == REDACTED_PLACEHOLDER
    assert redacted_payload["safe_label"] == "ok"
    assert redacted_payload["nested"]["authorization"] == REDACTED_PLACEHOLDER
    assert redacted_payload["nested"]["count"] == 3
    assert "topsecret" not in redacted_payload["items"][0]
    assert redacted_payload["items"][1] == "normal-item"


def test_full_observatory_telemetry_redaction_why_acted_and_timeline() -> None:
    service = AgentObservatoryService()
    service.record_assignment(
        AgentAssignment(
            assignment_id="asgn-p6-06",
            workflow_id="wf-100",
            agent_id="agent-builder-1",
            role="PR Builder",
            task_title="Implement Agent Observatory",
            current_task="Wire workflow timeline API",
            dependencies=["asgn-p6-01", "asgn-p6-03"],
            model_used="gemini-hydrogen-low",
            budget=BudgetConsumption(time_budget_seconds=600.0, cost_budget_usd=1.5),
            retry_state=RetryFailureState(max_retries=2),
        )
    )

    service.record_tool_call(
        "asgn-p6-06",
        ToolCallRecord(
            call_id="tc-secret",
            tool_name="http_client",
            arguments_summary="Authorization: Bearer supersecret_token_999999 api_key=sk_live_9876543210abcd",
            output_summary="Connected to postgres://svc:DbPass99@db:5432/app",
            status=ToolCallStatus.SUCCESS,
            duration_ms=85,
            model_used="gemini-hydrogen-low",
            why_invoked="Verify live telemetry endpoint health before deploying.",
        ),
    )

    service.record_decision(
        "asgn-p6-06",
        AgentDecision(
            decision_id="dec-arch",
            summary="Reuse existing packages/foundry_ui/agent_observatory.py",
            rationale="Preserves PR 18.5 compatibility while adding P6-06 timeline and redaction.",
            trigger_context="Audit found existing AgentObservatoryService with 4 passing tests.",
            alternatives_considered=["Create duplicate service module"],
            evidence_refs=["ev-pytest-1"],
        ),
    )

    service.record_evidence(
        "asgn-p6-06",
        EvidenceArtifact(
            artifact_id="ev-pytest-1",
            label="Pytest Verification Report",
            artifact_type="test_report",
            uri="artifacts/pytest-p6-06.json",
            summary="All tests passed with token=secret_val_123 redacted.",
            verified=True,
        ),
    )

    service.record_budget(
        "asgn-p6-06",
        elapsed_seconds=42.5,
        input_tokens=1800,
        output_tokens=640,
        cost_usd=0.0125,
    )

    service.request_approval(
        "asgn-p6-06",
        HumanApprovalRequest(
            request_id="apr-1",
            assignment_id="asgn-p6-06",
            title="Approve production rollout",
            action_summary="Deploy observatory routes using api_key=secret_deploy_key",
            reason="Production traffic routing requires explicit operator approval.",
            requested_by="agent-builder-1",
        ),
    )

    stored = service.get_assignment("asgn-p6-06")
    assert stored is not None
    assert stored.status == AssignmentStatus.BLOCKED
    assert stored.approval_state == ApprovalState.PENDING
    assert stored.dependencies == ["asgn-p6-01", "asgn-p6-03"]
    assert stored.tools_used == ["http_client"]
    assert stored.model_used == "gemini-hydrogen-low"
    assert stored.budget.total_tokens == 2440
    assert stored.budget.cost_usd == pytest.approx(0.0125)

    # Verify redaction across tool calls, evidence, and approval requests
    assert "supersecret_token_999999" not in stored.tool_calls[0].arguments_summary
    assert "sk_live_9876543210abcd" not in stored.tool_calls[0].arguments_summary
    assert "DbPass99" not in (stored.tool_calls[0].output_summary or "")
    assert stored.tool_calls[0].redaction_applied is True
    assert "secret_val_123" not in stored.evidence[0].summary
    assert "secret_deploy_key" not in stored.approval_requests[0].action_summary

    # Resolve approval and verify unblocked
    service.resolve_approval_request(
        "asgn-p6-06",
        "apr-1",
        approved=True,
        resolved_by="miles",
        resolution_note="Verified redaction and tests.",
    )
    assert stored.approval_state == ApprovalState.APPROVED
    assert stored.status == AssignmentStatus.ACTIVE

    # Inspect why agent acted
    why = service.inspect_why_acted("asgn-p6-06")
    assert why.agent_id == "agent-builder-1"
    assert why.model_used == "gemini-hydrogen-low"
    assert len(why.decisions) == 1
    assert "Preserves PR 18.5 compatibility" in why.decisions[0].rationale
    assert len(why.tool_call_reasons) == 1
    assert "Verify live telemetry endpoint health" in why.tool_call_reasons[0]["why_invoked"]
    assert len(why.evidence) == 1
    assert len(why.timeline_reasons) >= 6

    # Verify snapshot aggregation & timeline order
    snap = service.get_snapshot(workflow_id="wf-100")
    assert snap.total_assignments == 1
    assert snap.total_evidence_items == 1
    assert snap.total_tokens == 2440
    assert snap.total_elapsed_seconds == pytest.approx(42.5)
    seqs = [e.sequence for e in snap.timeline]
    assert seqs == sorted(seqs)


def test_retry_exhaustion_and_pause_resume_cancel_controls() -> None:
    service = AgentObservatoryService()
    service.record_assignment(
        AgentAssignment(
            assignment_id="asgn-ctrl",
            agent_id="agent-1",
            role="Builder",
            task_title="Run migration",
            retry_state=RetryFailureState(max_retries=1),
            supports_pause=True,
            supports_cancel=True,
        )
    )

    # First failure triggers retry
    a = service.record_retry(
        "asgn-ctrl", "Timeout connecting with password=abc", failure_category="network"
    )
    assert a.status == AssignmentStatus.RETRYING
    assert a.retry_state.is_retrying is True
    assert a.retry_state.attempt == 2
    assert "password=abc" not in (a.retry_state.last_error or "")

    # Pause & resume work when advertised
    a = service.pause_assignment("asgn-ctrl", actor="miles", reason="Investigating network flap")
    assert a.status == AssignmentStatus.PAUSED
    a = service.resume_assignment("asgn-ctrl", actor="miles", reason="Network restored")
    assert a.status == AssignmentStatus.ACTIVE

    # Second failure exhausts retries -> FAILED
    a = service.record_retry("asgn-ctrl", "Still unreachable", failure_category="network")
    assert a.status == AssignmentStatus.FAILED
    assert a.retry_state.is_retrying is False

    # Cancel works when advertised
    a = service.cancel_assignment("asgn-ctrl", actor="miles", reason="Aborting run")
    assert a.status == AssignmentStatus.CANCELLED

    # Cannot pause or cancel already cancelled assignment
    with pytest.raises(ObservatoryControlError, match="terminal state"):
        service.pause_assignment("asgn-ctrl")
    with pytest.raises(ObservatoryControlError, match="terminal state"):
        service.cancel_assignment("asgn-ctrl")

    # Controls rejected when NOT advertised
    service.record_assignment(
        AgentAssignment(
            assignment_id="asgn-no-ctrl",
            agent_id="agent-2",
            role="Verifier",
            task_title="Atomic verification",
            supports_pause=False,
            supports_cancel=False,
        )
    )
    with pytest.raises(ObservatoryControlError, match="does not support pause"):
        service.pause_assignment("asgn-no-ctrl")
    with pytest.raises(ObservatoryControlError, match="does not support cancel"):
        service.cancel_assignment("asgn-no-ctrl")


def test_control_plane_api_and_ui_routes() -> None:
    client = TestClient(app)
    headers = {"X-User-Role": "platform_admin"}

    # Empty observatory returns real telemetry only
    res = client.get("/api/v1/agent-observatory", headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["simulated_telemetry"] is False
    assert body["total_assignments"] == 0

    # L3 capabilities endpoint
    l3 = client.get("/api/v1/agent-observatory/capabilities/l3", headers=headers)
    assert l3.status_code == 200
    assert "openai-swarm-data-models" in l3.json()

    # Create assignment
    create_res = client.post(
        "/api/v1/agent-observatory/assignments",
        headers=headers,
        json={
            "assignment_id": "asgn-api-1",
            "workflow_id": "wf-api",
            "agent_id": "agent-coder-9",
            "role": "PR Builder",
            "task_title": "Build P6-06 observatory",
            "dependencies": ["asgn-api-0"],
            "model_used": "gemini-hydrogen-low",
            "time_budget_seconds": 300.0,
            "cost_budget_usd": 0.5,
            "supports_pause": True,
            "supports_cancel": False,
        },
    )
    assert create_res.status_code == 201

    # Record tool call with secret -> must be redacted
    tc_res = client.post(
        "/api/v1/agent-observatory/assignments/asgn-api-1/tool-calls",
        headers=headers,
        json={
            "call_id": "tc-api-1",
            "tool_name": "pytest",
            "arguments_summary": "env API_KEY=secret_value_xyz pytest -q",
            "status": "success",
            "output_summary": "10 passed",
            "duration_ms": 420,
            "why_invoked": "Validate observatory endpoints before commit.",
        },
    )
    assert tc_res.status_code == 200
    assert "secret_value_xyz" not in tc_res.json()["tool_calls"][0]["arguments_summary"]
    assert tc_res.json()["tool_calls"][0]["redaction_applied"] is True

    # Record decision, evidence, budget, approval
    assert (
        client.post(
            "/api/v1/agent-observatory/assignments/asgn-api-1/decisions",
            headers=headers,
            json={
                "decision_id": "d-1",
                "summary": "Use server-rendered HTML UI for /ui/agent-observatory",
                "rationale": "Matches P6-03 Foundry Home pattern with zero build overhead.",
            },
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/agent-observatory/assignments/asgn-api-1/evidence",
            headers=headers,
            json={
                "artifact_id": "ev-1",
                "label": "OpenAPI schema check",
                "artifact_type": "trace",
                "uri": "artifacts/openapi.json",
                "verified": True,
            },
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/agent-observatory/assignments/asgn-api-1/budget",
            headers=headers,
            json={
                "elapsed_seconds": 12.4,
                "input_tokens": 500,
                "output_tokens": 250,
                "cost_usd": 0.004,
            },
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/agent-observatory/assignments/asgn-api-1/approvals",
            headers=headers,
            json={
                "request_id": "req-1",
                "title": "Merge PR P6-06",
                "reason": "Human signoff for release.",
            },
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/agent-observatory/assignments/asgn-api-1/approvals/req-1/resolve",
            headers=headers,
            json={"approved": True, "resolved_by": "miles", "resolution_note": "LGTM"},
        ).status_code
        == 200
    )

    # Inspect why agent acted
    why_res = client.get("/api/v1/agent-observatory/assignments/asgn-api-1/why", headers=headers)
    assert why_res.status_code == 200
    why_body = why_res.json()
    assert why_body["assignment_id"] == "asgn-api-1"
    assert len(why_body["decisions"]) == 1
    assert len(why_body["tool_call_reasons"]) == 1

    # Pause & resume succeed; cancel returns 409 because supports_cancel=False
    pause_res = client.post(
        "/api/v1/agent-observatory/assignments/asgn-api-1/pause",
        headers=headers,
        json={"actor": "miles", "reason": "Check timeline"},
    )
    assert pause_res.status_code == 200
    assert pause_res.json()["status"] == "paused"

    resume_res = client.post(
        "/api/v1/agent-observatory/assignments/asgn-api-1/resume",
        headers=headers,
        json={"actor": "miles", "reason": "Continue"},
    )
    assert resume_res.status_code == 200
    assert resume_res.json()["status"] == "active"

    cancel_res = client.post(
        "/api/v1/agent-observatory/assignments/asgn-api-1/cancel",
        headers=headers,
        json={"actor": "miles", "reason": "Should be rejected"},
    )
    assert cancel_res.status_code == 409

    # Timeline filtering
    tl_res = client.get(
        "/api/v1/agent-observatory/timeline",
        headers=headers,
        params={"workflow_id": "wf-api", "event_type": TimelineEventType.CONTROL_PAUSED.value},
    )
    assert tl_res.status_code == 200
    assert tl_res.json()["count"] == 1

    # Server-rendered UI route
    ui_res = client.get("/ui/agent-observatory")
    assert ui_res.status_code == 200
    assert "AGENT OBSERVATORY &amp; WORKFLOW TIMELINE" in ui_res.text
    assert "/api/v1/agent-observatory" in ui_res.text
