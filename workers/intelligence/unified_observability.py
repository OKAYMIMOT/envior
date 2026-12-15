"""Unified Intelligence Observability Engine for PR IA-21.

Provides end-to-end trace correlation across workflows, tasks, parent agents,
subagents, model requests, context packages, tool calls, artifacts, evaluations,
and verifications. Guarantees attribution, cost/resource aggregation, error
diagnosis, and strict redaction of hidden chain-of-thought.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from packages.common_models.unified_observability import (
    AgentExecutionStatus,
    AgentStatusRecord,
    ApprovalRecord,
    ExecutionFailureRecord,
    ModelRequestRecord,
    ResourceUsage,
    TokenUsage,
    ToolActivityRecord,
    TraceEdge,
    TraceEntityKind,
    TraceNode,
    TraceRelationType,
    VerificationStatus,
    WorkflowObservabilitySummary,
    sanitize_metadata,
    sanitize_text,
)


class _WorkflowTraceState:
    """In-memory state for a single traced workflow."""

    def __init__(self, workflow_id: str) -> None:
        self.workflow_id = workflow_id
        self.nodes: dict[str, TraceNode] = {}
        self.edges: list[TraceEdge] = []
        self.agents: dict[str, AgentStatusRecord] = {}
        self.model_requests: list[ModelRequestRecord] = []
        self.tool_activity: list[ToolActivityRecord] = []
        self.failures: list[ExecutionFailureRecord] = []
        self.approvals: list[ApprovalRecord] = []
        self.final_verification_status: VerificationStatus = VerificationStatus.PENDING


class UnifiedIntelligenceObservability:
    """Authoritative observability service for model and agent execution."""

    def __init__(self, persist_dir: Path | None = None) -> None:
        self._persist_dir = persist_dir
        self._workflows: dict[str, _WorkflowTraceState] = {}

    def _get_or_create_state(self, workflow_id: str) -> _WorkflowTraceState:
        if workflow_id not in self._workflows:
            self._workflows[workflow_id] = _WorkflowTraceState(workflow_id)
        return self._workflows[workflow_id]

    def _require_state(self, workflow_id: str) -> _WorkflowTraceState:
        if workflow_id not in self._workflows:
            raise KeyError(f"Workflow '{workflow_id}' not found in observability store")
        return self._workflows[workflow_id]

    def _add_edge(
        self,
        state: _WorkflowTraceState,
        source_id: str,
        target_id: str,
        relation: TraceRelationType,
    ) -> TraceEdge:
        edge = TraceEdge(
            source_id=source_id,
            target_id=target_id,
            relation=relation,
            workflow_id=state.workflow_id,
        )
        state.edges.append(edge)
        return edge

    def start_workflow(
        self,
        workflow_id: str,
        name: str = "workflow",
        metadata: dict[str, Any] | None = None,
    ) -> TraceNode:
        """Register a root workflow node."""
        state = self._get_or_create_state(workflow_id)
        node = TraceNode(
            node_id=workflow_id,
            workflow_id=workflow_id,
            kind=TraceEntityKind.WORKFLOW,
            name=name,
            status="running",
            metadata=metadata or {},
        )
        state.nodes[node.node_id] = node
        return node

    def record_task(
        self,
        workflow_id: str,
        task_id: str,
        name: str,
        status: str = "running",
        metadata: dict[str, Any] | None = None,
    ) -> TraceNode:
        """Record a task and link it to its parent workflow."""
        state = self._get_or_create_state(workflow_id)
        if workflow_id not in state.nodes:
            self.start_workflow(workflow_id)
        node = TraceNode(
            node_id=task_id,
            workflow_id=workflow_id,
            kind=TraceEntityKind.TASK,
            name=name,
            task_id=task_id,
            status=status,
            metadata=metadata or {},
        )
        state.nodes[node.node_id] = node
        self._add_edge(state, workflow_id, task_id, TraceRelationType.CONTAINS)
        return node

    def record_agent(
        self,
        workflow_id: str,
        agent_id: str,
        role: str,
        *,
        task_id: str | None = None,
        parent_agent_id: str | None = None,
        status: AgentExecutionStatus = AgentExecutionStatus.RUNNING,
        metadata: dict[str, Any] | None = None,
    ) -> AgentStatusRecord:
        """Record a parent agent or subagent and establish trace relationships."""
        state = self._get_or_create_state(workflow_id)
        if workflow_id not in state.nodes:
            self.start_workflow(workflow_id)

        is_subagent = parent_agent_id is not None
        kind = TraceEntityKind.SUBAGENT if is_subagent else TraceEntityKind.PARENT_AGENT
        node = TraceNode(
            node_id=agent_id,
            workflow_id=workflow_id,
            kind=kind,
            name=role,
            task_id=task_id,
            parent_agent_id=parent_agent_id,
            agent_id=agent_id,
            status=status.value,
            metadata=metadata or {},
        )
        state.nodes[node.node_id] = node

        if is_subagent and parent_agent_id:
            self._add_edge(state, parent_agent_id, agent_id, TraceRelationType.SPAWNED)
        elif task_id:
            self._add_edge(state, task_id, agent_id, TraceRelationType.EXECUTED)
        else:
            self._add_edge(state, workflow_id, agent_id, TraceRelationType.EXECUTED)

        record = AgentStatusRecord(
            agent_id=agent_id,
            workflow_id=workflow_id,
            role=sanitize_text(role),
            is_subagent=is_subagent,
            parent_agent_id=parent_agent_id,
            status=status,
        )
        state.agents[agent_id] = record
        return record

    def update_agent_status(
        self,
        workflow_id: str,
        agent_id: str,
        status: AgentExecutionStatus,
    ) -> AgentStatusRecord:
        """Update the execution status of an existing agent."""
        state = self._require_state(workflow_id)
        if agent_id not in state.agents:
            raise KeyError(f"Agent '{agent_id}' not found in workflow '{workflow_id}'")
        record = state.agents[agent_id].model_copy(
            update={"status": status, "updated_at": datetime.now(UTC)}
        )
        state.agents[agent_id] = record
        if agent_id in state.nodes:
            state.nodes[agent_id].status = status.value
            if status in {
                AgentExecutionStatus.COMPLETED,
                AgentExecutionStatus.FAILED,
                AgentExecutionStatus.CANCELLED,
            }:
                state.nodes[agent_id].ended_at = datetime.now(UTC)
        return record

    def record_context_package(
        self,
        workflow_id: str,
        context_package_id: str,
        name: str,
        *,
        task_id: str | None = None,
        agent_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> TraceNode:
        """Record a context package and link it to the consuming agent/task."""
        state = self._get_or_create_state(workflow_id)
        node = TraceNode(
            node_id=context_package_id,
            workflow_id=workflow_id,
            kind=TraceEntityKind.CONTEXT_PACKAGE,
            name=name,
            task_id=task_id,
            agent_id=agent_id,
            status="assembled",
            metadata=metadata or {},
        )
        state.nodes[node.node_id] = node
        source = agent_id or task_id or workflow_id
        self._add_edge(state, source, context_package_id, TraceRelationType.USED_CONTEXT)
        return node

    def record_model_request(self, record: ModelRequestRecord) -> ModelRequestRecord:
        """Record an attributable model request and link it into the trace graph."""
        state = self._get_or_create_state(record.workflow_id)
        if record.workflow_id not in state.nodes:
            self.start_workflow(record.workflow_id)

        state.model_requests.append(record)
        node = TraceNode(
            node_id=record.request_id,
            workflow_id=record.workflow_id,
            kind=TraceEntityKind.MODEL_REQUEST,
            name=record.selected_model,
            task_id=record.task_id,
            parent_agent_id=record.parent_agent_id,
            agent_id=record.agent_id,
            status="completed" if record.success else "failed",
            duration_ms=record.model_latency_ms,
            metadata={
                "selected_model": record.selected_model,
                "routing_reason": record.routing_reason,
                "total_tokens": record.tokens.total_tokens,
                "estimated_cost_usd": record.resource_use.estimated_cost_usd,
                **record.metadata,
            },
        )
        state.nodes[node.node_id] = node

        source = record.agent_id or record.task_id or record.workflow_id
        self._add_edge(state, source, record.request_id, TraceRelationType.REQUESTED_MODEL)
        if record.context_package_id:
            self._add_edge(
                state,
                record.request_id,
                record.context_package_id,
                TraceRelationType.USED_CONTEXT,
            )

        if not record.success:
            self.record_failure(
                ExecutionFailureRecord(
                    workflow_id=record.workflow_id,
                    task_id=record.task_id,
                    agent_id=record.agent_id,
                    node_id=record.request_id,
                    error_type="ModelRequestError",
                    message=record.error_message or f"Model request failed for {record.selected_model}",
                    recoverable=True,
                    root_cause_hint=f"Model '{record.selected_model}' failed during inference",
                )
            )
        return record

    def record_tool_call(self, record: ToolActivityRecord) -> ToolActivityRecord:
        """Record a tool invocation and link it to the invoking agent."""
        state = self._get_or_create_state(record.workflow_id)
        if record.workflow_id not in state.nodes:
            self.start_workflow(record.workflow_id)

        state.tool_activity.append(record)
        node = TraceNode(
            node_id=record.tool_call_id,
            workflow_id=record.workflow_id,
            kind=TraceEntityKind.TOOL_CALL,
            name=record.tool_name,
            task_id=record.task_id,
            agent_id=record.agent_id,
            status="completed" if record.success else "failed",
            duration_ms=record.latency_ms,
            metadata=record.metadata,
        )
        state.nodes[node.node_id] = node

        source = record.agent_id or record.task_id or record.workflow_id
        self._add_edge(state, source, record.tool_call_id, TraceRelationType.INVOKED_TOOL)

        if not record.success:
            self.record_failure(
                ExecutionFailureRecord(
                    workflow_id=record.workflow_id,
                    task_id=record.task_id,
                    agent_id=record.agent_id,
                    node_id=record.tool_call_id,
                    error_type="ToolExecutionError",
                    message=record.error_message or f"Tool '{record.tool_name}' failed",
                    recoverable=True,
                    root_cause_hint=f"Tool '{record.tool_name}' returned an error",
                )
            )
        return record

    def record_artifact(
        self,
        workflow_id: str,
        artifact_id: str,
        name: str,
        *,
        task_id: str | None = None,
        agent_id: str | None = None,
        source_node_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> TraceNode:
        """Record an artifact produced by an agent, tool, or task."""
        state = self._get_or_create_state(workflow_id)
        node = TraceNode(
            node_id=artifact_id,
            workflow_id=workflow_id,
            kind=TraceEntityKind.ARTIFACT,
            name=name,
            task_id=task_id,
            agent_id=agent_id,
            status="produced",
            metadata=metadata or {},
        )
        state.nodes[node.node_id] = node
        source = source_node_id or agent_id or task_id or workflow_id
        self._add_edge(state, source, artifact_id, TraceRelationType.PRODUCED_ARTIFACT)
        return node

    def record_evaluation(
        self,
        workflow_id: str,
        evaluation_id: str,
        name: str,
        *,
        target_node_id: str | None = None,
        task_id: str | None = None,
        agent_id: str | None = None,
        score: float | None = None,
        passed: bool | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> TraceNode:
        """Record an evaluation linked to a workflow, task, or artifact."""
        state = self._get_or_create_state(workflow_id)
        eval_meta = sanitize_metadata(metadata or {})
        if score is not None:
            eval_meta["score"] = score
        if passed is not None:
            eval_meta["passed"] = passed
        node = TraceNode(
            node_id=evaluation_id,
            workflow_id=workflow_id,
            kind=TraceEntityKind.EVALUATION,
            name=name,
            task_id=task_id,
            agent_id=agent_id,
            status="passed" if passed else ("failed" if passed is False else "recorded"),
            metadata=eval_meta,
        )
        state.nodes[node.node_id] = node
        source = target_node_id or task_id or workflow_id
        self._add_edge(state, source, evaluation_id, TraceRelationType.EVALUATED_BY)
        return node

    def record_verification(
        self,
        workflow_id: str,
        verification_id: str,
        name: str,
        status: VerificationStatus,
        *,
        target_node_id: str | None = None,
        task_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> TraceNode:
        """Record a verification result and update workflow final verification status."""
        state = self._get_or_create_state(workflow_id)
        node = TraceNode(
            node_id=verification_id,
            workflow_id=workflow_id,
            kind=TraceEntityKind.VERIFICATION,
            name=name,
            task_id=task_id,
            status=status.value,
            metadata=metadata or {},
        )
        state.nodes[node.node_id] = node
        source = target_node_id or task_id or workflow_id
        self._add_edge(state, source, verification_id, TraceRelationType.VERIFIED_BY)
        state.final_verification_status = status
        return node

    def record_approval(self, record: ApprovalRecord) -> ApprovalRecord:
        """Record an approval gate event."""
        state = self._get_or_create_state(record.workflow_id)
        state.approvals.append(record)
        return record

    def record_failure(self, record: ExecutionFailureRecord) -> ExecutionFailureRecord:
        """Record an execution failure for diagnosis."""
        state = self._get_or_create_state(record.workflow_id)
        state.failures.append(record)
        return record

    def link_entities(
        self,
        workflow_id: str,
        source_id: str,
        target_id: str,
        relation: TraceRelationType,
    ) -> TraceEdge:
        """Create an explicit directed relationship between two trace nodes."""
        state = self._require_state(workflow_id)
        return self._add_edge(state, source_id, target_id, relation)

    def get_workflow_trace(self, workflow_id: str) -> WorkflowObservabilitySummary:
        """Assemble the complete, sanitized observability view for a workflow."""
        state = self._require_state(workflow_id)

        selected_models: list[str] = []
        routing_reasons: list[dict[str, str]] = []
        total_latency = 0.0
        prompt_tokens = 0
        completion_tokens = 0
        cached_tokens = 0
        cpu_ms = 0.0
        memory_mb = 0.0
        gpu_mb = 0.0
        cost_usd = 0.0

        for req in state.model_requests:
            if req.selected_model not in selected_models:
                selected_models.append(req.selected_model)
            routing_reasons.append(
                {
                    "request_id": req.request_id,
                    "selected_model": req.selected_model,
                    "routing_reason": req.routing_reason,
                }
            )
            total_latency += req.model_latency_ms
            prompt_tokens += req.tokens.prompt_tokens
            completion_tokens += req.tokens.completion_tokens
            cached_tokens += req.tokens.cached_tokens
            cpu_ms += req.resource_use.cpu_ms
            memory_mb = max(memory_mb, req.resource_use.memory_mb)
            gpu_mb = max(gpu_mb, req.resource_use.gpu_mb)
            cost_usd += req.resource_use.estimated_cost_usd

        for tool in state.tool_activity:
            cpu_ms += tool.resource_use.cpu_ms
            memory_mb = max(memory_mb, tool.resource_use.memory_mb)
            gpu_mb = max(gpu_mb, tool.resource_use.gpu_mb)
            cost_usd += tool.resource_use.estimated_cost_usd

        req_count = len(state.model_requests)
        avg_latency = round(total_latency / req_count, 3) if req_count else 0.0
        entity_counts = dict(Counter(n.kind.value for n in state.nodes.values()))

        return WorkflowObservabilitySummary(
            workflow_id=workflow_id,
            selected_models=selected_models,
            routing_reasons=routing_reasons,
            total_model_latency_ms=round(total_latency, 3),
            avg_model_latency_ms=avg_latency,
            token_consumption=TokenUsage(
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                cached_tokens=cached_tokens,
                total_tokens=prompt_tokens + completion_tokens,
            ),
            resource_use=ResourceUsage(
                cpu_ms=round(cpu_ms, 3),
                memory_mb=round(memory_mb, 3),
                gpu_mb=round(gpu_mb, 3),
                estimated_cost_usd=round(cost_usd, 6),
            ),
            agent_statuses=list(state.agents.values()),
            tool_activity=list(state.tool_activity),
            model_requests=list(state.model_requests),
            execution_failures=list(state.failures),
            approvals=list(state.approvals),
            final_verification_status=state.final_verification_status,
            nodes=list(state.nodes.values()),
            edges=list(state.edges),
            entity_counts=entity_counts,
            hidden_cot_redacted=True,
        )

    def get_attribution_breakdown(self, workflow_id: str) -> dict[str, Any]:
        """Return per-agent and per-model attribution of tokens, latency, cost, and activity."""
        state = self._require_state(workflow_id)
        by_agent: dict[str, dict[str, Any]] = {}
        by_model: dict[str, dict[str, Any]] = {}

        for agent_id, agent in state.agents.items():
            by_agent[agent_id] = {
                "role": agent.role,
                "is_subagent": agent.is_subagent,
                "parent_agent_id": agent.parent_agent_id,
                "status": agent.status.value,
                "model_requests": 0,
                "tool_calls": 0,
                "total_tokens": 0,
                "estimated_cost_usd": 0.0,
                "failures": 0,
            }

        for req in state.model_requests:
            aid = req.agent_id or "unassigned"
            entry = by_agent.setdefault(
                aid,
                {
                    "role": "unknown",
                    "is_subagent": False,
                    "parent_agent_id": req.parent_agent_id,
                    "status": "unknown",
                    "model_requests": 0,
                    "tool_calls": 0,
                    "total_tokens": 0,
                    "estimated_cost_usd": 0.0,
                    "failures": 0,
                },
            )
            entry["model_requests"] += 1
            entry["total_tokens"] += req.tokens.total_tokens
            entry["estimated_cost_usd"] = round(
                entry["estimated_cost_usd"] + req.resource_use.estimated_cost_usd, 6
            )

            mentry = by_model.setdefault(
                req.selected_model,
                {
                    "requests": 0,
                    "total_latency_ms": 0.0,
                    "total_tokens": 0,
                    "estimated_cost_usd": 0.0,
                    "failures": 0,
                },
            )
            mentry["requests"] += 1
            mentry["total_latency_ms"] = round(
                mentry["total_latency_ms"] + req.model_latency_ms, 3
            )
            mentry["total_tokens"] += req.tokens.total_tokens
            mentry["estimated_cost_usd"] = round(
                mentry["estimated_cost_usd"] + req.resource_use.estimated_cost_usd, 6
            )
            if not req.success:
                mentry["failures"] += 1

        for tool in state.tool_activity:
            aid = tool.agent_id or "unassigned"
            if aid in by_agent:
                by_agent[aid]["tool_calls"] += 1

        for fail in state.failures:
            aid = fail.agent_id or "unassigned"
            if aid in by_agent:
                by_agent[aid]["failures"] += 1

        return {
            "workflow_id": workflow_id,
            "by_agent": by_agent,
            "by_model": by_model,
        }

    def diagnose_failures(self, workflow_id: str) -> dict[str, Any]:
        """Return structured diagnostics for all execution failures in a workflow."""
        state = self._require_state(workflow_id)
        diagnostics: list[dict[str, Any]] = []
        for fail in state.failures:
            node = state.nodes.get(fail.node_id) if fail.node_id else None
            diagnostics.append(
                {
                    "failure_id": fail.failure_id,
                    "error_type": fail.error_type,
                    "message": fail.message,
                    "recoverable": fail.recoverable,
                    "root_cause_hint": fail.root_cause_hint,
                    "task_id": fail.task_id,
                    "agent_id": fail.agent_id,
                    "node_id": fail.node_id,
                    "node_kind": node.kind.value if node else None,
                    "node_name": node.name if node else None,
                }
            )
        return {
            "workflow_id": workflow_id,
            "failure_count": len(diagnostics),
            "has_unrecoverable_failures": any(not d["recoverable"] for d in diagnostics),
            "diagnostics": diagnostics,
        }

    def list_workflows(self) -> list[dict[str, Any]]:
        """List all tracked workflows with high-level status."""
        results: list[dict[str, Any]] = []
        for wf_id, state in self._workflows.items():
            results.append(
                {
                    "workflow_id": wf_id,
                    "node_count": len(state.nodes),
                    "edge_count": len(state.edges),
                    "agent_count": len(state.agents),
                    "model_request_count": len(state.model_requests),
                    "failure_count": len(state.failures),
                    "final_verification_status": state.final_verification_status.value,
                }
            )
        return results

    def persist_workflow(self, workflow_id: str) -> Path | None:
        """Persist a sanitized workflow trace to disk if persist_dir is configured."""
        if self._persist_dir is None:
            return None
        self._persist_dir.mkdir(parents=True, exist_ok=True)
        summary = self.get_workflow_trace(workflow_id)
        out_path = self._persist_dir / f"{workflow_id}.json"
        out_path.write_text(
            json.dumps(summary.model_dump(mode="json"), indent=2),
            encoding="utf-8",
        )
        return out_path
