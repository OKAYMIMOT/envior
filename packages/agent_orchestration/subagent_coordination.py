"""LM-10 — Dynamic Subagent Coordination Engine.

Extends ENVIOR's existing `DynamicSubagentDelegator` (PR IA-04) and shared
`ModelSessionManager` (LM-05) so that:
- Independent subtasks are delegated to specialist agents in DAG waves.
- Conflicting file/path writes are rejected before execution (`FileConflictError`).
- Agents are bound to allowed specialist profiles by policy (`AgentProfilePolicy`),
  preserving their tools and permissions regardless of model selection.
- Profile switches across subtasks are recorded in `ProfileSwitchTrace`.
- Multiple logical subagents share a bounded number of model sessions via
  `ModelSessionManager` rather than spawning one model process per agent.
- Structured outputs are aggregated and failed subtasks can be recovered.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from typing import Any

from packages.agent_orchestration.subagent_delegation import (
    DelegationError,
    DynamicSubagentDelegator,
    SubagentExecutionContext,
    SubagentHandler,
)
from packages.common_models.agent_contracts import AgentRole
from packages.common_models.subagent_coordination import (
    AgentProfilePolicy,
    CoordinatedExecutionReport,
    CoordinatedSubtaskSpec,
    CoordinationPlanRecord,
    ProfileSwitchTrace,
    SharedModelUsageSummary,
)
from packages.common_models.subagent_delegation import SubtaskObjectiveSpec
from workers.intelligence.model_session_manager import ModelSessionManager

__all__ = [
    "DEFAULT_AGENT_PROFILE_POLICIES",
    "DEFAULT_PROFILE_MODEL_MAP",
    "DynamicSubagentCoordinator",
    "UnauthorizedProfileError",
]


class UnauthorizedProfileError(PermissionError):
    """Raised when an agent attempts to use a specialist profile outside its policy."""


DEFAULT_PROFILE_MODEL_MAP: dict[str, str] = {
    "general_coordinator": "qwen2.5:14b",
    "research_synthesis": "qwen2.5:14b",
    "coding_implementation": "qwen2.5-coder:14b",
    "repo_architecture_analysis": "qwen2.5-coder:14b",
    "debugging_repair": "qwen2.5-coder:14b",
    "structured_extraction": "qwen2.5:14b",
    "review_critique": "qwen2.5-coder:14b",
}


DEFAULT_AGENT_PROFILE_POLICIES: dict[AgentRole, AgentProfilePolicy] = {
    AgentRole.PRODUCT_ANALYST: AgentProfilePolicy(
        role=AgentRole.PRODUCT_ANALYST,
        allowed_profiles=["general_coordinator", "research_synthesis", "structured_extraction"],
        default_profile="general_coordinator",
        notes="Intent classification, decomposition, and structured product synthesis.",
    ),
    AgentRole.RESEARCH_EVIDENCE_ANALYST: AgentProfilePolicy(
        role=AgentRole.RESEARCH_EVIDENCE_ANALYST,
        allowed_profiles=["research_synthesis", "structured_extraction", "general_coordinator"],
        default_profile="research_synthesis",
        notes="Evidence-backed research synthesis and source comparison.",
    ),
    AgentRole.REPO_REVERSE_ENGINEER: AgentProfilePolicy(
        role=AgentRole.REPO_REVERSE_ENGINEER,
        allowed_profiles=[
            "repo_architecture_analysis",
            "structured_extraction",
            "research_synthesis",
        ],
        default_profile="repo_architecture_analysis",
        notes="Codebase structure, dependency, and architecture extraction.",
    ),
    AgentRole.REQUIREMENTS_ENGINEER: AgentProfilePolicy(
        role=AgentRole.REQUIREMENTS_ENGINEER,
        allowed_profiles=["general_coordinator", "structured_extraction", "research_synthesis"],
        default_profile="structured_extraction",
        notes="Structured requirement extraction and traceability.",
    ),
    AgentRole.ARCHITECT: AgentProfilePolicy(
        role=AgentRole.ARCHITECT,
        allowed_profiles=[
            "repo_architecture_analysis",
            "general_coordinator",
            "review_critique",
        ],
        default_profile="repo_architecture_analysis",
        notes="Architecture design and interface mapping.",
    ),
    AgentRole.DATA_SCHEMA_ENGINEER: AgentProfilePolicy(
        role=AgentRole.DATA_SCHEMA_ENGINEER,
        allowed_profiles=["structured_extraction", "coding_implementation"],
        default_profile="structured_extraction",
        notes="Data models, schemas, and contract normalization.",
    ),
    AgentRole.BACKEND_ENGINEER: AgentProfilePolicy(
        role=AgentRole.BACKEND_ENGINEER,
        allowed_profiles=[
            "coding_implementation",
            "debugging_repair",
            "structured_extraction",
        ],
        default_profile="coding_implementation",
        notes="Backend implementation, refactoring, and targeted repair.",
    ),
    AgentRole.FRONTEND_UX_ENGINEER: AgentProfilePolicy(
        role=AgentRole.FRONTEND_UX_ENGINEER,
        allowed_profiles=["coding_implementation", "structured_extraction", "review_critique"],
        default_profile="coding_implementation",
        notes="UI/UX component implementation and design compliance.",
    ),
    AgentRole.INTEGRATION_ENGINEER: AgentProfilePolicy(
        role=AgentRole.INTEGRATION_ENGINEER,
        allowed_profiles=[
            "coding_implementation",
            "repo_architecture_analysis",
            "debugging_repair",
        ],
        default_profile="coding_implementation",
        notes="Cross-service integration and API wiring.",
    ),
    AgentRole.TEST_ENGINEER: AgentProfilePolicy(
        role=AgentRole.TEST_ENGINEER,
        allowed_profiles=["debugging_repair", "coding_implementation", "review_critique"],
        default_profile="debugging_repair",
        notes="Deterministic test execution, test design, and failure diagnosis.",
    ),
    AgentRole.SECURITY_REVIEWER: AgentProfilePolicy(
        role=AgentRole.SECURITY_REVIEWER,
        allowed_profiles=["review_critique", "repo_architecture_analysis"],
        default_profile="review_critique",
        notes="Security boundary review and vulnerability critique.",
    ),
    AgentRole.PERFORMANCE_RELIABILITY_ENGINEER: AgentProfilePolicy(
        role=AgentRole.PERFORMANCE_RELIABILITY_ENGINEER,
        allowed_profiles=["debugging_repair", "repo_architecture_analysis", "review_critique"],
        default_profile="debugging_repair",
        notes="Performance analysis, reliability profiling, and repair.",
    ),
    AgentRole.RELEASE_OPS_ENGINEER: AgentProfilePolicy(
        role=AgentRole.RELEASE_OPS_ENGINEER,
        allowed_profiles=["general_coordinator", "structured_extraction", "debugging_repair"],
        default_profile="general_coordinator",
        notes="Release readiness, operational checks, and structured summaries.",
    ),
    AgentRole.INDEPENDENT_VERIFIER: AgentProfilePolicy(
        role=AgentRole.INDEPENDENT_VERIFIER,
        allowed_profiles=["review_critique", "structured_extraction"],
        default_profile="review_critique",
        notes="Independent requirement and acceptance verification.",
    ),
}


class DynamicSubagentCoordinator:
    """Coordinates specialist subagents over shared local model sessions."""

    def __init__(
        self,
        *,
        delegator: DynamicSubagentDelegator | None = None,
        session_manager: ModelSessionManager | None = None,
        policies: dict[AgentRole, AgentProfilePolicy] | None = None,
        profile_model_map: dict[str, str] | None = None,
    ) -> None:
        self._delegator = delegator or DynamicSubagentDelegator()
        self._session_manager = session_manager or ModelSessionManager()
        self._policies: dict[AgentRole, AgentProfilePolicy] = dict(
            policies or DEFAULT_AGENT_PROFILE_POLICIES
        )
        self._profile_model_map: dict[str, str] = dict(
            profile_model_map or DEFAULT_PROFILE_MODEL_MAP
        )
        self._lock = threading.RLock()
        self._plans: dict[str, CoordinationPlanRecord] = {}
        self._role_last_profile: dict[AgentRole, str] = {}
        self._traces_by_plan: dict[str, list[ProfileSwitchTrace]] = {}
        self._routing_by_plan: dict[str, dict[str, dict[str, Any]]] = {}
        self._recovery_by_plan: dict[str, list[dict[str, Any]]] = {}
        self._all_traces: list[ProfileSwitchTrace] = []

    @property
    def delegator(self) -> DynamicSubagentDelegator:
        return self._delegator

    @property
    def session_manager(self) -> ModelSessionManager:
        return self._session_manager

    def list_policies(self) -> list[AgentProfilePolicy]:
        """Return all configured agent-to-specialist-profile policies."""
        return list(self._policies.values())

    def get_policy(self, role: AgentRole) -> AgentProfilePolicy:
        """Return the specialist profile policy for an agent role."""
        policy = self._policies.get(role)
        if policy is None:
            raise DelegationError(f"No specialist profile policy configured for role '{role}'.")
        return policy

    def resolve_profile_and_model(
        self,
        role: AgentRole,
        requested_profile: str | None = None,
        model_id_override: str | None = None,
    ) -> tuple[str, str]:
        """Validate requested specialist profile against policy and resolve local model ID."""
        policy = self.get_policy(role)
        profile_id = requested_profile or policy.default_profile
        if profile_id not in policy.allowed_profiles:
            raise UnauthorizedProfileError(
                f"Agent role '{role.value}' is not permitted to use specialist profile "
                f"'{profile_id}'. Allowed profiles: {policy.allowed_profiles}"
            )
        model_id = model_id_override or self._profile_model_map.get(
            profile_id, "qwen2.5-coder:14b"
        )
        return profile_id, model_id

    def create_coordination_plan(
        self,
        *,
        parent_task_id: str,
        parent_workflow_id: str,
        parent_objective: str,
        subtasks: list[CoordinatedSubtaskSpec],
        parent_context: dict[str, Any] | None = None,
        max_parallel: int = 4,
    ) -> CoordinationPlanRecord:
        """Validate policies, DAG dependencies, and write conflicts to create a plan."""
        subtask_profiles: dict[str, str] = {}
        subtask_models: dict[str, str] = {}
        subtask_roles: dict[str, AgentRole] = {}
        delegation_specs: list[SubtaskObjectiveSpec] = []

        for spec in subtasks:
            profile_id, model_id = self.resolve_profile_and_model(
                spec.role,
                requested_profile=spec.specialist_profile_id,
                model_id_override=spec.model_id_override,
            )
            subtask_profiles[spec.subtask_id] = profile_id
            subtask_models[spec.subtask_id] = model_id
            subtask_roles[spec.subtask_id] = spec.role

            enriched_context = dict(spec.scoped_context)
            enriched_context.update(
                {
                    "specialist_profile_id": profile_id,
                    "resolved_model_id": model_id,
                    "task_category": spec.task_category,
                }
            )
            input_payload = dict(spec.input_payload)
            input_payload.setdefault("objective", spec.objective)
            delegation_specs.append(
                SubtaskObjectiveSpec(
                    subtask_id=spec.subtask_id,
                    title=spec.title,
                    objective=spec.objective,
                    role=spec.role,
                    required_capabilities=list(spec.required_capabilities),
                    depends_on=list(spec.depends_on),
                    owned_paths=list(spec.owned_paths),
                    isolation_mode=spec.workspace_mode,
                    conflict_policy=spec.conflict_policy,
                    input_payload=input_payload,
                    scoped_context=enriched_context,
                    timeout_seconds=spec.timeout_seconds,
                    priority=spec.priority,
                )
            )

        delegation_plan = self._delegator.create_delegation_plan(
            parent_task_id=parent_task_id,
            parent_workflow_id=parent_workflow_id,
            parent_objective=parent_objective,
            parent_context=parent_context,
            subtasks=delegation_specs,
            max_parallel=max_parallel,
        )

        record = CoordinationPlanRecord(
            plan_id=delegation_plan.plan_id,
            parent_task_id=parent_task_id,
            parent_workflow_id=parent_workflow_id,
            parent_objective=parent_objective,
            subtask_profiles=subtask_profiles,
            subtask_models=subtask_models,
            subtask_roles=subtask_roles,
            execution_order=list(delegation_plan.topological_order),
            parallel_waves=[list(w) for w in delegation_plan.parallel_waves],
        )
        with self._lock:
            self._plans[record.plan_id] = record
            self._traces_by_plan[record.plan_id] = []
            self._routing_by_plan[record.plan_id] = {}
            self._recovery_by_plan[record.plan_id] = []
        return record

    def list_plans(self) -> list[CoordinationPlanRecord]:
        """List all coordination plans."""
        with self._lock:
            return list(self._plans.values())

    def get_plan(self, plan_id: str) -> CoordinationPlanRecord | None:
        """Return a single coordination plan by plan_id."""
        with self._lock:
            return self._plans.get(plan_id)

    def execute_plan(
        self,
        plan_id: str,
        *,
        handlers: dict[str, SubagentHandler] | None = None,
        default_handler: Callable[[SubagentExecutionContext], dict[str, Any]] | None = None,
    ) -> CoordinatedExecutionReport:
        """Execute a coordination plan using shared model sessions and profile tracing."""
        with self._lock:
            plan = self._plans.get(plan_id)
        if plan is None:
            raise KeyError(f"Unknown coordination plan '{plan_id}'.")

        wrapped_handlers: dict[str, SubagentHandler] = {}
        for subtask_id, profile_id in plan.subtask_profiles.items():
            model_id = plan.subtask_models[subtask_id]
            inner_handler = (handlers or {}).get(subtask_id) or default_handler
            wrapped_handlers[subtask_id] = self._make_shared_session_handler(
                plan_id=plan_id,
                subtask_id=subtask_id,
                profile_id=profile_id,
                model_id=model_id,
                inner_handler=inner_handler,
            )

        delegation_result = self._delegator.execute_plan(
            plan_id,
            handlers=wrapped_handlers,
        )

        with self._lock:
            traces = list(self._traces_by_plan.get(plan_id, []))
            routing = dict(self._routing_by_plan.get(plan_id, {}))
            recoveries = list(self._recovery_by_plan.get(plan_id, []))

        usage_summary = self._build_shared_usage_summary(traces)
        return CoordinatedExecutionReport(
            plan_id=plan_id,
            parent_task_id=plan.parent_task_id,
            parent_workflow_id=plan.parent_workflow_id,
            status=delegation_result.status,
            delegation_result=delegation_result,
            profile_switches=traces,
            shared_model_usage=usage_summary,
            subtask_routing=routing,
            recovery_actions=recoveries,
        )

    def recover_subtask(
        self,
        plan_id: str,
        subtask_id: str,
        *,
        action: str = "retry",
        handler: SubagentHandler | None = None,
    ) -> dict[str, Any]:
        """Recover a failed or blocked subtask via retry or skip."""
        with self._lock:
            plan = self._plans.get(plan_id)
        if plan is None:
            raise KeyError(f"Unknown coordination plan '{plan_id}'.")

        rec = self._delegator.recover_subtask(
            plan_id,
            subtask_id,
            strategy=action,
        )
        result_payload: dict[str, Any] = rec.model_dump(mode="json")
        if handler is not None and action == "retry":
            reexec = self.execute_plan(plan_id, handlers={subtask_id: handler})
            result_payload = {
                "subtask_id": subtask_id,
                "status": reexec.status,
                "recovered_record": rec.model_dump(mode="json"),
            }
        with self._lock:
            self._recovery_by_plan.setdefault(plan_id, []).append(
                {
                    "subtask_id": subtask_id,
                    "action": action,
                    "result": result_payload,
                }
            )
        return result_payload

    def get_shared_session_summary(self) -> SharedModelUsageSummary:
        """Return cumulative shared model session usage across all coordinated runs."""
        with self._lock:
            traces = list(self._all_traces)
        return self._build_shared_usage_summary(traces)

    def _make_shared_session_handler(
        self,
        *,
        plan_id: str,
        subtask_id: str,
        profile_id: str,
        model_id: str,
        inner_handler: SubagentHandler | None,
    ) -> SubagentHandler:
        def _handler(ctx: SubagentExecutionContext) -> dict[str, Any]:
            existing_session = self._session_manager.get_active_session_for_model(model_id)
            reused = existing_session is not None
            session = self._session_manager.load_model(model_id)
            req = self._session_manager.submit_request(
                agent_id=ctx.subagent_id,
                model_id=model_id,
                timeout_seconds=ctx.timeout_seconds,
                metadata={
                    "plan_id": plan_id,
                    "subtask_id": subtask_id,
                    "specialist_profile_id": profile_id,
                },
            )

            with self._lock:
                prev_profile = self._role_last_profile.get(ctx.role)
                self._role_last_profile[ctx.role] = profile_id
                trace = ProfileSwitchTrace(
                    trace_id=f"ptrace-{uuid.uuid4().hex[:10]}",
                    plan_id=plan_id,
                    subtask_id=subtask_id,
                    subagent_id=ctx.subagent_id,
                    role=ctx.role,
                    from_profile_id=prev_profile,
                    to_profile_id=profile_id,
                    model_id=model_id,
                    session_id=session.session_id,
                    reused_session=reused,
                    routing_reason=(
                        f"Reused shared session {session.session_id}"
                        if reused
                        else f"Loaded shared session {session.session_id}"
                    ),
                )
                self._traces_by_plan.setdefault(plan_id, []).append(trace)
                self._all_traces.append(trace)
                self._routing_by_plan.setdefault(plan_id, {})[subtask_id] = {
                    "profile_id": profile_id,
                    "model_id": model_id,
                    "session_id": session.session_id,
                    "reused_session": reused,
                    "allowed_tools_preserved": list(ctx.allowed_tools),
                }

            try:
                if inner_handler is not None:
                    result = inner_handler(ctx)
                else:
                    result = {
                        "summary": (
                            f"Completed subtask '{subtask_id}' via specialist profile "
                            f"'{profile_id}' on shared model '{model_id}'."
                        ),
                        "artifacts": [],
                        "evidence_refs": [
                            f"profile:{profile_id}",
                            f"model:{model_id}",
                            f"session:{session.session_id}",
                        ],
                        "status": "completed",
                    }
                self._session_manager.complete_request(req.request_id)
                return result
            except Exception as exc:
                self._session_manager.complete_request(req.request_id, error=str(exc))
                raise

        return _handler

    def _build_shared_usage_summary(
        self,
        traces: list[ProfileSwitchTrace],
    ) -> SharedModelUsageSummary:
        sessions_by_model: dict[str, list[str]] = {}
        agents_by_session: dict[str, list[str]] = {}
        distinct_agents: set[str] = set()
        distinct_models: set[str] = set()
        distinct_sessions: set[str] = set()
        reuse_count = 0

        for trace in traces:
            distinct_agents.add(trace.subagent_id)
            distinct_models.add(trace.model_id)
            if trace.session_id:
                distinct_sessions.add(trace.session_id)
                model_sessions = sessions_by_model.setdefault(trace.model_id, [])
                if trace.session_id not in model_sessions:
                    model_sessions.append(trace.session_id)
                session_agents = agents_by_session.setdefault(trace.session_id, [])
                if trace.subagent_id not in session_agents:
                    session_agents.append(trace.subagent_id)
            if trace.reused_session:
                reuse_count += 1

        metrics = self._session_manager.get_metrics()
        total = len(traces)
        ratio = round(reuse_count / total, 4) if total > 0 else 0.0
        return SharedModelUsageSummary(
            total_subtasks=total,
            distinct_agents=len(distinct_agents),
            distinct_models_used=len(distinct_models),
            distinct_sessions_used=len(distinct_sessions),
            session_reuse_count=reuse_count,
            duplicate_loads_prevented=metrics.duplicate_loads_prevented,
            session_reuse_ratio=ratio,
            sessions_by_model=sessions_by_model,
            agents_by_session=agents_by_session,
        )
