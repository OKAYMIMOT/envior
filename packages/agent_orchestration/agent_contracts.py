"""P7-04 — Agent contracts and role specialization runtime engine.

Makes agents reliable, bounded specialist workers with:
- Typed task input/output validation (invalid agent output is rejected)
- Least-privilege tool permission scopes (agents cannot exceed tool permissions)
- File ownership claims and conflict policies (fail_fast, escalate, queue)
- Budget and deadline enforcement
- Bounded retry and escalation evaluation
- Structured handoff validation between producer and consumer agents
- Independent review role enforcing separation of duties

Reuses existing ENVIOR modules (`packages.agent_orchestration.task_assignment`,
`packages.common_models.permission_boundaries`) and L3-verified capabilities.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import Any

from packages.agent_orchestration.task_assignment import (
    BudgetExceededError,
    ContractValidationError,
    ExecutionUsage,
    InputContract,
    OutputSchema,
    ScopeViolationError,
    TaskAssignment,
    TaskAssignmentManager,
    TaskBudget,
    TaskScope,
)
from packages.common_models.agent_contracts import (
    AgentHandoff,
    AgentRole,
    AgentTaskContract,
    ConflictPolicy,
    FieldType,
    FileConflict,
    FileOwnershipClaim,
    HandoffValidationResult,
    IndependentReviewRequest,
    IndependentReviewVerdict,
    RetryDecision,
    RetryEscalationPolicy,
    RetryOutcome,
    ReviewStatus,
    RoleSpecification,
    TaskLifecycleStatus,
    ToolPermissionScope,
    TypedContractSchema,
    TypedFieldSpec,
)
from packages.common_models.permission_boundaries import (
    ActorType,
    Capability,
    PermissionBoundary,
    PermissionBoundaryError,
    enforce_capability,
)

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Containerized isolated execution blueprint for contracted agent workers",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Structured Pydantic typed input/output contract and validation schemas",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI control-plane contract, authorization, and review API routes",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Escalation and human-approval notification dispatch blueprint",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Multi-agent role specialization, handoff, and task-ledger data contracts",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Scoped context and evidence retrieval payload contracts",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Feature-flagged policy gates for strict tool/review enforcement",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Deterministic cost and budget metering contract integration",
    },
}


class FileConflictError(RuntimeError):
    """Raised when a file ownership claim conflicts under FAIL_FAST policy."""

    def __init__(self, message: str, conflicts: list[FileConflict]) -> None:
        super().__init__(message)
        self.conflicts = conflicts


class IndependentReviewError(PermissionError):
    """Raised when separation-of-duties or independent review rules are violated."""


def _normalize_path(path: str) -> str:
    """Normalize repo-relative file paths for deterministic overlap comparisons."""
    cleaned = path.replace("\\", "/").strip()
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned.rstrip("/") if cleaned != "/" else "/"


def _paths_overlap(path_a: str, path_b: str) -> bool:
    """Return True if two normalized paths or prefixes overlap."""
    a = _normalize_path(path_a).rstrip("*")
    b = _normalize_path(path_b).rstrip("*")
    if not a or not b:
        return False
    if a == b:
        return True
    # Check directory prefix containment
    a_dir = a.rstrip("/") + "/"
    b_dir = b.rstrip("/") + "/"
    if b.startswith(a_dir) or a.startswith(b_dir):
        return True
    # Check glob matching when wildcards are present
    if "*" in path_a and PurePosixPath(b).match(_normalize_path(path_a)):
        return True
    return bool("*" in path_b and PurePosixPath(a).match(_normalize_path(path_b)))


def _read_only_scope(
    *,
    tools: list[str],
    actions: list[str],
    allow_network: bool = False,
) -> ToolPermissionScope:
    caps = [Capability.READ_REPO]
    if allow_network:
        caps.append(Capability.CALL_EXTERNAL_API)
    return ToolPermissionScope(
        allowed_tools=tools,
        denied_tools=["shell_exec", "write_file", "delete_file", "deploy_prod", "read_secrets"],
        allowed_actions=actions,
        allowed_capabilities=caps,
        allow_write=False,
        allow_network=allow_network,
    )


def _builder_scope(
    *,
    tools: list[str],
    actions: list[str],
    allowed_path_prefixes: list[str],
    allow_network: bool = False,
) -> ToolPermissionScope:
    caps = [Capability.READ_REPO, Capability.WRITE_REPO, Capability.EXECUTE_SANDBOX]
    if allow_network:
        caps.append(Capability.CALL_EXTERNAL_API)
    return ToolPermissionScope(
        allowed_tools=tools,
        denied_tools=["shell_exec", "deploy_prod", "read_secrets", "approve_self"],
        allowed_actions=actions,
        allowed_capabilities=caps,
        allow_write=True,
        allow_network=allow_network,
        allowed_path_prefixes=allowed_path_prefixes,
    )


def _default_budget(
    *,
    tokens: int = 32_000,
    cost_usd: float = 0.50,
    steps: int = 25,
    duration_seconds: float = 300.0,
) -> TaskBudget:
    return TaskBudget(
        max_tokens=tokens,
        max_cost_usd=cost_usd,
        max_steps=steps,
        max_duration_seconds=duration_seconds,
    )


def build_default_role_registry() -> dict[AgentRole, RoleSpecification]:
    """Build the canonical registry of 14 specialist agent roles."""
    return {
        AgentRole.PRODUCT_ANALYST: RoleSpecification(
            role=AgentRole.PRODUCT_ANALYST,
            title="Product Analyst",
            description="Translates user goals into scoped problem statements and acceptance criteria.",
            default_scope=_read_only_scope(
                tools=["read_file", "search_repo", "query_memory"],
                actions=["read", "analyze", "draft_spec"],
            ),
            default_budget=_default_budget(tokens=24_000, cost_usd=0.30, steps=15),
            default_retry_policy=RetryEscalationPolicy(escalation_target="requirements_engineer"),
        ),
        AgentRole.RESEARCH_EVIDENCE_ANALYST: RoleSpecification(
            role=AgentRole.RESEARCH_EVIDENCE_ANALYST,
            title="Research / Evidence Analyst",
            description="Collects verifiable evidence from permitted sources and builds citation graphs.",
            default_scope=_read_only_scope(
                tools=["read_file", "search_repo", "web_search", "query_memory"],
                actions=["read", "search", "cite_evidence"],
                allow_network=True,
            ),
            default_budget=_default_budget(tokens=32_000, cost_usd=0.45, steps=20),
            default_retry_policy=RetryEscalationPolicy(escalation_target="architect"),
        ),
        AgentRole.REPO_REVERSE_ENGINEER: RoleSpecification(
            role=AgentRole.REPO_REVERSE_ENGINEER,
            title="Repository Reverse Engineer",
            description="Extracts structural Software DNA, interfaces, and dependencies from repositories.",
            default_scope=_read_only_scope(
                tools=["read_file", "search_repo", "ast_parse", "git_log"],
                actions=["read", "inspect_ast", "map_dependencies"],
            ),
            default_budget=_default_budget(tokens=40_000, cost_usd=0.50, steps=25),
            default_retry_policy=RetryEscalationPolicy(escalation_target="architect"),
        ),
        AgentRole.REQUIREMENTS_ENGINEER: RoleSpecification(
            role=AgentRole.REQUIREMENTS_ENGINEER,
            title="Requirements Engineer",
            description="Compiles structured functional/non-functional requirements and testability criteria.",
            default_scope=_read_only_scope(
                tools=["read_file", "search_repo", "query_memory"],
                actions=["read", "compile_requirements", "validate_scope"],
            ),
            default_budget=_default_budget(tokens=24_000, cost_usd=0.35, steps=15),
            default_retry_policy=RetryEscalationPolicy(escalation_target="architect"),
        ),
        AgentRole.ARCHITECT: RoleSpecification(
            role=AgentRole.ARCHITECT,
            title="Architect",
            description="Designs system architecture, capability reuse plans, and interface contracts.",
            default_scope=_read_only_scope(
                tools=["read_file", "search_repo", "query_catalog", "query_memory"],
                actions=["read", "design", "select_architecture", "approve_handoff"],
            ),
            default_budget=_default_budget(tokens=48_000, cost_usd=0.75, steps=25),
            default_retry_policy=RetryEscalationPolicy(escalation_target="human_operator"),
        ),
        AgentRole.DATA_SCHEMA_ENGINEER: RoleSpecification(
            role=AgentRole.DATA_SCHEMA_ENGINEER,
            title="Data / Schema Engineer",
            description="Implements typed data models, schemas, and migration scripts.",
            default_scope=_builder_scope(
                tools=["read_file", "edit_file", "write_file", "search_repo", "run_pytest"],
                actions=["read", "write", "migrate", "test"],
                allowed_path_prefixes=["packages/common_models/", "migrations/", "tests/"],
            ),
            default_budget=_default_budget(tokens=40_000, cost_usd=0.60, steps=30),
            default_retry_policy=RetryEscalationPolicy(escalation_target="architect"),
        ),
        AgentRole.BACKEND_ENGINEER: RoleSpecification(
            role=AgentRole.BACKEND_ENGINEER,
            title="Backend Engineer",
            description="Builds API endpoints, domain services, and worker engines within claimed files.",
            default_scope=_builder_scope(
                tools=[
                    "read_file",
                    "edit_file",
                    "write_file",
                    "search_repo",
                    "run_pytest",
                    "run_ruff",
                ],
                actions=["read", "write", "test", "lint"],
                allowed_path_prefixes=["apps/control-plane/", "packages/", "workers/", "tests/"],
            ),
            default_budget=_default_budget(tokens=64_000, cost_usd=1.00, steps=40),
            default_retry_policy=RetryEscalationPolicy(escalation_target="architect"),
        ),
        AgentRole.FRONTEND_UX_ENGINEER: RoleSpecification(
            role=AgentRole.FRONTEND_UX_ENGINEER,
            title="Frontend / UX Engineer",
            description="Implements UI views, design tokens, and accessibility-compliant interfaces.",
            default_scope=_builder_scope(
                tools=["read_file", "edit_file", "write_file", "search_repo", "run_pytest"],
                actions=["read", "write", "render_ui", "test"],
                allowed_path_prefixes=[
                    "apps/dashboard/",
                    "packages/foundry_ui/",
                    "DESIGN.md",
                    "tests/",
                ],
            ),
            default_budget=_default_budget(tokens=56_000, cost_usd=0.85, steps=35),
            default_retry_policy=RetryEscalationPolicy(escalation_target="architect"),
        ),
        AgentRole.INTEGRATION_ENGINEER: RoleSpecification(
            role=AgentRole.INTEGRATION_ENGINEER,
            title="Integration Engineer",
            description="Synthesizes adapters and wires external/internal service boundaries.",
            default_scope=_builder_scope(
                tools=["read_file", "edit_file", "write_file", "search_repo", "run_pytest"],
                actions=["read", "write", "synthesize_adapter", "test"],
                allowed_path_prefixes=["packages/", "workers/", "apps/control-plane/", "tests/"],
            ),
            default_budget=_default_budget(tokens=48_000, cost_usd=0.75, steps=30),
            default_retry_policy=RetryEscalationPolicy(escalation_target="architect"),
        ),
        AgentRole.TEST_ENGINEER: RoleSpecification(
            role=AgentRole.TEST_ENGINEER,
            title="Test Engineer",
            description="Authors unit, integration, contract, and regression test suites.",
            default_scope=_builder_scope(
                tools=["read_file", "edit_file", "write_file", "search_repo", "run_pytest"],
                actions=["read", "write", "test"],
                allowed_path_prefixes=["tests/"],
            ),
            default_budget=_default_budget(tokens=48_000, cost_usd=0.65, steps=30),
            default_retry_policy=RetryEscalationPolicy(escalation_target="backend_engineer"),
        ),
        AgentRole.SECURITY_REVIEWER: RoleSpecification(
            role=AgentRole.SECURITY_REVIEWER,
            title="Security Reviewer",
            description="Performs independent static/dynamic security audits and trust-boundary checks.",
            default_scope=_read_only_scope(
                tools=["read_file", "search_repo", "run_semgrep", "run_trivy", "run_pytest"],
                actions=["read", "audit_security", "independent_review"],
            ),
            default_budget=_default_budget(tokens=40_000, cost_usd=0.60, steps=25),
            default_retry_policy=RetryEscalationPolicy(escalation_target="human_operator"),
            can_independently_verify=True,
            requires_independent_review=False,
        ),
        AgentRole.PERFORMANCE_RELIABILITY_ENGINEER: RoleSpecification(
            role=AgentRole.PERFORMANCE_RELIABILITY_ENGINEER,
            title="Performance / Reliability Engineer",
            description="Runs load, latency, fault-injection, and recovery benchmarks.",
            default_scope=_read_only_scope(
                tools=["read_file", "search_repo", "run_benchmark", "run_pytest"],
                actions=["read", "benchmark", "fault_inject"],
            ),
            default_budget=_default_budget(tokens=40_000, cost_usd=0.60, steps=25),
            default_retry_policy=RetryEscalationPolicy(escalation_target="architect"),
        ),
        AgentRole.RELEASE_OPS_ENGINEER: RoleSpecification(
            role=AgentRole.RELEASE_OPS_ENGINEER,
            title="Release / Operations Engineer",
            description="Prepares release dossiers, deployment manifests, and rollback verification.",
            default_scope=_read_only_scope(
                tools=["read_file", "search_repo", "check_release_gate", "generate_dossier"],
                actions=["read", "verify_release", "package"],
            ),
            default_budget=_default_budget(tokens=32_000, cost_usd=0.45, steps=20),
            default_retry_policy=RetryEscalationPolicy(escalation_target="human_operator"),
        ),
        AgentRole.INDEPENDENT_VERIFIER: RoleSpecification(
            role=AgentRole.INDEPENDENT_VERIFIER,
            title="Independent Verifier",
            description="Independently verifies outputs, tests, and evidence without sharing authorship.",
            default_scope=_read_only_scope(
                tools=["read_file", "search_repo", "run_pytest", "run_ruff", "inspect_evidence"],
                actions=["read", "verify", "independent_review"],
            ),
            default_budget=_default_budget(tokens=40_000, cost_usd=0.60, steps=25),
            default_retry_policy=RetryEscalationPolicy(escalation_target="human_operator"),
            can_independently_verify=True,
            requires_independent_review=False,
        ),
    }


ROLE_REGISTRY: dict[AgentRole, RoleSpecification] = build_default_role_registry()


def _matches_field_type(value: Any, field_type: FieldType) -> bool:
    if field_type == FieldType.ANY:
        return True
    if field_type == FieldType.BOOLEAN:
        return isinstance(value, bool)
    if field_type == FieldType.INTEGER:
        return isinstance(value, int) and not isinstance(value, bool)
    if field_type == FieldType.FLOAT:
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if field_type == FieldType.STRING:
        return isinstance(value, str)
    if field_type == FieldType.LIST:
        return isinstance(value, list)
    if field_type == FieldType.OBJECT:
        return isinstance(value, dict)
    return False


def validate_typed_payload(
    schema: TypedContractSchema,
    payload: dict[str, Any],
    *,
    direction: str = "output",
) -> list[str]:
    """Validate a dict payload against a TypedContractSchema and return error messages."""
    if not isinstance(payload, dict):
        return [f"Expected {direction} payload to be a dict, got {type(payload).__name__}."]

    errors: list[str] = []
    spec_by_name: dict[str, TypedFieldSpec] = {f.name: f for f in schema.fields}

    if schema.strict:
        unexpected = sorted(set(payload.keys()) - set(spec_by_name.keys()))
        if unexpected:
            errors.append(
                f"Unexpected {direction} fields not declared in schema '{schema.schema_name}': {unexpected}"
            )

    for spec in schema.fields:
        if spec.name not in payload:
            if spec.required:
                errors.append(
                    f"Missing required {direction} field '{spec.name}' in schema '{schema.schema_name}'."
                )
            continue

        value = payload[spec.name]
        if not _matches_field_type(value, spec.field_type):
            errors.append(
                f"Field '{spec.name}' expected type '{spec.field_type.value}', "
                f"got '{type(value).__name__}'."
            )
            continue

        if spec.allowed_values is not None and value not in spec.allowed_values:
            errors.append(
                f"Field '{spec.name}' value {value!r} not in allowed values {spec.allowed_values}."
            )

        if (
            spec.min_value is not None
            and isinstance(value, (int, float))
            and not isinstance(value, bool)
            and value < spec.min_value
        ):
            errors.append(f"Field '{spec.name}' value {value} is below min_value {spec.min_value}.")

        if (
            spec.max_value is not None
            and isinstance(value, (int, float))
            and not isinstance(value, bool)
            and value > spec.max_value
        ):
            errors.append(f"Field '{spec.name}' value {value} exceeds max_value {spec.max_value}.")

        if (
            spec.min_length is not None
            and isinstance(value, (str, list, dict))
            and len(value) < spec.min_length
        ):
            errors.append(
                f"Field '{spec.name}' length {len(value)} is below min_length {spec.min_length}."
            )

    return errors


class AgentContractEngine:
    """Enforces agent contracts, tool scopes, file ownership, budgets, retries, handoffs, and reviews."""

    def __init__(
        self,
        role_registry: dict[AgentRole, RoleSpecification] | None = None,
    ) -> None:
        self._roles: dict[AgentRole, RoleSpecification] = dict(role_registry or ROLE_REGISTRY)
        self._assignment_manager = TaskAssignmentManager()
        self._contracts: dict[str, AgentTaskContract] = {}
        self._ownership: dict[str, FileOwnershipClaim] = {}
        self._retry_history: dict[str, list[RetryDecision]] = {}
        self._handoffs: list[AgentHandoff] = []
        self._reviews: dict[str, list[IndependentReviewVerdict]] = {}

    def list_roles(self) -> list[RoleSpecification]:
        """Return all registered specialist role specifications."""
        return list(self._roles.values())

    def get_role(self, role: AgentRole) -> RoleSpecification:
        """Return the specification for a given specialist role."""
        if role not in self._roles:
            raise KeyError(f"Unknown agent role '{role}'.")
        return self._roles[role]

    def list_contracts(self) -> list[AgentTaskContract]:
        """Return all registered task contracts."""
        return list(self._contracts.values())

    def get_contract(self, task_id: str) -> AgentTaskContract | None:
        """Return a contract by task_id or None."""
        return self._contracts.get(task_id)

    def list_ownership_claims(self) -> list[FileOwnershipClaim]:
        """Return all active file ownership claims."""
        return list(self._ownership.values())

    def get_retry_history(self, task_id: str) -> list[RetryDecision]:
        """Return recorded retry/escalation decisions for a task."""
        return list(self._retry_history.get(task_id, []))

    def get_reviews(self, task_id: str) -> list[IndependentReviewVerdict]:
        """Return all independent review verdicts for a task."""
        return list(self._reviews.get(task_id, []))

    def list_handoffs(self) -> list[AgentHandoff]:
        """Return all validated handoffs."""
        return list(self._handoffs)

    def create_contract(
        self,
        *,
        task_id: str,
        agent_id: str,
        role: AgentRole,
        title: str,
        input_schema: TypedContractSchema,
        input_payload: dict[str, Any],
        output_schema: TypedContractSchema,
        deadline: datetime,
        tool_scope: ToolPermissionScope | None = None,
        owned_paths: list[str] | None = None,
        conflict_policy: ConflictPolicy = ConflictPolicy.FAIL_FAST,
        budget: TaskBudget | None = None,
        retry_policy: RetryEscalationPolicy | None = None,
        definition_of_done: list[str] | None = None,
        required_evidence: list[str] | None = None,
        requires_independent_review: bool | None = None,
        now: datetime | None = None,
    ) -> tuple[AgentTaskContract, list[FileConflict]]:
        """Create and register a bounded agent task contract with input & ownership validation."""
        if task_id in self._contracts:
            raise ContractValidationError(f"Task contract '{task_id}' already exists.")

        role_spec = self.get_role(role)
        current = now or datetime.now(UTC)
        if current.tzinfo is None:
            current = current.replace(tzinfo=UTC)
        dl = deadline if deadline.tzinfo is not None else deadline.replace(tzinfo=UTC)
        if dl <= current:
            raise ContractValidationError("Task deadline must be in the future.")

        # Validate typed input payload
        input_errors = validate_typed_payload(input_schema, input_payload, direction="input")
        if input_errors:
            raise ContractValidationError("; ".join(input_errors))

        effective_scope = tool_scope or role_spec.default_scope.model_copy(deep=True)
        effective_budget = budget or role_spec.default_budget.model_copy(deep=True)
        effective_retry = retry_policy or role_spec.default_retry_policy.model_copy(deep=True)
        effective_review = (
            role_spec.requires_independent_review
            if requires_independent_review is None
            else requires_independent_review
        )

        # Enforce that read-only roles cannot be silently granted forbidden capabilities
        for forbidden_cap in (
            Capability.EXECUTE_HOST_SHELL,
            Capability.MANAGE_SECRETS,
            Capability.ADMINISTER_PLATFORM,
        ):
            if forbidden_cap in effective_scope.allowed_capabilities:
                raise PermissionBoundaryError(
                    f"Agent '{agent_id}' cannot be granted prohibited capability '{forbidden_cap.value}'."
                )

        normalized_paths = [_normalize_path(p) for p in (owned_paths or []) if p.strip()]
        conflicts: list[FileConflict] = []
        if normalized_paths:
            conflicts = self._claim_files(
                task_id=task_id,
                agent_id=agent_id,
                role=role,
                paths=normalized_paths,
                policy=conflict_policy,
            )

        status = TaskLifecycleStatus.ASSIGNED
        if conflicts and conflict_policy == ConflictPolicy.ESCALATE:
            status = TaskLifecycleStatus.ESCALATED

        contract = AgentTaskContract(
            task_id=task_id,
            agent_id=agent_id,
            role=role,
            title=title,
            input_schema=input_schema,
            input_payload=input_payload,
            output_schema=output_schema,
            tool_scope=effective_scope,
            owned_paths=normalized_paths,
            conflict_policy=conflict_policy,
            budget=effective_budget,
            deadline=dl,
            retry_policy=effective_retry,
            definition_of_done=definition_of_done or [],
            required_evidence=required_evidence or [],
            requires_independent_review=effective_review,
            status=status,
            created_at=current,
        )
        self._contracts[task_id] = contract
        return contract, conflicts

    def _claim_files(
        self,
        *,
        task_id: str,
        agent_id: str,
        role: AgentRole,
        paths: list[str],
        policy: ConflictPolicy,
    ) -> list[FileConflict]:
        conflicts: list[FileConflict] = []
        for req_path in paths:
            for existing in self._ownership.values():
                if existing.task_id == task_id or not existing.exclusive:
                    continue
                for owned_path in existing.paths:
                    if _paths_overlap(req_path, owned_path):
                        resolution: str
                        if policy == ConflictPolicy.FAIL_FAST:
                            resolution = "blocked"
                        elif policy == ConflictPolicy.ESCALATE:
                            resolution = "escalated"
                        else:
                            resolution = "queued"
                        conflicts.append(
                            FileConflict(
                                requested_path=req_path,
                                conflicting_path=owned_path,
                                owning_task_id=existing.task_id,
                                owning_agent_id=existing.agent_id,
                                policy_applied=policy,
                                resolution=resolution,  # type: ignore[arg-type]
                            )
                        )

        if conflicts and policy == ConflictPolicy.FAIL_FAST:
            detail = ", ".join(
                f"{c.requested_path} overlaps {c.conflicting_path} (owned by {c.owning_task_id})"
                for c in conflicts
            )
            raise FileConflictError(f"File ownership conflict: {detail}", conflicts)

        if not conflicts:
            self._ownership[task_id] = FileOwnershipClaim(
                task_id=task_id,
                agent_id=agent_id,
                role=role,
                paths=paths,
                exclusive=True,
                conflict_policy=policy,
            )
        return conflicts

    def release_files(self, task_id: str) -> bool:
        """Release active file ownership claims held by a task."""
        return self._ownership.pop(task_id, None) is not None

    def _build_permission_boundary(self, contract: AgentTaskContract) -> PermissionBoundary:
        return PermissionBoundary(
            actor_type=ActorType.AGENT,
            actor_id=contract.agent_id,
            allowed_capabilities=frozenset(contract.tool_scope.allowed_capabilities),
            denied_capabilities=frozenset(contract.tool_scope.denied_capabilities),
            resource_scopes=tuple(contract.tool_scope.allowed_path_prefixes),
        )

    def authorize_tool_call(
        self,
        task_id: str,
        *,
        tool: str,
        action: str,
        capability: Capability | None = None,
        target_path: str | None = None,
        is_write: bool = False,
        uses_network: bool = False,
        now: datetime | None = None,
    ) -> bool:
        """Enforce tool, action, capability, path, ownership, and deadline boundaries."""
        contract = self._require_contract(task_id)
        current = now or datetime.now(UTC)
        if current.tzinfo is None:
            current = current.replace(tzinfo=UTC)

        if current > contract.deadline:
            raise ScopeViolationError(f"Task '{task_id}' has exceeded its deadline.")

        scope = contract.tool_scope
        if tool in scope.denied_tools:
            raise ScopeViolationError(
                f"Tool '{tool}' is explicitly denied for agent '{contract.agent_id}' ({contract.role.value})."
            )

        if tool not in scope.allowed_tools:
            raise ScopeViolationError(
                f"Tool '{tool}' is outside allowed tools {scope.allowed_tools} for role '{contract.role.value}'."
            )

        if action not in scope.allowed_actions:
            raise ScopeViolationError(
                f"Action '{action}' is outside allowed actions {scope.allowed_actions} for role '{contract.role.value}'."
            )

        if is_write and not scope.allow_write:
            raise ScopeViolationError(
                f"Agent '{contract.agent_id}' ({contract.role.value}) is read-only and cannot perform write actions."
            )

        if uses_network and not scope.allow_network:
            raise ScopeViolationError(
                f"Agent '{contract.agent_id}' ({contract.role.value}) is not permitted to use network access."
            )

        boundary = self._build_permission_boundary(contract)
        required_cap = capability
        if required_cap is None:
            if is_write:
                required_cap = Capability.WRITE_REPO
            elif uses_network:
                required_cap = Capability.CALL_EXTERNAL_API
            else:
                required_cap = Capability.READ_REPO

        normalized_target = _normalize_path(target_path) if target_path else None
        # Only enforce resource_scopes via PermissionBoundary on write operations or when explicitly scoped
        cap_resource = normalized_target if (is_write and normalized_target) else None
        enforce_capability(boundary, required_cap, resource=cap_resource)

        if normalized_target is not None and is_write:
            for protected in scope.protected_path_prefixes:
                if _paths_overlap(normalized_target, protected):
                    raise PermissionBoundaryError(
                        f"Agent '{contract.agent_id}' cannot write to protected path '{normalized_target}'."
                    )
            if contract.owned_paths and not any(
                _paths_overlap(normalized_target, owned) for owned in contract.owned_paths
            ):
                raise ScopeViolationError(
                    f"Path '{normalized_target}' is outside task '{task_id}' owned paths {contract.owned_paths}."
                )

        return True

    def check_budget(self, task_id: str, usage: ExecutionUsage) -> bool:
        """Validate resource usage against the contract's TaskBudget."""
        contract = self._require_contract(task_id)
        adapter_assignment = TaskAssignment(
            task_id=contract.task_id,
            worker_id=contract.agent_id,
            title=contract.title,
            input_contract=InputContract(),
            budget=contract.budget,
            deadline=contract.deadline,
            output_schema=OutputSchema(),
            scope=TaskScope(),
            assigned_at=contract.created_at,
        )
        return self._assignment_manager.check_budget(adapter_assignment, usage)

    def complete_task(
        self,
        task_id: str,
        *,
        output_payload: dict[str, Any],
        usage: ExecutionUsage,
        evidence_artifacts: list[str] | None = None,
        now: datetime | None = None,
    ) -> AgentTaskContract:
        """Validate typed agent output, budget, deadline, and evidence; reject invalid output."""
        contract = self._require_contract(task_id)
        current = now or datetime.now(UTC)
        if current.tzinfo is None:
            current = current.replace(tzinfo=UTC)

        if current > contract.deadline:
            self._contracts[task_id] = contract.model_copy(
                update={"status": TaskLifecycleStatus.FAILED, "usage": usage}
            )
            raise ScopeViolationError(f"Task '{task_id}' completed after deadline.")

        try:
            self.check_budget(task_id, usage)
        except BudgetExceededError:
            self._contracts[task_id] = contract.model_copy(
                update={"status": TaskLifecycleStatus.FAILED, "usage": usage}
            )
            raise

        output_errors = validate_typed_payload(
            contract.output_schema, output_payload, direction="output"
        )
        if output_errors:
            self._contracts[task_id] = contract.model_copy(
                update={"status": TaskLifecycleStatus.REJECTED, "usage": usage}
            )
            raise ContractValidationError("; ".join(output_errors))

        artifacts = list(evidence_artifacts or [])
        missing_evidence = [e for e in contract.required_evidence if e not in artifacts]
        if missing_evidence:
            self._contracts[task_id] = contract.model_copy(
                update={"status": TaskLifecycleStatus.REJECTED, "usage": usage}
            )
            raise ContractValidationError(
                f"Output missing required evidence artifacts: {missing_evidence}"
            )

        # Agents cannot mark their own work independently verified.
        next_status = (
            TaskLifecycleStatus.COMPLETED_UNVERIFIED
            if contract.requires_independent_review
            else TaskLifecycleStatus.VERIFIED
        )
        updated = contract.model_copy(
            update={
                "status": next_status,
                "output_payload": output_payload,
                "evidence_artifacts": artifacts,
                "usage": usage,
            }
        )
        self._contracts[task_id] = updated
        return updated

    def evaluate_failure(
        self,
        task_id: str,
        *,
        error_category: str,
        error_message: str,
    ) -> RetryDecision:
        """Evaluate a task failure against the contract's retry and escalation policy."""
        contract = self._require_contract(task_id)
        policy = contract.retry_policy
        attempt_number = contract.attempts + 1

        if error_category in policy.immediate_escalation_categories:
            decision = RetryDecision(
                task_id=task_id,
                attempt_number=attempt_number,
                error_category=error_category,
                error_message=error_message,
                outcome=RetryOutcome.ESCALATE,
                next_backoff_seconds=0.0,
                escalate_to=policy.escalation_target,
                requires_human_approval=True,
            )
            new_status = TaskLifecycleStatus.ESCALATED
        elif error_category in policy.retryable_categories and attempt_number <= policy.max_retries:
            backoff = policy.backoff_seconds * (policy.backoff_multiplier ** (attempt_number - 1))
            decision = RetryDecision(
                task_id=task_id,
                attempt_number=attempt_number,
                error_category=error_category,
                error_message=error_message,
                outcome=RetryOutcome.RETRY,
                next_backoff_seconds=round(backoff, 3),
                escalate_to=None,
                requires_human_approval=False,
            )
            new_status = TaskLifecycleStatus.RUNNING
        elif error_category in policy.retryable_categories:
            decision = RetryDecision(
                task_id=task_id,
                attempt_number=attempt_number,
                error_category=error_category,
                error_message=error_message,
                outcome=RetryOutcome.ESCALATE,
                next_backoff_seconds=0.0,
                escalate_to=policy.escalation_target,
                requires_human_approval=policy.require_human_on_exhaustion,
            )
            new_status = TaskLifecycleStatus.ESCALATED
        else:
            decision = RetryDecision(
                task_id=task_id,
                attempt_number=attempt_number,
                error_category=error_category,
                error_message=error_message,
                outcome=RetryOutcome.ABORT,
                next_backoff_seconds=0.0,
                escalate_to=policy.escalation_target,
                requires_human_approval=policy.require_human_on_exhaustion,
            )
            new_status = TaskLifecycleStatus.FAILED

        self._contracts[task_id] = contract.model_copy(
            update={"attempts": attempt_number, "status": new_status}
        )
        self._retry_history.setdefault(task_id, []).append(decision)
        return decision

    def validate_and_record_handoff(self, handoff: AgentHandoff) -> HandoffValidationResult:
        """Validate producer output, evidence, consumer input schema, and optional ownership transfer."""
        errors: list[str] = []
        from_contract = self._contracts.get(handoff.from_task_id)
        to_contract = self._contracts.get(handoff.to_task_id)

        if from_contract is None:
            errors.append(f"Producer task '{handoff.from_task_id}' not found.")
        if to_contract is None:
            errors.append(f"Consumer task '{handoff.to_task_id}' not found.")

        if from_contract is not None:
            if from_contract.agent_id != handoff.from_agent_id:
                errors.append(
                    f"Producer agent mismatch: expected '{from_contract.agent_id}', got '{handoff.from_agent_id}'."
                )
            if from_contract.role != handoff.from_role:
                errors.append(
                    f"Producer role mismatch: expected '{from_contract.role.value}', got '{handoff.from_role.value}'."
                )
            errors.extend(
                validate_typed_payload(
                    from_contract.output_schema,
                    handoff.payload,
                    direction="handoff_producer_output",
                )
            )
            missing_evidence = [
                e for e in from_contract.required_evidence if e not in handoff.evidence_refs
            ]
            if missing_evidence:
                errors.append(f"Handoff missing required producer evidence: {missing_evidence}")

        if to_contract is not None:
            if to_contract.agent_id != handoff.to_agent_id:
                errors.append(
                    f"Consumer agent mismatch: expected '{to_contract.agent_id}', got '{handoff.to_agent_id}'."
                )
            if to_contract.role != handoff.to_role:
                errors.append(
                    f"Consumer role mismatch: expected '{to_contract.role.value}', got '{handoff.to_role.value}'."
                )
            errors.extend(
                validate_typed_payload(
                    to_contract.input_schema, handoff.payload, direction="handoff_consumer_input"
                )
            )

        if errors:
            return HandoffValidationResult(
                handoff_id=handoff.handoff_id,
                valid=False,
                errors=errors,
            )

        transferred_paths: list[str] = []
        if (
            handoff.transfer_file_ownership
            and from_contract is not None
            and to_contract is not None
        ):
            existing_claim = self._ownership.pop(from_contract.task_id, None)
            if existing_claim is not None:
                transferred_paths = list(existing_claim.paths)
                merged_paths = sorted(set(to_contract.owned_paths) | set(transferred_paths))
                self._ownership[to_contract.task_id] = FileOwnershipClaim(
                    task_id=to_contract.task_id,
                    agent_id=to_contract.agent_id,
                    role=to_contract.role,
                    paths=merged_paths,
                    exclusive=True,
                    conflict_policy=to_contract.conflict_policy,
                )
                self._contracts[to_contract.task_id] = to_contract.model_copy(
                    update={"owned_paths": merged_paths}
                )

        self._handoffs.append(handoff)
        return HandoffValidationResult(
            handoff_id=handoff.handoff_id,
            valid=True,
            errors=[],
            transferred_paths=transferred_paths,
        )

    def submit_independent_review(
        self, request: IndependentReviewRequest
    ) -> IndependentReviewVerdict:
        """Enforce independent review separation of duties and record review verdict."""
        contract = self._require_contract(request.task_id)
        reviewer_spec = self.get_role(request.reviewer_role)

        if not reviewer_spec.can_independently_verify:
            raise IndependentReviewError(
                f"Role '{request.reviewer_role.value}' is not authorized to perform independent verification."
            )

        if request.reviewer_agent_id == contract.agent_id:
            raise IndependentReviewError(
                f"Agent '{request.reviewer_agent_id}' cannot independently verify its own task '{contract.task_id}'."
            )

        if contract.output_payload is None:
            raise IndependentReviewError(
                f"Task '{contract.task_id}' has no validated output to review."
            )

        if request.status == ReviewStatus.APPROVED:
            missing_evidence = [
                e for e in contract.required_evidence if e not in request.verified_evidence_refs
            ]
            if missing_evidence:
                raise IndependentReviewError(
                    f"Cannot approve task '{contract.task_id}' without verifying required evidence: {missing_evidence}"
                )

        verdict = IndependentReviewVerdict(
            review_id=request.review_id,
            task_id=contract.task_id,
            author_agent_id=contract.agent_id,
            reviewer_agent_id=request.reviewer_agent_id,
            reviewer_role=request.reviewer_role,
            status=request.status,
            findings=request.findings,
            verified_evidence_refs=request.verified_evidence_refs,
            notes=request.notes,
        )
        self._reviews.setdefault(contract.task_id, []).append(verdict)

        status_map = {
            ReviewStatus.APPROVED: TaskLifecycleStatus.VERIFIED,
            ReviewStatus.CHANGES_REQUESTED: TaskLifecycleStatus.CHANGES_REQUESTED,
            ReviewStatus.REJECTED: TaskLifecycleStatus.REJECTED,
        }
        self._contracts[contract.task_id] = contract.model_copy(
            update={"status": status_map[request.status]}
        )
        if request.status == ReviewStatus.APPROVED:
            self.release_files(contract.task_id)

        return verdict

    def _require_contract(self, task_id: str) -> AgentTaskContract:
        contract = self._contracts.get(task_id)
        if contract is None:
            raise KeyError(f"Task contract '{task_id}' not found.")
        return contract
