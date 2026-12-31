"""UI-20 — Agent/Task Detail & Intervention Queue service and Stitch-ready UI.

Reuses P6-06 Agent Observatory telemetry, redaction, and L3-verified capability
definitions from ``packages.foundry_ui.agent_observatory`` plus RBAC enforcement
from ``packages.common_models.rbac``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from html import escape
from typing import Any
from uuid import uuid4

from packages.common_models.agent_task_detail import (
    DEFAULT_CATEGORY_PERMISSION,
    ActionEvidenceItem,
    ActionEvidenceKind,
    AgentTaskDetailView,
    AgentTaskMetadata,
    InterventionAuditEntry,
    InterventionCategory,
    InterventionImpact,
    InterventionItem,
    InterventionOption,
    InterventionQueueSummary,
    InterventionStatus,
    ValidationResultRecord,
)
from packages.common_models.rbac import Permission, Role, has_permission
from packages.foundry_ui.agent_observatory import (
    L3_VERIFIED_CAPABILITIES,
    AgentObservatoryService,
    AssignmentStatus,
    redact_sensitive_payload,
    redact_sensitive_text,
)

__all__ = [
    "L3_VERIFIED_CAPABILITIES",
    "AgentTaskDetailService",
    "InterventionAuthorizationError",
    "InterventionExpiredError",
    "InterventionStateError",
    "render_agent_task_detail_html",
]


class InterventionAuthorizationError(PermissionError):
    """Raised when a caller's RBAC role lacks permission to resolve an intervention."""


class InterventionExpiredError(ValueError):
    """Raised when attempting to resolve an expired intervention."""


class InterventionStateError(ValueError):
    """Raised when an intervention state transition or option selection is invalid."""


_IMPACT_RANK: dict[InterventionImpact, int] = {
    InterventionImpact.CRITICAL: 0,
    InterventionImpact.HIGH: 1,
    InterventionImpact.MEDIUM: 2,
    InterventionImpact.LOW: 3,
}

_STATUS_RANK: dict[InterventionStatus, int] = {
    InterventionStatus.PENDING: 0,
    InterventionStatus.DEFERRED: 1,
    InterventionStatus.APPROVED: 2,
    InterventionStatus.REJECTED: 3,
    InterventionStatus.EXPIRED: 4,
    InterventionStatus.CANCELLED: 5,
}


class AgentTaskDetailService:
    """Service powering UI-20 Agent/Task Detail and the Intervention Queue."""

    def __init__(self, observatory: AgentObservatoryService) -> None:
        self._observatory = observatory
        self._metadata: dict[str, AgentTaskMetadata] = {}
        self._interventions: dict[str, InterventionItem] = {}

    @property
    def observatory(self) -> AgentObservatoryService:
        return self._observatory

    def _require_assignment(self, assignment_id: str) -> Any:
        assignment = self._observatory.get_assignment(assignment_id)
        if assignment is None:
            raise KeyError(f"Assignment '{assignment_id}' not found.")
        return assignment

    def enrich_task_metadata(
        self,
        assignment_id: str,
        *,
        agent_version: str | None = None,
        task_objective: str | None = None,
        accepted_inputs: dict[str, Any] | None = None,
        parent_workflow_id: str | None = None,
        ended_at: datetime | None = None,
    ) -> AgentTaskMetadata:
        """Attach or update Section 9.2 metadata on an existing assignment."""
        assignment = self._require_assignment(assignment_id)
        existing = self._metadata.get(assignment_id) or AgentTaskMetadata(
            assignment_id=assignment_id,
            task_objective=assignment.task_title,
            parent_workflow_id=assignment.workflow_id,
        )

        changed = existing.redaction_applied
        objective = existing.task_objective
        if task_objective is not None:
            objective, r_obj = redact_sensitive_text(task_objective)
            changed = changed or r_obj

        inputs = existing.accepted_inputs
        if accepted_inputs is not None:
            redacted_inputs, r_in = redact_sensitive_payload(accepted_inputs)
            inputs = redacted_inputs if isinstance(redacted_inputs, dict) else {}
            changed = changed or r_in

        updated = existing.model_copy(
            update={
                "agent_version": agent_version or existing.agent_version,
                "task_objective": objective,
                "accepted_inputs": inputs,
                "parent_workflow_id": (
                    parent_workflow_id
                    if parent_workflow_id is not None
                    else existing.parent_workflow_id or assignment.workflow_id
                ),
                "ended_at": ended_at if ended_at is not None else existing.ended_at,
                "redaction_applied": changed,
            }
        )
        self._metadata[assignment_id] = updated
        return updated

    def record_validation_result(
        self,
        assignment_id: str,
        record: ValidationResultRecord,
    ) -> AgentTaskMetadata:
        """Attach a structured validation result to an assignment (auto-redacted)."""
        assignment = self._require_assignment(assignment_id)
        meta = self._metadata.get(assignment_id) or AgentTaskMetadata(
            assignment_id=assignment_id,
            task_objective=assignment.task_title,
            parent_workflow_id=assignment.workflow_id,
        )
        summary, r_sum = redact_sensitive_text(record.summary)
        evidence_ref = record.evidence_ref
        r_ref = False
        if evidence_ref is not None:
            evidence_ref, r_ref = redact_sensitive_text(evidence_ref)

        sanitized = record.model_copy(
            update={
                "summary": summary,
                "evidence_ref": evidence_ref,
                "redaction_applied": record.redaction_applied or r_sum or r_ref,
            }
        )
        existing_checks = [c for c in meta.validation_results if c.check_id != sanitized.check_id]
        existing_checks.append(sanitized)
        updated = meta.model_copy(
            update={
                "validation_results": existing_checks,
                "redaction_applied": meta.redaction_applied or sanitized.redaction_applied,
            }
        )
        self._metadata[assignment_id] = updated
        return updated

    def _compute_dependent_tasks(self, assignment_id: str) -> list[str]:
        snapshot = self._observatory.get_snapshot()
        return sorted(
            a.assignment_id
            for a in snapshot.assignments
            if assignment_id in a.dependencies and a.assignment_id != assignment_id
        )

    def _refresh_expiry(self, now: datetime | None = None) -> None:
        current = now or datetime.now(UTC)
        for item_id, item in list(self._interventions.items()):
            if (
                item.status in {InterventionStatus.PENDING, InterventionStatus.DEFERRED}
                and item.expires_at is not None
                and item.expires_at <= current
            ):
                audit_entry = InterventionAuditEntry(
                    entry_id=f"aud-{uuid4().hex[:10]}",
                    action="expired",
                    actor="system",
                    actor_role="system",
                    decision=InterventionStatus.EXPIRED.value,
                    note="Intervention exceeded its expiry window without resolution.",
                    authorized=True,
                    timestamp=current,
                )
                self._interventions[item_id] = item.model_copy(
                    update={
                        "status": InterventionStatus.EXPIRED,
                        "resolved_at": current,
                        "audit_trail": [*item.audit_trail, audit_entry],
                    }
                )

    def get_agent_task_detail(
        self,
        assignment_id: str,
        *,
        now: datetime | None = None,
    ) -> AgentTaskDetailView:
        """Assemble the complete Section 9.2 Agent/Task Detail view."""
        self._refresh_expiry(now=now)
        assignment = self._require_assignment(assignment_id)
        meta = self._metadata.get(assignment_id) or AgentTaskMetadata(
            assignment_id=assignment_id,
            task_objective=assignment.task_title,
            parent_workflow_id=assignment.workflow_id,
        )

        ended_at = meta.ended_at
        if ended_at is None and assignment.status in {
            AssignmentStatus.COMPLETED,
            AssignmentStatus.FAILED,
            AssignmentStatus.CANCELLED,
        }:
            ended_at = assignment.updated_at

        if ended_at is not None:
            duration_seconds = max(0.0, (ended_at - assignment.started_at).total_seconds())
        elif assignment.budget.elapsed_seconds > 0:
            duration_seconds = float(assignment.budget.elapsed_seconds)
        else:
            current = now or datetime.now(UTC)
            duration_seconds = max(0.0, (current - assignment.started_at).total_seconds())

        linked_interventions = [
            item for item in self._interventions.values() if item.assignment_id == assignment_id
        ]
        linked_interventions.sort(
            key=lambda x: (_STATUS_RANK[x.status], _IMPACT_RANK[x.impact], x.created_at)
        )

        trail: list[ActionEvidenceItem] = []
        for dec in assignment.decisions:
            trail.append(
                ActionEvidenceItem(
                    item_id=f"dec:{dec.decision_id}",
                    kind=ActionEvidenceKind.DECISION,
                    summary=dec.summary,
                    rationale_summary=dec.rationale or dec.trigger_context,
                    evidence_refs=list(dec.evidence_refs),
                    model_used=assignment.model_used,
                    status=dec.approval_state.value,
                    redaction_applied=dec.redaction_applied,
                    timestamp=dec.timestamp,
                )
            )
        for call in assignment.tool_calls:
            trail.append(
                ActionEvidenceItem(
                    item_id=f"tool:{call.call_id}",
                    kind=ActionEvidenceKind.TOOL_CALL,
                    summary=f"{call.tool_name} ({call.status.value}, {call.duration_ms}ms)",
                    rationale_summary=call.why_invoked or call.arguments_summary,
                    evidence_refs=[call.output_summary] if call.output_summary else [],
                    tool_name=call.tool_name,
                    model_used=call.model_used or assignment.model_used,
                    status=call.status.value,
                    redaction_applied=call.redaction_applied,
                    timestamp=call.timestamp,
                )
            )
        for ev in assignment.evidence:
            trail.append(
                ActionEvidenceItem(
                    item_id=f"ev:{ev.artifact_id}",
                    kind=ActionEvidenceKind.EVIDENCE,
                    summary=ev.label,
                    rationale_summary=ev.summary,
                    evidence_refs=[ev.uri] if ev.uri else [ev.artifact_id],
                    status="verified" if ev.verified else "unverified",
                    redaction_applied=ev.redaction_applied,
                    timestamp=ev.recorded_at,
                )
            )
        for val in meta.validation_results:
            trail.append(
                ActionEvidenceItem(
                    item_id=f"val:{val.check_id}",
                    kind=ActionEvidenceKind.VALIDATION,
                    summary=f"{val.check_name}: {val.status.value}",
                    rationale_summary=val.summary,
                    evidence_refs=[val.evidence_ref] if val.evidence_ref else [],
                    status=val.status.value,
                    redaction_applied=val.redaction_applied,
                    timestamp=val.verified_at,
                )
            )
        for item in linked_interventions:
            trail.append(
                ActionEvidenceItem(
                    item_id=f"int:{item.intervention_id}",
                    kind=ActionEvidenceKind.INTERVENTION,
                    summary=f"[{item.category.value}] {item.title}",
                    rationale_summary=item.reason,
                    evidence_refs=list(item.evidence),
                    status=item.status.value,
                    redaction_applied=item.redaction_applied,
                    timestamp=item.resolved_at or item.created_at,
                )
            )

        trail.sort(key=lambda entry: entry.timestamp)

        budget_dict = assignment.budget.model_dump(mode="json")
        budget_dict["total_tokens"] = assignment.budget.total_tokens

        return AgentTaskDetailView(
            assignment_id=assignment.assignment_id,
            agent_id=assignment.agent_id,
            role=assignment.role,
            agent_version=meta.agent_version,
            task_title=assignment.task_title,
            task_objective=meta.task_objective or assignment.task_title,
            current_task=assignment.current_task or assignment.task_title,
            accepted_inputs=meta.accepted_inputs,
            model_used=assignment.model_used,
            tools_used=list(assignment.tools_used),
            started_at=assignment.started_at,
            ended_at=ended_at,
            duration_seconds=round(duration_seconds, 3),
            status=assignment.status.value,
            outputs=list(assignment.outputs),
            evidence=[e.model_dump(mode="json") for e in assignment.evidence],
            validation_results=list(meta.validation_results),
            errors=list(assignment.errors),
            retry_state=assignment.retry_state.model_dump(mode="json"),
            budget=budget_dict,
            approval_state=assignment.approval_state.value,
            approval_requests=[a.model_dump(mode="json") for a in assignment.approval_requests],
            interventions=linked_interventions,
            parent_workflow_id=meta.parent_workflow_id or assignment.workflow_id,
            dependencies=list(assignment.dependencies),
            dependent_tasks=self._compute_dependent_tasks(assignment_id),
            tool_calls=[t.model_dump(mode="json") for t in assignment.tool_calls],
            action_evidence_trail=trail,
            supports_pause=assignment.supports_pause,
            supports_cancel=assignment.supports_cancel,
            private_chain_of_thought_exposed=False,
            telemetry_source="real_workflow_telemetry",
            simulated_telemetry=False,
        )

    def enqueue_intervention(
        self,
        *,
        intervention_id: str,
        category: InterventionCategory,
        title: str,
        reason: str,
        impact: InterventionImpact = InterventionImpact.MEDIUM,
        impact_summary: str = "",
        evidence: list[str] | None = None,
        options: list[InterventionOption] | None = None,
        consequences: str = "",
        requester: str = "agent",
        assignment_id: str | None = None,
        workflow_id: str | None = None,
        required_permission: Permission | None = None,
        expires_at: datetime | None = None,
        actor_role: Role = Role.PROJECT_ADMIN,
        now: datetime | None = None,
    ) -> InterventionItem:
        """Add a human decision item to the centralized Intervention Queue."""
        current = now or datetime.now(UTC)
        redacted = False

        clean_title, r1 = redact_sensitive_text(title)
        clean_impact, r2 = redact_sensitive_text(impact_summary)
        clean_reason, r3 = redact_sensitive_text(reason)
        clean_consequences, r4 = redact_sensitive_text(consequences)
        redacted = r1 or r2 or r3 or r4

        clean_evidence: list[str] = []
        for ev in evidence or []:
            c_ev, r_ev = redact_sensitive_text(ev)
            clean_evidence.append(c_ev)
            redacted = redacted or r_ev

        clean_options: list[InterventionOption] = []
        for opt in options or []:
            c_label, rl = redact_sensitive_text(opt.label)
            c_desc, rd = redact_sensitive_text(opt.description)
            c_cons, rc = redact_sensitive_text(opt.consequences)
            redacted = redacted or rl or rd or rc
            clean_options.append(
                opt.model_copy(
                    update={
                        "label": c_label,
                        "description": c_desc,
                        "consequences": c_cons,
                    }
                )
            )

        if not clean_options:
            clean_options = [
                InterventionOption(
                    option_id="approve",
                    label="Approve action",
                    description="Authorize the requested operation to proceed.",
                    consequences=clean_consequences or "Execution continues with audit record.",
                    is_recommended=True,
                ),
                InterventionOption(
                    option_id="reject",
                    label="Reject action",
                    description="Block the requested operation and keep workflow paused.",
                    consequences="Dependent tasks remain blocked until revised.",
                    is_recommended=False,
                ),
            ]

        perm = required_permission or DEFAULT_CATEGORY_PERMISSION[category]
        initial_audit = InterventionAuditEntry(
            entry_id=f"aud-{uuid4().hex[:10]}",
            action="enqueued",
            actor=requester,
            actor_role=actor_role.value,
            note=f"Queued under category '{category.value}' requiring '{perm.value}'.",
            authorized=True,
            timestamp=current,
        )

        item = InterventionItem(
            intervention_id=intervention_id,
            assignment_id=assignment_id,
            workflow_id=workflow_id,
            category=category,
            title=clean_title,
            impact=impact,
            impact_summary=clean_impact,
            reason=clean_reason,
            evidence=clean_evidence,
            options=clean_options,
            consequences=clean_consequences,
            requester=requester,
            required_permission=perm,
            status=InterventionStatus.PENDING,
            redaction_applied=redacted,
            created_at=current,
            expires_at=expires_at,
            audit_trail=[initial_audit],
        )
        self._interventions[intervention_id] = item
        self._refresh_expiry(now=current)
        return self._interventions[intervention_id]

    def get_intervention(
        self,
        intervention_id: str,
        *,
        now: datetime | None = None,
    ) -> InterventionItem | None:
        self._refresh_expiry(now=now)
        return self._interventions.get(intervention_id)

    def list_interventions(
        self,
        *,
        category: InterventionCategory | None = None,
        status: InterventionStatus | None = None,
        assignment_id: str | None = None,
        impact: InterventionImpact | None = None,
        now: datetime | None = None,
    ) -> InterventionQueueSummary:
        """Return filtered centralized Intervention Queue summary."""
        self._refresh_expiry(now=now)
        all_items = list(self._interventions.values())

        filtered = [
            item
            for item in all_items
            if (category is None or item.category == category)
            and (status is None or item.status == status)
            and (assignment_id is None or item.assignment_id == assignment_id)
            and (impact is None or item.impact == impact)
        ]
        filtered.sort(
            key=lambda x: (
                _STATUS_RANK[x.status],
                _IMPACT_RANK[x.impact],
                x.expires_at or datetime.max.replace(tzinfo=UTC),
                x.created_at,
            )
        )

        by_category: dict[str, int] = {}
        for item in all_items:
            by_category[item.category.value] = by_category.get(item.category.value, 0) + 1

        return InterventionQueueSummary(
            total_items=len(all_items),
            pending_count=sum(1 for i in all_items if i.status == InterventionStatus.PENDING),
            approved_count=sum(1 for i in all_items if i.status == InterventionStatus.APPROVED),
            rejected_count=sum(1 for i in all_items if i.status == InterventionStatus.REJECTED),
            deferred_count=sum(1 for i in all_items if i.status == InterventionStatus.DEFERRED),
            expired_count=sum(1 for i in all_items if i.status == InterventionStatus.EXPIRED),
            critical_pending_count=sum(
                1
                for i in all_items
                if i.status == InterventionStatus.PENDING
                and i.impact == InterventionImpact.CRITICAL
            ),
            by_category=by_category,
            server_side_rbac_enforced=True,
            items=filtered,
        )

    def resolve_intervention(
        self,
        intervention_id: str,
        *,
        decision: InterventionStatus,
        actor: str,
        actor_role: Role,
        chosen_option_id: str | None = None,
        note: str = "",
        now: datetime | None = None,
    ) -> InterventionItem:
        """Resolve an intervention with strict server-side RBAC and expiry checks."""
        current = now or datetime.now(UTC)
        self._refresh_expiry(now=current)
        item = self._interventions.get(intervention_id)
        if item is None:
            raise KeyError(f"Intervention '{intervention_id}' not found.")

        if decision not in {
            InterventionStatus.APPROVED,
            InterventionStatus.REJECTED,
            InterventionStatus.DEFERRED,
            InterventionStatus.CANCELLED,
        }:
            raise InterventionStateError(f"Unsupported resolution decision '{decision.value}'.")

        if item.status == InterventionStatus.EXPIRED:
            raise InterventionExpiredError(
                f"Intervention '{intervention_id}' has expired and cannot be resolved."
            )

        if item.status not in {InterventionStatus.PENDING, InterventionStatus.DEFERRED}:
            raise InterventionStateError(
                f"Intervention '{intervention_id}' is already in terminal state '{item.status.value}'."
            )

        clean_note, r_note = redact_sensitive_text(note)

        # Server-side RBAC check — no approval UI may bypass authorization.
        if not has_permission(actor_role, item.required_permission, is_project_member=True):
            denied_entry = InterventionAuditEntry(
                entry_id=f"aud-{uuid4().hex[:10]}",
                action="unauthorized_attempt",
                actor=actor,
                actor_role=actor_role.value,
                decision=decision.value,
                chosen_option_id=chosen_option_id,
                note=(
                    f"Denied: role '{actor_role.value}' lacks required permission "
                    f"'{item.required_permission.value}'."
                ),
                authorized=False,
                timestamp=current,
            )
            self._interventions[intervention_id] = item.model_copy(
                update={"audit_trail": [*item.audit_trail, denied_entry]}
            )
            raise InterventionAuthorizationError(
                f"Role '{actor_role.value}' lacks required permission "
                f"'{item.required_permission.value}' to resolve intervention '{intervention_id}'."
            )

        if chosen_option_id is not None:
            valid_option_ids = {opt.option_id for opt in item.options}
            if valid_option_ids and chosen_option_id not in valid_option_ids:
                raise InterventionStateError(
                    f"Option '{chosen_option_id}' is not valid for intervention '{intervention_id}'."
                )

        audit_entry = InterventionAuditEntry(
            entry_id=f"aud-{uuid4().hex[:10]}",
            action="resolved",
            actor=actor,
            actor_role=actor_role.value,
            decision=decision.value,
            chosen_option_id=chosen_option_id,
            note=clean_note,
            authorized=True,
            timestamp=current,
        )
        updated = item.model_copy(
            update={
                "status": decision,
                "chosen_option_id": chosen_option_id,
                "resolved_by": actor,
                "resolved_by_role": actor_role.value,
                "resolution_note": clean_note,
                "redaction_applied": item.redaction_applied or r_note,
                "resolved_at": current,
                "audit_trail": [*item.audit_trail, audit_entry],
            }
        )
        self._interventions[intervention_id] = updated
        return updated


def _status_badge_class(status_val: str) -> str:
    lowered = status_val.lower()
    if lowered in {"completed", "passed", "approved", "verified", "success"}:
        return "badge-emerald"
    if lowered in {"failed", "rejected", "critical", "error", "expired"}:
        return "badge-rose"
    if lowered in {"pending", "paused", "retrying", "blocked", "deferred", "high"}:
        return "badge-amber"
    return "badge-sky"


def render_agent_task_detail_html(
    *,
    detail: AgentTaskDetailView | None,
    queue: InterventionQueueSummary,
    all_assignment_ids: list[str],
    selected_category: str | None = None,
    selected_status: str | None = None,
) -> str:
    """Render the Stitch-ready dark-first HTML for UI-20 Agent/Task Detail & Intervention Queue."""
    assignment_pills = "".join(
        f'<a class="nav-pill{" active" if detail and detail.assignment_id == aid else ""}" '
        f'href="/api/v1/ux/agent-detail/ui?assignment_id={escape(aid)}">'
        f'<span class="mono">{escape(aid)}</span></a>'
        for aid in all_assignment_ids
    )
    if not assignment_pills:
        assignment_pills = '<span class="muted">No active agent executions recorded yet.</span>'

    if detail is not None:
        validation_rows = (
            "".join(
                f'<div class="list-row">'
                f"<div><strong>{escape(v.check_name)}</strong>"
                f'<div class="muted">{escape(v.summary)}</div></div>'
                f'<span class="badge {_status_badge_class(v.status.value)}">{escape(v.status.value)}</span>'
                f"</div>"
                for v in detail.validation_results
            )
            or '<div class="muted">No validation checks recorded yet.</div>'
        )

        trail_rows = (
            "".join(
                f'<div class="list-row">'
                f'<div><span class="badge badge-sky">{escape(item.kind.value)}</span> '
                f"<strong>{escape(item.summary)}</strong>"
                f'<div class="muted">{escape(item.rationale_summary)}</div></div>'
                f'<span class="mono muted">{escape(item.timestamp.strftime("%H:%M:%S UTC"))}</span>'
                f"</div>"
                for item in detail.action_evidence_trail
            )
            or '<div class="muted">No observable actions or evidence recorded yet.</div>'
        )

        inputs_html = (
            "".join(
                f'<div class="kv-cell"><span class="kv-label">{escape(str(k))}</span>'
                f'<span class="mono">{escape(str(v))}</span></div>'
                for k, v in detail.accepted_inputs.items()
            )
            or '<div class="muted">No accepted inputs registered.</div>'
        )

        deps_html = ", ".join(escape(d) for d in detail.dependencies) or "None"
        dependents_html = ", ".join(escape(d) for d in detail.dependent_tasks) or "None"
        tools_html = ", ".join(escape(t) for t in detail.tools_used) or "None"
        errors_html = (
            "".join(f'<div class="callout-rose">{escape(err)}</div>' for err in detail.errors)
            or '<div class="muted">No errors recorded.</div>'
        )
        budget = detail.budget
        retry = detail.retry_state

        detail_panel_html = f"""
        <section class="panel" aria-label="Agent and Task Detail">
          <div class="panel-header">
            <div>
              <h2>{escape(detail.task_title)}</h2>
              <div class="muted mono">
                {escape(detail.agent_id)} · {escape(detail.role)} · v{escape(detail.agent_version)}
              </div>
            </div>
            <span class="badge {_status_badge_class(detail.status)}">{escape(detail.status)}</span>
          </div>
          <p class="objective">{escape(detail.task_objective)}</p>
          <div class="kv-grid">
            <div class="kv-cell"><span class="kv-label">Model</span><span class="mono">{escape(detail.model_used or "unassigned")}</span></div>
            <div class="kv-cell"><span class="kv-label">Duration</span><span class="mono">{detail.duration_seconds:.2f}s</span></div>
            <div class="kv-cell"><span class="kv-label">Tokens / Cost</span><span class="mono">{budget.get("total_tokens", 0)} tok · ${float(budget.get("cost_usd", 0.0)):.4f}</span></div>
            <div class="kv-cell"><span class="kv-label">Retries</span><span class="mono">{retry.get("attempt", 1)} / {retry.get("max_retries", 3)}</span></div>
            <div class="kv-cell"><span class="kv-label">Parent Workflow</span><span class="mono">{escape(detail.parent_workflow_id or "none")}</span></div>
            <div class="kv-cell"><span class="kv-label">Tools Used</span><span class="mono">{tools_html}</span></div>
            <div class="kv-cell"><span class="kv-label">Dependencies</span><span class="mono">{deps_html}</span></div>
            <div class="kv-cell"><span class="kv-label">Dependent Tasks</span><span class="mono">{dependents_html}</span></div>
          </div>
          <h3>Accepted Inputs (Redacted)</h3>
          <div class="kv-grid">{inputs_html}</div>
          <h3>Validation Results</h3>
          <div class="stack">{validation_rows}</div>
          <h3>Errors &amp; Retries</h3>
          <div class="stack">{errors_html}</div>
          <h3>Observable Action &amp; Evidence Trail</h3>
          <div class="notice-banner">Concise action/evidence trail tied to observable inputs and artifacts — private chain-of-thought is never exposed.</div>
          <div class="stack">{trail_rows}</div>
        </section>
        """
    else:
        detail_panel_html = """
        <section class="panel" aria-label="Agent and Task Detail">
          <h2>Agent &amp; Task Detail</h2>
          <p class="muted">Select an active or completed agent execution above to inspect identity, inputs, validation results, retries, budget, and observable action/evidence trail.</p>
        </section>
        """

    rec_badge = ' <span class="badge badge-emerald">Recommended</span>'
    intervention_cards = []
    for item in queue.items:
        opts_html = "".join(
            f'<div class="option-chip">'
            f"<strong>{escape(opt.label)}</strong>"
            f"{rec_badge if opt.is_recommended else ''}"
            f'<div class="muted">{escape(opt.consequences or opt.description)}</div>'
            f"</div>"
            for opt in item.options
        )
        ev_html = "".join(f'<span class="mono tag">{escape(ev)}</span>' for ev in item.evidence)
        expiry_str = (
            item.expires_at.strftime("%Y-%m-%d %H:%M UTC") if item.expires_at else "No expiry"
        )
        intervention_cards.append(
            f"""
            <article class="card" data-intervention-id="{escape(item.intervention_id)}">
              <div class="panel-header">
                <div>
                  <strong>{escape(item.title)}</strong>
                  <div class="muted mono">{escape(item.intervention_id)} · {escape(item.category.value)}</div>
                </div>
                <div class="pill-row">
                  <span class="badge {_status_badge_class(item.impact.value)}">{escape(item.impact.value)}</span>
                  <span class="badge {_status_badge_class(item.status.value)}">{escape(item.status.value)}</span>
                </div>
              </div>
              <p class="reason">{escape(item.reason)}</p>
              <div class="kv-grid compact">
                <div class="kv-cell"><span class="kv-label">Requester</span><span class="mono">{escape(item.requester)}</span></div>
                <div class="kv-cell"><span class="kv-label">Required Permission</span><span class="mono">{escape(item.required_permission.value)}</span></div>
                <div class="kv-cell"><span class="kv-label">Expiry</span><span class="mono">{escape(expiry_str)}</span></div>
                <div class="kv-cell"><span class="kv-label">Audit Entries</span><span class="mono">{len(item.audit_trail)}</span></div>
              </div>
              <div class="muted"><strong>Consequences:</strong> {escape(item.consequences or item.impact_summary or "None specified")}</div>
              <div class="tag-row">{ev_html}</div>
              <div class="stack">{opts_html}</div>
            </article>
            """
        )

    queue_html = "".join(intervention_cards) or (
        '<div class="muted">No interventions match the current filter.</div>'
    )

    category_options = "".join(
        f'<option value="{c.value}"{" selected" if selected_category == c.value else ""}>{escape(c.value)}</option>'
        for c in InterventionCategory
    )
    status_options = "".join(
        f'<option value="{s.value}"{" selected" if selected_status == s.value else ""}>{escape(s.value)}</option>'
        for s in InterventionStatus
    )

    return f"""<!doctype html>
<html lang="en" data-theme="dark">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>ENVIOR — Agent/Task Detail &amp; Intervention Queue (UI-20)</title>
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
      background: var(--bg-surface);
      border-bottom: 1px solid var(--border-subtle);
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
    }}
    .topbar h1 {{ margin: 0; font-size: 18px; font-weight: 700; }}
    .shell {{ max-width: 1280px; margin: 0 auto; padding: 24px; display: flex; flex-direction: column; gap: 18px; }}
    .kpi-strip {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 12px; }}
    .kpi {{
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: 12px;
      padding: 14px 16px;
    }}
    .kpi-label {{ font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em; color: var(--text-secondary); }}
    .kpi-val {{ font-size: 20px; font-weight: 700; margin-top: 4px; }}
    .nav-strip {{ display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }}
    .nav-pill {{
      padding: 5px 12px;
      border-radius: 999px;
      background: var(--bg-elevated);
      border: 1px solid var(--border-subtle);
      color: var(--text-primary);
      text-decoration: none;
    }}
    .nav-pill.active {{ background: var(--accent); border-color: var(--accent-hover); }}
    .workspace {{
      display: grid;
      grid-template-columns: minmax(0, 1.25fr) minmax(320px, 0.95fr);
      gap: 16px;
    }}
    @media (max-width: 960px) {{ .workspace {{ grid-template-columns: 1fr; }} }}
    .panel, .card {{
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: 12px;
      padding: 18px;
      display: flex;
      flex-direction: column;
      gap: 12px;
    }}
    .card {{ background: var(--bg-elevated); }}
    .panel-header {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; }}
    .panel h2 {{ margin: 0; font-size: 16px; }}
    .panel h3 {{ margin: 6px 0 0; font-size: 13px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--text-secondary); }}
    .muted {{ color: var(--text-secondary); font-size: 12.5px; }}
    .objective, .reason {{ margin: 0; color: var(--text-primary); }}
    .kv-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 10px; }}
    .kv-grid.compact {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
    .kv-cell {{
      background: var(--bg-elevated);
      border: 1px solid var(--border-subtle);
      border-radius: 8px;
      padding: 8px 10px;
      display: flex;
      flex-direction: column;
      gap: 2px;
    }}
    .kv-label {{ font-size: 11px; color: var(--text-muted); text-transform: uppercase; }}
    .stack {{ display: flex; flex-direction: column; gap: 8px; }}
    .list-row {{
      background: var(--bg-elevated);
      border: 1px solid var(--border-subtle);
      border-radius: 8px;
      padding: 10px 12px;
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 10px;
    }}
    .option-chip {{
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: 8px;
      padding: 8px 10px;
    }}
    .badge {{
      display: inline-block;
      padding: 2px 10px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 600;
      text-transform: uppercase;
    }}
    .badge-emerald {{ background: rgba(16, 185, 129, 0.16); color: var(--emerald); border: 1px solid rgba(16, 185, 129, 0.35); }}
    .badge-amber {{ background: rgba(217, 119, 6, 0.16); color: var(--amber); border: 1px solid rgba(217, 119, 6, 0.35); }}
    .badge-rose {{ background: rgba(244, 63, 94, 0.16); color: var(--rose); border: 1px solid rgba(244, 63, 94, 0.35); }}
    .badge-sky {{ background: rgba(6, 182, 212, 0.16); color: var(--sky); border: 1px solid rgba(6, 182, 212, 0.35); }}
    .notice-banner {{
      background: rgba(6, 182, 212, 0.12);
      border-left: 3px solid var(--sky);
      padding: 8px 10px;
      border-radius: 6px;
      font-size: 12px;
      color: var(--text-secondary);
    }}
    .callout-rose {{
      background: rgba(244, 63, 94, 0.14);
      border-left: 3px solid var(--rose);
      padding: 8px 10px;
      border-radius: 6px;
      font-size: 12.5px;
    }}
    .pill-row, .tag-row {{ display: flex; gap: 6px; flex-wrap: wrap; }}
    .tag {{
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: 6px;
      padding: 2px 8px;
    }}
    .filter-bar {{ display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }}
    select, button {{
      background: var(--bg-elevated);
      color: var(--text-primary);
      border: 1px solid var(--border-strong);
      border-radius: 8px;
      padding: 6px 10px;
      font-size: 12.5px;
    }}
    button.primary {{ background: var(--accent); border-color: var(--accent-hover); cursor: pointer; font-weight: 600; }}
  </style>
</head>
<body>
  <header class="topbar">
    <h1>ENVIOR · Agent/Task Detail &amp; Intervention Queue</h1>
    <div class="pill-row">
      <span class="badge badge-sky">Real Workflow Telemetry</span>
      <span class="badge badge-emerald">Server-Side RBAC Enforced</span>
    </div>
  </header>
  <main class="shell">
    <section class="kpi-strip" aria-label="Intervention Queue Metrics">
      <div class="kpi"><div class="kpi-label">Pending Interventions</div><div class="kpi-val mono">{queue.pending_count}</div></div>
      <div class="kpi"><div class="kpi-label">Critical Pending</div><div class="kpi-val mono">{queue.critical_pending_count}</div></div>
      <div class="kpi"><div class="kpi-label">Approved</div><div class="kpi-val mono">{queue.approved_count}</div></div>
      <div class="kpi"><div class="kpi-label">Expired</div><div class="kpi-val mono">{queue.expired_count}</div></div>
    </section>
    <nav class="nav-strip" aria-label="Agent Executions">
      <span class="muted">Executions:</span>
      {assignment_pills}
    </nav>
    <div class="workspace">
      {detail_panel_html}
      <section class="panel" aria-label="Centralized Intervention Queue">
        <div class="panel-header">
          <h2>Intervention Queue ({queue.total_items})</h2>
          <span class="muted">Server-authorized decisions only</span>
        </div>
        <form class="filter-bar" method="get" action="/api/v1/ux/agent-detail/ui">
          {f'<input type="hidden" name="assignment_id" value="{escape(detail.assignment_id)}" />' if detail else ""}
          <select name="category" aria-label="Filter by category">
            <option value="">All categories</option>
            {category_options}
          </select>
          <select name="status" aria-label="Filter by status">
            <option value="">All statuses</option>
            {status_options}
          </select>
          <button type="submit" class="primary">Filter</button>
        </form>
        <div class="stack">{queue_html}</div>
      </section>
    </div>
  </main>
</body>
</html>
"""
