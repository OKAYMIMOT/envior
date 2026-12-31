"""PR IA-02 — Standardized Agent Contract System & Versioned Agent Registry.

Provides one consistent, versioned definition and execution contract for all
ENVIOR and DscvrySrch agents:
- Versioned `AgentContractRegistry` with semver resolution and strict validation
- Input and output schema validation reusing `validate_typed_payload`
- Enforceable tool, action, capability, write, network, and protected-path guards
- All 11 canonical core agent definitions (Shared Intelligence Runtime §5.1)
- All 7 existing Discovery specialists mapped into standardized contracts
- Seamless bridge to `AgentContractEngine` so existing P7-04 workflows remain intact

Reuses existing ENVIOR modules and L3-verified capabilities:
`instructor-container-blueprint`, `instructor-data-models`, `instructor-api-subsystem`,
`resend-python-container-blueprint`, `openai-swarm-data-models`,
`qdrant-client-data-models`, `unleash-client-python-container-blueprint`,
`stripe-python-api-subsystem`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from packages.agent_orchestration.agent_contracts import (
    L3_VERIFIED_CAPABILITIES,
    AgentContractEngine,
    _builder_scope,
    _default_budget,
    _normalize_path,
    _paths_overlap,
    _read_only_scope,
    validate_typed_payload,
)
from packages.agent_orchestration.task_assignment import (
    ContractValidationError,
    ScopeViolationError,
)
from packages.common_models.agent_contracts import (
    AgentRole,
    AgentTaskContract,
    ConflictPolicy,
    CoreAgentRole,
    ExecutionTier,
    FieldType,
    FileConflict,
    MemoryIsolationLevel,
    MemoryScopePolicy,
    ModelExecutionPolicy,
    QualityCriteria,
    RetryEscalationPolicy,
    RoleSpecification,
    StandardAgentContract,
    TimeoutPolicy,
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
from packages.network_orchestration.specialist_orchestrator import (
    _DEFAULT_RESPONSIBILITIES,
    SpecialistContribution,
    SpecialistSystem,
)
from workers.intelligence.model_routing import ALLOWED_PLANNING_MODEL, ALLOWED_TASK_MODEL


def _semver_key(version: str) -> tuple[int, int, int]:
    major, minor, patch = version.split(".")
    return (int(major), int(minor), int(patch))


def _standard_input_schema(
    name: str,
    extra_fields: list[TypedFieldSpec] | None = None,
) -> TypedContractSchema:
    fields: list[TypedFieldSpec] = [
        TypedFieldSpec(name="task_id", field_type=FieldType.STRING, required=True, min_length=1),
        TypedFieldSpec(name="objective", field_type=FieldType.STRING, required=True, min_length=1),
        TypedFieldSpec(name="context", field_type=FieldType.OBJECT, required=False),
    ]
    if extra_fields:
        fields.extend(extra_fields)
    return TypedContractSchema(schema_name=name, schema_version="1.0", fields=fields, strict=True)


def _standard_output_schema(
    name: str,
    extra_fields: list[TypedFieldSpec] | None = None,
) -> TypedContractSchema:
    fields: list[TypedFieldSpec] = [
        TypedFieldSpec(
            name="status",
            field_type=FieldType.STRING,
            required=True,
            allowed_values=["completed", "blocked", "needs_escalation"],
        ),
        TypedFieldSpec(name="summary", field_type=FieldType.STRING, required=True, min_length=1),
        TypedFieldSpec(name="evidence_refs", field_type=FieldType.LIST, required=True),
        TypedFieldSpec(
            name="confidence",
            field_type=FieldType.FLOAT,
            required=True,
            min_value=0.0,
            max_value=1.0,
        ),
    ]
    if extra_fields:
        fields.extend(extra_fields)
    return TypedContractSchema(schema_name=name, schema_version="1.0", fields=fields, strict=True)


class AgentContractRegistry:
    """Versioned registry for standardized agent contracts with validation and enforcement."""

    def __init__(self, contracts: list[StandardAgentContract] | None = None) -> None:
        self._contracts: dict[str, dict[str, StandardAgentContract]] = {}
        for contract in contracts or []:
            self.register(contract)

    def register(self, contract: StandardAgentContract | dict[str, Any]) -> StandardAgentContract:
        """Validate and register a versioned agent contract. Rejects invalid or duplicate versions."""
        if isinstance(contract, dict):
            try:
                parsed = StandardAgentContract.model_validate(contract)
            except Exception as exc:
                raise ContractValidationError(f"Invalid agent contract: {exc}") from exc
        elif isinstance(contract, StandardAgentContract):
            parsed = StandardAgentContract.model_validate(contract.model_dump())
        else:
            raise ContractValidationError(
                f"Expected StandardAgentContract or dict, got {type(contract).__name__}."
            )

        versions = self._contracts.setdefault(parsed.agent_id, {})
        if parsed.version in versions:
            raise ContractValidationError(
                f"Agent contract '{parsed.agent_id}' version '{parsed.version}' is already registered."
            )
        versions[parsed.version] = parsed
        return parsed

    def get(self, agent_id: str, version: str | None = None) -> StandardAgentContract:
        """Retrieve a registered agent contract by ID and optional semantic version (defaults to latest)."""
        versions = self._contracts.get(agent_id)
        if not versions:
            raise KeyError(f"Agent contract '{agent_id}' is not registered.")
        if version is not None:
            if version not in versions:
                raise KeyError(
                    f"Agent contract '{agent_id}' version '{version}' not found "
                    f"(available: {sorted(versions.keys(), key=_semver_key)})."
                )
            return versions[version]
        latest = max(versions.keys(), key=_semver_key)
        return versions[latest]

    def list_versions(self, agent_id: str) -> list[str]:
        """Return all registered semantic versions for an agent in ascending order."""
        versions = self._contracts.get(agent_id)
        if not versions:
            raise KeyError(f"Agent contract '{agent_id}' is not registered.")
        return sorted(versions.keys(), key=_semver_key)

    def list_agents(
        self,
        *,
        role: CoreAgentRole | None = None,
        discovery_only: bool = False,
        include_all_versions: bool = False,
    ) -> list[StandardAgentContract]:
        """List registered agent contracts, optionally filtered by role or Discovery origin."""
        results: list[StandardAgentContract] = []
        for agent_id in sorted(self._contracts.keys()):
            versions = self._contracts[agent_id]
            selected = (
                [versions[v] for v in sorted(versions.keys(), key=_semver_key)]
                if include_all_versions
                else [versions[max(versions.keys(), key=_semver_key)]]
            )
            for contract in selected:
                if role is not None and contract.role != role:
                    continue
                if discovery_only and contract.discovery_system is None:
                    continue
                results.append(contract)
        return results

    def get_by_discovery_system(
        self,
        system: SpecialistSystem | str,
        *,
        version: str | None = None,
    ) -> StandardAgentContract:
        """Look up the standardized contract mapped to a Discovery specialist system."""
        sys_key = system.value if isinstance(system, SpecialistSystem) else str(system).upper()
        agent_id = f"discovery.{sys_key.lower()}"
        return self.get(agent_id, version=version)

    def validate_input(
        self,
        agent_id: str,
        payload: dict[str, Any],
        *,
        version: str | None = None,
    ) -> list[str]:
        """Validate an input payload against the agent's versioned input_schema."""
        contract = self.get(agent_id, version=version)
        return validate_typed_payload(contract.input_schema, payload, direction="input")

    def validate_output(
        self,
        agent_id: str,
        payload: dict[str, Any],
        *,
        version: str | None = None,
    ) -> list[str]:
        """Validate an output payload against the agent's versioned output_schema and quality criteria."""
        contract = self.get(agent_id, version=version)
        errors = validate_typed_payload(contract.output_schema, payload, direction="output")
        if (
            not errors
            and "confidence" in payload
            and isinstance(payload["confidence"], (int, float))
            and not isinstance(payload["confidence"], bool)
            and payload["confidence"] < contract.quality_criteria.min_confidence
            and payload.get("status") == "completed"
        ):
            errors.append(
                f"Output confidence {payload['confidence']} is below minimum threshold "
                f"{contract.quality_criteria.min_confidence} for agent '{contract.agent_id}'."
            )
        return errors

    def authorize_tool(
        self,
        agent_id: str,
        *,
        tool: str,
        action: str,
        capability: Capability | None = None,
        target_path: str | None = None,
        is_write: bool = False,
        uses_network: bool = False,
        version: str | None = None,
    ) -> bool:
        """Enforce least-privilege tool, action, capability, write, network, and path permissions."""
        contract = self.get(agent_id, version=version)
        scope: ToolPermissionScope = contract.permissions

        if tool in scope.denied_tools:
            raise ScopeViolationError(
                f"Tool '{tool}' is explicitly denied for agent '{contract.agent_id}'."
            )
        if contract.allowed_tools and tool not in contract.allowed_tools:
            raise ScopeViolationError(
                f"Tool '{tool}' is outside allowed_tools for agent '{contract.agent_id}'."
            )
        if scope.allowed_tools and tool not in scope.allowed_tools:
            raise ScopeViolationError(
                f"Tool '{tool}' is outside permissions.allowed_tools for agent '{contract.agent_id}'."
            )
        if scope.allowed_actions and action not in scope.allowed_actions:
            raise ScopeViolationError(
                f"Action '{action}' is not permitted for agent '{contract.agent_id}'."
            )
        if is_write and not scope.allow_write:
            raise ScopeViolationError(
                f"Write operations are disabled for read-only agent '{contract.agent_id}'."
            )
        if uses_network and not scope.allow_network:
            raise ScopeViolationError(
                f"Network access is disabled for agent '{contract.agent_id}'."
            )

        if capability is not None:
            if capability in scope.denied_capabilities:
                raise PermissionBoundaryError(
                    f"Capability '{capability.value}' is denied for agent '{contract.agent_id}'."
                )
            boundary = PermissionBoundary(
                actor_id=contract.agent_id,
                actor_type=ActorType.AGENT,
                allowed_capabilities=frozenset(scope.allowed_capabilities),
            )
            enforce_capability(boundary, capability)

        if target_path is not None:
            norm_target = _normalize_path(target_path)
            for protected in scope.protected_path_prefixes:
                if _paths_overlap(norm_target, protected):
                    raise PermissionBoundaryError(
                        f"Access to protected path '{norm_target}' is forbidden for agent '{contract.agent_id}'."
                    )
            if (
                is_write
                and scope.allowed_path_prefixes
                and not any(
                    _paths_overlap(norm_target, prefix) for prefix in scope.allowed_path_prefixes
                )
            ):
                raise ScopeViolationError(
                    f"Write target '{norm_target}' is outside allowed_path_prefixes for '{contract.agent_id}'."
                )

        return True

    def to_role_specification(
        self,
        agent_id: str,
        *,
        version: str | None = None,
    ) -> RoleSpecification:
        """Adapt a StandardAgentContract into a legacy P7-04 RoleSpecification."""
        contract = self.get(agent_id, version=version)
        legacy = contract.legacy_role or _CORE_TO_LEGACY_ROLE[contract.role]
        return RoleSpecification(
            role=legacy,
            title=contract.name,
            description=contract.description,
            default_scope=contract.permissions.model_copy(deep=True),
            default_budget=contract.budget_policy.model_copy(deep=True),
            default_retry_policy=contract.failure_policy.model_copy(deep=True),
            can_independently_verify=contract.quality_criteria.can_independently_verify,
            requires_independent_review=contract.quality_criteria.requires_independent_verification,
        )

    def create_task_contract(
        self,
        engine: AgentContractEngine,
        *,
        agent_id: str,
        task_id: str,
        input_payload: dict[str, Any],
        deadline: datetime,
        owned_paths: list[str] | None = None,
        conflict_policy: ConflictPolicy = ConflictPolicy.FAIL_FAST,
        version: str | None = None,
        now: datetime | None = None,
    ) -> tuple[AgentTaskContract, list[FileConflict]]:
        """Instantiate an executable P7-04 AgentTaskContract from a registered StandardAgentContract."""
        contract = self.get(agent_id, version=version)
        legacy_role = contract.legacy_role or _CORE_TO_LEGACY_ROLE[contract.role]
        return engine.create_contract(
            task_id=task_id,
            agent_id=contract.agent_id,
            role=legacy_role,
            title=f"{contract.name} ({contract.version})",
            input_schema=contract.input_schema,
            input_payload=input_payload,
            output_schema=contract.output_schema,
            deadline=deadline,
            tool_scope=contract.permissions.model_copy(deep=True),
            owned_paths=owned_paths,
            conflict_policy=conflict_policy,
            budget=contract.budget_policy.model_copy(deep=True),
            retry_policy=contract.failure_policy.model_copy(deep=True),
            definition_of_done=list(contract.quality_criteria.acceptance_checks),
            required_evidence=list(contract.quality_criteria.required_evidence_types),
            requires_independent_review=contract.quality_criteria.requires_independent_verification,
            now=now,
        )


_CORE_TO_LEGACY_ROLE: dict[CoreAgentRole, AgentRole] = {
    CoreAgentRole.ORCHESTRATOR: AgentRole.ARCHITECT,
    CoreAgentRole.ARCHITECT: AgentRole.ARCHITECT,
    CoreAgentRole.RESEARCHER: AgentRole.RESEARCH_EVIDENCE_ANALYST,
    CoreAgentRole.REPOSITORY_ANALYST: AgentRole.REPO_REVERSE_ENGINEER,
    CoreAgentRole.ENGINEER: AgentRole.BACKEND_ENGINEER,
    CoreAgentRole.DEBUGGER: AgentRole.BACKEND_ENGINEER,
    CoreAgentRole.TESTER: AgentRole.TEST_ENGINEER,
    CoreAgentRole.SECURITY_REVIEWER: AgentRole.SECURITY_REVIEWER,
    CoreAgentRole.QUALITY_REVIEWER: AgentRole.INDEPENDENT_VERIFIER,
    CoreAgentRole.LIBRARIAN: AgentRole.REPO_REVERSE_ENGINEER,
    CoreAgentRole.EVALUATOR: AgentRole.PERFORMANCE_RELIABILITY_ENGINEER,
}


def build_core_agent_contracts() -> list[StandardAgentContract]:
    """Build the 11 canonical Shared Intelligence Runtime core agent contracts (§5.1)."""
    return [
        StandardAgentContract(
            agent_id="core.orchestrator",
            name="Orchestrator",
            role=CoreAgentRole.ORCHESTRATOR,
            description="Coordinates workflows, decomposes objectives into tasks, and delegates to specialists.",
            objectives=[
                "Decompose objectives into dependency-ordered specialist tasks",
                "Enforce budgets, permissions, and independent verification gates",
            ],
            input_schema=_standard_input_schema(
                "orchestrator_input",
                [TypedFieldSpec(name="workflow_id", field_type=FieldType.STRING, required=False)],
            ),
            output_schema=_standard_output_schema(
                "orchestrator_output",
                [TypedFieldSpec(name="delegated_tasks", field_type=FieldType.LIST, required=True)],
            ),
            allowed_tools=[
                "read_file",
                "search_repo",
                "query_memory",
                "delegate_task",
                "query_catalog",
            ],
            permissions=_read_only_scope(
                tools=[
                    "read_file",
                    "search_repo",
                    "query_memory",
                    "delegate_task",
                    "query_catalog",
                ],
                actions=["read", "plan", "delegate", "coordinate"],
            ),
            memory_scope=MemoryScopePolicy(
                read_namespaces=["workflow", "project", "catalog", "engineering_memory"],
                write_namespaces=["workflow_state"],
                isolation_level=MemoryIsolationLevel.WORKFLOW,
                max_context_tokens=32_000,
            ),
            model_policy=ModelExecutionPolicy(
                preferred_tier=ExecutionTier.TIER_2_QWEN_STRONG,
                preferred_local_models=["qwen2.5-coder:14b", "qwen2.5:7b"],
                allow_remote_escalation=True,
                allowed_remote_models=[ALLOWED_PLANNING_MODEL],
                require_tool_calling=True,
                max_escalation_tier=ExecutionTier.TIER_3_ESCALATION,
            ),
            budget_policy=_default_budget(
                tokens=48_000, cost_usd=0.60, steps=30, duration_seconds=600.0
            ),
            timeout_policy=TimeoutPolicy(
                soft_timeout_seconds=180.0,
                hard_timeout_seconds=600.0,
                per_tool_timeout_seconds=60.0,
            ),
            quality_criteria=QualityCriteria(
                min_confidence=0.75,
                required_evidence_types=["task_graph", "verification_reference"],
                requires_independent_verification=True,
                acceptance_checks=["all_subtasks_have_contracts", "verification_scheduled"],
            ),
            failure_policy=RetryEscalationPolicy(max_retries=2, escalation_target="human_operator"),
            version="1.0.0",
            legacy_role=AgentRole.ARCHITECT,
        ),
        StandardAgentContract(
            agent_id="core.architect",
            name="Architect",
            role=CoreAgentRole.ARCHITECT,
            description="Designs system architecture, capability reuse plans, and interface contracts.",
            objectives=[
                "Produce architecture plans prioritizing verified capability reuse",
                "Define explicit interfaces, security boundaries, and rollback paths",
            ],
            input_schema=_standard_input_schema("architect_input"),
            output_schema=_standard_output_schema(
                "architect_output",
                [
                    TypedFieldSpec(
                        name="architecture_plan", field_type=FieldType.OBJECT, required=True
                    )
                ],
            ),
            allowed_tools=["read_file", "search_repo", "query_catalog", "query_memory"],
            permissions=_read_only_scope(
                tools=["read_file", "search_repo", "query_catalog", "query_memory"],
                actions=["read", "design", "select_architecture", "approve_handoff"],
            ),
            memory_scope=MemoryScopePolicy(
                read_namespaces=["project", "catalog", "architecture_decisions"],
                write_namespaces=["architecture_decisions"],
                isolation_level=MemoryIsolationLevel.PROJECT,
                max_context_tokens=32_000,
            ),
            model_policy=ModelExecutionPolicy(
                preferred_tier=ExecutionTier.TIER_2_QWEN_STRONG,
                preferred_local_models=["qwen2.5-coder:14b"],
                allow_remote_escalation=True,
                allowed_remote_models=[ALLOWED_PLANNING_MODEL],
                max_escalation_tier=ExecutionTier.TIER_3_ESCALATION,
            ),
            budget_policy=_default_budget(
                tokens=48_000, cost_usd=0.75, steps=25, duration_seconds=420.0
            ),
            timeout_policy=TimeoutPolicy(
                soft_timeout_seconds=180.0,
                hard_timeout_seconds=420.0,
                per_tool_timeout_seconds=60.0,
            ),
            quality_criteria=QualityCriteria(
                min_confidence=0.75,
                required_evidence_types=["architecture_plan", "capability_reuse_check"],
                requires_independent_verification=True,
                acceptance_checks=["reuses_existing_modules", "documents_security_boundaries"],
            ),
            failure_policy=RetryEscalationPolicy(max_retries=2, escalation_target="human_operator"),
            version="1.0.0",
            legacy_role=AgentRole.ARCHITECT,
        ),
        StandardAgentContract(
            agent_id="core.researcher",
            name="Researcher",
            role=CoreAgentRole.RESEARCHER,
            description="Investigates external information, synthesizes findings, and validates evidence.",
            objectives=[
                "Gather verifiable primary-source evidence for research objectives",
                "Preserve citations, uncertainty, and conflicting viewpoints",
            ],
            input_schema=_standard_input_schema("researcher_input"),
            output_schema=_standard_output_schema(
                "researcher_output",
                [
                    TypedFieldSpec(
                        name="findings", field_type=FieldType.LIST, required=True, min_length=1
                    )
                ],
            ),
            allowed_tools=["read_file", "search_repo", "web_search", "query_memory"],
            permissions=_read_only_scope(
                tools=["read_file", "search_repo", "web_search", "query_memory"],
                actions=["read", "search", "cite_evidence"],
                allow_network=True,
            ),
            memory_scope=MemoryScopePolicy(
                read_namespaces=["research", "discovery_memory", "project"],
                write_namespaces=["research_findings"],
                isolation_level=MemoryIsolationLevel.WORKFLOW,
                max_context_tokens=24_000,
            ),
            model_policy=ModelExecutionPolicy(
                preferred_tier=ExecutionTier.TIER_1_QWEN_SMALL,
                preferred_local_models=["qwen2.5:7b", "qwen2.5-coder:7b"],
                allow_remote_escalation=False,
            ),
            budget_policy=_default_budget(
                tokens=32_000, cost_usd=0.45, steps=20, duration_seconds=300.0
            ),
            timeout_policy=TimeoutPolicy(
                soft_timeout_seconds=120.0,
                hard_timeout_seconds=300.0,
                per_tool_timeout_seconds=45.0,
            ),
            quality_criteria=QualityCriteria(
                min_confidence=0.70,
                required_evidence_types=["source_citation"],
                requires_independent_verification=True,
                acceptance_checks=["claims_have_evidence_refs"],
            ),
            failure_policy=RetryEscalationPolicy(max_retries=2, escalation_target="architect"),
            version="1.0.0",
            legacy_role=AgentRole.RESEARCH_EVIDENCE_ANALYST,
        ),
        StandardAgentContract(
            agent_id="core.repository_analyst",
            name="Repository Analyst",
            role=CoreAgentRole.REPOSITORY_ANALYST,
            description="Reverse-engineers repositories and extracts structural Software DNA and dependencies.",
            objectives=[
                "Inspect repository modules, AST symbols, routes, and dependencies deterministically",
                "Identify reusable components and architectural gaps",
            ],
            input_schema=_standard_input_schema(
                "repository_analyst_input",
                [
                    TypedFieldSpec(
                        name="repo_path", field_type=FieldType.STRING, required=True, min_length=1
                    )
                ],
            ),
            output_schema=_standard_output_schema(
                "repository_analyst_output",
                [TypedFieldSpec(name="components", field_type=FieldType.LIST, required=True)],
            ),
            allowed_tools=["read_file", "search_repo", "ast_parse", "git_log"],
            permissions=_read_only_scope(
                tools=["read_file", "search_repo", "ast_parse", "git_log"],
                actions=["read", "inspect_ast", "map_dependencies"],
            ),
            memory_scope=MemoryScopePolicy(
                read_namespaces=["project", "catalog", "software_dna"],
                write_namespaces=["software_dna"],
                isolation_level=MemoryIsolationLevel.PROJECT,
                max_context_tokens=32_000,
            ),
            model_policy=ModelExecutionPolicy(
                preferred_tier=ExecutionTier.TIER_2_QWEN_STRONG,
                preferred_local_models=["qwen2.5-coder:14b", "qwen2.5-coder:7b"],
                allow_remote_escalation=False,
            ),
            budget_policy=_default_budget(
                tokens=40_000, cost_usd=0.50, steps=25, duration_seconds=300.0
            ),
            timeout_policy=TimeoutPolicy(
                soft_timeout_seconds=120.0,
                hard_timeout_seconds=300.0,
                per_tool_timeout_seconds=60.0,
            ),
            quality_criteria=QualityCriteria(
                min_confidence=0.75,
                required_evidence_types=["file_inventory", "symbol_map"],
                requires_independent_verification=True,
                acceptance_checks=["grounded_in_repository_files"],
            ),
            failure_policy=RetryEscalationPolicy(max_retries=2, escalation_target="architect"),
            version="1.0.0",
            legacy_role=AgentRole.REPO_REVERSE_ENGINEER,
        ),
        StandardAgentContract(
            agent_id="core.engineer",
            name="Engineer",
            role=CoreAgentRole.ENGINEER,
            description="Implements approved code changes within bounded file ownership and test criteria.",
            objectives=[
                "Implement scoped changes cleanly while reusing existing ENVIOR capabilities",
                "Verify code compiles and passes targeted unit tests before handoff",
            ],
            input_schema=_standard_input_schema(
                "engineer_input",
                [TypedFieldSpec(name="target_paths", field_type=FieldType.LIST, required=False)],
            ),
            output_schema=_standard_output_schema(
                "engineer_output",
                [TypedFieldSpec(name="modified_files", field_type=FieldType.LIST, required=True)],
            ),
            allowed_tools=[
                "read_file",
                "edit_file",
                "write_file",
                "search_repo",
                "run_pytest",
                "run_ruff",
            ],
            permissions=_builder_scope(
                tools=[
                    "read_file",
                    "edit_file",
                    "write_file",
                    "search_repo",
                    "run_pytest",
                    "run_ruff",
                ],
                actions=["read", "write", "test", "lint"],
                allowed_path_prefixes=["apps/", "packages/", "workers/", "tests/", "docs/"],
            ),
            memory_scope=MemoryScopePolicy(
                read_namespaces=["workflow", "project", "catalog", "engineering_memory"],
                write_namespaces=["workflow_artifacts"],
                isolation_level=MemoryIsolationLevel.TASK,
                max_context_tokens=32_000,
            ),
            model_policy=ModelExecutionPolicy(
                preferred_tier=ExecutionTier.TIER_2_QWEN_STRONG,
                preferred_local_models=["qwen2.5-coder:14b", "qwen2.5-coder:7b"],
                allow_remote_escalation=True,
                allowed_remote_models=[ALLOWED_TASK_MODEL],
                require_tool_calling=True,
                max_escalation_tier=ExecutionTier.TIER_3_ESCALATION,
            ),
            budget_policy=_default_budget(
                tokens=64_000, cost_usd=1.00, steps=40, duration_seconds=600.0
            ),
            timeout_policy=TimeoutPolicy(
                soft_timeout_seconds=240.0,
                hard_timeout_seconds=600.0,
                per_tool_timeout_seconds=120.0,
            ),
            quality_criteria=QualityCriteria(
                min_confidence=0.75,
                required_evidence_types=["diff", "pytest_result"],
                requires_independent_verification=True,
                acceptance_checks=["tests_executed", "no_protected_path_edits"],
            ),
            failure_policy=RetryEscalationPolicy(max_retries=2, escalation_target="debugger"),
            version="1.0.0",
            legacy_role=AgentRole.BACKEND_ENGINEER,
        ),
        StandardAgentContract(
            agent_id="core.debugger",
            name="Debugger",
            role=CoreAgentRole.DEBUGGER,
            description="Diagnoses root causes of test, runtime, or build failures and applies minimal repairs.",
            objectives=[
                "Reproduce and isolate root causes from logs and failing tests",
                "Apply minimal targeted fixes with regression tests",
            ],
            input_schema=_standard_input_schema(
                "debugger_input",
                [
                    TypedFieldSpec(
                        name="failure_trace",
                        field_type=FieldType.STRING,
                        required=True,
                        min_length=1,
                    )
                ],
            ),
            output_schema=_standard_output_schema(
                "debugger_output",
                [
                    TypedFieldSpec(
                        name="root_cause", field_type=FieldType.STRING, required=True, min_length=1
                    ),
                    TypedFieldSpec(name="modified_files", field_type=FieldType.LIST, required=True),
                ],
            ),
            allowed_tools=["read_file", "edit_file", "search_repo", "run_pytest", "run_ruff"],
            permissions=_builder_scope(
                tools=["read_file", "edit_file", "search_repo", "run_pytest", "run_ruff"],
                actions=["read", "write", "diagnose", "test", "lint"],
                allowed_path_prefixes=["apps/", "packages/", "workers/", "tests/"],
            ),
            memory_scope=MemoryScopePolicy(
                read_namespaces=["workflow", "project", "failure_history"],
                write_namespaces=["failure_history"],
                isolation_level=MemoryIsolationLevel.TASK,
                max_context_tokens=32_000,
            ),
            model_policy=ModelExecutionPolicy(
                preferred_tier=ExecutionTier.TIER_2_QWEN_STRONG,
                preferred_local_models=["qwen2.5-coder:14b"],
                allow_remote_escalation=True,
                allowed_remote_models=[ALLOWED_TASK_MODEL],
                require_tool_calling=True,
                max_escalation_tier=ExecutionTier.TIER_3_ESCALATION,
            ),
            budget_policy=_default_budget(
                tokens=56_000, cost_usd=0.85, steps=35, duration_seconds=480.0
            ),
            timeout_policy=TimeoutPolicy(
                soft_timeout_seconds=180.0,
                hard_timeout_seconds=480.0,
                per_tool_timeout_seconds=120.0,
            ),
            quality_criteria=QualityCriteria(
                min_confidence=0.75,
                required_evidence_types=["root_cause_analysis", "pytest_result"],
                requires_independent_verification=True,
                acceptance_checks=["reproduced_and_fixed", "regression_test_added"],
            ),
            failure_policy=RetryEscalationPolicy(max_retries=2, escalation_target="architect"),
            version="1.0.0",
            legacy_role=AgentRole.BACKEND_ENGINEER,
        ),
        StandardAgentContract(
            agent_id="core.tester",
            name="Tester",
            role=CoreAgentRole.TESTER,
            description="Designs and executes unit, contract, integration, and regression test suites.",
            objectives=[
                "Author deterministic tests covering positive, edge, and negative paths",
                "Report exact test execution counts and pass/fail evidence",
            ],
            input_schema=_standard_input_schema("tester_input"),
            output_schema=_standard_output_schema(
                "tester_output",
                [
                    TypedFieldSpec(
                        name="tests_passed",
                        field_type=FieldType.INTEGER,
                        required=True,
                        min_value=0,
                    ),
                    TypedFieldSpec(
                        name="tests_failed",
                        field_type=FieldType.INTEGER,
                        required=True,
                        min_value=0,
                    ),
                ],
            ),
            allowed_tools=["read_file", "edit_file", "write_file", "search_repo", "run_pytest"],
            permissions=_builder_scope(
                tools=["read_file", "edit_file", "write_file", "search_repo", "run_pytest"],
                actions=["read", "write", "test"],
                allowed_path_prefixes=["tests/"],
            ),
            memory_scope=MemoryScopePolicy(
                read_namespaces=["workflow", "project", "test_history"],
                write_namespaces=["test_history"],
                isolation_level=MemoryIsolationLevel.TASK,
                max_context_tokens=24_000,
            ),
            model_policy=ModelExecutionPolicy(
                preferred_tier=ExecutionTier.TIER_1_QWEN_SMALL,
                preferred_local_models=["qwen2.5-coder:7b", "qwen2.5-coder:14b"],
                allow_remote_escalation=False,
            ),
            budget_policy=_default_budget(
                tokens=48_000, cost_usd=0.65, steps=30, duration_seconds=360.0
            ),
            timeout_policy=TimeoutPolicy(
                soft_timeout_seconds=150.0,
                hard_timeout_seconds=360.0,
                per_tool_timeout_seconds=120.0,
            ),
            quality_criteria=QualityCriteria(
                min_confidence=0.80,
                required_evidence_types=["pytest_output"],
                requires_independent_verification=True,
                acceptance_checks=["tests_executed_without_mocking_verdict"],
            ),
            failure_policy=RetryEscalationPolicy(max_retries=2, escalation_target="engineer"),
            version="1.0.0",
            legacy_role=AgentRole.TEST_ENGINEER,
        ),
        StandardAgentContract(
            agent_id="core.security_reviewer",
            name="Security Reviewer",
            role=CoreAgentRole.SECURITY_REVIEWER,
            description="Independently audits permissions, trust boundaries, secrets handling, and vulnerabilities.",
            objectives=[
                "Verify least-privilege boundaries and absence of secret leakage",
                "Emit independent security approval or rejection verdicts",
            ],
            input_schema=_standard_input_schema("security_reviewer_input"),
            output_schema=_standard_output_schema(
                "security_reviewer_output",
                [
                    TypedFieldSpec(
                        name="verdict",
                        field_type=FieldType.STRING,
                        required=True,
                        allowed_values=["approved", "changes_requested", "rejected"],
                    ),
                    TypedFieldSpec(name="findings", field_type=FieldType.LIST, required=True),
                ],
            ),
            allowed_tools=["read_file", "search_repo", "run_semgrep", "run_trivy", "run_pytest"],
            permissions=_read_only_scope(
                tools=["read_file", "search_repo", "run_semgrep", "run_trivy", "run_pytest"],
                actions=["read", "audit_security", "independent_review"],
            ),
            memory_scope=MemoryScopePolicy(
                read_namespaces=["workflow", "project", "security_policies"],
                write_namespaces=["security_reviews"],
                isolation_level=MemoryIsolationLevel.WORKFLOW,
                max_context_tokens=24_000,
            ),
            model_policy=ModelExecutionPolicy(
                preferred_tier=ExecutionTier.TIER_2_QWEN_STRONG,
                preferred_local_models=["qwen2.5-coder:14b"],
                allow_remote_escalation=False,
            ),
            budget_policy=_default_budget(
                tokens=40_000, cost_usd=0.60, steps=25, duration_seconds=360.0
            ),
            timeout_policy=TimeoutPolicy(
                soft_timeout_seconds=150.0,
                hard_timeout_seconds=360.0,
                per_tool_timeout_seconds=90.0,
            ),
            quality_criteria=QualityCriteria(
                min_confidence=0.80,
                required_evidence_types=["security_audit_findings"],
                requires_independent_verification=False,
                can_independently_verify=True,
                acceptance_checks=["separation_of_duties_enforced"],
            ),
            failure_policy=RetryEscalationPolicy(max_retries=1, escalation_target="human_operator"),
            version="1.0.0",
            legacy_role=AgentRole.SECURITY_REVIEWER,
        ),
        StandardAgentContract(
            agent_id="core.quality_reviewer",
            name="Quality Reviewer",
            role=CoreAgentRole.QUALITY_REVIEWER,
            description="Independently evaluates deliverables, test evidence, and contract compliance.",
            objectives=[
                "Verify deliverables against acceptance criteria without sharing authorship",
                "Reject unverified claims or incomplete evidence",
            ],
            input_schema=_standard_input_schema("quality_reviewer_input"),
            output_schema=_standard_output_schema(
                "quality_reviewer_output",
                [
                    TypedFieldSpec(
                        name="verdict",
                        field_type=FieldType.STRING,
                        required=True,
                        allowed_values=["approved", "changes_requested", "rejected"],
                    ),
                    TypedFieldSpec(name="findings", field_type=FieldType.LIST, required=True),
                ],
            ),
            allowed_tools=[
                "read_file",
                "search_repo",
                "run_pytest",
                "run_ruff",
                "inspect_evidence",
            ],
            permissions=_read_only_scope(
                tools=["read_file", "search_repo", "run_pytest", "run_ruff", "inspect_evidence"],
                actions=["read", "verify", "independent_review"],
            ),
            memory_scope=MemoryScopePolicy(
                read_namespaces=["workflow", "project", "verification_records"],
                write_namespaces=["verification_records"],
                isolation_level=MemoryIsolationLevel.WORKFLOW,
                max_context_tokens=24_000,
            ),
            model_policy=ModelExecutionPolicy(
                preferred_tier=ExecutionTier.TIER_2_QWEN_STRONG,
                preferred_local_models=["qwen2.5-coder:14b"],
                allow_remote_escalation=False,
            ),
            budget_policy=_default_budget(
                tokens=40_000, cost_usd=0.60, steps=25, duration_seconds=360.0
            ),
            timeout_policy=TimeoutPolicy(
                soft_timeout_seconds=150.0,
                hard_timeout_seconds=360.0,
                per_tool_timeout_seconds=90.0,
            ),
            quality_criteria=QualityCriteria(
                min_confidence=0.80,
                required_evidence_types=["verification_report"],
                requires_independent_verification=False,
                can_independently_verify=True,
                acceptance_checks=["separation_of_duties_enforced", "reproducible_test_evidence"],
            ),
            failure_policy=RetryEscalationPolicy(max_retries=1, escalation_target="human_operator"),
            version="1.0.0",
            legacy_role=AgentRole.INDEPENDENT_VERIFIER,
        ),
        StandardAgentContract(
            agent_id="core.librarian",
            name="Librarian",
            role=CoreAgentRole.LIBRARIAN,
            description="Maintains reusable knowledge, capability catalog records, and engineering memory.",
            objectives=[
                "Index verified capabilities, provenance, and engineering lessons",
                "Keep memory namespaces clean, deduplicated, and secret-free",
            ],
            input_schema=_standard_input_schema("librarian_input"),
            output_schema=_standard_output_schema(
                "librarian_output",
                [
                    TypedFieldSpec(
                        name="indexed_records",
                        field_type=FieldType.INTEGER,
                        required=True,
                        min_value=0,
                    )
                ],
            ),
            allowed_tools=[
                "read_file",
                "search_repo",
                "query_catalog",
                "query_memory",
                "update_memory",
            ],
            permissions=_read_only_scope(
                tools=[
                    "read_file",
                    "search_repo",
                    "query_catalog",
                    "query_memory",
                    "update_memory",
                ],
                actions=["read", "index", "curate_memory"],
            ),
            memory_scope=MemoryScopePolicy(
                read_namespaces=["project", "catalog", "engineering_memory", "discovery_memory"],
                write_namespaces=["catalog", "engineering_memory"],
                isolation_level=MemoryIsolationLevel.PROJECT,
                max_context_tokens=24_000,
                allow_cross_project_read=True,
            ),
            model_policy=ModelExecutionPolicy(
                preferred_tier=ExecutionTier.TIER_1_QWEN_SMALL,
                preferred_local_models=["qwen2.5:7b"],
                allow_remote_escalation=False,
            ),
            budget_policy=_default_budget(
                tokens=28_000, cost_usd=0.35, steps=20, duration_seconds=240.0
            ),
            timeout_policy=TimeoutPolicy(
                soft_timeout_seconds=90.0, hard_timeout_seconds=240.0, per_tool_timeout_seconds=45.0
            ),
            quality_criteria=QualityCriteria(
                min_confidence=0.75,
                required_evidence_types=["provenance_record"],
                requires_independent_verification=True,
                acceptance_checks=["provenance_attached", "secrets_redacted"],
            ),
            failure_policy=RetryEscalationPolicy(max_retries=2, escalation_target="architect"),
            version="1.0.0",
            legacy_role=AgentRole.REPO_REVERSE_ENGINEER,
        ),
        StandardAgentContract(
            agent_id="core.evaluator",
            name="Evaluator",
            role=CoreAgentRole.EVALUATOR,
            description="Benchmarks local Qwen models and evaluates agent performance against objective suites.",
            objectives=[
                "Run repeatable benchmark suites measuring correctness, schema validity, and latency",
                "Record evidence-based model and agent performance scores",
            ],
            input_schema=_standard_input_schema(
                "evaluator_input",
                [
                    TypedFieldSpec(
                        name="benchmark_suite",
                        field_type=FieldType.STRING,
                        required=True,
                        min_length=1,
                    )
                ],
            ),
            output_schema=_standard_output_schema(
                "evaluator_output",
                [
                    TypedFieldSpec(name="metrics", field_type=FieldType.OBJECT, required=True),
                    TypedFieldSpec(name="passed", field_type=FieldType.BOOLEAN, required=True),
                ],
            ),
            allowed_tools=[
                "read_file",
                "search_repo",
                "run_benchmark",
                "run_pytest",
                "query_memory",
            ],
            permissions=_read_only_scope(
                tools=["read_file", "search_repo", "run_benchmark", "run_pytest", "query_memory"],
                actions=["read", "benchmark", "evaluate"],
            ),
            memory_scope=MemoryScopePolicy(
                read_namespaces=["benchmarks", "model_registry", "workflow"],
                write_namespaces=["benchmarks"],
                isolation_level=MemoryIsolationLevel.PROJECT,
                max_context_tokens=24_000,
            ),
            model_policy=ModelExecutionPolicy(
                preferred_tier=ExecutionTier.TIER_0_DETERMINISTIC,
                preferred_local_models=["qwen2.5:7b"],
                allow_remote_escalation=False,
            ),
            budget_policy=_default_budget(
                tokens=32_000, cost_usd=0.45, steps=25, duration_seconds=420.0
            ),
            timeout_policy=TimeoutPolicy(
                soft_timeout_seconds=180.0,
                hard_timeout_seconds=420.0,
                per_tool_timeout_seconds=120.0,
            ),
            quality_criteria=QualityCriteria(
                min_confidence=0.85,
                required_evidence_types=["benchmark_metrics"],
                requires_independent_verification=False,
                can_independently_verify=True,
                acceptance_checks=["repeatable_measurements", "metrics_persisted"],
            ),
            failure_policy=RetryEscalationPolicy(max_retries=1, escalation_target="human_operator"),
            version="1.0.0",
            legacy_role=AgentRole.PERFORMANCE_RELIABILITY_ENGINEER,
        ),
    ]


_DISCOVERY_ROLE_MAP: dict[SpecialistSystem, CoreAgentRole] = {
    SpecialistSystem.FRONTIER: CoreAgentRole.RESEARCHER,
    SpecialistSystem.EVIDENCE: CoreAgentRole.RESEARCHER,
    SpecialistSystem.FAILURE_LAB: CoreAgentRole.DEBUGGER,
    SpecialistSystem.PATTERN: CoreAgentRole.ARCHITECT,
    SpecialistSystem.AFTERMATH: CoreAgentRole.QUALITY_REVIEWER,
    SpecialistSystem.HUMANITY_ATLAS: CoreAgentRole.RESEARCHER,
    SpecialistSystem.GHOST: CoreAgentRole.SECURITY_REVIEWER,
}

_DISCOVERY_DISPLAY_NAMES: dict[SpecialistSystem, str] = {
    SpecialistSystem.FRONTIER: "Discovery Frontier Specialist",
    SpecialistSystem.EVIDENCE: "Discovery Evidence Specialist",
    SpecialistSystem.FAILURE_LAB: "Discovery Failure Lab Specialist",
    SpecialistSystem.PATTERN: "Discovery Pattern Specialist",
    SpecialistSystem.AFTERMATH: "Discovery Aftermath Specialist",
    SpecialistSystem.HUMANITY_ATLAS: "Discovery Humanity Atlas Specialist",
    SpecialistSystem.GHOST: "Discovery Ghost Specialist",
}


def build_discovery_specialist_contracts() -> list[StandardAgentContract]:
    """Map all 7 existing Discovery specialists into standardized PR IA-02 contracts."""
    contracts: list[StandardAgentContract] = []
    for sys_id in SpecialistSystem:
        responsibility = _DEFAULT_RESPONSIBILITIES[sys_id]
        mapped_role = _DISCOVERY_ROLE_MAP[sys_id]
        allow_net = sys_id in {
            SpecialistSystem.FRONTIER,
            SpecialistSystem.EVIDENCE,
            SpecialistSystem.HUMANITY_ATLAS,
        }
        tools = ["read_file", "search_repo", "query_memory"]
        if allow_net:
            tools.append("web_search")

        input_schema = TypedContractSchema(
            schema_name=f"discovery_{sys_id.value.lower()}_input",
            schema_version="1.0",
            fields=[
                TypedFieldSpec(
                    name="investigation_id",
                    field_type=FieldType.STRING,
                    required=True,
                    min_length=1,
                ),
                TypedFieldSpec(
                    name="topic", field_type=FieldType.STRING, required=True, min_length=1
                ),
                TypedFieldSpec(name="context", field_type=FieldType.OBJECT, required=False),
            ],
            strict=True,
        )
        output_schema = TypedContractSchema(
            schema_name=f"discovery_{sys_id.value.lower()}_output",
            schema_version="1.0",
            fields=[
                TypedFieldSpec(
                    name="system",
                    field_type=FieldType.STRING,
                    required=True,
                    allowed_values=[sys_id.value],
                ),
                TypedFieldSpec(
                    name="responsibility", field_type=FieldType.STRING, required=True, min_length=1
                ),
                TypedFieldSpec(
                    name="findings", field_type=FieldType.LIST, required=True, min_length=1
                ),
                TypedFieldSpec(name="evidence_refs", field_type=FieldType.LIST, required=True),
                TypedFieldSpec(
                    name="confidence",
                    field_type=FieldType.FLOAT,
                    required=True,
                    min_value=0.0,
                    max_value=1.0,
                ),
                TypedFieldSpec(
                    name="stance",
                    field_type=FieldType.STRING,
                    required=True,
                    allowed_values=["support", "caution", "oppose"],
                ),
                TypedFieldSpec(name="metadata", field_type=FieldType.OBJECT, required=False),
            ],
            strict=True,
        )

        contracts.append(
            StandardAgentContract(
                agent_id=f"discovery.{sys_id.value.lower()}",
                name=_DISCOVERY_DISPLAY_NAMES[sys_id],
                role=mapped_role,
                description=responsibility,
                objectives=[
                    responsibility,
                    "Return structured SpecialistContribution with evidence references and stance",
                ],
                input_schema=input_schema,
                output_schema=output_schema,
                allowed_tools=tools,
                permissions=_read_only_scope(
                    tools=tools,
                    actions=["read", "analyze", "cite_evidence"],
                    allow_network=allow_net,
                ),
                memory_scope=MemoryScopePolicy(
                    read_namespaces=["discovery_memory", f"discovery.{sys_id.value.lower()}"],
                    write_namespaces=[f"discovery.{sys_id.value.lower()}"],
                    isolation_level=MemoryIsolationLevel.WORKFLOW,
                    max_context_tokens=16_000,
                ),
                model_policy=ModelExecutionPolicy(
                    preferred_tier=ExecutionTier.TIER_1_QWEN_SMALL,
                    preferred_local_models=["qwen2.5:7b"],
                    allow_remote_escalation=False,
                ),
                budget_policy=_default_budget(
                    tokens=24_000, cost_usd=0.35, steps=15, duration_seconds=240.0
                ),
                timeout_policy=TimeoutPolicy(
                    soft_timeout_seconds=90.0,
                    hard_timeout_seconds=240.0,
                    per_tool_timeout_seconds=45.0,
                ),
                quality_criteria=QualityCriteria(
                    min_confidence=0.60,
                    required_evidence_types=["evidence_ref"],
                    requires_independent_verification=True,
                    acceptance_checks=["non_empty_findings", "valid_stance"],
                ),
                failure_policy=RetryEscalationPolicy(
                    max_retries=2, escalation_target="orchestrator"
                ),
                version="1.0.0",
                legacy_role=AgentRole.RESEARCH_EVIDENCE_ANALYST,
                discovery_system=sys_id.value,
                metadata={
                    "source_module": "packages.network_orchestration.specialist_orchestrator"
                },
            )
        )
    return contracts


def build_default_agent_registry() -> AgentContractRegistry:
    """Return a registry pre-populated with all 11 core agents + 7 Discovery specialists."""
    return AgentContractRegistry(
        contracts=[
            *build_core_agent_contracts(),
            *build_discovery_specialist_contracts(),
        ]
    )


def validate_specialist_contribution(
    contribution: SpecialistContribution,
    *,
    registry: AgentContractRegistry | None = None,
) -> list[str]:
    """Validate an existing Discovery SpecialistContribution against its standardized contract."""
    reg = registry or build_default_agent_registry()
    agent_id = f"discovery.{contribution.system.value.lower()}"
    return reg.validate_output(agent_id, contribution.model_dump(mode="json"))


__all__ = [
    "AgentContractRegistry",
    "L3_VERIFIED_CAPABILITIES",
    "build_core_agent_contracts",
    "build_default_agent_registry",
    "build_discovery_specialist_contracts",
    "validate_specialist_contribution",
]
