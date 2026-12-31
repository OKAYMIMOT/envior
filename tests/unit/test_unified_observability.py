"""Unit and API tests for PR IA-21 — Unified Intelligence Observability."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

# Ensure apps/control-plane is importable for route testing
_CP_PATH = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
if _CP_PATH not in sys.path:
    sys.path.insert(0, _CP_PATH)

from app.unified_observability_routes import (  # noqa: E402
    reset_unified_observability,
)
from app.unified_observability_routes import (  # noqa: E402
    router as unified_observability_router,
)

from packages.common_models.unified_observability import (  # noqa: E402
    L3_VERIFIED_CAPABILITIES,
    AgentExecutionStatus,
    ApprovalRecord,
    ApprovalStatus,
    ExecutionFailureRecord,
    ModelRequestRecord,
    ResourceUsage,
    TokenUsage,
    ToolActivityRecord,
    TraceEntityKind,
    TraceRelationType,
    VerificationStatus,
    sanitize_metadata,
    sanitize_text,
)
from workers.intelligence.unified_observability import (  # noqa: E402
    UnifiedIntelligenceObservability,
)


def _build_full_workflow(obs: UnifiedIntelligenceObservability, wf_id: str = "wf-ia21-01") -> None:
    """Populate a complete end-to-end workflow covering all 10 trace entity kinds."""
    obs.start_workflow(wf_id, name="PR IA-21 End-to-End Workflow")
    obs.record_task(wf_id, "task-1", name="Implement feature")
    obs.record_agent(
        wf_id,
        "agent-parent",
        role="Lead Architect",
        task_id="task-1",
        status=AgentExecutionStatus.RUNNING,
    )
    obs.record_agent(
        wf_id,
        "agent-sub-1",
        role="PR Builder",
        task_id="task-1",
        parent_agent_id="agent-parent",
        status=AgentExecutionStatus.RUNNING,
    )
    obs.record_context_package(
        wf_id,
        "ctx-1",
        name="Repo + PR Spec Context",
        task_id="task-1",
        agent_id="agent-sub-1",
    )
    obs.record_model_request(
        ModelRequestRecord(
            request_id="mreq-1",
            workflow_id=wf_id,
            task_id="task-1",
            agent_id="agent-sub-1",
            parent_agent_id="agent-parent",
            context_package_id="ctx-1",
            selected_model="qwen2.5-coder:14b",
            routing_reason="Local coding task routed to shared Qwen inference",
            model_latency_ms=420.5,
            tokens=TokenUsage(prompt_tokens=1200, completion_tokens=350, cached_tokens=200),
            resource_use=ResourceUsage(
                cpu_ms=150.0, memory_mb=512.0, gpu_mb=8192.0, estimated_cost_usd=0.0025
            ),
        )
    )
    obs.record_tool_call(
        ToolActivityRecord(
            tool_call_id="tool-1",
            workflow_id=wf_id,
            task_id="task-1",
            agent_id="agent-sub-1",
            tool_name="pytest_runner",
            latency_ms=850.0,
            success=True,
            resource_use=ResourceUsage(cpu_ms=400.0, memory_mb=256.0, estimated_cost_usd=0.0005),
        )
    )
    obs.record_artifact(
        wf_id,
        "art-1",
        name="unified_observability.py",
        task_id="task-1",
        agent_id="agent-sub-1",
        source_node_id="tool-1",
    )
    obs.record_evaluation(
        wf_id,
        "eval-1",
        name="Independent Agent Eval",
        target_node_id="art-1",
        task_id="task-1",
        agent_id="agent-sub-1",
        score=0.96,
        passed=True,
    )
    obs.record_approval(
        ApprovalRecord(
            approval_id="appr-1",
            workflow_id=wf_id,
            task_id="task-1",
            agent_id="agent-parent",
            action="merge_pr",
            status=ApprovalStatus.APPROVED,
            approver="policy-engine",
            reason="All checks passed",
        )
    )
    obs.record_verification(
        wf_id,
        "ver-1",
        name="Final CI Verification",
        status=VerificationStatus.PASSED,
        target_node_id="art-1",
        task_id="task-1",
    )
    obs.update_agent_status(wf_id, "agent-sub-1", AgentExecutionStatus.COMPLETED)
    obs.update_agent_status(wf_id, "agent-parent", AgentExecutionStatus.COMPLETED)


def test_complete_workflow_trace_relationships_and_fields() -> None:
    obs = UnifiedIntelligenceObservability()
    _build_full_workflow(obs, "wf-full")

    summary = obs.get_workflow_trace("wf-full")

    # All 10 required entity kinds present
    expected_kinds = {k.value for k in TraceEntityKind}
    assert expected_kinds.issubset(set(summary.entity_counts.keys()))

    # Key trace relationships exist
    edge_relations = {(e.source_id, e.target_id, e.relation) for e in summary.edges}
    assert ("wf-full", "task-1", TraceRelationType.CONTAINS) in edge_relations
    assert ("task-1", "agent-parent", TraceRelationType.EXECUTED) in edge_relations
    assert ("agent-parent", "agent-sub-1", TraceRelationType.SPAWNED) in edge_relations
    assert ("agent-sub-1", "mreq-1", TraceRelationType.REQUESTED_MODEL) in edge_relations
    assert ("mreq-1", "ctx-1", TraceRelationType.USED_CONTEXT) in edge_relations
    assert ("agent-sub-1", "tool-1", TraceRelationType.INVOKED_TOOL) in edge_relations
    assert ("tool-1", "art-1", TraceRelationType.PRODUCED_ARTIFACT) in edge_relations
    assert ("art-1", "eval-1", TraceRelationType.EVALUATED_BY) in edge_relations
    assert ("art-1", "ver-1", TraceRelationType.VERIFIED_BY) in edge_relations

    # Required exposed telemetry
    assert summary.selected_models == ["qwen2.5-coder:14b"]
    assert (
        summary.routing_reasons[0]["routing_reason"]
        == "Local coding task routed to shared Qwen inference"
    )
    assert summary.total_model_latency_ms == 420.5
    assert summary.avg_model_latency_ms == 420.5
    assert summary.token_consumption.prompt_tokens == 1200
    assert summary.token_consumption.completion_tokens == 350
    assert summary.token_consumption.total_tokens == 1550
    assert summary.resource_use.cpu_ms == 550.0
    assert summary.resource_use.gpu_mb == 8192.0
    assert summary.resource_use.estimated_cost_usd == 0.003
    assert len(summary.agent_statuses) == 2
    assert all(a.status == AgentExecutionStatus.COMPLETED for a in summary.agent_statuses)
    assert len(summary.tool_activity) == 1
    assert len(summary.approvals) == 1
    assert summary.final_verification_status == VerificationStatus.PASSED
    assert summary.hidden_cot_redacted is True


def test_attribution_and_cost_resource_breakdown() -> None:
    obs = UnifiedIntelligenceObservability()
    _build_full_workflow(obs, "wf-attr")

    breakdown = obs.get_attribution_breakdown("wf-attr")
    assert breakdown["workflow_id"] == "wf-attr"
    assert breakdown["by_agent"]["agent-sub-1"]["model_requests"] == 1
    assert breakdown["by_agent"]["agent-sub-1"]["tool_calls"] == 1
    assert breakdown["by_agent"]["agent-sub-1"]["total_tokens"] == 1550
    assert breakdown["by_agent"]["agent-sub-1"]["estimated_cost_usd"] == 0.0025
    assert breakdown["by_model"]["qwen2.5-coder:14b"]["requests"] == 1
    assert breakdown["by_model"]["qwen2.5-coder:14b"]["total_latency_ms"] == 420.5


def test_failure_diagnosis_for_model_tool_and_explicit_errors() -> None:
    obs = UnifiedIntelligenceObservability()
    obs.start_workflow("wf-err", name="Failure Diagnosis Test")
    obs.record_agent("wf-err", "agent-1", role="Builder")

    obs.record_model_request(
        ModelRequestRecord(
            request_id="mreq-fail",
            workflow_id="wf-err",
            agent_id="agent-1",
            selected_model="qwen2.5-coder:14b",
            routing_reason="default",
            model_latency_ms=100.0,
            success=False,
            error_message="Context window exceeded",
        )
    )
    obs.record_tool_call(
        ToolActivityRecord(
            tool_call_id="tool-fail",
            workflow_id="wf-err",
            agent_id="agent-1",
            tool_name="git_commit",
            latency_ms=25.0,
            success=False,
            error_message="Nothing to commit",
        )
    )
    obs.record_failure(
        ExecutionFailureRecord(
            workflow_id="wf-err",
            agent_id="agent-1",
            error_type="SandboxViolation",
            message="Disallowed host access",
            recoverable=False,
            root_cause_hint="Blocked by execution isolation policy",
        )
    )

    diag = obs.diagnose_failures("wf-err")
    assert diag["failure_count"] == 3
    assert diag["has_unrecoverable_failures"] is True
    error_types = {d["error_type"] for d in diag["diagnostics"]}
    assert error_types == {"ModelRequestError", "ToolExecutionError", "SandboxViolation"}


def test_hidden_chain_of_thought_is_strictly_redacted(tmp_path: Path) -> None:
    assert (
        sanitize_text("Visible <think>secret reasoning</think> output")
        == "Visible [REDACTED_COT] output"
    )
    cleaned = sanitize_metadata(
        {
            "safe": "ok",
            "chain_of_thought": "secret step 1",
            "hidden_reasoning": "secret step 2",
            "reasoning_content": "secret step 3",
            "nested": {
                "internal_monologue": "do not leak",
                "note": "Check <reasoning>hidden</reasoning> result",
            },
        }
    )
    assert "chain_of_thought" not in cleaned
    assert "hidden_reasoning" not in cleaned
    assert "reasoning_content" not in cleaned
    assert "internal_monologue" not in cleaned["nested"]
    assert "hidden" not in cleaned["nested"]["note"]

    obs = UnifiedIntelligenceObservability(persist_dir=tmp_path)
    obs.start_workflow(
        "wf-cot",
        name="Workflow <think>secret</think>",
        metadata={"chain_of_thought": "LEAK", "env": "prod"},
    )
    obs.record_model_request(
        ModelRequestRecord(
            workflow_id="wf-cot",
            selected_model="qwen2.5-coder:14b",
            routing_reason="Selected <thinking>private cot</thinking> by policy",
            model_latency_ms=50.0,
            metadata={"reasoning_content": "SECRET_COT", "tier": "local"},
        )
    )

    persisted = obs.persist_workflow("wf-cot")
    assert persisted is not None
    raw_json = persisted.read_text(encoding="utf-8")
    assert "LEAK" not in raw_json
    assert "SECRET_COT" not in raw_json
    assert "private cot" not in raw_json
    parsed = json.loads(raw_json)
    assert parsed["hidden_cot_redacted"] is True


def test_l3_capabilities_and_fastapi_routes(tmp_path: Path) -> None:
    assert len(L3_VERIFIED_CAPABILITIES) == 8
    assert "instructor-data-models" in L3_VERIFIED_CAPABILITIES
    assert "stripe-python-api-subsystem" in L3_VERIFIED_CAPABILITIES

    reset_unified_observability(UnifiedIntelligenceObservability(persist_dir=tmp_path))
    app = FastAPI()
    app.include_router(unified_observability_router)
    client = TestClient(app)

    res_caps = client.get("/api/v1/observability/unified/capabilities/l3")
    assert res_caps.status_code == 200
    assert len(res_caps.json()) == 8

    res_wf = client.post(
        "/api/v1/observability/unified/workflows",
        json={"workflow_id": "wf-api-1", "name": "API Traced Workflow"},
    )
    assert res_wf.status_code == 201

    res_agent = client.post(
        "/api/v1/observability/unified/workflows/wf-api-1/agents",
        json={"agent_id": "ag-1", "role": "Planner", "status": "running"},
    )
    assert res_agent.status_code == 201

    res_req = client.post(
        "/api/v1/observability/unified/model-requests",
        json={
            "workflow_id": "wf-api-1",
            "agent_id": "ag-1",
            "selected_model": "qwen2.5-coder:14b",
            "routing_reason": "local-first",
            "model_latency_ms": 120.0,
            "tokens": {"prompt_tokens": 100, "completion_tokens": 50},
        },
    )
    assert res_req.status_code == 201

    res_ver = client.post(
        "/api/v1/observability/unified/workflows/wf-api-1/verification",
        json={"verification_id": "ver-api-1", "name": "Smoke", "status": "passed"},
    )
    assert res_ver.status_code == 201

    res_trace = client.get("/api/v1/observability/unified/workflows/wf-api-1/trace")
    assert res_trace.status_code == 200
    body = res_trace.json()
    assert body["final_verification_status"] == "passed"
    assert body["token_consumption"]["total_tokens"] == 150

    res_attr = client.get("/api/v1/observability/unified/workflows/wf-api-1/attribution")
    assert res_attr.status_code == 200
    assert res_attr.json()["by_model"]["qwen2.5-coder:14b"]["requests"] == 1

    res_diag = client.get("/api/v1/observability/unified/workflows/wf-api-1/diagnostics")
    assert res_diag.status_code == 200
    assert res_diag.json()["failure_count"] == 0

    res_404 = client.get("/api/v1/observability/unified/workflows/does-not-exist/trace")
    assert res_404.status_code == 404
