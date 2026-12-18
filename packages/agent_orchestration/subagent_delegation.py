"""PR IA-04 — Dynamic Subagent Delegation engine.

Allows a parent orchestrator to dynamically decompose objectives, select
specialist roles, construct dependency graphs, enforce strict context and
workspace isolation, execute independent subagents in parallel, validate
structured outputs and handoffs, handle blockers/timeouts/cancellations,
and recover the parent workflow after subtask failures.

Reuses existing ENVIOR modules:
- `packages.agent_orchestration.agent_contracts` (AgentContractEngine, ROLE_REGISTRY, L3_VERIFIED_CAPABILITIES)
- `packages.agent_orchestration.task_assignment` (ContractValidationError, ExecutionUsage, TaskBudget)
- `workers.foundry.dependency_scheduler` (DependencyAwareScheduler, TaskDAG, detect_ownership_conflict)
- `packages.network_orchestration.specialist_selection` (SpecialistSelector, SpecialistProfile, SelectionCriteria)
"""

from __future__ import annotations

import copy
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from packages.agent_orchestration.agent_contracts import (
    L3_VERIFIED_CAPABILITIES,
    ROLE_REGISTRY,
    AgentContractEngine,
    FileConflictError,
    validate_typed_payload,
)
from packages.agent_orchestration.task_assignment import (
    ContractValidationError,
    ExecutionUsage,
)
from packages.common_models.agent_contracts import (
    AgentHandoff,
    AgentRole,
    ConflictPolicy,
    FileConflict,
    RetryEscalationPolicy,
    RetryOutcome,
    TypedContractSchema,
)
from packages.common_models.dependency_scheduler import (
    OwnershipScope,
    ResourcePoolLimits,
    ScheduledTaskSpec,
    TaskStatus,
)
from packages.common_models.subagent_delegation import (
    AggregatedDelegationResult,
    BlockerReport,
    BlockerSeverity,
    DelegationPlan,
    SpecialistSelectionRecord,
    SubagentStatus,
    SubagentTaskRecord,
    SubtaskObjectiveSpec,
    WorkspaceConflictRecord,
    WorkspaceIsolationMode,
    default_subagent_input_schema,
    default_subagent_output_schema,
)
from packages.network_orchestration.specialist_selection import (
    SelectionCriteria,
    SpecialistProfile,
    SpecialistSelector,
)
from workers.foundry.dependency_scheduler import (
    CyclicDependencyError,
    DependencyAwareScheduler,
    TaskDAG,
    UnknownDependencyError,
    detect_ownership_conflict,
)

__all__ = [
    "L3_VERIFIED_CAPABILITIES",
    "DelegationError",
    "DynamicSubagentDelegator",
    "ObjectiveBoundaryError",
    "SubagentExecutionContext",
    "SubagentHandler",
]


class DelegationError(RuntimeError):
    """Base error for dynamic subagent delegation failures."""


class ObjectiveBoundaryError(PermissionError):
    """Raised when a subagent attempts to redefine the parent objective."""


@dataclass(frozen=True)
class SubagentExecutionContext:
    """Strictly scoped execution context passed to a single subagent.

    Guarantees a subagent receives ONLY its assigned objective, scoped context,
    validated inputs, upstream handoff payloads from declared dependencies,
    and bounded tool/workspace metadata—never full parent history or sibling data.
    """

    plan_id: str
    subtask_id: str
    parent_task_id: str
    parent_workflow_id: str
    subagent_id: str
    role: AgentRole
    objective: str
    scoped_context: dict[str, Any] = field(default_factory=dict)
    input_payload: dict[str, Any] = field(default_factory=dict)
    upstream_handoffs: dict[str, dict[str, Any]] = field(default_factory=dict)
    owned_paths: tuple[str, ...] = ()
    assigned_workspace: str | None = None
    assigned_branch: str | None = None
    allowed_tools: tuple[str, ...] = ()
    timeout_seconds: float = 60.0


SubagentHandler = Callable[[SubagentExecutionContext], dict[str, Any]]


def _build_specialist_profiles() -> list[SpecialistProfile]:
    """Map ENVIOR's canonical ROLE_REGISTRY into SpecialistProfile records."""
    profiles: list[SpecialistProfile] = []
    for role, spec in ROLE_REGISTRY.items():
        caps = tuple(
            sorted(
                set(spec.default_scope.allowed_tools)
                | set(spec.default_scope.allowed_actions)
                | {role.value}
            )
        )
        task_types = (
            role.value,
            "engineering",
            "analysis" if not spec.default_scope.allow_write else "implementation",
        )
        profiles.append(
            SpecialistProfile(
                specialist_id=role.value,
                name=spec.title,
                supported_task_types=task_types,
                capabilities=caps,
                cost_per_unit=spec.default_budget.max_cost_usd,
                evidence_score=0.9 if spec.requires_independent_review else 0.85,
                available=True,
                is_fallback=(role == AgentRole.BACKEND_ENGINEER),
            )
        )
    return profiles


def _default_subagent_handler(ctx: SubagentExecutionContext) -> dict[str, Any]:
    """Deterministic fallback handler for testing and dry-run plan execution."""
    return {
        "summary": f"{ctx.role.value} completed '{ctx.objective}'",
        "artifacts": [f"artifact://{ctx.plan_id}/{ctx.subtask_id}/result.json"],
        "evidence_refs": [f"ev://{ctx.plan_id}/{ctx.subtask_id}"],
        "status": "completed",
    }


def _compute_parallel_waves(dag: TaskDAG) -> list[list[str]]:
    """Group DAG tasks into topological execution waves of independent tasks."""
    order = dag.topological_order()
    depth: dict[str, int] = {}
    for task_id in order:
        spec = dag.tasks[task_id]
        if not spec.dependencies:
            depth[task_id] = 0
        else:
            depth[task_id] = 1 + max(depth[dep] for dep in spec.dependencies)
    if not depth:
        return []
    max_depth = max(depth.values())
    waves: list[list[str]] = [[] for _ in range(max_depth + 1)]
    for task_id in order:
        waves[depth[task_id]].append(task_id)
    return waves


def _is_ancestor(dag: TaskDAG, candidate_ancestor: str, node: str) -> bool:
    """Return True if `candidate_ancestor` is a transitive dependency of `node`."""
    return node in dag.descendants(candidate_ancestor)


@dataclass
class _PlanRuntimeState:
    """Internal mutable runtime container for a delegation plan."""

    plan: DelegationPlan
    specs: dict[str, SubtaskObjectiveSpec]
    dag: TaskDAG
    output_schemas: dict[str, TypedContractSchema]
    input_payloads: dict[str, dict[str, Any]]
    max_parallel: int = 4
    handoffs: list[AgentHandoff] = field(default_factory=list)


class DynamicSubagentDelegator:
    """Orchestrates dynamic specialist subagent creation, execution, and recovery."""

    def __init__(
        self,
        contract_engine: AgentContractEngine | None = None,
        specialist_selector: SpecialistSelector | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._contract_engine = contract_engine or AgentContractEngine()
        self._selector = specialist_selector or SpecialistSelector()
        self._specialist_profiles = _build_specialist_profiles()
        self._plans: dict[str, _PlanRuntimeState] = {}

    @property
    def contract_engine(self) -> AgentContractEngine:
        return self._contract_engine

    # ------------------------------------------------------------------
    # 1. Task decomposition
    # ------------------------------------------------------------------

    def decompose_objective(
        self,
        parent_objective: str,
        *,
        parent_context: dict[str, Any] | None = None,
        roles: list[AgentRole] | None = None,
    ) -> list[SubtaskObjectiveSpec]:
        """Decompose a parent objective into role-scoped specialist subtasks.

        Each generated subtask receives only the slice of context relevant to its
        stage rather than the entire parent context.
        """
        ctx = dict(parent_context or {})
        selected_roles = roles or [
            AgentRole.ARCHITECT,
            AgentRole.BACKEND_ENGINEER,
            AgentRole.TEST_ENGINEER,
        ]
        specs: list[SubtaskObjectiveSpec] = []
        previous_id: str | None = None
        for idx, role in enumerate(selected_roles, start=1):
            subtask_id = f"subtask-{idx}-{role.value}"
            role_spec = ROLE_REGISTRY[role]
            # Scope context to only keys explicitly tagged for this role or shared metadata
            scoped: dict[str, Any] = {}
            if "project_id" in ctx:
                scoped["project_id"] = ctx["project_id"]
            role_slice = ctx.get(role.value)
            if isinstance(role_slice, dict):
                scoped.update(role_slice)
            depends_on = [previous_id] if previous_id is not None else []
            specs.append(
                SubtaskObjectiveSpec(
                    subtask_id=subtask_id,
                    title=f"{role_spec.title}: {parent_objective[:60]}",
                    objective=f"[{role_spec.title}] {parent_objective}",
                    role=role,
                    depends_on=depends_on,
                    scoped_context=scoped,
                    owned_paths=list(role_spec.default_scope.allowed_path_prefixes[:1]),
                )
            )
            previous_id = subtask_id
        return specs

    # ------------------------------------------------------------------
    # 2. Specialist selection
    # ------------------------------------------------------------------

    def select_specialist(self, spec: SubtaskObjectiveSpec) -> SpecialistSelectionRecord:
        """Select the best specialist role for a subtask with explainable reasoning."""
        if spec.role is not None:
            return SpecialistSelectionRecord(
                subtask_id=spec.subtask_id,
                selected_role=spec.role,
                explicitly_pinned=True,
                used_fallback=False,
                score=1.0,
                explanation=f"Explicitly assigned to specialist role '{spec.role.value}'.",
            )

        task_type = "implementation" if spec.owned_paths else "engineering"
        criteria = SelectionCriteria(
            task_type=task_type,
            required_capabilities=tuple(spec.required_capabilities),
            allow_fallback=True,
        )
        result = self._selector.select(self._specialist_profiles, criteria)
        if result.selected is None:
            selected_role = AgentRole.BACKEND_ENGINEER
            score = 0.0
            used_fallback = True
            explanation = f"Fallback to '{selected_role.value}': {result.explanation}"
        else:
            selected_role = AgentRole(result.selected.specialist_id)
            used_fallback = result.used_fallback
            matched = [c for c in result.candidates if c.specialist_id == result.selected.specialist_id]
            score = round(min(1.0, max(0.0, matched[0].score)) if matched else 0.5, 4)
            explanation = result.explanation

        return SpecialistSelectionRecord(
            subtask_id=spec.subtask_id,
            selected_role=selected_role,
            explicitly_pinned=False,
            used_fallback=used_fallback,
            score=score,
            explanation=explanation,
        )

    # ------------------------------------------------------------------
    # 3. Parent-child delegation plan & dependency graph generation
    # ------------------------------------------------------------------

    def create_delegation_plan(
        self,
        *,
        parent_task_id: str,
        parent_objective: str,
        subtasks: list[SubtaskObjectiveSpec] | None = None,
        parent_workflow_id: str = "wf-default",
        parent_context: dict[str, Any] | None = None,
        auto_decompose_roles: list[AgentRole] | None = None,
        max_parallel: int = 4,
        plan_id: str | None = None,
    ) -> DelegationPlan:
        """Create a validated parent-child delegation plan with DAG & conflict checks."""
        with self._lock:
            resolved_plan_id = plan_id or f"del-{uuid.uuid4().hex[:10]}"
            resolved_specs = (
                list(subtasks)
                if subtasks is not None
                else self.decompose_objective(
                    parent_objective,
                    parent_context=parent_context,
                    roles=auto_decompose_roles,
                )
            )
            if not resolved_specs:
                raise DelegationError("Delegation plan must contain at least one subtask.")

            seen_ids: set[str] = set()
            for spec in resolved_specs:
                if spec.subtask_id in seen_ids:
                    raise DelegationError(f"Duplicate subtask_id '{spec.subtask_id}'.")
                seen_ids.add(spec.subtask_id)

            # Build and validate acyclic DAG using ENVIOR's TaskDAG
            dag = TaskDAG()
            dag_specs: list[ScheduledTaskSpec] = []
            for spec in resolved_specs:
                dag_specs.append(
                    ScheduledTaskSpec(
                        task_id=spec.subtask_id,
                        name=spec.title,
                        dependencies=list(spec.depends_on),
                        estimated_duration_ms=max(1, int(spec.estimated_duration_seconds * 1000)),
                        priority=spec.priority,
                        ownership=OwnershipScope(write_files=list(spec.owned_paths)),
                    )
                )
            try:
                dag.add_tasks(dag_specs)
            except (CyclicDependencyError, UnknownDependencyError):
                raise

            topo_order = dag.topological_order()
            waves = _compute_parallel_waves(dag)

            # Specialist selection
            selections: list[SpecialistSelectionRecord] = []
            selected_roles: dict[str, AgentRole] = {}
            for spec in resolved_specs:
                sel = self.select_specialist(spec)
                selections.append(sel)
                selected_roles[spec.subtask_id] = sel.selected_role

            # Workspace conflict detection & prevention for potentially concurrent tasks
            workspace_conflicts: list[WorkspaceConflictRecord] = []
            file_conflicts: list[FileConflict] = []
            assigned_workspaces: dict[str, str] = {}
            assigned_branches: dict[str, str] = {}

            spec_map = {s.subtask_id: s for s in resolved_specs}
            for i, spec_a in enumerate(resolved_specs):
                if spec_a.isolation_mode == WorkspaceIsolationMode.ISOLATED_WORKSPACE:
                    assigned_workspaces[spec_a.subtask_id] = (
                        f"workspaces/subagents/{resolved_plan_id}/{spec_a.subtask_id}"
                    )
                elif spec_a.isolation_mode == WorkspaceIsolationMode.BRANCH_OWNERSHIP:
                    assigned_branches[spec_a.subtask_id] = (
                        f"subagent/{resolved_plan_id}/{spec_a.subtask_id}"
                    )

                for spec_b in resolved_specs[i + 1 :]:
                    # Dependent tasks never run simultaneously
                    if _is_ancestor(dag, spec_a.subtask_id, spec_b.subtask_id) or _is_ancestor(
                        dag, spec_b.subtask_id, spec_a.subtask_id
                    ):
                        continue
                    scope_a = OwnershipScope(write_files=list(spec_a.owned_paths))
                    scope_b = OwnershipScope(write_files=list(spec_b.owned_paths))
                    conflict_result = detect_ownership_conflict(scope_a, scope_b)
                    if conflict_result is None:
                        continue
                    _, overlap_reasons = conflict_result

                    # Determine conflict resolution strategy
                    both_isolated = (
                        spec_a.isolation_mode == WorkspaceIsolationMode.ISOLATED_WORKSPACE
                        and spec_b.isolation_mode == WorkspaceIsolationMode.ISOLATED_WORKSPACE
                    )
                    both_branched = (
                        spec_a.isolation_mode == WorkspaceIsolationMode.BRANCH_OWNERSHIP
                        and spec_b.isolation_mode == WorkspaceIsolationMode.BRANCH_OWNERSHIP
                    )
                    if both_isolated:
                        assigned_workspaces.setdefault(
                            spec_a.subtask_id,
                            f"workspaces/subagents/{resolved_plan_id}/{spec_a.subtask_id}",
                        )
                        assigned_workspaces.setdefault(
                            spec_b.subtask_id,
                            f"workspaces/subagents/{resolved_plan_id}/{spec_b.subtask_id}",
                        )
                        workspace_conflicts.append(
                            WorkspaceConflictRecord(
                                subtask_a=spec_a.subtask_id,
                                subtask_b=spec_b.subtask_id,
                                overlapping_paths=overlap_reasons,
                                resolution="isolated_workspace",
                                detail="Assigned isolated workspaces; explicit integration step required.",
                            )
                        )
                    elif both_branched:
                        assigned_branches.setdefault(
                            spec_a.subtask_id, f"subagent/{resolved_plan_id}/{spec_a.subtask_id}"
                        )
                        assigned_branches.setdefault(
                            spec_b.subtask_id, f"subagent/{resolved_plan_id}/{spec_b.subtask_id}"
                        )
                        workspace_conflicts.append(
                            WorkspaceConflictRecord(
                                subtask_a=spec_a.subtask_id,
                                subtask_b=spec_b.subtask_id,
                                overlapping_paths=overlap_reasons,
                                resolution="branch_ownership",
                                detail="Assigned isolated Git branches; merge integration step required.",
                            )
                        )
                    elif (
                        spec_a.conflict_policy == ConflictPolicy.FAIL_FAST
                        or spec_b.conflict_policy == ConflictPolicy.FAIL_FAST
                    ):
                        fc = FileConflict(
                            requested_path=spec_b.owned_paths[0] if spec_b.owned_paths else "",
                            conflicting_path=spec_a.owned_paths[0] if spec_a.owned_paths else "",
                            owning_task_id=spec_a.subtask_id,
                            owning_agent_id=f"subagent-{resolved_plan_id}-{spec_a.subtask_id}",
                            policy_applied=ConflictPolicy.FAIL_FAST,
                            resolution="blocked",
                        )
                        raise FileConflictError(
                            f"Workspace conflict between concurrent subtasks '{spec_a.subtask_id}' "
                            f"and '{spec_b.subtask_id}': {'; '.join(overlap_reasons)}",
                            conflicts=[fc],
                        )
                    else:
                        workspace_conflicts.append(
                            WorkspaceConflictRecord(
                                subtask_a=spec_a.subtask_id,
                                subtask_b=spec_b.subtask_id,
                                overlapping_paths=overlap_reasons,
                                resolution="serialized",
                                detail="Concurrent overlapping edits serialized by DependencyAwareScheduler.",
                            )
                        )

            # Register parent orchestrator contract sink for validated subagent handoffs
            parent_contract_id = f"{resolved_plan_id}:parent"
            self._contract_engine.create_contract(
                task_id=parent_contract_id,
                agent_id=f"orchestrator-{parent_task_id}",
                role=AgentRole.ARCHITECT,
                title=f"Parent orchestrator: {parent_objective[:60]}",
                input_schema=TypedContractSchema(
                    schema_name="parent_handoff_sink",
                    fields=[],
                    strict=False,
                ),
                input_payload={"parent_objective": parent_objective},
                output_schema=TypedContractSchema(
                    schema_name="parent_plan_output",
                    fields=[],
                    strict=False,
                ),
                deadline=datetime.now(UTC) + timedelta(hours=2),
                owned_paths=[],
                conflict_policy=ConflictPolicy.QUEUE,
                requires_independent_review=False,
            )

            # Register bounded AgentTaskContracts for every subagent in AgentContractEngine
            records: dict[str, SubagentTaskRecord] = {}
            output_schemas: dict[str, TypedContractSchema] = {}
            input_payloads: dict[str, dict[str, Any]] = {}

            for spec in resolved_specs:
                role = selected_roles[spec.subtask_id]
                subagent_id = f"subagent-{resolved_plan_id}-{spec.subtask_id}"
                contract_task_id = f"{resolved_plan_id}:{spec.subtask_id}"
                in_schema = spec.input_schema or default_subagent_input_schema()
                out_schema = spec.output_schema or default_subagent_output_schema()
                in_payload = (
                    copy.deepcopy(spec.input_payload)
                    if spec.input_payload is not None
                    else {
                        "objective": spec.objective,
                        "context": copy.deepcopy(spec.scoped_context),
                    }
                )
                # Use QUEUE in contract engine when isolated/branched or serialized so plan registration succeeds
                contract_owned_paths = (
                    []
                    if spec.isolation_mode
                    in (
                        WorkspaceIsolationMode.ISOLATED_WORKSPACE,
                        WorkspaceIsolationMode.BRANCH_OWNERSHIP,
                    )
                    else list(spec.owned_paths)
                )
                contract_conflict_policy = (
                    ConflictPolicy.QUEUE
                    if spec.conflict_policy == ConflictPolicy.FAIL_FAST and not contract_owned_paths
                    else spec.conflict_policy
                )
                _, contract_file_conflicts = self._contract_engine.create_contract(
                    task_id=contract_task_id,
                    agent_id=subagent_id,
                    role=role,
                    title=spec.title,
                    input_schema=in_schema,
                    input_payload=in_payload,
                    output_schema=out_schema,
                    deadline=datetime.now(UTC) + timedelta(seconds=max(spec.timeout_seconds * 4, 300.0)),
                    owned_paths=contract_owned_paths,
                    conflict_policy=contract_conflict_policy,
                    budget=spec.budget,
                    retry_policy=spec.retry_policy or RetryEscalationPolicy(max_retries=1),
                    required_evidence=list(spec.required_evidence),
                    requires_independent_review=False,
                )
                file_conflicts.extend(contract_file_conflicts)

                output_schemas[spec.subtask_id] = out_schema
                input_payloads[spec.subtask_id] = in_payload
                records[spec.subtask_id] = SubagentTaskRecord(
                    subtask_id=spec.subtask_id,
                    parent_task_id=parent_task_id,
                    parent_workflow_id=parent_workflow_id,
                    parent_objective=parent_objective,
                    subagent_id=subagent_id,
                    role=role,
                    title=spec.title,
                    objective=spec.objective,
                    scoped_context=copy.deepcopy(spec.scoped_context),
                    depends_on=list(spec.depends_on),
                    owned_paths=list(spec.owned_paths),
                    isolation_mode=spec.isolation_mode,
                    assigned_workspace=assigned_workspaces.get(spec.subtask_id),
                    assigned_branch=assigned_branches.get(spec.subtask_id),
                    timeout_seconds=spec.timeout_seconds,
                    optional=spec.optional,
                    status=SubagentStatus.READY if not spec.depends_on else SubagentStatus.PENDING,
                )

            plan = DelegationPlan(
                plan_id=resolved_plan_id,
                parent_task_id=parent_task_id,
                parent_workflow_id=parent_workflow_id,
                parent_objective=parent_objective,
                subtasks=records,
                topological_order=topo_order,
                parallel_waves=waves,
                specialist_selections=selections,
                workspace_conflicts=workspace_conflicts,
                file_conflicts=file_conflicts,
                status="planned",
            )
            self._plans[resolved_plan_id] = _PlanRuntimeState(
                plan=plan,
                specs=spec_map,
                dag=dag,
                output_schemas=output_schemas,
                input_payloads=input_payloads,
                max_parallel=max_parallel,
            )
            return plan.model_copy(deep=True)

    def get_plan(self, plan_id: str) -> DelegationPlan | None:
        with self._lock:
            state = self._plans.get(plan_id)
            return state.plan.model_copy(deep=True) if state else None

    def list_plans(self) -> list[DelegationPlan]:
        with self._lock:
            return [state.plan.model_copy(deep=True) for state in self._plans.values()]

    # ------------------------------------------------------------------
    # 4. Execution (parallel independent tasks + dependencies + timeouts + retries)
    # ------------------------------------------------------------------

    def _build_execution_context(
        self,
        state: _PlanRuntimeState,
        subtask_id: str,
    ) -> SubagentExecutionContext:
        record = state.plan.subtasks[subtask_id]
        role_spec = ROLE_REGISTRY[record.role]
        upstream_handoffs: dict[str, dict[str, Any]] = {}
        for dep_id in record.depends_on:
            dep_rec = state.plan.subtasks.get(dep_id)
            if dep_rec and dep_rec.output_payload is not None:
                upstream_handoffs[dep_id] = copy.deepcopy(dep_rec.output_payload)

        return SubagentExecutionContext(
            plan_id=state.plan.plan_id,
            subtask_id=subtask_id,
            parent_task_id=state.plan.parent_task_id,
            parent_workflow_id=state.plan.parent_workflow_id,
            subagent_id=record.subagent_id,
            role=record.role,
            objective=record.objective,
            scoped_context=copy.deepcopy(record.scoped_context),
            input_payload=copy.deepcopy(state.input_payloads[subtask_id]),
            upstream_handoffs=upstream_handoffs,
            owned_paths=tuple(record.owned_paths),
            assigned_workspace=record.assigned_workspace,
            assigned_branch=record.assigned_branch,
            allowed_tools=tuple(role_spec.default_scope.allowed_tools),
            timeout_seconds=record.timeout_seconds,
        )

    def _run_handler_with_timeout(
        self,
        handler: SubagentHandler,
        ctx: SubagentExecutionContext,
    ) -> dict[str, Any]:
        with ThreadPoolExecutor(max_workers=1) as timeout_pool:
            future = timeout_pool.submit(handler, ctx)
            try:
                return future.result(timeout=ctx.timeout_seconds)
            except FuturesTimeoutError as exc:
                future.cancel()
                raise TimeoutError(
                    f"Subagent '{ctx.subagent_id}' exceeded timeout of {ctx.timeout_seconds}s"
                ) from exc

    def _record_completion_handoff(
        self,
        state: _PlanRuntimeState,
        record: SubagentTaskRecord,
        output_payload: dict[str, Any],
    ) -> AgentHandoff:
        handoff_id = f"ho-{state.plan.plan_id}-{record.subtask_id}-{record.attempt}"
        handoff = AgentHandoff(
            handoff_id=handoff_id,
            from_task_id=f"{state.plan.plan_id}:{record.subtask_id}",
            from_agent_id=record.subagent_id,
            from_role=record.role,
            to_task_id=f"{state.plan.plan_id}:parent",
            to_agent_id=f"orchestrator-{state.plan.parent_task_id}",
            to_role=AgentRole.ARCHITECT,
            payload=copy.deepcopy(output_payload),
            evidence_refs=list(record.evidence_refs),
            summary=str(output_payload.get("summary", f"Handoff from {record.subtask_id}")),
        )
        validation = self._contract_engine.validate_and_record_handoff(handoff)
        if not validation.valid:
            raise ContractValidationError(
                f"Structured handoff validation failed for '{record.subtask_id}': "
                f"{'; '.join(validation.errors)}"
            )
        state.handoffs.append(handoff)
        record.handoff_ids.append(handoff_id)
        return handoff

    def execute_plan(
        self,
        plan_id: str,
        *,
        handlers: dict[str, SubagentHandler] | None = None,
        role_handlers: dict[AgentRole, SubagentHandler] | None = None,
        default_handler: SubagentHandler | None = None,
    ) -> AggregatedDelegationResult:
        """Execute all runnable subtasks in dependency order with parallel waves."""
        with self._lock:
            state = self._require_plan_state(plan_id)
            state.plan.status = "running"

            # Build a DependencyAwareScheduler for remaining runnable tasks
            scheduler = DependencyAwareScheduler(
                limits=ResourcePoolLimits(
                    max_concurrent_tasks=state.max_parallel,
                    max_cpu_units=float(max(state.max_parallel * 2, 8)),
                    max_memory_mb=max(state.max_parallel * 2048, 8192),
                    max_io_slots=max(state.max_parallel * 2, 8),
                    max_queue_depth=max(len(state.plan.subtasks) * 2, 16),
                )
            )
            runnable_ids: set[str] = set()
            completed_or_skipped: set[str] = set()

            for sid, rec in state.plan.subtasks.items():
                if rec.status == SubagentStatus.COMPLETED:
                    completed_or_skipped.add(sid)
                elif rec.status in (SubagentStatus.PENDING, SubagentStatus.READY):
                    runnable_ids.add(sid)

            # Exclude tasks whose required (non-optional) dependencies failed, blocked, or cancelled
            blocked_by_dep: set[str] = set()
            for sid in state.plan.topological_order:
                if sid not in runnable_ids:
                    continue
                rec = state.plan.subtasks[sid]
                for dep_id in rec.depends_on:
                    dep_rec = state.plan.subtasks[dep_id]
                    dep_ok = dep_rec.status == SubagentStatus.COMPLETED or (
                        dep_rec.optional and dep_rec.status == SubagentStatus.CANCELLED
                    )
                    if not dep_ok and dep_id not in runnable_ids:
                        blocked_by_dep.add(sid)
                        break
                    if dep_id in blocked_by_dep:
                        blocked_by_dep.add(sid)
                        break

            runnable_ids -= blocked_by_dep

            sched_specs: list[ScheduledTaskSpec] = []
            for sid in state.plan.topological_order:
                if sid not in runnable_ids:
                    continue
                spec = state.specs[sid]
                # Only pass shared file ownership when SHARED_SERIALIZED
                ownership_files = (
                    list(spec.owned_paths)
                    if spec.isolation_mode == WorkspaceIsolationMode.SHARED_SERIALIZED
                    else []
                )
                active_deps = [d for d in spec.depends_on if d in runnable_ids]
                sched_specs.append(
                    ScheduledTaskSpec(
                        task_id=sid,
                        name=spec.title,
                        dependencies=active_deps,
                        estimated_duration_ms=max(1, int(spec.estimated_duration_seconds * 1000)),
                        priority=spec.priority,
                        ownership=OwnershipScope(write_files=ownership_files),
                    )
                )
            if sched_specs:
                scheduler.submit_tasks(sched_specs)

        def _executor(spec: ScheduledTaskSpec) -> dict[str, Any]:
            sid = spec.task_id
            with self._lock:
                rec = state.plan.subtasks[sid]
                if rec.status in (SubagentStatus.CANCELLED, SubagentStatus.BLOCKED):
                    raise RuntimeError(f"Subtask '{sid}' is {rec.status.value}")
                rec.status = SubagentStatus.RUNNING
                rec.started_at = datetime.now(UTC)
                handler = (
                    (handlers or {}).get(sid)
                    or (role_handlers or {}).get(rec.role)
                    or default_handler
                    or _default_subagent_handler
                )

            contract_task_id = f"{plan_id}:{sid}"
            while True:
                with self._lock:
                    rec = state.plan.subtasks[sid]
                    if rec.status == SubagentStatus.CANCELLED:
                        raise RuntimeError(f"Subtask '{sid}' cancelled")
                    rec.attempt += 1
                    ctx = self._build_execution_context(state, sid)

                try:
                    raw_output = self._run_handler_with_timeout(handler, ctx)
                    if not isinstance(raw_output, dict):
                        raise ContractValidationError(
                            f"Subagent '{sid}' must return a dict matching its output schema."
                        )
                    # Enforce parent objective immutability
                    if "parent_objective" in raw_output and (
                        raw_output["parent_objective"] != state.plan.parent_objective
                    ):
                        raise ObjectiveBoundaryError(
                            f"Subagent '{sid}' attempted to redefine parent objective."
                        )
                    if "redefined_parent_objective" in raw_output:
                        raise ObjectiveBoundaryError(
                            f"Subagent '{sid}' attempted to redefine parent objective."
                        )

                    # Validate output schema strictly via AgentContractEngine
                    out_schema = state.output_schemas[sid]
                    schema_errors = validate_typed_payload(
                        out_schema, raw_output, direction=f"subagent:{sid}:output"
                    )
                    if schema_errors:
                        raise ContractValidationError("; ".join(schema_errors))

                    evidence_refs = [
                        str(e) for e in raw_output.get("evidence_refs", []) if str(e).strip()
                    ]
                    artifacts = [
                        str(a) for a in raw_output.get("artifacts", []) if str(a).strip()
                    ]
                    with self._lock:
                        self._contract_engine.complete_task(
                            contract_task_id,
                            output_payload=raw_output,
                            evidence_artifacts=evidence_refs,
                            usage=ExecutionUsage(
                                tokens_used=256,
                                cost_usd=0.01,
                                steps_taken=1,
                                elapsed_seconds=0.1,
                            ),
                        )
                        rec.output_payload = copy.deepcopy(raw_output)
                        rec.artifacts = artifacts
                        rec.evidence_refs = evidence_refs
                        rec.error = None
                        rec.status = SubagentStatus.COMPLETED
                        rec.completed_at = datetime.now(UTC)
                        self._record_completion_handoff(state, rec, raw_output)
                    return raw_output

                except ObjectiveBoundaryError as exc:
                    with self._lock:
                        rec.error = str(exc)
                        rec.status = SubagentStatus.ESCALATED
                        rec.escalation_reason = "Subagent attempted to redefine parent objective."
                        self._contract_engine.release_files(contract_task_id)
                    raise
                except Exception as exc:
                    if isinstance(exc, TimeoutError):
                        category = "timeout"
                    elif isinstance(exc, ContractValidationError):
                        category = "validation_retry"
                    else:
                        category = "transient_error"

                    with self._lock:
                        decision = self._contract_engine.evaluate_failure(
                            contract_task_id,
                            error_category=category,
                            error_message=str(exc),
                        )
                        rec.retry_history.append(decision)
                        if decision.outcome == RetryOutcome.RETRY:
                            continue
                        rec.error = str(exc)
                        if isinstance(exc, TimeoutError):
                            rec.status = SubagentStatus.TIMED_OUT
                        elif decision.outcome == RetryOutcome.ESCALATE:
                            rec.status = SubagentStatus.ESCALATED
                            rec.escalation_reason = (
                                f"Escalated to '{decision.escalate_to}': {decision.error_message}"
                            )
                        else:
                            rec.status = SubagentStatus.FAILED
                        self._contract_engine.release_files(contract_task_id)
                    raise

        if sched_specs:
            snapshot = scheduler.run_all(_executor)
            # Reflect any scheduler-cascaded cancellations onto subtask records
            with self._lock:
                for sid, tstate in snapshot.tasks.items():
                    rec = state.plan.subtasks[sid]
                    if tstate.status == TaskStatus.CANCELLED and rec.status in (
                        SubagentStatus.PENDING,
                        SubagentStatus.READY,
                    ):
                        rec.status = SubagentStatus.CANCELLED
                        rec.error = tstate.error or "Cancelled due to upstream subtask failure."

        return self.aggregate_results(plan_id)

    # ------------------------------------------------------------------
    # 5. Blocker reporting
    # ------------------------------------------------------------------

    def report_blocker(
        self,
        plan_id: str,
        subtask_id: str,
        *,
        summary: str,
        severity: BlockerSeverity = BlockerSeverity.HIGH,
        details: str = "",
        uncertainty_score: float = 0.5,
        suggested_resolution: str = "",
        blocking_downstream: bool = True,
    ) -> BlockerReport:
        """Record a structured blocker and uncertainty report from a subagent."""
        with self._lock:
            state = self._require_plan_state(plan_id)
            rec = self._require_subtask(state, subtask_id)
            blocker = BlockerReport(
                blocker_id=f"blk-{uuid.uuid4().hex[:8]}",
                subtask_id=subtask_id,
                subagent_id=rec.subagent_id,
                severity=severity,
                summary=summary,
                details=details,
                uncertainty_score=uncertainty_score,
                suggested_resolution=suggested_resolution,
                blocking_downstream=blocking_downstream,
            )
            rec.blockers.append(blocker)
            if details:
                rec.uncertainty_notes.append(f"[{severity.value}] {summary}: {details}")
            rec.status = SubagentStatus.BLOCKED
            self._contract_engine.release_files(f"{plan_id}:{subtask_id}")
            return blocker

    # ------------------------------------------------------------------
    # 6. Subagent cancellation
    # ------------------------------------------------------------------

    def cancel_subagent(
        self,
        plan_id: str,
        subtask_id: str,
        *,
        reason: str = "Cancelled by parent orchestrator",
        cascade: bool = True,
    ) -> list[str]:
        """Cancel a subagent and optionally cascade cancellation to downstream dependents."""
        with self._lock:
            state = self._require_plan_state(plan_id)
            self._require_subtask(state, subtask_id)
            to_cancel = [subtask_id]
            if cascade:
                to_cancel.extend(state.dag.descendants(subtask_id))

            cancelled: list[str] = []
            for sid in to_cancel:
                rec = state.plan.subtasks[sid]
                if rec.status in (SubagentStatus.COMPLETED, SubagentStatus.CANCELLED):
                    continue
                rec.status = SubagentStatus.CANCELLED
                rec.error = (
                    reason
                    if sid == subtask_id
                    else f"Cascaded cancellation from '{subtask_id}': {reason}"
                )
                rec.completed_at = datetime.now(UTC)
                self._contract_engine.release_files(f"{plan_id}:{sid}")
                cancelled.append(sid)

            if all(r.status == SubagentStatus.CANCELLED for r in state.plan.subtasks.values()):
                state.plan.status = "cancelled"
            return cancelled

    # ------------------------------------------------------------------
    # 7. Parent workflow recovery after subtask failure
    # ------------------------------------------------------------------

    def recover_subtask(
        self,
        plan_id: str,
        subtask_id: str,
        *,
        strategy: str = "retry",
        new_role: AgentRole | None = None,
        updated_context: dict[str, Any] | None = None,
        resolution_note: str = "Recovered by parent orchestrator",
    ) -> SubagentTaskRecord:
        """Recover a failed, timed-out, escalated, or blocked subtask for parent resumption."""
        with self._lock:
            state = self._require_plan_state(plan_id)
            rec = self._require_subtask(state, subtask_id)
            recoverable = {
                SubagentStatus.FAILED,
                SubagentStatus.ESCALATED,
                SubagentStatus.TIMED_OUT,
                SubagentStatus.BLOCKED,
            }
            if rec.status not in recoverable:
                raise DelegationError(
                    f"Subtask '{subtask_id}' in status '{rec.status.value}' cannot be recovered."
                )

            if strategy == "skip_optional":
                if not rec.optional:
                    raise DelegationError(
                        f"Cannot skip non-optional subtask '{subtask_id}'."
                    )
                rec.status = SubagentStatus.CANCELLED
                rec.error = f"Skipped optional subtask: {resolution_note}"
                rec.completed_at = datetime.now(UTC)
            elif strategy in ("retry", "reassign_role"):
                if strategy == "reassign_role":
                    if new_role is None:
                        raise DelegationError("new_role is required when strategy='reassign_role'.")
                    rec.role = new_role
                if updated_context:
                    rec.scoped_context.update(copy.deepcopy(updated_context))
                    state.input_payloads[subtask_id]["context"] = copy.deepcopy(rec.scoped_context)
                # Re-register a fresh contract in AgentContractEngine for the recovered attempt
                spec = state.specs[subtask_id]
                contract_task_id = f"{plan_id}:{subtask_id}"
                self._contract_engine.release_files(contract_task_id)
                self._contract_engine._contracts.pop(contract_task_id, None)  # noqa: SLF001
                self._contract_engine._retry_history.pop(contract_task_id, None)  # noqa: SLF001
                self._contract_engine.create_contract(
                    task_id=contract_task_id,
                    agent_id=rec.subagent_id,
                    role=rec.role,
                    title=rec.title,
                    input_schema=spec.input_schema or default_subagent_input_schema(),
                    input_payload=copy.deepcopy(state.input_payloads[subtask_id]),
                    output_schema=state.output_schemas[subtask_id],
                    deadline=datetime.now(UTC) + timedelta(seconds=max(rec.timeout_seconds * 4, 300.0)),
                    owned_paths=(
                        []
                        if rec.isolation_mode
                        in (
                            WorkspaceIsolationMode.ISOLATED_WORKSPACE,
                            WorkspaceIsolationMode.BRANCH_OWNERSHIP,
                        )
                        else list(rec.owned_paths)
                    ),
                    conflict_policy=ConflictPolicy.QUEUE,
                    budget=spec.budget,
                    retry_policy=spec.retry_policy or RetryEscalationPolicy(max_retries=1),
                    required_evidence=list(spec.required_evidence),
                    requires_independent_review=False,
                )
                rec.status = SubagentStatus.READY
                rec.error = None
                rec.escalation_reason = None
                # Also re-open downstream tasks that were cascaded-cancelled from this failure
                for desc_id in state.dag.descendants(subtask_id):
                    desc_rec = state.plan.subtasks[desc_id]
                    if desc_rec.status == SubagentStatus.CANCELLED:
                        desc_rec.status = SubagentStatus.PENDING
                        desc_rec.error = None
            else:
                raise DelegationError(f"Unsupported recovery strategy '{strategy}'.")

            if subtask_id not in state.plan.recovered_subtasks:
                state.plan.recovered_subtasks.append(subtask_id)
            return rec.model_copy(deep=True)

    # ------------------------------------------------------------------
    # 8. Result aggregation
    # ------------------------------------------------------------------

    def aggregate_results(self, plan_id: str) -> AggregatedDelegationResult:
        """Aggregate all subagent outputs, artifacts, evidence, blockers, and handoffs."""
        with self._lock:
            state = self._require_plan_state(plan_id)
            completed: list[str] = []
            failed: list[str] = []
            blocked: list[str] = []
            cancelled: list[str] = []
            outputs: dict[str, dict[str, Any]] = {}
            all_artifacts: list[str] = []
            all_evidence: list[str] = []
            all_blockers: list[BlockerReport] = []

            for sid in state.plan.topological_order:
                rec = state.plan.subtasks[sid]
                if rec.status == SubagentStatus.COMPLETED:
                    completed.append(sid)
                    if rec.output_payload is not None:
                        outputs[sid] = copy.deepcopy(rec.output_payload)
                elif rec.status in (
                    SubagentStatus.FAILED,
                    SubagentStatus.ESCALATED,
                    SubagentStatus.TIMED_OUT,
                ):
                    failed.append(sid)
                elif rec.status == SubagentStatus.BLOCKED:
                    blocked.append(sid)
                elif rec.status == SubagentStatus.CANCELLED:
                    cancelled.append(sid)

                for art in rec.artifacts:
                    if art not in all_artifacts:
                        all_artifacts.append(art)
                for ev in rec.evidence_refs:
                    if ev not in all_evidence:
                        all_evidence.append(ev)
                all_blockers.extend(rec.blockers)

            total = len(state.plan.subtasks)
            optional_cancelled = sum(
                1 for sid in cancelled if state.plan.subtasks[sid].optional
            )
            agg_status: Literal["completed", "partially_completed", "failed", "cancelled"]
            if len(completed) + optional_cancelled == total and len(completed) > 0:
                agg_status = "completed"
            elif len(cancelled) == total:
                agg_status = "cancelled"
            elif completed:
                agg_status = "partially_completed"
            else:
                agg_status = "failed"

            state.plan.status = agg_status
            summary = (
                f"Delegation plan '{plan_id}' {agg_status}: "
                f"{len(completed)}/{total} completed, {len(failed)} failed, "
                f"{len(blocked)} blocked, {len(cancelled)} cancelled."
            )
            return AggregatedDelegationResult(
                plan_id=plan_id,
                parent_task_id=state.plan.parent_task_id,
                parent_workflow_id=state.plan.parent_workflow_id,
                parent_objective=state.plan.parent_objective,
                status=agg_status,
                completed_subtasks=completed,
                failed_subtasks=failed,
                blocked_subtasks=blocked,
                cancelled_subtasks=cancelled,
                outputs_by_subtask=outputs,
                all_artifacts=all_artifacts,
                all_evidence_refs=all_evidence,
                blockers=all_blockers,
                handoffs=list(state.handoffs),
                recovered_from_failures=list(state.plan.recovered_subtasks),
                summary=summary,
            )

    def _require_plan_state(self, plan_id: str) -> _PlanRuntimeState:
        state = self._plans.get(plan_id)
        if state is None:
            raise KeyError(f"Unknown delegation plan '{plan_id}'.")
        return state

    def _require_subtask(
        self, state: _PlanRuntimeState, subtask_id: str
    ) -> SubagentTaskRecord:
        rec = state.plan.subtasks.get(subtask_id)
        if rec is None:
            raise KeyError(
                f"Unknown subtask '{subtask_id}' in delegation plan '{state.plan.plan_id}'."
            )
        return rec
