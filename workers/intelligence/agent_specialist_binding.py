"""LM-08 — Agent-to-Specialist Binding Engine.

Connects logical ENVIOR agents to benchmark-qualified specialist profiles
through policy contracts rather than hardcoded model endpoints. Supports:
- Multi-stage profile switching per agent (e.g., Repository Analyst using
  `repo_architecture_analysis` for inspection and `structured_extraction` for
  artifact generation).
- Preservation of each agent's tools, permissions, memory scope, budget,
  timeout, quality threshold, and input/output schemas across profile switches.
- Deterministic-first enforcement for tool-driven agents such as Tester.
- Independent verifier isolation for Quality Reviewer.
- Full execution trace visibility for every resolution and profile switch.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from packages.common_models.agent_specialist_binding import (
    AgentBindingTraceEntry,
    AgentSpecialistBindingContract,
    AgentStageResolutionRequest,
    AgentStageResolutionResult,
)
from packages.common_models.specialist_profiles import SpecialistProfileId
from packages.common_models.specialist_router import (
    RoutingStatus,
    SpecialistRoutingDecision,
    SpecialistRoutingRequest,
)
from workers.intelligence.specialist_profile_registry import SpecialistProfileRegistry
from workers.intelligence.specialist_router import (
    DETERMINISTIC_TASK_CATEGORIES,
    LocalExecutor,
    RemoteExecutor,
    SpecialistModelRouter,
)


def build_default_agent_bindings() -> list[AgentSpecialistBindingContract]:
    """Build canonical LM-08 agent-to-specialist binding contracts."""
    return [
        AgentSpecialistBindingContract(
            agent_id="coordinator",
            agent_role="coordinator",
            display_name="Coordinator / Task Planner",
            supported_task_categories=[
                "task_planning",
                "intent_classification",
                "task_decomposition",
                "structured_extraction",
                "status_summary",
            ],
            allowed_specialist_profiles=[
                SpecialistProfileId.COORDINATOR_TASK_PLANNING.value,
                SpecialistProfileId.STRUCTURED_EXTRACTION.value,
            ],
            stage_profile_map={
                "classify": [SpecialistProfileId.COORDINATOR_TASK_PLANNING.value],
                "decompose": [SpecialistProfileId.COORDINATOR_TASK_PLANNING.value],
                "extract_plan": [SpecialistProfileId.STRUCTURED_EXTRACTION.value],
            },
            required_tools=["task_graph_validator", "workflow_registry"],
            permissions=["read:project", "write:task_graph"],
            memory_scope="workflow",
            input_schema={"type": "object", "required": ["objective"]},
            output_schema={"type": "object", "required": ["tasks", "dependencies"]},
            budget_usd=0.10,
            timeout_seconds=30.0,
            quality_threshold=0.80,
        ),
        AgentSpecialistBindingContract(
            agent_id="repository_analyst",
            agent_role="repository_analyst",
            display_name="Repository Analyst",
            supported_task_categories=[
                "repo_analysis",
                "architecture_analysis",
                "structured_extraction",
                "research_synthesis",
                "search",
                "ast_parse",
            ],
            allowed_specialist_profiles=[
                SpecialistProfileId.REPO_ARCHITECTURE_ANALYSIS.value,
                SpecialistProfileId.STRUCTURED_EXTRACTION.value,
                SpecialistProfileId.RESEARCH_SYNTHESIS.value,
            ],
            stage_profile_map={
                "inspect": [SpecialistProfileId.REPO_ARCHITECTURE_ANALYSIS.value],
                "extract": [SpecialistProfileId.STRUCTURED_EXTRACTION.value],
                "research": [SpecialistProfileId.RESEARCH_SYNTHESIS.value],
            },
            required_tools=["repo_reader", "ast_indexer", "code_search"],
            permissions=["read:repository", "read:memory"],
            memory_scope="repository",
            input_schema={"type": "object", "required": ["repo_path"]},
            output_schema={"type": "object", "required": ["findings", "evidence_refs"]},
            budget_usd=0.20,
            timeout_seconds=60.0,
            quality_threshold=0.80,
        ),
        AgentSpecialistBindingContract(
            agent_id="researcher",
            agent_role="researcher",
            display_name="Research & Synthesis Agent",
            supported_task_categories=[
                "research_synthesis",
                "structured_extraction",
                "embedding_retrieval",
                "lookup",
            ],
            allowed_specialist_profiles=[
                SpecialistProfileId.RESEARCH_SYNTHESIS.value,
                SpecialistProfileId.STRUCTURED_EXTRACTION.value,
                SpecialistProfileId.EMBEDDING_RETRIEVAL.value,
            ],
            stage_profile_map={
                "retrieve": [SpecialistProfileId.EMBEDDING_RETRIEVAL.value],
                "synthesize": [SpecialistProfileId.RESEARCH_SYNTHESIS.value],
                "extract": [SpecialistProfileId.STRUCTURED_EXTRACTION.value],
            },
            required_tools=["doc_fetcher", "citation_verifier", "vector_search"],
            permissions=["read:knowledge", "read:external_docs"],
            memory_scope="research",
            input_schema={"type": "object", "required": ["query"]},
            output_schema={"type": "object", "required": ["summary", "citations"]},
            budget_usd=0.20,
            timeout_seconds=60.0,
            quality_threshold=0.80,
        ),
        AgentSpecialistBindingContract(
            agent_id="engineer",
            agent_role="engineer",
            display_name="Coding & Implementation Engineer",
            supported_task_categories=[
                "coding",
                "code_generation",
                "refactoring",
                "structured_extraction",
                "lint",
                "format",
            ],
            allowed_specialist_profiles=[
                SpecialistProfileId.CODING_IMPLEMENTATION.value,
                SpecialistProfileId.STRUCTURED_EXTRACTION.value,
            ],
            stage_profile_map={
                "implement": [SpecialistProfileId.CODING_IMPLEMENTATION.value],
                "extract_patch_metadata": [SpecialistProfileId.STRUCTURED_EXTRACTION.value],
            },
            required_tools=["file_editor", "diff_applier", "linter"],
            permissions=["read:repository", "write:workspace_files"],
            memory_scope="workspace",
            input_schema={"type": "object", "required": ["spec", "target_files"]},
            output_schema={"type": "object", "required": ["patch", "changed_files"]},
            budget_usd=0.35,
            timeout_seconds=120.0,
            quality_threshold=0.82,
        ),
        AgentSpecialistBindingContract(
            agent_id="debugger",
            agent_role="debugger",
            display_name="Debugging & Repair Agent",
            supported_task_categories=[
                "debugging",
                "repair",
                "root_cause_analysis",
                "repo_analysis",
                "run_tests",
            ],
            allowed_specialist_profiles=[
                SpecialistProfileId.DEBUGGING_REPAIR.value,
                SpecialistProfileId.REPO_ARCHITECTURE_ANALYSIS.value,
            ],
            stage_profile_map={
                "diagnose": [SpecialistProfileId.REPO_ARCHITECTURE_ANALYSIS.value],
                "repair": [SpecialistProfileId.DEBUGGING_REPAIR.value],
            },
            required_tools=["test_runner", "log_reader", "file_editor"],
            permissions=["read:repository", "read:test_logs", "write:workspace_files"],
            memory_scope="workspace",
            input_schema={"type": "object", "required": ["failure_trace"]},
            output_schema={"type": "object", "required": ["root_cause", "fix_patch"]},
            budget_usd=0.30,
            timeout_seconds=90.0,
            quality_threshold=0.82,
        ),
        AgentSpecialistBindingContract(
            agent_id="tester",
            agent_role="tester",
            display_name="Deterministic Test & Failure Interpretation Agent",
            supported_task_categories=[
                "run_tests",
                "lint",
                "format",
                "schema_validate",
                "test_design",
                "failure_interpretation",
                "structured_extraction",
            ],
            allowed_specialist_profiles=[
                SpecialistProfileId.DEBUGGING_REPAIR.value,
                SpecialistProfileId.STRUCTURED_EXTRACTION.value,
            ],
            stage_profile_map={
                "execute_tests": [],
                "design_tests": [SpecialistProfileId.STRUCTURED_EXTRACTION.value],
                "interpret_failure": [SpecialistProfileId.DEBUGGING_REPAIR.value],
            },
            required_tools=["pytest_runner", "ruff_runner", "coverage_collector"],
            permissions=["read:repository", "execute:test_sandbox"],
            memory_scope="test_run",
            input_schema={"type": "object", "required": ["test_targets"]},
            output_schema={"type": "object", "required": ["passed", "results"]},
            budget_usd=0.15,
            timeout_seconds=90.0,
            quality_threshold=0.80,
            deterministic_first=True,
        ),
        AgentSpecialistBindingContract(
            agent_id="quality_reviewer",
            agent_role="quality_reviewer",
            display_name="Quality Reviewer",
            supported_task_categories=[
                "review",
                "code_review",
                "critique",
                "structured_extraction",
            ],
            allowed_specialist_profiles=[
                SpecialistProfileId.REVIEW_CRITIQUE.value,
                SpecialistProfileId.STRUCTURED_EXTRACTION.value,
            ],
            stage_profile_map={
                "review": [SpecialistProfileId.REVIEW_CRITIQUE.value],
                "summarize_findings": [SpecialistProfileId.STRUCTURED_EXTRACTION.value],
            },
            required_tools=["diff_reader", "policy_checker"],
            permissions=["read:repository", "read:diffs"],
            memory_scope="review",
            input_schema={"type": "object", "required": ["diff"]},
            output_schema={"type": "object", "required": ["approved", "findings"]},
            budget_usd=0.20,
            timeout_seconds=60.0,
            quality_threshold=0.85,
            independent_verifier_isolated=True,
        ),
    ]


class AgentSpecialistBindingEngine:
    """Policy engine binding ENVIOR agents to specialist profiles via SpecialistModelRouter."""

    def __init__(
        self,
        *,
        router: SpecialistModelRouter | None = None,
        profile_registry: SpecialistProfileRegistry | None = None,
        load_defaults: bool = True,
    ) -> None:
        self._profile_registry = profile_registry or SpecialistProfileRegistry()
        self._router = router or SpecialistModelRouter(self._profile_registry)
        self._bindings: dict[str, AgentSpecialistBindingContract] = {}
        self._traces: list[AgentBindingTraceEntry] = []
        self._last_profile_by_scope: dict[tuple[str, str], str] = {}

        if load_defaults:
            for contract in build_default_agent_bindings():
                self.register_binding(contract)

    @property
    def router(self) -> SpecialistModelRouter:
        return self._router

    @property
    def profile_registry(self) -> SpecialistProfileRegistry:
        return self._profile_registry

    def register_binding(
        self,
        contract: AgentSpecialistBindingContract,
        *,
        overwrite: bool = True,
    ) -> AgentSpecialistBindingContract:
        """Register or update an agent-to-specialist binding contract."""
        aid = contract.agent_id.strip()
        if aid in self._bindings and not overwrite:
            raise ValueError(f"Agent binding '{aid}' already exists.")

        # Validate stage_profile_map only references profiles in allowed_specialist_profiles
        allowed_set = set(contract.allowed_specialist_profiles)
        for stage, stage_profiles in contract.stage_profile_map.items():
            disallowed = [p for p in stage_profiles if p not in allowed_set]
            if disallowed:
                raise ValueError(
                    f"stage_profile_map['{stage}'] references profiles not in "
                    f"allowed_specialist_profiles: {disallowed}"
                )

        stored = contract.model_copy(
            deep=True,
            update={"agent_id": aid, "updated_at": datetime.now(UTC)},
        )
        self._bindings[aid] = stored
        return stored

    def get_binding(self, agent_id: str) -> AgentSpecialistBindingContract | None:
        """Retrieve a binding contract by agent_id."""
        return self._bindings.get(agent_id.strip())

    def list_bindings(self, *, enabled_only: bool = False) -> list[AgentSpecialistBindingContract]:
        """List all registered agent binding contracts."""
        items = [self._bindings[k] for k in sorted(self._bindings.keys())]
        if enabled_only:
            return [b for b in items if b.enabled]
        return items

    def resolve_stage(
        self,
        request: AgentStageResolutionRequest,
        *,
        local_executor: LocalExecutor | None = None,
        remote_executor: RemoteExecutor | None = None,
    ) -> AgentStageResolutionResult:
        """Resolve (and optionally execute) a specialist profile for an agent stage.

        Enforces:
        - Agent binding existence and enabled state.
        - Supported task category policy.
        - Independent verifier separation when `independent_verifier_isolated=True`.
        - Stage-to-profile mapping intersected with `allowed_specialist_profiles`.
        - Preservation of agent tools, permissions, memory_scope, budget, timeout,
          quality_threshold, and input/output schemas.
        - Execution trace recording with explicit profile-switch visibility.
        """
        binding = self.get_binding(request.agent_id)
        if binding is None:
            raise KeyError(f"No specialist binding registered for agent '{request.agent_id}'.")
        if not binding.enabled:
            raise ValueError(f"Agent binding '{binding.agent_id}' is disabled.")

        if binding.independent_verifier_isolated and request.requested_by_verifier:
            raise PermissionError(
                f"Agent '{binding.agent_id}' is isolated from independent verifier checks; "
                "independent verification must run separately."
            )

        if request.task_category not in binding.supported_task_categories:
            raise ValueError(
                f"Task category '{request.task_category}' is not supported by agent "
                f"'{binding.agent_id}'. Supported: {binding.supported_task_categories}"
            )

        # Determine candidate profile IDs for this stage
        stage_profiles = binding.stage_profile_map.get(request.stage)
        if stage_profiles is not None and len(stage_profiles) > 0:
            candidate_profiles = [
                p for p in stage_profiles if p in binding.allowed_specialist_profiles
            ]
        else:
            candidate_profiles = list(binding.allowed_specialist_profiles)

        # Deterministic-first short-circuit for tool-driven agents on deterministic categories
        if (
            binding.deterministic_first
            and request.task_category in DETERMINISTIC_TASK_CATEGORIES
        ):
            decision = SpecialistRoutingDecision(
                decision_id=f"det-{uuid.uuid4().hex[:10]}",
                task_id=request.task_id,
                task_category=request.task_category,
                status=RoutingStatus.DETERMINISTIC,
                selected_profile_id=None,
                selected_model_id=None,
                provider="deterministic_tool",
                rationale=(
                    f"Agent '{binding.agent_id}' enforces deterministic_first for "
                    f"task_category='{request.task_category}'; bypassing LLM."
                ),
            )
        else:
            routing_req = SpecialistRoutingRequest(
                task_id=request.task_id,
                task_category=request.task_category,
                prompt=request.prompt,
                required_capabilities=list(request.required_capabilities),
                allowed_profile_ids=candidate_profiles,
                context_tokens=request.context_tokens,
                quality_threshold=binding.quality_threshold,
                latency_target_ms=request.latency_target_ms,
                privacy_classification=request.privacy_classification,
                budget_usd=binding.budget_usd,
                experimental_mode=request.experimental_mode,
                allow_remote_escalation=request.allow_remote_escalation,
            )
            if local_executor is not None or remote_executor is not None:
                decision = self._router.route_and_execute(
                    routing_req,
                    local_executor=local_executor,
                    remote_executor=remote_executor,
                )
            else:
                decision = self._router.route(routing_req)

        scope_key = (binding.agent_id, request.workflow_id or "default")
        previous_profile = self._last_profile_by_scope.get(scope_key)
        selected_profile = decision.selected_profile_id
        profile_switched = (
            previous_profile is not None
            and selected_profile is not None
            and previous_profile != selected_profile
        )
        if selected_profile is not None:
            self._last_profile_by_scope[scope_key] = selected_profile

        trace = AgentBindingTraceEntry(
            trace_id=f"abt-{uuid.uuid4().hex[:12]}",
            agent_id=binding.agent_id,
            agent_role=binding.agent_role,
            workflow_id=request.workflow_id,
            task_id=request.task_id,
            stage=request.stage,
            task_category=request.task_category,
            previous_profile_id=previous_profile,
            selected_profile_id=selected_profile,
            selected_model_id=decision.selected_model_id,
            profile_switched=profile_switched,
            routing_status=decision.status,
            routing_decision_id=decision.decision_id,
            rationale=decision.rationale,
            preserved_tools=list(binding.required_tools),
            preserved_permissions=list(binding.permissions),
            memory_scope=binding.memory_scope,
            output_schema=dict(binding.output_schema),
        )
        self._traces.append(trace)

        return AgentStageResolutionResult(
            agent_id=binding.agent_id,
            agent_role=binding.agent_role,
            stage=request.stage,
            task_category=request.task_category,
            candidate_profile_ids=candidate_profiles,
            selected_profile_id=selected_profile,
            selected_model_id=decision.selected_model_id,
            routing_status=decision.status,
            routing_decision_id=decision.decision_id,
            rationale=decision.rationale,
            profile_switched=profile_switched,
            previous_profile_id=previous_profile,
            preserved_tools=list(binding.required_tools),
            preserved_permissions=list(binding.permissions),
            memory_scope=binding.memory_scope,
            input_schema=dict(binding.input_schema),
            output_schema=dict(binding.output_schema),
            budget_usd=binding.budget_usd,
            timeout_seconds=binding.timeout_seconds,
            quality_threshold=binding.quality_threshold,
            trace=trace,
        )

    def get_traces(
        self,
        *,
        agent_id: str | None = None,
        workflow_id: str | None = None,
        switches_only: bool = False,
    ) -> list[AgentBindingTraceEntry]:
        """Return recorded execution traces, optionally filtered by agent/workflow/switches."""
        result = list(self._traces)
        if agent_id:
            result = [t for t in result if t.agent_id == agent_id]
        if workflow_id:
            result = [t for t in result if t.workflow_id == workflow_id]
        if switches_only:
            result = [t for t in result if t.profile_switched]
        return result

    def summary(self) -> dict[str, Any]:
        """Return a concise observability summary of registered bindings and profile switches."""
        switches = sum(1 for t in self._traces if t.profile_switched)
        return {
            "total_bindings": len(self._bindings),
            "enabled_bindings": sum(1 for b in self._bindings.values() if b.enabled),
            "total_traces": len(self._traces),
            "profile_switches": switches,
            "agents": sorted(self._bindings.keys()),
        }
