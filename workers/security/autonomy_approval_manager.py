"""Autonomy and Approval Manager service (PR IA-20).

Enforces configurable agent autonomy modes (guided, supervised_autonomous,
trusted_autonomous), project-level autonomy settings, agent-level and
tool-level permissions, operation approval rules, hard budget limits,
an approval queue, immutable approval history, and strict rejection handling.
"""

from __future__ import annotations

import fnmatch
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import TypeVar

from packages.common_models.autonomy_approval import (
    RISK_LEVEL_ORDER,
    AgentPermissionPolicy,
    ApprovalHistoryEntry,
    ApprovalQueueItem,
    ApprovalQueueStatus,
    AuthorizationDecision,
    AuthorizationOutcome,
    AutonomyMode,
    BudgetLimitConfig,
    BudgetUsage,
    OperationApprovalRule,
    OperationRequest,
    ProjectAutonomySettings,
    RiskLevel,
    RuleAction,
    ToolPermissionPolicy,
)
from workers.security.approval_gates import (
    HUMAN_APPROVER_ROLES,
    ApprovalBypassError,
    ApprovalDeniedError,
    ApprovalExpiredError,
    ApprovalRequiredError,
)

T = TypeVar("T")


class BudgetExceededError(PermissionError):
    """Raised when an operation exceeds configured project or agent budget limits."""


class AutonomyApprovalManager:
    """Centralized, prompt-independent autonomy and approval enforcement engine."""

    def __init__(self, default_approval_ttl_seconds: int = 3600) -> None:
        self._default_approval_ttl_seconds = default_approval_ttl_seconds
        self._project_settings: dict[str, ProjectAutonomySettings] = {}
        self._agent_policies: dict[tuple[str | None, str], AgentPermissionPolicy] = {}
        self._tool_policies: dict[tuple[str | None, str], ToolPermissionPolicy] = {}
        self._rules: dict[str, OperationApprovalRule] = {}
        self._project_usage: dict[str, BudgetUsage] = {}
        self._agent_usage: dict[tuple[str, str], BudgetUsage] = {}
        self._tool_calls: dict[tuple[str, str], int] = {}
        self._queue: dict[str, ApprovalQueueItem] = {}
        self._history: list[ApprovalHistoryEntry] = []

    # ------------------------------------------------------------------
    # Project-level autonomy settings
    # ------------------------------------------------------------------

    def set_project_settings(self, settings: ProjectAutonomySettings) -> ProjectAutonomySettings:
        """Configure project-level autonomy mode, budget limits, and guardrails."""
        updated = settings.model_copy(update={"updated_at": datetime.now(UTC)})
        self._project_settings[updated.project_id] = updated
        return updated

    def get_project_settings(self, project_id: str) -> ProjectAutonomySettings:
        """Return project autonomy settings, defaulting to supervised_autonomous."""
        if project_id not in self._project_settings:
            self._project_settings[project_id] = ProjectAutonomySettings(project_id=project_id)
        return self._project_settings[project_id]

    def set_autonomy_mode(
        self,
        project_id: str,
        mode: AutonomyMode,
        updated_by: str = "system",
    ) -> ProjectAutonomySettings:
        """Update the autonomy mode for a project."""
        current = self.get_project_settings(project_id)
        updated = current.model_copy(
            update={"mode": mode, "updated_by": updated_by, "updated_at": datetime.now(UTC)}
        )
        self._project_settings[project_id] = updated
        return updated

    # ------------------------------------------------------------------
    # Agent-level & tool-level permissions
    # ------------------------------------------------------------------

    def set_agent_policy(self, policy: AgentPermissionPolicy) -> AgentPermissionPolicy:
        """Register or update an agent-level permission policy."""
        self._agent_policies[(policy.project_id, policy.agent_id)] = policy
        return policy

    def get_agent_policy(
        self, agent_id: str, project_id: str | None = None
    ) -> AgentPermissionPolicy | None:
        """Lookup project-scoped agent policy first, then global agent policy."""
        if project_id is not None and (project_id, agent_id) in self._agent_policies:
            return self._agent_policies[(project_id, agent_id)]
        return self._agent_policies.get((None, agent_id))

    def set_tool_policy(self, policy: ToolPermissionPolicy) -> ToolPermissionPolicy:
        """Register or update a tool-level permission policy."""
        self._tool_policies[(policy.project_id, policy.tool_name)] = policy
        return policy

    def get_tool_policy(
        self, tool_name: str, project_id: str | None = None
    ) -> ToolPermissionPolicy | None:
        """Lookup project-scoped tool policy first, then global tool policy."""
        if project_id is not None and (project_id, tool_name) in self._tool_policies:
            return self._tool_policies[(project_id, tool_name)]
        return self._tool_policies.get((None, tool_name))

    # ------------------------------------------------------------------
    # Operation approval rules
    # ------------------------------------------------------------------

    def add_rule(self, rule: OperationApprovalRule) -> OperationApprovalRule:
        """Add or replace an operation approval rule."""
        self._rules[rule.rule_id] = rule
        return rule

    def remove_rule(self, rule_id: str) -> bool:
        """Remove an operation approval rule by ID."""
        return self._rules.pop(rule_id, None) is not None

    def list_rules(self, project_id: str | None = None) -> list[OperationApprovalRule]:
        """List rules applicable to a project (or all rules), ordered by priority."""
        rules = [
            r
            for r in self._rules.values()
            if project_id is None or r.project_id is None or r.project_id == project_id
        ]
        return sorted(rules, key=lambda r: (r.priority, r.rule_id))

    # ------------------------------------------------------------------
    # Budget tracking
    # ------------------------------------------------------------------

    def get_project_usage(self, project_id: str) -> BudgetUsage:
        return self._project_usage.setdefault(project_id, BudgetUsage())

    def get_agent_usage(self, project_id: str, agent_id: str) -> BudgetUsage:
        return self._agent_usage.setdefault((project_id, agent_id), BudgetUsage())

    def record_usage(
        self,
        project_id: str,
        agent_id: str,
        cost_usd: float = 0.0,
        tokens: int = 0,
        tool_name: str | None = None,
    ) -> None:
        """Record actual resource consumption after an operation executes."""
        p_usage = self.get_project_usage(project_id)
        p_usage.spent_cost_usd = round(p_usage.spent_cost_usd + cost_usd, 6)
        p_usage.spent_tokens += tokens
        p_usage.executed_operations += 1

        a_usage = self.get_agent_usage(project_id, agent_id)
        a_usage.spent_cost_usd = round(a_usage.spent_cost_usd + cost_usd, 6)
        a_usage.spent_tokens += tokens
        a_usage.executed_operations += 1

        if tool_name:
            key = (project_id, tool_name)
            self._tool_calls[key] = self._tool_calls.get(key, 0) + 1

    # ------------------------------------------------------------------
    # Approval queue & history
    # ------------------------------------------------------------------

    def list_approval_queue(
        self,
        project_id: str | None = None,
        status: ApprovalQueueStatus | None = None,
    ) -> list[ApprovalQueueItem]:
        """List approval queue items filtered by project and/or status."""
        self._expire_stale_requests()
        items = list(self._queue.values())
        if project_id is not None:
            items = [i for i in items if i.project_id == project_id]
        if status is not None:
            items = [i for i in items if i.status == status]
        return sorted(items, key=lambda i: i.created_at)

    def get_approval_request(self, request_id: str) -> ApprovalQueueItem | None:
        self._expire_stale_requests()
        return self._queue.get(request_id)

    def approve_request(
        self,
        request_id: str,
        approver_id: str,
        approver_role: str,
        note: str = "",
    ) -> ApprovalQueueItem:
        """Approve a pending request after verifying human role and non-self-approval."""
        item = self._get_pending_or_raise(request_id)
        if approver_role not in HUMAN_APPROVER_ROLES:
            raise ApprovalBypassError(
                f"Role '{approver_role}' is not authorized to approve requests."
            )
        if approver_id == item.agent_id:
            raise ApprovalBypassError("Agents cannot self-approve their own operations.")

        item.status = ApprovalQueueStatus.APPROVED
        item.decided_at = datetime.now(UTC)
        item.decided_by = approver_id
        item.decided_role = approver_role
        item.decision_note = note
        self._record_history(
            event_type="approved",
            project_id=item.project_id,
            agent_id=item.agent_id,
            operation=item.operation,
            tool_name=item.tool_name,
            request_id=item.request_id,
            actor_id=approver_id,
            actor_role=approver_role,
            outcome=ApprovalQueueStatus.APPROVED.value,
            reason=note or "Approved by human reviewer",
        )
        return item

    def reject_request(
        self,
        request_id: str,
        reviewer_id: str,
        reviewer_role: str,
        reason: str = "Rejected by reviewer",
    ) -> ApprovalQueueItem:
        """Reject a pending approval request so the operation cannot execute."""
        item = self._get_pending_or_raise(request_id)
        if reviewer_role not in HUMAN_APPROVER_ROLES:
            raise ApprovalBypassError(
                f"Role '{reviewer_role}' is not authorized to reject requests."
            )

        item.status = ApprovalQueueStatus.REJECTED
        item.decided_at = datetime.now(UTC)
        item.decided_by = reviewer_id
        item.decided_role = reviewer_role
        item.decision_note = reason
        self._record_history(
            event_type="rejected",
            project_id=item.project_id,
            agent_id=item.agent_id,
            operation=item.operation,
            tool_name=item.tool_name,
            request_id=item.request_id,
            actor_id=reviewer_id,
            actor_role=reviewer_role,
            outcome=ApprovalQueueStatus.REJECTED.value,
            reason=reason,
        )
        return item

    def get_approval_history(
        self,
        project_id: str | None = None,
        agent_id: str | None = None,
    ) -> list[ApprovalHistoryEntry]:
        """Return immutable approval and enforcement history entries."""
        entries = list(self._history)
        if project_id is not None:
            entries = [e for e in entries if e.project_id == project_id]
        if agent_id is not None:
            entries = [e for e in entries if e.agent_id == agent_id]
        return entries

    # ------------------------------------------------------------------
    # Core evaluation & guarded execution
    # ------------------------------------------------------------------

    def evaluate_operation(
        self,
        request: OperationRequest,
        enqueue_if_needed: bool = True,
    ) -> AuthorizationDecision:
        """Evaluate whether an operation is allowed, requires approval, or is denied."""
        self._expire_stale_requests()
        settings = self.get_project_settings(request.project_id)
        mode = settings.mode

        # 1. Project-level allow/block checks
        if settings.allowed_agents and request.agent_id not in settings.allowed_agents:
            return self._deny(
                request, mode, f"Agent '{request.agent_id}' is not allowed in project."
            )
        if request.tool_name and request.tool_name in settings.blocked_tools:
            return self._deny(request, mode, f"Tool '{request.tool_name}' is blocked in project.")

        # 2. Agent-level permission checks
        agent_policy = self.get_agent_policy(request.agent_id, request.project_id)
        effective_risk = request.risk_level
        if agent_policy is not None:
            if self._matches_any(request.operation, agent_policy.denied_operations):
                return self._deny(
                    request,
                    mode,
                    f"Operation '{request.operation}' is denied for agent '{request.agent_id}'.",
                )
            if agent_policy.allowed_operations and not self._matches_any(
                request.operation, agent_policy.allowed_operations
            ):
                return self._deny(
                    request,
                    mode,
                    f"Operation '{request.operation}' is not permitted for agent '{request.agent_id}'.",
                )
            if request.tool_name:
                if request.tool_name in agent_policy.denied_tools:
                    return self._deny(
                        request,
                        mode,
                        f"Tool '{request.tool_name}' is denied for agent '{request.agent_id}'.",
                    )
                if (
                    agent_policy.allowed_tools
                    and request.tool_name not in agent_policy.allowed_tools
                ):
                    return self._deny(
                        request,
                        mode,
                        f"Tool '{request.tool_name}' is not permitted for agent '{request.agent_id}'.",
                    )

        # 3. Tool-level permission checks
        tool_policy = (
            self.get_tool_policy(request.tool_name, request.project_id)
            if request.tool_name
            else None
        )
        tool_requires_approval = False
        if tool_policy is not None:
            if not tool_policy.enabled:
                return self._deny(request, mode, f"Tool '{request.tool_name}' is disabled.")
            if request.agent_id in tool_policy.denied_agents:
                return self._deny(
                    request,
                    mode,
                    f"Agent '{request.agent_id}' is denied access to tool '{request.tool_name}'.",
                )
            if tool_policy.allowed_agents and request.agent_id not in tool_policy.allowed_agents:
                return self._deny(
                    request,
                    mode,
                    f"Agent '{request.agent_id}' is not allowed to use tool '{request.tool_name}'.",
                )
            if tool_policy.max_calls_per_project is not None:
                calls = self._tool_calls.get((request.project_id, tool_policy.tool_name), 0)
                if calls >= tool_policy.max_calls_per_project:
                    return self._deny(
                        request,
                        mode,
                        f"Tool '{request.tool_name}' reached max_calls_per_project ({tool_policy.max_calls_per_project}).",
                    )
            if RISK_LEVEL_ORDER[tool_policy.risk_level] > RISK_LEVEL_ORDER[effective_risk]:
                effective_risk = tool_policy.risk_level
            tool_requires_approval = tool_policy.requires_approval

        # Agent max risk check (against effective risk)
        if agent_policy is not None and (
            RISK_LEVEL_ORDER[effective_risk] > RISK_LEVEL_ORDER[agent_policy.max_risk_level]
        ):
            return self._deny(
                request,
                mode,
                f"Risk level '{effective_risk}' exceeds agent max_risk_level '{agent_policy.max_risk_level}'.",
            )

        # 4. Hard budget limits (project & agent) — independent of prompts
        budget_error = self._check_hard_budget_limits(request, settings.budget_limits, agent_policy)
        if budget_error is not None:
            return self._deny(request, mode, budget_error)

        remaining_usd = round(
            settings.budget_limits.max_cost_usd
            - self.get_project_usage(request.project_id).spent_cost_usd,
            6,
        )

        # 5. If caller supplied an approval_request_id, validate it strictly
        if request.approval_request_id is not None:
            return self._evaluate_existing_approval(request, mode, remaining_usd)

        # 6. Operation approval rules (ordered by priority)
        matched_rule = self._match_rule(request, effective_risk)
        if matched_rule is not None:
            if matched_rule.action == RuleAction.DENY:
                return self._deny(
                    request,
                    mode,
                    f"Denied by rule '{matched_rule.name}'.",
                    matched_rule_id=matched_rule.rule_id,
                )
            if matched_rule.action == RuleAction.REQUIRE_APPROVAL:
                return self._require_approval(
                    request,
                    mode,
                    f"Approval required by rule '{matched_rule.name}'.",
                    enqueue_if_needed=enqueue_if_needed,
                    matched_rule_id=matched_rule.rule_id,
                    budget_remaining_usd=remaining_usd,
                )

        # 7. Tool requires_approval or sensitive operation or cost threshold
        if tool_requires_approval:
            return self._require_approval(
                request,
                mode,
                f"Tool '{request.tool_name}' requires human approval.",
                enqueue_if_needed=enqueue_if_needed,
                budget_remaining_usd=remaining_usd,
            )

        if request.sensitive and settings.require_approval_for_sensitive:
            return self._require_approval(
                request,
                mode,
                "Sensitive operation requires human authorization.",
                enqueue_if_needed=enqueue_if_needed,
                budget_remaining_usd=remaining_usd,
            )

        if request.estimated_cost_usd > settings.budget_limits.approval_threshold_usd:
            return self._require_approval(
                request,
                mode,
                f"Estimated cost ${request.estimated_cost_usd:.2f} exceeds approval threshold "
                f"${settings.budget_limits.approval_threshold_usd:.2f}.",
                enqueue_if_needed=enqueue_if_needed,
                budget_remaining_usd=remaining_usd,
            )

        # 8. Autonomy mode policy
        if mode == AutonomyMode.GUIDED:
            return self._require_approval(
                request,
                mode,
                "Guided mode requires human approval before execution.",
                enqueue_if_needed=enqueue_if_needed,
                budget_remaining_usd=remaining_usd,
            )

        if (
            mode == AutonomyMode.SUPERVISED_AUTONOMOUS
            and RISK_LEVEL_ORDER[effective_risk] >= RISK_LEVEL_ORDER[RiskLevel.HIGH]
        ):
            return self._require_approval(
                request,
                mode,
                f"Supervised autonomous mode requires approval for '{effective_risk}' risk operations.",
                enqueue_if_needed=enqueue_if_needed,
                budget_remaining_usd=remaining_usd,
            )

        if mode == AutonomyMode.TRUSTED_AUTONOMOUS and effective_risk == RiskLevel.CRITICAL:
            return self._require_approval(
                request,
                mode,
                "Trusted autonomous mode still requires approval for critical-risk operations.",
                enqueue_if_needed=enqueue_if_needed,
                budget_remaining_usd=remaining_usd,
            )

        self._record_history(
            event_type="allowed",
            project_id=request.project_id,
            agent_id=request.agent_id,
            operation=request.operation,
            tool_name=request.tool_name,
            outcome=AuthorizationOutcome.ALLOW.value,
            reason=f"Authorized under {mode.value} mode",
        )
        return AuthorizationDecision(
            outcome=AuthorizationOutcome.ALLOW,
            allowed=True,
            reason=f"Authorized under {mode.value} mode.",
            mode=mode,
            matched_rule_id=matched_rule.rule_id if matched_rule else None,
            budget_remaining_usd=remaining_usd,
        )

    def execute_guarded(
        self,
        request: OperationRequest,
        fn: Callable[[], T],
    ) -> T:
        """Evaluate authorization, run `fn` only if allowed, and record usage."""
        decision = self.evaluate_operation(request, enqueue_if_needed=True)
        if not decision.allowed:
            if decision.outcome == AuthorizationOutcome.REQUIRE_APPROVAL:
                raise ApprovalRequiredError(
                    f"{decision.reason} (approval_request_id={decision.approval_request_id})"
                )
            if "rejected" in decision.reason.lower():
                raise ApprovalDeniedError(decision.reason)
            if "budget" in decision.reason.lower() or "limit" in decision.reason.lower():
                raise BudgetExceededError(decision.reason)
            raise PermissionError(decision.reason)

        result = fn()
        self.record_usage(
            project_id=request.project_id,
            agent_id=request.agent_id,
            cost_usd=request.estimated_cost_usd,
            tokens=request.estimated_tokens,
            tool_name=request.tool_name,
        )
        self._record_history(
            event_type="executed",
            project_id=request.project_id,
            agent_id=request.agent_id,
            operation=request.operation,
            tool_name=request.tool_name,
            request_id=request.approval_request_id,
            outcome="executed",
            reason="Operation executed after authorization",
        )
        return result

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _evaluate_existing_approval(
        self,
        request: OperationRequest,
        mode: AutonomyMode,
        remaining_usd: float,
    ) -> AuthorizationDecision:
        item = self._queue.get(request.approval_request_id or "")
        if item is None:
            return self._deny(
                request, mode, f"Unknown approval_request_id '{request.approval_request_id}'."
            )
        if (
            item.project_id != request.project_id
            or item.agent_id != request.agent_id
            or item.operation != request.operation
        ):
            return self._deny(
                request,
                mode,
                "Approval request scope does not match the requested operation.",
            )
        if item.status == ApprovalQueueStatus.REJECTED:
            return self._deny(
                request,
                mode,
                f"Operation was rejected (request_id={item.request_id}): {item.decision_note}",
            )
        if item.status == ApprovalQueueStatus.EXPIRED:
            return self._deny(
                request,
                mode,
                f"Approval request '{item.request_id}' has expired.",
            )
        if item.status == ApprovalQueueStatus.PENDING:
            return AuthorizationDecision(
                outcome=AuthorizationOutcome.REQUIRE_APPROVAL,
                allowed=False,
                reason=f"Approval request '{item.request_id}' is still pending.",
                mode=mode,
                approval_request_id=item.request_id,
                budget_remaining_usd=remaining_usd,
            )
        self._record_history(
            event_type="allowed",
            project_id=request.project_id,
            agent_id=request.agent_id,
            operation=request.operation,
            tool_name=request.tool_name,
            request_id=item.request_id,
            actor_id=item.decided_by,
            actor_role=item.decided_role,
            outcome=AuthorizationOutcome.ALLOW.value,
            reason=f"Authorized via approved request '{item.request_id}'",
        )
        return AuthorizationDecision(
            outcome=AuthorizationOutcome.ALLOW,
            allowed=True,
            reason=f"Authorized via approved request '{item.request_id}'.",
            mode=mode,
            approval_request_id=item.request_id,
            budget_remaining_usd=remaining_usd,
        )

    def _check_hard_budget_limits(
        self,
        request: OperationRequest,
        project_limits: BudgetLimitConfig,
        agent_policy: AgentPermissionPolicy | None,
    ) -> str | None:
        p_usage = self.get_project_usage(request.project_id)
        if p_usage.spent_cost_usd + request.estimated_cost_usd > project_limits.max_cost_usd:
            return (
                f"Project budget limit exceeded: ${p_usage.spent_cost_usd + request.estimated_cost_usd:.2f} "
                f"> ${project_limits.max_cost_usd:.2f}."
            )
        if p_usage.spent_tokens + request.estimated_tokens > project_limits.max_tokens:
            return (
                f"Project token limit exceeded: {p_usage.spent_tokens + request.estimated_tokens} "
                f"> {project_limits.max_tokens}."
            )
        if p_usage.executed_operations + 1 > project_limits.max_operations:
            return f"Project max_operations limit ({project_limits.max_operations}) exceeded."

        if agent_policy is not None and agent_policy.budget_limits is not None:
            a_limits = agent_policy.budget_limits
            a_usage = self.get_agent_usage(request.project_id, request.agent_id)
            if a_usage.spent_cost_usd + request.estimated_cost_usd > a_limits.max_cost_usd:
                return (
                    f"Agent budget limit exceeded: ${a_usage.spent_cost_usd + request.estimated_cost_usd:.2f} "
                    f"> ${a_limits.max_cost_usd:.2f}."
                )
            if a_usage.spent_tokens + request.estimated_tokens > a_limits.max_tokens:
                return (
                    f"Agent token limit exceeded: {a_usage.spent_tokens + request.estimated_tokens} "
                    f"> {a_limits.max_tokens}."
                )
            if a_usage.executed_operations + 1 > a_limits.max_operations:
                return f"Agent max_operations limit ({a_limits.max_operations}) exceeded."
        return None

    def _match_rule(
        self, request: OperationRequest, effective_risk: RiskLevel
    ) -> OperationApprovalRule | None:
        for rule in self.list_rules(project_id=request.project_id):
            if not rule.enabled:
                continue
            if not fnmatch.fnmatch(request.operation, rule.operation_pattern):
                continue
            tool_value = request.tool_name or ""
            if rule.tool_pattern != "*" and not fnmatch.fnmatch(tool_value, rule.tool_pattern):
                continue
            if RISK_LEVEL_ORDER[effective_risk] < RISK_LEVEL_ORDER[rule.min_risk_level]:
                continue
            if request.estimated_cost_usd < rule.min_cost_usd:
                continue
            return rule
        return None

    def _require_approval(
        self,
        request: OperationRequest,
        mode: AutonomyMode,
        reason: str,
        enqueue_if_needed: bool,
        matched_rule_id: str | None = None,
        budget_remaining_usd: float | None = None,
    ) -> AuthorizationDecision:
        request_id: str | None = None
        if enqueue_if_needed:
            request_id = f"apr-{uuid.uuid4().hex[:12]}"
            now = datetime.now(UTC)
            item = ApprovalQueueItem(
                request_id=request_id,
                project_id=request.project_id,
                agent_id=request.agent_id,
                operation=request.operation,
                tool_name=request.tool_name,
                risk_level=request.risk_level,
                sensitive=request.sensitive,
                estimated_cost_usd=request.estimated_cost_usd,
                estimated_tokens=request.estimated_tokens,
                reason=reason,
                status=ApprovalQueueStatus.PENDING,
                created_at=now,
                expires_at=now + timedelta(seconds=self._default_approval_ttl_seconds),
                metadata=dict(request.metadata),
            )
            self._queue[request_id] = item
            self._record_history(
                event_type="queued",
                project_id=request.project_id,
                agent_id=request.agent_id,
                operation=request.operation,
                tool_name=request.tool_name,
                request_id=request_id,
                outcome=ApprovalQueueStatus.PENDING.value,
                reason=reason,
            )
        return AuthorizationDecision(
            outcome=AuthorizationOutcome.REQUIRE_APPROVAL,
            allowed=False,
            reason=reason,
            mode=mode,
            approval_request_id=request_id,
            matched_rule_id=matched_rule_id,
            budget_remaining_usd=budget_remaining_usd,
        )

    def _deny(
        self,
        request: OperationRequest,
        mode: AutonomyMode,
        reason: str,
        matched_rule_id: str | None = None,
    ) -> AuthorizationDecision:
        self._record_history(
            event_type="denied",
            project_id=request.project_id,
            agent_id=request.agent_id,
            operation=request.operation,
            tool_name=request.tool_name,
            request_id=request.approval_request_id,
            outcome=AuthorizationOutcome.DENY.value,
            reason=reason,
        )
        return AuthorizationDecision(
            outcome=AuthorizationOutcome.DENY,
            allowed=False,
            reason=reason,
            mode=mode,
            matched_rule_id=matched_rule_id,
        )

    def _get_pending_or_raise(self, request_id: str) -> ApprovalQueueItem:
        self._expire_stale_requests()
        item = self._queue.get(request_id)
        if item is None:
            raise KeyError(f"Approval request '{request_id}' not found.")
        if item.status == ApprovalQueueStatus.EXPIRED:
            raise ApprovalExpiredError(f"Approval request '{request_id}' has expired.")
        if item.status != ApprovalQueueStatus.PENDING:
            raise ValueError(
                f"Approval request '{request_id}' is already finalized with status '{item.status}'."
            )
        return item

    def _expire_stale_requests(self) -> None:
        now = datetime.now(UTC)
        for item in self._queue.values():
            if (
                item.status == ApprovalQueueStatus.PENDING
                and item.expires_at is not None
                and now >= item.expires_at
            ):
                item.status = ApprovalQueueStatus.EXPIRED
                self._record_history(
                    event_type="expired",
                    project_id=item.project_id,
                    agent_id=item.agent_id,
                    operation=item.operation,
                    tool_name=item.tool_name,
                    request_id=item.request_id,
                    outcome=ApprovalQueueStatus.EXPIRED.value,
                    reason="Approval request expired before decision",
                )

    def _record_history(
        self,
        *,
        event_type: str,
        project_id: str,
        agent_id: str,
        operation: str,
        tool_name: str | None = None,
        request_id: str | None = None,
        actor_id: str | None = None,
        actor_role: str | None = None,
        outcome: str,
        reason: str = "",
    ) -> None:
        self._history.append(
            ApprovalHistoryEntry(
                event_id=f"ev-{uuid.uuid4().hex[:12]}",
                event_type=event_type,
                project_id=project_id,
                agent_id=agent_id,
                operation=operation,
                tool_name=tool_name,
                request_id=request_id,
                actor_id=actor_id,
                actor_role=actor_role,
                outcome=outcome,
                reason=reason,
            )
        )

    @staticmethod
    def _matches_any(value: str, patterns: list[str]) -> bool:
        return any(fnmatch.fnmatch(value, pat) for pat in patterns)


_default_manager = AutonomyApprovalManager()


def get_autonomy_approval_manager() -> AutonomyApprovalManager:
    """Return the singleton AutonomyApprovalManager instance."""
    return _default_manager
