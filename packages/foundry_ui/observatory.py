"""UI-19 — Observatory: Execution & Agent Operations Engine + Stitch-ready HTML Renderer.

Builds the operational control room for actual ENVIOR activity on top of the
existing P6-06 AgentObservatoryService (packages/foundry_ui/agent_observatory.py)
and reuses all 8 L3-verified ENVIOR capabilities without rebuilding telemetry
storage or secret redaction.
"""

from __future__ import annotations

import html
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from packages.common_models.observatory import (
    InterventionAuditEntry,
    InterventionCategory,
    InterventionQueueItem,
    ModelToolRoutingSummary,
    ObservatoryExperienceMode,
    ObservatoryMetrics,
    ObservatoryTab,
    ObservatoryWorkspaceState,
    TraceRecord,
    WorkflowGraphEdge,
    WorkflowRunStatus,
    WorkflowRunSummary,
    WorkflowTaskNode,
    WorkflowTaskStatus,
    WorkflowViewMode,
)
from packages.foundry_ui.agent_observatory import (
    L3_VERIFIED_CAPABILITIES as BASE_L3_CAPABILITIES,
)
from packages.foundry_ui.agent_observatory import (
    AgentAssignment,
    AgentObservatoryService,
    ApprovalState,
    AssignmentStatus,
    BudgetConsumption,
    HumanApprovalRequest,
    ObservatoryControlError,
    RetryFailureState,
    redact_sensitive_payload,
    redact_sensitive_text,
)

# Reuse the canonical 8 L3-verified ENVIOR capabilities directly.
L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = dict(BASE_L3_CAPABILITIES)


class ObservatoryNotFoundError(KeyError):
    """Raised when a workflow, task, or intervention item does not exist."""


@dataclass
class _WorkflowMeta:
    workflow_id: str
    project_id: str | None = None
    title: str = ""
    current_stage: str = "execution"
    correlation_id: str = field(default_factory=lambda: f"corr-{uuid4().hex[:12]}")


@dataclass
class _TaskMeta:
    project_id: str | None = None
    stage: str = "execution"
    correlation_id: str = ""
    blockers: list[str] = field(default_factory=list)
    input_refs: list[str] = field(default_factory=list)
    output_refs: list[str] = field(default_factory=list)


@dataclass
class _RoutingPolicyMeta:
    provider: str = "local"
    model_name: str = ""
    routing_policy: str = "policy_enforced"
    reason_category: str = "task_execution"
    budget_limit_usd: float | None = None
    cache_hits: int = 0
    fallbacks: int = 0


_ASSIGNMENT_TO_TASK_STATUS: dict[AssignmentStatus, WorkflowTaskStatus] = {
    AssignmentStatus.ACTIVE: WorkflowTaskStatus.RUNNING,
    AssignmentStatus.PAUSED: WorkflowTaskStatus.PAUSED,
    AssignmentStatus.RETRYING: WorkflowTaskStatus.RETRYING,
    AssignmentStatus.COMPLETED: WorkflowTaskStatus.COMPLETED,
    AssignmentStatus.FAILED: WorkflowTaskStatus.FAILED,
    AssignmentStatus.BLOCKED: WorkflowTaskStatus.BLOCKED,
    AssignmentStatus.CANCELLED: WorkflowTaskStatus.CANCELLED,
}


def _infer_provider(model_name: str) -> str:
    lowered = model_name.lower()
    if "gemini" in lowered:
        return "google"
    if "qwen" in lowered or "llama" in lowered or "ollama" in lowered or "mistral" in lowered:
        return "ollama-local"
    if "claude" in lowered:
        return "anthropic"
    if "gpt" in lowered or "o1" in lowered or "o3" in lowered:
        return "openai"
    return "local"


def _compute_topological_layers(nodes: list[WorkflowTaskNode]) -> dict[str, int]:
    """Compute deterministic topological depth for workflow dependency graph layout."""
    by_id = {n.task_id: n for n in nodes}
    memo: dict[str, int] = {}

    def depth(task_id: str, visiting: set[str]) -> int:
        if task_id in memo:
            return memo[task_id]
        if task_id in visiting:
            return 0
        node = by_id.get(task_id)
        if node is None or not node.dependencies:
            memo[task_id] = 0
            return 0
        visiting.add(task_id)
        parent_depths = [
            depth(dep, visiting) for dep in node.dependencies if dep in by_id
        ]
        visiting.remove(task_id)
        layer = (max(parent_depths) + 1) if parent_depths else 0
        memo[task_id] = layer
        return layer

    for node in nodes:
        depth(node.task_id, set())
    return memo


class ObservatoryEngine:
    """Operational control room unifying live activity, workflows, routing, and interventions."""

    def __init__(self, base_service: AgentObservatoryService | None = None) -> None:
        self._base = base_service or AgentObservatoryService()
        self._workflows: dict[str, _WorkflowMeta] = {}
        self._task_meta: dict[str, _TaskMeta] = {}
        self._routing_policies: dict[str, _RoutingPolicyMeta] = {}
        self._interventions: dict[str, InterventionQueueItem] = {}

    @property
    def base_service(self) -> AgentObservatoryService:
        """Expose the reused AgentObservatoryService."""
        return self._base

    def register_workflow(
        self,
        *,
        workflow_id: str,
        title: str,
        project_id: str | None = None,
        current_stage: str = "execution",
        correlation_id: str | None = None,
    ) -> _WorkflowMeta:
        """Register or update workflow-level project, stage, and correlation metadata."""
        clean_title, _ = redact_sensitive_text(title)
        clean_stage, _ = redact_sensitive_text(current_stage)
        existing = self._workflows.get(workflow_id)
        corr = correlation_id or (
            existing.correlation_id if existing else f"corr-{uuid4().hex[:12]}"
        )
        meta = _WorkflowMeta(
            workflow_id=workflow_id,
            project_id=project_id if project_id is not None else (existing.project_id if existing else None),
            title=clean_title,
            current_stage=clean_stage,
            correlation_id=corr,
        )
        self._workflows[workflow_id] = meta
        return meta

    def record_task(
        self,
        *,
        assignment_id: str,
        agent_id: str,
        role: str,
        task_title: str,
        workflow_id: str,
        project_id: str | None = None,
        stage: str = "execution",
        current_task: str = "",
        dependencies: list[str] | None = None,
        blockers: list[str] | None = None,
        model_used: str | None = None,
        tools_used: list[str] | None = None,
        status: AssignmentStatus = AssignmentStatus.ACTIVE,
        input_refs: list[str] | None = None,
        output_refs: list[str] | None = None,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cost_usd: float = 0.0,
        elapsed_seconds: float = 0.0,
        time_budget_seconds: float | None = None,
        cost_budget_usd: float | None = None,
        max_retries: int = 3,
        supports_pause: bool = True,
        supports_cancel: bool = True,
        correlation_id: str | None = None,
    ) -> WorkflowTaskNode:
        """Record a real workflow task into the reused AgentObservatoryService + metadata."""
        wf_meta = self._workflows.get(workflow_id)
        if wf_meta is None:
            wf_meta = self.register_workflow(
                workflow_id=workflow_id,
                title=f"Workflow {workflow_id}",
                project_id=project_id,
                current_stage=stage,
                correlation_id=correlation_id,
            )
        elif project_id and not wf_meta.project_id:
            wf_meta.project_id = project_id

        clean_blockers, _ = redact_sensitive_payload(list(blockers or []))
        clean_inputs, _ = redact_sensitive_payload(list(input_refs or []))
        clean_outputs, _ = redact_sensitive_payload(list(output_refs or []))
        clean_stage, _ = redact_sensitive_text(stage)

        assignment = AgentAssignment(
            assignment_id=assignment_id,
            agent_id=agent_id,
            role=role,
            task_title=task_title,
            workflow_id=workflow_id,
            current_task=current_task or task_title,
            dependencies=list(dependencies or []),
            model_used=model_used,
            tools_used=list(tools_used or []),
            status=status,
            budget=BudgetConsumption(
                elapsed_seconds=elapsed_seconds,
                time_budget_seconds=time_budget_seconds,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cost_usd=cost_usd,
                cost_budget_usd=cost_budget_usd,
            ),
            retry_state=RetryFailureState(max_retries=max_retries),
            supports_pause=supports_pause,
            supports_cancel=supports_cancel,
        )
        stored = self._base.record_assignment(assignment)
        self._task_meta[assignment_id] = _TaskMeta(
            project_id=project_id or wf_meta.project_id,
            stage=clean_stage,
            correlation_id=correlation_id or wf_meta.correlation_id,
            blockers=clean_blockers,
            input_refs=clean_inputs,
            output_refs=clean_outputs,
        )
        return self._to_task_node(stored)

    def register_routing_policy(
        self,
        *,
        model_name: str,
        provider: str | None = None,
        routing_policy: str = "policy_enforced",
        reason_category: str = "task_execution",
        budget_limit_usd: float | None = None,
        cache_hits: int = 0,
        fallbacks: int = 0,
    ) -> ModelToolRoutingSummary:
        """Register or update model routing metadata and budget threshold (secrets redacted)."""
        clean_model, _ = redact_sensitive_text(model_name)
        clean_policy, _ = redact_sensitive_text(routing_policy)
        clean_reason, _ = redact_sensitive_text(reason_category)
        clean_provider, _ = redact_sensitive_text(provider or _infer_provider(clean_model))

        self._routing_policies[clean_model] = _RoutingPolicyMeta(
            provider=clean_provider,
            model_name=clean_model,
            routing_policy=clean_policy,
            reason_category=clean_reason,
            budget_limit_usd=budget_limit_usd,
            cache_hits=max(0, cache_hits),
            fallbacks=max(0, fallbacks),
        )
        for item in self._build_routing_summaries(self._base.get_snapshot().assignments):
            if item.model_name == clean_model:
                return item
        return ModelToolRoutingSummary(
            provider=clean_provider,
            model_name=clean_model,
            routing_policy=clean_policy,
            reason_category=clean_reason,
            budget_limit_usd=budget_limit_usd,
            cache_hits=max(0, cache_hits),
            fallbacks=max(0, fallbacks),
            redaction_active=True,
        )

    def create_intervention(
        self,
        *,
        intervention_id: str,
        assignment_id: str,
        title: str,
        category: InterventionCategory = InterventionCategory.ARCHITECTURE_APPROVAL,
        impact: str = "",
        reason: str = "",
        evidence_refs: list[str] | None = None,
        options: list[str] | None = None,
        consequences: str = "",
        requester: str = "agent",
        expires_at: datetime | None = None,
    ) -> InterventionQueueItem:
        """Create a human intervention item linked to an existing assignment approval gate."""
        assignment = self._base.get_assignment(assignment_id)
        if assignment is None:
            raise ObservatoryNotFoundError(f"Assignment '{assignment_id}' not found.")

        clean_title, r1 = redact_sensitive_text(title)
        clean_impact, r2 = redact_sensitive_text(impact)
        clean_reason, r3 = redact_sensitive_text(reason)
        clean_conseq, r4 = redact_sensitive_text(consequences)
        clean_evidence, r5 = redact_sensitive_payload(list(evidence_refs or []))
        clean_options, r6 = redact_sensitive_payload(list(options or ["approve", "reject"]))
        redacted = any((r1, r2, r3, r4, r5, r6))

        self._base.request_approval(
            assignment_id,
            HumanApprovalRequest(
                request_id=intervention_id,
                assignment_id=assignment_id,
                title=clean_title,
                action_summary=clean_impact,
                reason=clean_reason,
                requested_by=requester,
            ),
        )
        tmeta = self._task_meta.get(assignment_id)
        item = InterventionQueueItem(
            intervention_id=intervention_id,
            assignment_id=assignment_id,
            workflow_id=assignment.workflow_id,
            project_id=tmeta.project_id if tmeta else None,
            category=category,
            title=clean_title,
            impact=clean_impact,
            reason=clean_reason,
            evidence_refs=clean_evidence,
            options=clean_options,
            consequences=clean_conseq,
            requester=requester,
            state=ApprovalState.PENDING.value,
            expires_at=expires_at,
            redaction_applied=redacted,
            audit_trail=[
                InterventionAuditEntry(
                    actor=requester,
                    action="requested",
                    note=clean_reason or clean_title,
                )
            ],
        )
        self._interventions[intervention_id] = item
        return item

    def resolve_intervention(
        self,
        intervention_id: str,
        *,
        approved: bool,
        resolved_by: str,
        resolution_note: str = "",
    ) -> InterventionQueueItem:
        """Resolve an intervention item and persist the decision in the audit trail."""
        item = self._interventions.get(intervention_id)
        if item is None:
            raise ObservatoryNotFoundError(f"Intervention '{intervention_id}' not found.")

        clean_note, was_redacted = redact_sensitive_text(resolution_note)
        self._base.resolve_approval_request(
            item.assignment_id,
            intervention_id,
            approved=approved,
            resolved_by=resolved_by,
            resolution_note=clean_note,
        )
        now = datetime.now(UTC)
        new_state = ApprovalState.APPROVED.value if approved else ApprovalState.REJECTED.value
        updated = item.model_copy(
            update={
                "state": new_state,
                "resolved_by": resolved_by,
                "resolution_note": clean_note,
                "resolved_at": now,
                "redaction_applied": item.redaction_applied or was_redacted,
                "audit_trail": [
                    *item.audit_trail,
                    InterventionAuditEntry(
                        actor=resolved_by,
                        action="approved" if approved else "rejected",
                        note=clean_note,
                        timestamp=now,
                    ),
                ],
            }
        )
        self._interventions[intervention_id] = updated
        return updated

    def control_workflow(
        self,
        workflow_id: str,
        *,
        action: str,
        actor: str = "operator",
        reason: str = "",
    ) -> WorkflowRunSummary:
        """Pause, resume, or cancel tasks in a workflow strictly where supported."""
        if action not in {"pause", "resume", "cancel"}:
            raise ObservatoryControlError(f"Unsupported control action '{action}'.")

        snapshot = self._base.get_snapshot(workflow_id=workflow_id)
        if not snapshot.assignments:
            raise ObservatoryNotFoundError(f"Workflow '{workflow_id}' not found.")

        actionable = [
            a
            for a in snapshot.assignments
            if a.status not in {AssignmentStatus.COMPLETED, AssignmentStatus.CANCELLED}
        ]
        if not actionable:
            raise ObservatoryControlError(
                f"Workflow '{workflow_id}' has no active or paused tasks to {action}."
            )

        changed = 0
        last_error: ObservatoryControlError | None = None
        for assignment in actionable:
            try:
                if action == "pause":
                    self._base.pause_assignment(
                        assignment.assignment_id, actor=actor, reason=reason
                    )
                    changed += 1
                elif action == "resume":
                    if assignment.status == AssignmentStatus.PAUSED:
                        self._base.resume_assignment(
                            assignment.assignment_id, actor=actor, reason=reason
                        )
                        changed += 1
                elif action == "cancel":
                    self._base.cancel_assignment(
                        assignment.assignment_id, actor=actor, reason=reason
                    )
                    changed += 1
            except ObservatoryControlError as exc:
                last_error = exc

        if changed == 0 and last_error is not None:
            raise last_error
        if changed == 0:
            raise ObservatoryControlError(
                f"No tasks in workflow '{workflow_id}' were eligible for '{action}'."
            )

        return self.get_workflow(workflow_id)

    def get_workflow(self, workflow_id: str) -> WorkflowRunSummary:
        """Return a single workflow run with dependency graph and tabular nodes."""
        snapshot = self._base.get_snapshot(workflow_id=workflow_id)
        if not snapshot.assignments and workflow_id not in self._workflows:
            raise ObservatoryNotFoundError(f"Workflow '{workflow_id}' not found.")
        return self._build_workflow_summary(workflow_id, snapshot.assignments)

    def get_workspace_state(
        self,
        *,
        tab: ObservatoryTab = ObservatoryTab.LIVE_ACTIVITY,
        mode: ObservatoryExperienceMode = ObservatoryExperienceMode.BUILDER,
        workflow_view: WorkflowViewMode = WorkflowViewMode.GRAPH,
        project_id: str | None = None,
        workflow_id: str | None = None,
        status_filter: WorkflowTaskStatus | None = None,
    ) -> ObservatoryWorkspaceState:
        """Assemble the full truthful Observatory state preserving project context."""
        snapshot = self._base.get_snapshot(workflow_id=workflow_id)
        assignments = snapshot.assignments

        if project_id:
            assignments = [
                a
                for a in assignments
                if self._project_id_for_assignment(a) == project_id
            ]

        all_nodes = [self._to_task_node(a) for a in assignments]
        if status_filter is not None:
            live_nodes = [n for n in all_nodes if n.status == status_filter]
        else:
            live_nodes = list(all_nodes)

        # Group assignments by workflow_id
        wf_groups: dict[str, list[AgentAssignment]] = {}
        for a in assignments:
            wf_id = a.workflow_id or "unassigned-workflow"
            wf_groups.setdefault(wf_id, []).append(a)
        for wf_id, wf_meta in self._workflows.items():
            if workflow_id and wf_id != workflow_id:
                continue
            if project_id and wf_meta.project_id != project_id:
                continue
            wf_groups.setdefault(wf_id, [])

        workflows = [
            self._build_workflow_summary(wf_id, wf_assignments)
            for wf_id, wf_assignments in wf_groups.items()
        ]

        routing_summaries = self._build_routing_summaries(assignments)
        interventions = self._collect_interventions(
            assignments=assignments, project_id=project_id, workflow_id=workflow_id
        )
        traces = self._build_traces(
            workflow_id=workflow_id, project_id=project_id, limit=100
        )

        project_ids = {
            pid
            for pid in (
                *(n.project_id for n in all_nodes),
                *(w.project_id for w in workflows),
            )
            if pid
        }
        active_wf_statuses = {
            WorkflowRunStatus.QUEUED,
            WorkflowRunStatus.RUNNING,
            WorkflowRunStatus.PAUSED,
            WorkflowRunStatus.WAITING,
        }
        metrics = ObservatoryMetrics(
            active_projects=len(project_ids),
            active_workflows=sum(1 for w in workflows if w.status in active_wf_statuses),
            total_workflows=len(workflows),
            running_tasks=sum(
                1
                for n in all_nodes
                if n.status in {WorkflowTaskStatus.RUNNING, WorkflowTaskStatus.RETRYING}
            ),
            paused_tasks=sum(1 for n in all_nodes if n.status == WorkflowTaskStatus.PAUSED),
            waiting_approvals=sum(1 for i in interventions if i.state == ApprovalState.PENDING.value),
            failed_tasks=sum(1 for n in all_nodes if n.status == WorkflowTaskStatus.FAILED),
            completed_tasks=sum(1 for n in all_nodes if n.status == WorkflowTaskStatus.COMPLETED),
            total_tokens=sum(n.input_tokens + n.output_tokens for n in all_nodes),
            total_cost_usd=round(sum(n.cost_usd for n in all_nodes), 6),
            total_elapsed_seconds=round(sum(n.elapsed_seconds for n in all_nodes), 3),
            redaction_active=True,
        )

        return ObservatoryWorkspaceState(
            active_tab=tab,
            experience_mode=mode,
            workflow_view_mode=workflow_view,
            active_project_id=project_id,
            active_workflow_id=workflow_id or (workflows[0].workflow_id if workflows else None),
            telemetry_source="real_workflow_telemetry",
            simulated_telemetry=False,
            metrics=metrics,
            live_activity=live_nodes,
            workflows=workflows,
            routing_summaries=routing_summaries,
            interventions=interventions,
            recent_traces=traces,
            l3_capabilities_reused=L3_VERIFIED_CAPABILITIES,
            metadata={
                "supports_graph_and_table_views": True,
                "private_chain_of_thought_exposed": False,
                "secret_redaction_enforced": True,
            },
        )

    def _project_id_for_assignment(self, assignment: AgentAssignment) -> str | None:
        tmeta = self._task_meta.get(assignment.assignment_id)
        if tmeta and tmeta.project_id:
            return tmeta.project_id
        if assignment.workflow_id and assignment.workflow_id in self._workflows:
            return self._workflows[assignment.workflow_id].project_id
        return None

    def _to_task_node(self, assignment: AgentAssignment) -> WorkflowTaskNode:
        wf_id = assignment.workflow_id or "unassigned-workflow"
        wf_meta = self._workflows.get(wf_id)
        tmeta = self._task_meta.get(assignment.assignment_id)
        corr = (
            (tmeta.correlation_id if tmeta and tmeta.correlation_id else None)
            or (wf_meta.correlation_id if wf_meta else f"corr-{assignment.assignment_id}")
        )
        artifact_links = [
            e.uri or e.artifact_id for e in assignment.evidence
        ]
        return WorkflowTaskNode(
            task_id=assignment.assignment_id,
            assignment_id=assignment.assignment_id,
            workflow_id=wf_id,
            project_id=self._project_id_for_assignment(assignment),
            stage=tmeta.stage if tmeta else (wf_meta.current_stage if wf_meta else "execution"),
            title=assignment.current_task or assignment.task_title,
            agent_id=assignment.agent_id,
            agent_role=assignment.role,
            status=_ASSIGNMENT_TO_TASK_STATUS.get(assignment.status, WorkflowTaskStatus.PENDING),
            dependencies=list(assignment.dependencies),
            blockers=list(tmeta.blockers) if tmeta else [],
            model_used=assignment.model_used,
            tools_used=list(assignment.tools_used),
            correlation_id=corr,
            input_refs=list(tmeta.input_refs) if tmeta else [],
            output_refs=list(tmeta.output_refs) if tmeta else list(assignment.outputs),
            artifact_links=artifact_links,
            input_tokens=assignment.budget.input_tokens,
            output_tokens=assignment.budget.output_tokens,
            cost_usd=assignment.budget.cost_usd,
            elapsed_seconds=assignment.budget.elapsed_seconds,
            retry_count=max(0, assignment.retry_state.attempt - 1),
            max_retries=assignment.retry_state.max_retries,
            last_error=assignment.retry_state.last_error,
            supports_pause=assignment.supports_pause,
            supports_cancel=assignment.supports_cancel,
            approval_required=assignment.approval_state == ApprovalState.PENDING,
            approval_state=assignment.approval_state.value,
            started_at=assignment.started_at,
            updated_at=assignment.updated_at,
        )

    def _build_workflow_summary(
        self, workflow_id: str, assignments: list[AgentAssignment]
    ) -> WorkflowRunSummary:
        wf_meta = self._workflows.get(workflow_id)
        nodes = [self._to_task_node(a) for a in assignments]
        layers = _compute_topological_layers(nodes)
        for node in nodes:
            node.layer = layers.get(node.task_id, 0)
        nodes.sort(key=lambda n: (n.layer, n.started_at, n.task_id))

        node_ids = {n.task_id for n in nodes}
        edges: list[WorkflowGraphEdge] = []
        for node in nodes:
            for dep in node.dependencies:
                if dep in node_ids:
                    edges.append(
                        WorkflowGraphEdge(
                            source_task_id=dep,
                            target_task_id=node.task_id,
                            relation="depends_on",
                        )
                    )
            if node.retry_count > 0:
                edges.append(
                    WorkflowGraphEdge(
                        source_task_id=node.task_id,
                        target_task_id=node.task_id,
                        relation="retry_branch",
                    )
                )

        active_path = [
            n.task_id
            for n in nodes
            if n.status
            in {
                WorkflowTaskStatus.COMPLETED,
                WorkflowTaskStatus.RUNNING,
                WorkflowTaskStatus.RETRYING,
                WorkflowTaskStatus.PAUSED,
            }
        ]

        statuses = {n.status for n in nodes}
        pending_approvals = sum(1 for n in nodes if n.approval_required)
        if not nodes:
            wf_status = WorkflowRunStatus.QUEUED
        elif WorkflowTaskStatus.FAILED in statuses:
            wf_status = WorkflowRunStatus.FAILED
        elif pending_approvals > 0:
            wf_status = WorkflowRunStatus.WAITING
        elif WorkflowTaskStatus.RUNNING in statuses or WorkflowTaskStatus.RETRYING in statuses:
            wf_status = WorkflowRunStatus.RUNNING
        elif WorkflowTaskStatus.PAUSED in statuses:
            wf_status = WorkflowRunStatus.PAUSED
        elif statuses == {WorkflowTaskStatus.COMPLETED}:
            wf_status = WorkflowRunStatus.COMPLETED
        elif statuses == {WorkflowTaskStatus.CANCELLED}:
            wf_status = WorkflowRunStatus.CANCELLED
        else:
            wf_status = WorkflowRunStatus.QUEUED

        current_stage = wf_meta.current_stage if wf_meta else "execution"
        for n in nodes:
            if n.status in {WorkflowTaskStatus.RUNNING, WorkflowTaskStatus.RETRYING, WorkflowTaskStatus.BLOCKED}:
                current_stage = n.stage
                break

        return WorkflowRunSummary(
            workflow_id=workflow_id,
            project_id=(wf_meta.project_id if wf_meta else None)
            or (nodes[0].project_id if nodes else None),
            title=wf_meta.title if wf_meta and wf_meta.title else f"Workflow {workflow_id}",
            current_stage=current_stage,
            status=wf_status,
            correlation_id=wf_meta.correlation_id if wf_meta else f"corr-{workflow_id}",
            active_execution_path=active_path,
            nodes=nodes,
            edges=edges,
            total_tasks=len(nodes),
            completed_tasks=sum(1 for n in nodes if n.status == WorkflowTaskStatus.COMPLETED),
            active_tasks=sum(
                1
                for n in nodes
                if n.status in {WorkflowTaskStatus.RUNNING, WorkflowTaskStatus.RETRYING}
            ),
            blocked_tasks=sum(1 for n in nodes if n.status == WorkflowTaskStatus.BLOCKED),
            failed_tasks=sum(1 for n in nodes if n.status == WorkflowTaskStatus.FAILED),
            pending_approvals=pending_approvals,
            total_tokens=sum(n.input_tokens + n.output_tokens for n in nodes),
            total_cost_usd=round(sum(n.cost_usd for n in nodes), 6),
            total_elapsed_seconds=round(sum(n.elapsed_seconds for n in nodes), 3),
            supports_pause=any(n.supports_pause for n in nodes),
            supports_cancel=any(n.supports_cancel for n in nodes),
            simulated_telemetry=False,
        )

    def _build_routing_summaries(
        self, assignments: list[AgentAssignment]
    ) -> list[ModelToolRoutingSummary]:
        grouped: dict[str, dict[str, Any]] = {}

        for model_name, policy in self._routing_policies.items():
            grouped[model_name] = {
                "provider": policy.provider,
                "routing_policy": policy.routing_policy,
                "reason_category": policy.reason_category,
                "invocations": 0,
                "failures": 0,
                "fallbacks": policy.fallbacks,
                "input_tokens": 0,
                "output_tokens": 0,
                "total_cost_usd": 0.0,
                "durations_ms": [],
                "cache_hits": policy.cache_hits,
                "budget_limit_usd": policy.budget_limit_usd,
                "tools": set(),
            }

        for a in assignments:
            model_name = a.model_used or "unreported"
            entry = grouped.setdefault(
                model_name,
                {
                    "provider": _infer_provider(model_name),
                    "routing_policy": "policy_enforced",
                    "reason_category": "task_execution",
                    "invocations": 0,
                    "failures": 0,
                    "fallbacks": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "total_cost_usd": 0.0,
                    "durations_ms": [],
                    "cache_hits": 0,
                    "budget_limit_usd": a.budget.cost_budget_usd,
                    "tools": set(),
                },
            )
            entry["invocations"] += max(1, len(a.tool_calls))
            entry["failures"] += len(a.errors) + (1 if a.status == AssignmentStatus.FAILED else 0)
            entry["input_tokens"] += a.budget.input_tokens
            entry["output_tokens"] += a.budget.output_tokens
            entry["total_cost_usd"] += a.budget.cost_usd
            if a.budget.cost_budget_usd is not None and entry["budget_limit_usd"] is None:
                entry["budget_limit_usd"] = a.budget.cost_budget_usd
            for tc in a.tool_calls:
                entry["tools"].add(tc.tool_name)
                if tc.duration_ms > 0:
                    entry["durations_ms"].append(tc.duration_ms)
            for tool in a.tools_used:
                entry["tools"].add(tool)

        summaries: list[ModelToolRoutingSummary] = []
        for model_name, entry in sorted(grouped.items()):
            durations = entry["durations_ms"]
            avg_ms = round(sum(durations) / len(durations), 2) if durations else 0.0
            total_cost = round(float(entry["total_cost_usd"]), 6)
            limit = entry["budget_limit_usd"]
            budget_alert = bool(limit is not None and total_cost >= limit)
            summaries.append(
                ModelToolRoutingSummary(
                    provider=entry["provider"],
                    model_name=model_name,
                    routing_policy=entry["routing_policy"],
                    reason_category=entry["reason_category"],
                    invocations=entry["invocations"],
                    failures=entry["failures"],
                    fallbacks=entry["fallbacks"],
                    input_tokens=entry["input_tokens"],
                    output_tokens=entry["output_tokens"],
                    total_cost_usd=total_cost,
                    avg_latency_ms=avg_ms,
                    cache_hits=entry["cache_hits"],
                    budget_limit_usd=limit,
                    budget_alert=budget_alert,
                    redaction_active=True,
                    tools_attributed=sorted(entry["tools"]),
                )
            )
        return summaries

    def _collect_interventions(
        self,
        *,
        assignments: list[AgentAssignment],
        project_id: str | None = None,
        workflow_id: str | None = None,
    ) -> list[InterventionQueueItem]:
        items: dict[str, InterventionQueueItem] = {}
        for iid, item in self._interventions.items():
            if project_id and item.project_id != project_id:
                continue
            if workflow_id and item.workflow_id != workflow_id:
                continue
            items[iid] = item

        # Also surface any direct AgentObservatoryService approval requests.
        for a in assignments:
            for req in a.approval_requests:
                if req.request_id in items:
                    continue
                items[req.request_id] = InterventionQueueItem(
                    intervention_id=req.request_id,
                    assignment_id=req.assignment_id,
                    workflow_id=a.workflow_id,
                    project_id=self._project_id_for_assignment(a),
                    category=InterventionCategory.ARCHITECTURE_APPROVAL,
                    title=req.title,
                    impact=req.action_summary,
                    reason=req.reason,
                    requester=req.requested_by,
                    state=req.state.value,
                    resolved_by=req.resolved_by,
                    resolution_note=req.resolution_note,
                    redaction_applied=req.redaction_applied,
                    requested_at=req.requested_at,
                    resolved_at=req.resolved_at,
                )

        return sorted(items.values(), key=lambda x: x.requested_at, reverse=True)

    def _build_traces(
        self,
        *,
        workflow_id: str | None = None,
        project_id: str | None = None,
        limit: int = 100,
    ) -> list[TraceRecord]:
        events = self._base.get_timeline(workflow_id=workflow_id, limit=limit)
        traces: list[TraceRecord] = []
        for evt in events:
            tmeta = self._task_meta.get(evt.assignment_id)
            wf_meta = self._workflows.get(evt.workflow_id or "")
            evt_project_id = (
                (tmeta.project_id if tmeta else None)
                or (wf_meta.project_id if wf_meta else None)
            )
            if project_id and evt_project_id != project_id:
                continue
            corr = (
                (tmeta.correlation_id if tmeta and tmeta.correlation_id else None)
                or (wf_meta.correlation_id if wf_meta else f"corr-{evt.assignment_id}")
            )
            traces.append(
                TraceRecord(
                    event_id=evt.event_id,
                    sequence=evt.sequence,
                    correlation_id=corr,
                    workflow_id=evt.workflow_id,
                    project_id=evt_project_id,
                    assignment_id=evt.assignment_id,
                    agent_id=evt.agent_id,
                    event_type=evt.event_type.value,
                    summary=evt.summary,
                    why_acted=evt.why_acted,
                    tool_name=evt.tool_name,
                    model_used=evt.model_used,
                    duration_ms=evt.duration_ms,
                    cost_usd=evt.cost_usd,
                    redaction_applied=evt.redaction_applied,
                    timestamp=evt.timestamp,
                )
            )
        return traces


def _esc(value: Any) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def render_observatory_html(state: ObservatoryWorkspaceState) -> str:
    """Render the Stitch-ready dark-first UI-19 Observatory HTML workspace."""
    e = _esc
    tabs = [
        (ObservatoryTab.LIVE_ACTIVITY, "Live Activity"),
        (ObservatoryTab.WORKFLOWS, "Workflows"),
        (ObservatoryTab.AGENTS, "Agents"),
        (ObservatoryTab.ROUTING_COSTS, "Model & Tool Routing"),
        (ObservatoryTab.INTERVENTIONS, "Intervention Queue"),
        (ObservatoryTab.TRACES, "Execution Traces"),
    ]
    tab_html = "".join(
        f'<span class="tab {"active" if state.active_tab == t else ""}">{e(label)}</span>'
        for t, label in tabs
    )

    project_pill = (
        f'<span class="pill sky mono">project: {e(state.active_project_id)}</span>'
        if state.active_project_id
        else '<span class="pill mono">scope: all projects</span>'
    )

    if state.live_activity:
        live_rows = "".join(
            f"""<div class="row">
              <div class="row-head">
                <strong>{e(n.title)}</strong>
                <span class="pill {e(n.status.value)}">{e(n.status.value)}</span>
              </div>
              <div class="muted mono">
                agent: {e(n.agent_id)} ({e(n.agent_role)}) | stage: {e(n.stage)} | model: {e(n.model_used or "unreported")} | corr: {e(n.correlation_id)}
              </div>
              <div class="muted mono">
                tokens: {n.input_tokens + n.output_tokens} | cost: ${n.cost_usd:.4f} | elapsed: {n.elapsed_seconds:.1f}s | retries: {n.retry_count}/{n.max_retries}
              </div>
            </div>"""
            for n in state.live_activity
        )
    else:
        live_rows = '<div class="empty">No real workflow telemetry recorded yet.</div>'

    if state.workflows:
        wf_blocks = []
        for wf in state.workflows:
            if state.workflow_view_mode == WorkflowViewMode.TABLE:
                rows_html = "".join(
                    f"<tr><td class='mono'>{e(n.task_id)}</td><td>{e(n.title)}</td>"
                    f"<td><span class='pill {e(n.status.value)}'>{e(n.status.value)}</span></td>"
                    f"<td class='mono'>{e(', '.join(n.dependencies) or 'none')}</td>"
                    f"<td class='mono'>{e(n.model_used or 'unreported')}</td></tr>"
                    for n in wf.nodes
                )
                body_html = (
                    "<table class='wf-table'><thead><tr>"
                    "<th>Task</th><th>Title</th><th>Status</th><th>Dependencies</th><th>Model</th>"
                    f"</tr></thead><tbody>{rows_html}</tbody></table>"
                )
            else:
                node_cards = "".join(
                    f"<div class='graph-node'><span class='mono'>L{n.layer} · {e(n.task_id)}</span>"
                    f"<div>{e(n.title)}</div>"
                    f"<span class='pill {e(n.status.value)}'>{e(n.status.value)}</span></div>"
                    for n in wf.nodes
                )
                empty_wf_html = '<div class="empty">No tasks in workflow.</div>'
                body_html = f"<div class='graph-strip'>{node_cards or empty_wf_html}</div>"

            wf_blocks.append(
                f"""<div class="row">
                  <div class="row-head">
                    <strong>{e(wf.title)} <span class="muted mono">({e(wf.workflow_id)})</span></strong>
                    <span class="pill {e(wf.status.value)}">{e(wf.status.value)}</span>
                  </div>
                  <div class="muted mono">stage: {e(wf.current_stage)} | corr: {e(wf.correlation_id)} | path: {e(' -> '.join(wf.active_execution_path) or 'idle')}</div>
                  {body_html}
                </div>"""
            )
        workflows_html = "".join(wf_blocks)
    else:
        workflows_html = '<div class="empty">No active workflow runs recorded yet.</div>'

    if state.routing_summaries:
        routing_html = "".join(
            f"""<div class="row">
              <div class="row-head">
                <strong class="mono">{e(r.provider)} / {e(r.model_name)}</strong>
                <span class="pill {'failed' if r.budget_alert else 'completed'}">{'budget_alert' if r.budget_alert else e(r.routing_policy)}</span>
              </div>
              <div class="muted mono">
                calls: {r.invocations} | failures: {r.failures} | fallbacks: {r.fallbacks} | cost: ${r.total_cost_usd:.4f} | redacted: {str(r.redaction_active).lower()}
              </div>
            </div>"""
            for r in state.routing_summaries
        )
    else:
        routing_html = '<div class="empty">No model or tool routing telemetry measured yet.</div>'

    if state.interventions:
        interventions_html = "".join(
            f"""<div class="row">
              <div class="row-head">
                <strong>{e(i.title)}</strong>
                <span class="pill {e(i.state)}">{e(i.state)}</span>
              </div>
              <div class="muted">Category: {e(i.category.value)} | Impact: {e(i.impact or 'unspecified')} | Requester: {e(i.requester)}</div>
              <div class="muted mono">Options: {e(', '.join(i.options))}</div>
            </div>"""
            for i in state.interventions
        )
    else:
        interventions_html = '<div class="empty">No human interventions pending.</div>'

    m = state.metrics
    return f"""<!doctype html>
<html lang="en" data-theme="dark">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>ENVIOR — Observatory (Execution &amp; Agent Operations)</title>
  <style>
    :root {{
      --bg-canvas: #0b0c0e;
      --bg-surface: #14161a;
      --bg-elevated: #22262e;
      --border-subtle: #262a32;
      --border-strong: #363c48;
      --text-primary: #f1f3f5;
      --text-secondary: #a1a8b3;
      --text-muted: #6b7280;
      --accent: #315c4b;
      --accent-hover: #3d725d;
      --emerald: #10b981;
      --amber: #d97706;
      --rose: #f43f5e;
      --sky: #06b6d4;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: var(--bg-canvas);
      color: var(--text-primary);
      font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 14px;
      line-height: 1.5;
    }}
    .mono {{ font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; }}
    .topbar {{
      min-height: 58px;
      padding: 10px 24px;
      border-bottom: 1px solid var(--border-subtle);
      background: var(--bg-surface);
      display: flex;
      align-items: center;
      justify-content: space-between;
      flex-wrap: wrap;
      gap: 12px;
    }}
    .brand {{ font-size: 14px; font-weight: 700; letter-spacing: 0.04em; }}
    .tabbar {{
      display: flex; flex-wrap: wrap; gap: 8px;
      padding: 12px 24px; border-bottom: 1px solid var(--border-subtle);
      background: var(--bg-surface);
    }}
    .tab {{
      padding: 6px 12px; border-radius: 8px; font-size: 12.5px; font-weight: 600;
      background: var(--bg-elevated); color: var(--text-secondary);
      border: 1px solid var(--border-subtle);
    }}
    .tab.active {{ background: var(--accent); border-color: var(--accent); color: #ffffff; }}
    .container {{ max-width: 1280px; margin: 0 auto; padding: 24px; display: flex; flex-direction: column; gap: 18px; }}
    .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; }}
    .split-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 16px; }}
    .card {{
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: 12px;
      padding: 18px;
    }}
    .card h2 {{ margin: 0 0 12px; font-size: 15px; font-weight: 600; }}
    .kpi-label {{ font-size: 11px; text-transform: uppercase; letter-spacing: 0.06em; color: var(--text-secondary); }}
    .kpi-value {{ font-size: 22px; font-weight: 700; margin-top: 4px; }}
    .row {{
      background: var(--bg-elevated); border: 1px solid var(--border-subtle);
      border-radius: 8px; padding: 12px; margin-bottom: 10px;
    }}
    .row-head {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; }}
    .pill {{
      display: inline-flex; align-items: center; padding: 2px 10px; border-radius: 999px;
      font-size: 11px; font-weight: 600; background: var(--bg-surface); color: var(--text-secondary);
      border: 1px solid var(--border-subtle);
    }}
    .pill.running, .pill.active {{ color: var(--emerald); border-color: rgba(16,185,129,0.4); }}
    .pill.paused, .pill.retrying, .pill.waiting, .pill.blocked, .pill.pending {{ color: var(--amber); border-color: rgba(217,119,6,0.4); }}
    .pill.failed, .pill.cancelled, .pill.rejected {{ color: var(--rose); border-color: rgba(244,63,94,0.4); }}
    .pill.completed, .pill.approved, .pill.sky {{ color: var(--sky); border-color: rgba(6,182,212,0.4); }}
    .graph-strip {{ display: flex; flex-wrap: wrap; gap: 10px; margin-top: 10px; }}
    .graph-node {{
      background: var(--bg-surface); border: 1px solid var(--border-strong);
      border-radius: 8px; padding: 10px 12px; min-width: 170px;
    }}
    .wf-table {{ width: 100%; border-collapse: collapse; margin-top: 10px; font-size: 12.5px; }}
    .wf-table th, .wf-table td {{ text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--border-subtle); }}
    .muted {{ color: var(--text-secondary); font-size: 12px; margin-top: 4px; }}
    .empty {{ color: var(--text-muted); font-size: 13px; padding: 8px 0; }}
  </style>
</head>
<body>
  <header class="topbar">
    <div class="brand">ENVIOR · OBSERVATORY — EXECUTION &amp; AGENT OPERATIONS</div>
    <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
      {project_pill}
      <span class="pill mono">mode: {e(state.experience_mode.value)}</span>
      <span class="pill mono">view: {e(state.workflow_view_mode.value)}</span>
      <span class="pill running mono">{e(state.telemetry_source)} · redacted</span>
    </div>
  </header>
  <nav class="tabbar" aria-label="Observatory Views">{tab_html}</nav>
  <main class="container">
    <section class="kpi-grid" aria-label="Observatory Metrics">
      <div class="card"><div class="kpi-label">Active Workflows</div><div class="kpi-value mono">{m.active_workflows} / {m.total_workflows}</div></div>
      <div class="card"><div class="kpi-label">Running Tasks</div><div class="kpi-value mono">{m.running_tasks}</div></div>
      <div class="card"><div class="kpi-label">Waiting Approvals</div><div class="kpi-value mono">{m.waiting_approvals}</div></div>
      <div class="card"><div class="kpi-label">Failed Tasks</div><div class="kpi-value mono">{m.failed_tasks}</div></div>
      <div class="card"><div class="kpi-label">Total Tokens</div><div class="kpi-value mono">{m.total_tokens}</div></div>
      <div class="card"><div class="kpi-label">Total Cost</div><div class="kpi-value mono">${m.total_cost_usd:.4f}</div></div>
    </section>
    <section class="split-grid">
      <div class="card"><h2>Live Activity</h2>{live_rows}</div>
      <div class="card"><h2>Intervention Queue</h2>{interventions_html}</div>
    </section>
    <section class="card"><h2>Workflow Visualization ({e(state.workflow_view_mode.value)})</h2>{workflows_html}</section>
    <section class="card"><h2>Model &amp; Tool Routing</h2>{routing_html}</section>
  </main>
</body>
</html>
"""
