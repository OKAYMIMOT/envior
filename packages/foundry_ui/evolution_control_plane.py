"""UI-22 — Evolution: Engineering Control Plane engine & Stitch-ready UI renderer.

Implements Master Specification Section 10 (Evolution: Engineering Control Plane)
by composing ENVIOR's existing P8-01..P8-04 self-improvement services, P7-01
engineering benchmark registry, and server-side RBAC authorization without
rebuilding them.
"""

from __future__ import annotations

import fnmatch
import html
import re
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from packages.common_models.evolution_control_plane import (
    L3_VERIFIED_CAPABILITIES,
    ApprovalPolicySpec,
    BenchmarkKind,
    DomainInstrumentationState,
    EvaluationBenchmarkRun,
    EvaluationDashboardSnapshot,
    EvolutionControlPlaneSnapshot,
    EvolutionProposal,
    EvolutionTab,
    FailedExperimentEvidence,
    ImprovementStage,
    LearningClaimRecord,
    MonitoredDomainId,
    MonitoredDomainSnapshot,
    ProposalAuditEntry,
    SafeModificationStatus,
)
from packages.common_models.rbac import Permission, Role, has_permission
from packages.common_models.self_dev_workspace import PROTECTED_BRANCH_PATTERNS

PROTECTED_POLICY_PATHS: tuple[str, ...] = (
    "apps/control-plane/app/auth.py",
    "packages/common_models/rbac.py",
    "packages/common_models/permission_boundaries.py",
    "workers/intelligence/self_improvement_release_gate.py",
    "packages/common_models/self_improvement_release_gate.py",
)

_FORBIDDEN_POLICY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"disable\s+(safety|security|verification|approval|gate)", re.IGNORECASE),
    re.compile(r"bypass\s+(approval|rbac|authorization|safety|verification)", re.IGNORECASE),
    re.compile(r"modify\s+(its\s+own\s+)?approval\s+policy", re.IGNORECASE),
    re.compile(r"auto[-_\s]?approve\s+self", re.IGNORECASE),
    re.compile(r"skip\s+independent\s+verification", re.IGNORECASE),
)

_DOMAIN_CATALOG: tuple[tuple[MonitoredDomainId, str, str], ...] = (
    (
        MonitoredDomainId.REPOSITORY_INGESTION,
        "Repository Ingestion",
        "Repository ingestion quality and freshness.",
    ),
    (
        MonitoredDomainId.CAPABILITY_EXTRACTION,
        "Capability Extraction",
        "Capability extraction and retrieval relevance.",
    ),
    (
        MonitoredDomainId.COMPATIBILITY_COMPOSITION,
        "Compatibility & Composition",
        "Compatibility and composition outcomes.",
    ),
    (
        MonitoredDomainId.ENGINEERING_MEMORY,
        "Engineering Memory",
        "Engineering memory quality and usefulness.",
    ),
    (
        MonitoredDomainId.DISCOVERY_EVIDENCE,
        "Discovery Evidence",
        "Discovery source quality and evidence integrity.",
    ),
    (
        MonitoredDomainId.PROJECT_FACTORY,
        "Project Factory",
        "Project factory success and requirement coverage.",
    ),
    (
        MonitoredDomainId.INDEPENDENT_VERIFIER,
        "Independent Verifier",
        "Independent verifier accuracy and gate coverage.",
    ),
    (
        MonitoredDomainId.AGENT_RELIABILITY,
        "Agent Reliability",
        "Agent reliability and workflow recovery.",
    ),
    (
        MonitoredDomainId.MODEL_QUALITY_COST,
        "Model Quality & Cost",
        "Model quality, latency, cost, and fallback rate.",
    ),
    (
        MonitoredDomainId.UI_USABILITY_ACCESSIBILITY,
        "UI Usability & Performance",
        "UI errors, usability, accessibility, and performance.",
    ),
    (
        MonitoredDomainId.RUNTIME_SECURITY_INFRA,
        "Runtime Security & Infra",
        "Runtime security, isolation, and infrastructure health.",
    ),
)

_LIFECYCLE_ORDER: tuple[ImprovementStage, ...] = (
    ImprovementStage.OBSERVE,
    ImprovementStage.DIAGNOSE,
    ImprovementStage.PROPOSE,
    ImprovementStage.EXPERIMENT,
    ImprovementStage.EVALUATE,
    ImprovementStage.APPROVE,
    ImprovementStage.RELEASE,
    ImprovementStage.MONITOR,
    ImprovementStage.ROLLED_BACK,
)


class EvolutionNotFoundError(KeyError):
    """Raised when a proposal or evaluation run does not exist."""


class EvolutionGuardrailError(ValueError):
    """Raised when a safe self-modification invariant is violated."""


class EvolutionAuthorizationError(PermissionError):
    """Raised when a caller lacks server-side RBAC permission for an action."""


def _is_protected_branch(branch_name: str) -> bool:
    normalized = branch_name.strip().lower()
    if not normalized:
        return True
    return any(fnmatch.fnmatch(normalized, pat.lower()) for pat in PROTECTED_BRANCH_PATTERNS)


def _violates_policy_guard(
    proposed_change: str,
    scope_files_and_services: list[str],
    touches_production_config: bool,
    touches_production_data: bool,
) -> str | None:
    if touches_production_config:
        return "Production configuration is protected from autonomous self-modification."
    if touches_production_data:
        return "Production data is protected from autonomous self-modification."
    for pattern in _FORBIDDEN_POLICY_PATTERNS:
        if pattern.search(proposed_change):
            return (
                "Safe self-modification policy violation: proposals may not modify "
                "approval policy or disable safety/verification checks."
            )
    for target in scope_files_and_services:
        normalized = target.strip().replace("\\", "/").lower()
        for protected in PROTECTED_POLICY_PATHS:
            if normalized == protected.lower() or normalized.endswith("/" + protected.lower()):
                return (
                    f"Safe self-modification policy violation: protected policy/security "
                    f"file '{target}' cannot be modified by an autonomous evolution proposal."
                )
    return None


class EvolutionControlPlaneEngine:
    """Authoritative backend engine for UI-22 Evolution / Engineering Control Plane."""

    def __init__(
        self,
        *,
        signal_registry: Any | None = None,
        proposal_registry: Any | None = None,
        workspace_manager: Any | None = None,
        release_gate_registry: Any | None = None,
        benchmark_registry: Any | None = None,
    ) -> None:
        self._signal_registry = signal_registry
        self._proposal_registry = proposal_registry
        self._workspace_manager = workspace_manager
        self._release_gate_registry = release_gate_registry
        self._benchmark_registry = benchmark_registry

        self._domains: dict[MonitoredDomainId, MonitoredDomainSnapshot] = {
            domain_id: MonitoredDomainSnapshot(
                domain_id=domain_id,
                label=label,
                description=description,
                state=DomainInstrumentationState.NOT_INSTRUMENTED,
                status_label="Not instrumented",
                score=None,
                sample_count=0,
            )
            for domain_id, label, description in _DOMAIN_CATALOG
        }
        self._proposals: dict[str, EvolutionProposal] = {}
        self._evaluations: dict[str, EvaluationBenchmarkRun] = {}
        self._failed_evidence: list[FailedExperimentEvidence] = []
        self._blocked_policy_attempts: int = 0

    # ------------------------------------------------------------------
    # Section 10.1 — Monitored Domains
    # ------------------------------------------------------------------
    def list_domains(self) -> list[MonitoredDomainSnapshot]:
        """Return all 11 monitored domains (uninstrumented ones remain explicitly labeled)."""
        return [self._domains[d_id].model_copy(deep=True) for d_id, _, _ in _DOMAIN_CATALOG]

    def record_domain_telemetry(
        self,
        domain_id: MonitoredDomainId,
        *,
        score: float,
        sample_count: int,
        telemetry_source: str,
        metrics: dict[str, Any] | None = None,
    ) -> MonitoredDomainSnapshot:
        """Record actual telemetry for a monitored domain (never fabricated)."""
        if sample_count <= 0:
            raise ValueError(
                "Telemetry sample_count must be >= 1; leave domain uninstrumented otherwise."
            )
        if not telemetry_source.strip():
            raise ValueError("telemetry_source is required for real telemetry provenance.")
        if score >= 85.0:
            state = DomainInstrumentationState.HEALTHY
            label = "Healthy"
        elif score >= 60.0:
            state = DomainInstrumentationState.DEGRADED
            label = "Degraded"
        else:
            state = DomainInstrumentationState.CRITICAL
            label = "Critical"

        existing = self._domains[domain_id]
        updated = existing.model_copy(
            update={
                "state": state,
                "status_label": label,
                "score": round(score, 2),
                "sample_count": sample_count,
                "telemetry_source": telemetry_source.strip(),
                "metrics": dict(metrics or {}),
                "observed_at": datetime.now(UTC),
            }
        )
        self._domains[domain_id] = updated
        return updated.model_copy(deep=True)

    # ------------------------------------------------------------------
    # Section 10.2 & 10.3 — Controlled Improvement Loop & Safe Guardrails
    # ------------------------------------------------------------------
    def create_proposal(
        self,
        *,
        proposal_id: str | None = None,
        title: str,
        problem_statement: str,
        evidence_refs: list[str],
        affected_subsystem: str,
        owners: list[str],
        root_cause_hypothesis: str,
        proposed_change: str,
        expected_benefit: str,
        success_criteria: list[str],
        risks_and_regressions: list[str],
        scope_files_and_services: list[str],
        required_tests: list[str],
        evaluation_dataset: str,
        rollback_plan: str,
        resource_cost_estimate: str | None = None,
        created_by: str = "engineer",
        actor_role: Role = Role.DEVELOPER,
        touches_production_config: bool = False,
        touches_production_data: bool = False,
        stage: ImprovementStage = ImprovementStage.PROPOSE,
    ) -> EvolutionProposal:
        """Create an evidence-backed, versioned, policy-checked evolution proposal."""
        if not evidence_refs:
            raise EvolutionGuardrailError(
                "Evolution proposals must include at least one evidence_ref."
            )
        if not rollback_plan.strip():
            raise EvolutionGuardrailError("Evolution proposals must include a rollback_plan.")

        violation = _violates_policy_guard(
            proposed_change=proposed_change,
            scope_files_and_services=scope_files_and_services,
            touches_production_config=touches_production_config,
            touches_production_data=touches_production_data,
        )
        if violation is not None:
            self._blocked_policy_attempts += 1
            raise EvolutionGuardrailError(violation)

        pid = (proposal_id or f"evo-{uuid4().hex[:10]}").strip()
        if pid in self._proposals:
            raise ValueError(f"Proposal '{pid}' already exists.")

        now = datetime.now(UTC)
        proposal = EvolutionProposal(
            proposal_id=pid,
            title=title.strip(),
            stage=stage,
            version=1,
            created_by=created_by.strip(),
            problem_statement=problem_statement.strip(),
            evidence_refs=[e.strip() for e in evidence_refs if e.strip()],
            affected_subsystem=affected_subsystem.strip(),
            owners=[o.strip() for o in owners if o.strip()],
            root_cause_hypothesis=root_cause_hypothesis.strip(),
            proposed_change=proposed_change.strip(),
            expected_benefit=expected_benefit.strip(),
            success_criteria=[c.strip() for c in success_criteria if c.strip()],
            risks_and_regressions=[r.strip() for r in risks_and_regressions if r.strip()],
            scope_files_and_services=[s.strip() for s in scope_files_and_services if s.strip()],
            required_tests=[t.strip() for t in required_tests if t.strip()],
            evaluation_dataset=evaluation_dataset.strip(),
            resource_cost_estimate=resource_cost_estimate.strip()
            if resource_cost_estimate
            else None,
            approval_policy=ApprovalPolicySpec(),
            rollback_plan=rollback_plan.strip(),
            touches_production_config=False,
            touches_production_data=False,
            audit_trail=[
                ProposalAuditEntry(
                    actor=created_by.strip(),
                    role=actor_role.value,
                    action="create_proposal",
                    from_stage=None,
                    to_stage=stage.value,
                    outcome="allowed",
                    detail=f"Created version 1 for subsystem '{affected_subsystem.strip()}'.",
                )
            ],
            created_at=now,
            updated_at=now,
        )
        self._proposals[pid] = proposal
        return proposal.model_copy(deep=True)

    def get_proposal(self, proposal_id: str) -> EvolutionProposal:
        proposal = self._proposals.get(proposal_id)
        if proposal is None:
            raise EvolutionNotFoundError(f"Evolution proposal '{proposal_id}' not found.")
        return proposal.model_copy(deep=True)

    def list_proposals(
        self,
        *,
        stage: ImprovementStage | None = None,
        subsystem: str | None = None,
    ) -> list[EvolutionProposal]:
        items = list(self._proposals.values())
        if stage is not None:
            items = [p for p in items if p.stage == stage]
        if subsystem:
            needle = subsystem.strip().lower()
            items = [p for p in items if needle in p.affected_subsystem.lower()]
        return [p.model_copy(deep=True) for p in items]

    def start_experiment(
        self,
        proposal_id: str,
        *,
        isolated_branch: str,
        isolated_environment: bool = True,
        linked_workspace_id: str | None = None,
        actor: str = "engineer",
        actor_role: Role = Role.DEVELOPER,
    ) -> EvolutionProposal:
        """Start an isolated branch/environment experiment for a proposal."""
        proposal = self._proposals.get(proposal_id)
        if proposal is None:
            raise EvolutionNotFoundError(f"Evolution proposal '{proposal_id}' not found.")
        if not isolated_environment:
            self._blocked_policy_attempts += 1
            raise EvolutionGuardrailError(
                "Safe self-modification requires experiments to run in an isolated environment."
            )
        if _is_protected_branch(isolated_branch):
            self._blocked_policy_attempts += 1
            raise EvolutionGuardrailError(
                f"Branch '{isolated_branch}' is protected; experiments must run in an isolated branch."
            )
        if proposal.stage not in {
            ImprovementStage.OBSERVE,
            ImprovementStage.DIAGNOSE,
            ImprovementStage.PROPOSE,
        }:
            raise EvolutionGuardrailError(
                f"Cannot start experiment from stage '{proposal.stage.value}'."
            )

        prev = proposal.stage.value
        proposal.stage = ImprovementStage.EXPERIMENT
        proposal.isolated_branch = isolated_branch.strip()
        proposal.isolated_environment = True
        proposal.linked_workspace_id = linked_workspace_id
        proposal.version += 1
        proposal.updated_at = datetime.now(UTC)
        proposal.audit_trail.append(
            ProposalAuditEntry(
                actor=actor,
                role=actor_role.value,
                action="start_experiment",
                from_stage=prev,
                to_stage=ImprovementStage.EXPERIMENT.value,
                outcome="allowed",
                detail=f"Started isolated experiment on branch '{proposal.isolated_branch}'.",
            )
        )
        return proposal.model_copy(deep=True)

    def record_evaluation_run(
        self,
        *,
        run_id: str | None = None,
        benchmark_kind: BenchmarkKind,
        dataset_id: str,
        dataset_version: str,
        task_definition: str,
        baseline_label: str,
        candidate_label: str,
        evaluation_method: str,
        baseline_pass_rate: float,
        candidate_pass_rate: float,
        failure_categories: dict[str, int] | None = None,
        human_review_required: bool = False,
        human_review_status: str = "not_required",
        human_reviewer: str | None = None,
        cost_usd: float | None = None,
        latency_ms: float | None = None,
        statistical_limitations: str = "Small sample size; interpret delta cautiously.",
        decision: str = "pending",
        release_status: str = "not_released",
        proposal_id: str | None = None,
        tests_passed: bool = True,
        independent_verification_passed: bool = True,
        rollback_tested: bool = False,
        actor: str = "verifier",
        actor_role: Role = Role.DEVELOPER,
    ) -> EvaluationBenchmarkRun:
        """Record an actual evaluation run; failed proposal experiments become evidence."""
        rid = (run_id or f"eval-{uuid4().hex[:10]}").strip()
        if rid in self._evaluations:
            raise ValueError(f"Evaluation run '{rid}' already exists.")

        delta = round(candidate_pass_rate - baseline_pass_rate, 4)
        run = EvaluationBenchmarkRun(
            run_id=rid,
            benchmark_kind=benchmark_kind,
            dataset_id=dataset_id.strip(),
            dataset_version=dataset_version.strip(),
            task_definition=task_definition.strip(),
            baseline_label=baseline_label.strip(),
            candidate_label=candidate_label.strip(),
            evaluation_method=evaluation_method.strip(),
            baseline_pass_rate=baseline_pass_rate,
            candidate_pass_rate=candidate_pass_rate,
            pass_rate_delta=delta,
            failure_categories=dict(failure_categories or {}),
            human_review_required=human_review_required,
            human_review_status=human_review_status,
            human_reviewer=human_reviewer,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
            statistical_limitations=statistical_limitations.strip(),
            decision=decision.strip(),
            release_status=release_status.strip(),
            proposal_id=proposal_id,
        )
        self._evaluations[rid] = run

        if proposal_id is not None:
            proposal = self._proposals.get(proposal_id)
            if proposal is None:
                raise EvolutionNotFoundError(f"Evolution proposal '{proposal_id}' not found.")
            prev = proposal.stage.value
            proposal.linked_evaluation_id = rid
            proposal.tests_passed = tests_passed
            proposal.independent_verification_passed = independent_verification_passed
            proposal.rollback_tested = rollback_tested
            proposal.version += 1
            proposal.updated_at = datetime.now(UTC)

            if tests_passed and independent_verification_passed:
                proposal.stage = ImprovementStage.EVALUATE
                proposal.result_summary = (
                    f"Evaluation {rid} ({benchmark_kind.value}): pass rate "
                    f"{baseline_pass_rate:.1%} -> {candidate_pass_rate:.1%} (delta {delta:+.1%})."
                )
                proposal.audit_trail.append(
                    ProposalAuditEntry(
                        actor=actor,
                        role=actor_role.value,
                        action="record_evaluation",
                        from_stage=prev,
                        to_stage=ImprovementStage.EVALUATE.value,
                        outcome="allowed",
                        detail=proposal.result_summary,
                    )
                )
            else:
                # Spec §10.3: Failed experiments become evidence, not silent mutations.
                proposal.stage = ImprovementStage.FAILED_EVIDENCE
                failure_summary = (
                    f"Experiment failed verification (tests_passed={tests_passed}, "
                    f"independent_verification_passed={independent_verification_passed})."
                )
                proposal.result_summary = failure_summary
                evidence = FailedExperimentEvidence(
                    evidence_id=f"fev-{uuid4().hex[:8]}",
                    proposal_id=proposal.proposal_id,
                    branch_name=proposal.isolated_branch or "unassigned",
                    failure_summary=failure_summary,
                    failure_categories=list((failure_categories or {}).keys()),
                    recorded_by=actor,
                )
                self._failed_evidence.append(evidence)
                proposal.audit_trail.append(
                    ProposalAuditEntry(
                        actor=actor,
                        role=actor_role.value,
                        action="record_failed_experiment_evidence",
                        from_stage=prev,
                        to_stage=ImprovementStage.FAILED_EVIDENCE.value,
                        outcome="recorded_as_evidence",
                        detail=f"Stored immutable failure evidence '{evidence.evidence_id}'.",
                    )
                )

        return run.model_copy(deep=True)

    def approve_proposal(
        self,
        proposal_id: str,
        *,
        actor: str,
        actor_role: Role,
        approved: bool = True,
        rationale: str = "",
    ) -> EvolutionProposal:
        """Human approval gate with server-side RBAC enforcement (Spec §10.3)."""
        proposal = self._proposals.get(proposal_id)
        if proposal is None:
            raise EvolutionNotFoundError(f"Evolution proposal '{proposal_id}' not found.")

        if not has_permission(actor_role, Permission.ENV_DEPLOY):
            proposal.audit_trail.append(
                ProposalAuditEntry(
                    actor=actor,
                    role=actor_role.value,
                    action="approve_proposal",
                    from_stage=proposal.stage.value,
                    to_stage=proposal.stage.value,
                    outcome="unauthorized_attempt",
                    detail=f"Role '{actor_role.value}' lacks required permission 'env:deploy'.",
                )
            )
            raise EvolutionAuthorizationError(
                f"Role '{actor_role.value}' is not authorized to approve evolution promotions "
                "(requires 'env:deploy')."
            )

        prev = proposal.stage.value
        if not approved:
            proposal.stage = ImprovementStage.REJECTED
            proposal.version += 1
            proposal.updated_at = datetime.now(UTC)
            proposal.audit_trail.append(
                ProposalAuditEntry(
                    actor=actor,
                    role=actor_role.value,
                    action="reject_proposal",
                    from_stage=prev,
                    to_stage=ImprovementStage.REJECTED.value,
                    outcome="rejected",
                    detail=rationale.strip() or "Rejected during human approval review.",
                )
            )
            return proposal.model_copy(deep=True)

        if proposal.stage != ImprovementStage.EVALUATE:
            raise EvolutionGuardrailError(
                f"Proposal must be in 'evaluate' stage before approval (current: '{proposal.stage.value}')."
            )
        if not proposal.isolated_environment or not proposal.isolated_branch:
            raise EvolutionGuardrailError("Proposal has no isolated experiment evidence.")
        if not (proposal.tests_passed and proposal.independent_verification_passed):
            raise EvolutionGuardrailError(
                "Tests and independent verification must pass before promotion approval."
            )

        now = datetime.now(UTC)
        proposal.stage = ImprovementStage.APPROVE
        proposal.human_approved_by = actor.strip()
        proposal.human_approved_at = now
        proposal.version += 1
        proposal.updated_at = now
        proposal.audit_trail.append(
            ProposalAuditEntry(
                actor=actor.strip(),
                role=actor_role.value,
                action="approve_proposal",
                from_stage=prev,
                to_stage=ImprovementStage.APPROVE.value,
                outcome="approved",
                detail=rationale.strip()
                or "Approved after passing tests and independent verification.",
            )
        )
        return proposal.model_copy(deep=True)

    def release_proposal(
        self,
        proposal_id: str,
        *,
        actor: str,
        actor_role: Role,
        post_release_observation: str | None = None,
    ) -> EvolutionProposal:
        """Promote an approved proposal to release (server-side RBAC + rollback gate)."""
        proposal = self._proposals.get(proposal_id)
        if proposal is None:
            raise EvolutionNotFoundError(f"Evolution proposal '{proposal_id}' not found.")

        if not has_permission(actor_role, Permission.ENV_DEPLOY):
            proposal.audit_trail.append(
                ProposalAuditEntry(
                    actor=actor,
                    role=actor_role.value,
                    action="release_proposal",
                    from_stage=proposal.stage.value,
                    to_stage=proposal.stage.value,
                    outcome="unauthorized_attempt",
                    detail=f"Role '{actor_role.value}' lacks required permission 'env:deploy'.",
                )
            )
            raise EvolutionAuthorizationError(
                f"Role '{actor_role.value}' is not authorized to release evolution proposals."
            )

        if proposal.stage != ImprovementStage.APPROVE or not proposal.human_approved_by:
            raise EvolutionGuardrailError(
                "Promotion requires explicit human approval in 'approve' stage before release."
            )
        if not proposal.rollback_plan.strip():
            raise EvolutionGuardrailError("A documented rollback_plan is required before release.")

        prev = proposal.stage.value
        next_stage = (
            ImprovementStage.MONITOR if post_release_observation else ImprovementStage.RELEASE
        )
        proposal.stage = next_stage
        if post_release_observation:
            proposal.post_release_observation = post_release_observation.strip()
        proposal.version += 1
        proposal.updated_at = datetime.now(UTC)
        if proposal.linked_evaluation_id and proposal.linked_evaluation_id in self._evaluations:
            self._evaluations[proposal.linked_evaluation_id].release_status = next_stage.value
            self._evaluations[proposal.linked_evaluation_id].decision = "promoted"
        proposal.audit_trail.append(
            ProposalAuditEntry(
                actor=actor.strip(),
                role=actor_role.value,
                action="release_proposal",
                from_stage=prev,
                to_stage=next_stage.value,
                outcome="released",
                detail=post_release_observation or "Promoted with active rollback plan.",
            )
        )
        return proposal.model_copy(deep=True)

    def rollback_proposal(
        self,
        proposal_id: str,
        *,
        actor: str,
        actor_role: Role,
        reason: str,
    ) -> EvolutionProposal:
        """Roll back a released/monitored proposal with full attribution."""
        proposal = self._proposals.get(proposal_id)
        if proposal is None:
            raise EvolutionNotFoundError(f"Evolution proposal '{proposal_id}' not found.")

        if not has_permission(actor_role, Permission.ENV_DEPLOY):
            proposal.audit_trail.append(
                ProposalAuditEntry(
                    actor=actor,
                    role=actor_role.value,
                    action="rollback_proposal",
                    from_stage=proposal.stage.value,
                    to_stage=proposal.stage.value,
                    outcome="unauthorized_attempt",
                    detail=f"Role '{actor_role.value}' lacks required permission 'env:deploy'.",
                )
            )
            raise EvolutionAuthorizationError(
                f"Role '{actor_role.value}' is not authorized to roll back evolution releases."
            )

        if proposal.stage not in {ImprovementStage.RELEASE, ImprovementStage.MONITOR}:
            raise EvolutionGuardrailError(
                f"Only released or monitored proposals can be rolled back (current: '{proposal.stage.value}')."
            )

        prev = proposal.stage.value
        proposal.stage = ImprovementStage.ROLLED_BACK
        proposal.post_release_observation = f"Rolled back: {reason.strip()}"
        proposal.version += 1
        proposal.updated_at = datetime.now(UTC)
        if proposal.linked_evaluation_id and proposal.linked_evaluation_id in self._evaluations:
            self._evaluations[proposal.linked_evaluation_id].release_status = "rolled_back"
        proposal.audit_trail.append(
            ProposalAuditEntry(
                actor=actor.strip(),
                role=actor_role.value,
                action="rollback_proposal",
                from_stage=prev,
                to_stage=ImprovementStage.ROLLED_BACK.value,
                outcome="rolled_back",
                detail=reason.strip(),
            )
        )
        return proposal.model_copy(deep=True)

    def record_learning_claim(
        self,
        proposal_id: str,
        *,
        evaluation_run_id: str,
        summary: str,
        verified_by: str = "verifier",
    ) -> LearningClaimRecord:
        """Spec §10.3: Refuse learning claims unless measurable evaluation proves improvement."""
        proposal = self._proposals.get(proposal_id)
        if proposal is None:
            raise EvolutionNotFoundError(f"Evolution proposal '{proposal_id}' not found.")

        run = self._evaluations.get(evaluation_run_id)
        if run is None:
            raise EvolutionGuardrailError(
                f"Learning claim rejected: evaluation run '{evaluation_run_id}' does not exist."
            )
        if run.candidate_pass_rate <= run.baseline_pass_rate:
            raise EvolutionGuardrailError(
                "Learning claim rejected: measurable evaluation does not show a positive "
                f"future result delta ({run.baseline_pass_rate:.1%} -> {run.candidate_pass_rate:.1%})."
            )

        claim = LearningClaimRecord(
            claim_id=f"lrn-{uuid4().hex[:8]}",
            proposal_id=proposal_id,
            evaluation_run_id=evaluation_run_id,
            summary=summary.strip(),
            baseline_pass_rate=run.baseline_pass_rate,
            candidate_pass_rate=run.candidate_pass_rate,
            measured_delta=round(run.candidate_pass_rate - run.baseline_pass_rate, 4),
            verified_by=verified_by.strip(),
        )
        proposal.learning_claims.append(claim)
        proposal.updated_at = datetime.now(UTC)
        proposal.audit_trail.append(
            ProposalAuditEntry(
                actor=verified_by.strip(),
                role="verifier",
                action="record_learning_claim",
                from_stage=proposal.stage.value,
                to_stage=proposal.stage.value,
                outcome="verified",
                detail=f"Verified learning claim '{claim.claim_id}' with delta {claim.measured_delta:+.1%}.",
            )
        )
        return claim.model_copy(deep=True)

    # ------------------------------------------------------------------
    # Section 10.4 — Evaluation Dashboard & Unified Snapshot
    # ------------------------------------------------------------------
    def get_evaluation_dashboard(self) -> EvaluationDashboardSnapshot:
        """Return strictly separated model benchmark vs engineering quality runs."""
        model_runs: list[EvaluationBenchmarkRun] = []
        engineering_runs: list[EvaluationBenchmarkRun] = []

        for run in self._evaluations.values():
            if run.benchmark_kind == BenchmarkKind.MODEL_BENCHMARK:
                model_runs.append(run.model_copy(deep=True))
            else:
                engineering_runs.append(run.model_copy(deep=True))

        # Surface real evaluated runs from P7-01 EngineeringTaskBenchmarkRegistry if present
        if self._benchmark_registry is not None:
            try:
                for report in self._benchmark_registry.list_reports():
                    run_id = f"p7-{report.report_id}"
                    if run_id in self._evaluations:
                        continue
                    engineering_runs.append(
                        EvaluationBenchmarkRun(
                            run_id=run_id,
                            benchmark_kind=BenchmarkKind.ENGINEERING_PRODUCT_QUALITY,
                            dataset_id=report.dataset_id,
                            dataset_version=report.dataset_version,
                            task_definition=f"P7-01 Engineering Task Suite ({report.dataset_id})",
                            baseline_label="p7-baseline",
                            candidate_label=f"{report.provider}/{report.model_id}",
                            evaluation_method="p7_independent_engineering_benchmark",
                            baseline_pass_rate=0.0,
                            candidate_pass_rate=round(float(report.overall_pass_rate), 4),
                            pass_rate_delta=round(float(report.overall_pass_rate), 4),
                            cost_usd=float(getattr(report, "total_cost_usd", 0.0)),
                            latency_ms=float(getattr(report, "mean_latency_ms", 0.0)),
                            decision=str(getattr(report, "promotion_verdict", "evaluated")),
                            release_status="not_released",
                        )
                    )
            except Exception:
                pass

        return EvaluationDashboardSnapshot(
            model_benchmark_runs=model_runs,
            engineering_quality_runs=engineering_runs,
        )

    def _collect_upstream_p8_counts(self) -> dict[str, int]:
        counts = {
            "p8_01_signal_reports": 0,
            "p8_02_work_packages": 0,
            "p8_03_isolated_workspaces": 0,
            "p8_04_release_gate_evaluations": 0,
        }
        try:
            if self._signal_registry is not None:
                counts["p8_01_signal_reports"] = len(self._signal_registry.list_reports())
        except Exception:
            pass
        try:
            if self._proposal_registry is not None:
                counts["p8_02_work_packages"] = len(self._proposal_registry.list_packages())
        except Exception:
            pass
        try:
            if self._workspace_manager is not None:
                counts["p8_03_isolated_workspaces"] = len(self._workspace_manager.list_workspaces())
        except Exception:
            pass
        try:
            if self._release_gate_registry is not None:
                counts["p8_04_release_gate_evaluations"] = len(
                    self._release_gate_registry.list_evaluations()
                )
        except Exception:
            pass
        return counts

    def build_snapshot(
        self,
        *,
        active_tab: EvolutionTab = EvolutionTab.DOMAINS,
    ) -> EvolutionControlPlaneSnapshot:
        """Build the complete UI-22 Evolution Engineering Control Plane read model."""
        domains = self.list_domains()
        instrumented = sum(
            1 for d in domains if d.state != DomainInstrumentationState.NOT_INSTRUMENTED
        )
        return EvolutionControlPlaneSnapshot(
            active_tab=active_tab,
            simulated_telemetry=False,
            monitored_domains=domains,
            instrumented_domain_count=instrumented,
            uninstrumented_domain_count=len(domains) - instrumented,
            proposals=self.list_proposals(),
            failed_experiment_evidence=[e.model_copy(deep=True) for e in self._failed_evidence],
            evaluation_dashboard=self.get_evaluation_dashboard(),
            safe_modification_status=SafeModificationStatus(
                blocked_policy_mutation_attempts=self._blocked_policy_attempts,
                protected_branches=list(PROTECTED_BRANCH_PATTERNS),
                protected_policy_paths=list(PROTECTED_POLICY_PATHS),
            ),
            upstream_p8_counts=self._collect_upstream_p8_counts(),
            l3_capabilities_reused=list(L3_VERIFIED_CAPABILITIES.keys()),
        )


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _domain_badge_class(state: DomainInstrumentationState) -> str:
    if state == DomainInstrumentationState.HEALTHY:
        return "pill-emerald"
    if state == DomainInstrumentationState.DEGRADED:
        return "pill-amber"
    if state == DomainInstrumentationState.CRITICAL:
        return "pill-rose"
    return "pill-muted"


def _stage_badge_class(stage: ImprovementStage) -> str:
    if stage in {ImprovementStage.APPROVE, ImprovementStage.RELEASE, ImprovementStage.MONITOR}:
        return "pill-emerald"
    if stage in {ImprovementStage.EXPERIMENT, ImprovementStage.EVALUATE}:
        return "pill-sky"
    if stage in {
        ImprovementStage.ROLLED_BACK,
        ImprovementStage.FAILED_EVIDENCE,
        ImprovementStage.REJECTED,
    }:
        return "pill-rose"
    return "pill-amber"


def render_evolution_control_plane_html(
    snapshot: EvolutionControlPlaneSnapshot,
    *,
    theme: str = "dark",
) -> str:
    """Render the Stitch-ready Evolution / Engineering Control Plane UI (UI-22)."""
    theme_attr = "light" if theme == "light" else "dark"

    tabs = [
        (EvolutionTab.DOMAINS, "Monitored Domains"),
        (EvolutionTab.PROPOSALS, "Improvement Loop"),
        (EvolutionTab.EVALUATIONS, "Evaluation Dashboard"),
        (EvolutionTab.GUARDRAILS, "Safe Self-Modification"),
    ]
    tab_links = "".join(
        f'<a class="tab-link{" active" if tab == snapshot.active_tab else ""}" '
        f'href="/api/v1/ux/evolution/ui?tab={tab.value}&theme={theme_attr}" '
        f'aria-current="{"page" if tab == snapshot.active_tab else "false"}">{_esc(label)}</a>'
        for tab, label in tabs
    )

    # Monitored Domains Grid (Spec §10.1)
    domain_cards = []
    for d in snapshot.monitored_domains:
        score_text = f"{d.score:.1f}%" if d.score is not None else "Not instrumented"
        meta = (
            f"{d.sample_count} samples · {_esc(d.telemetry_source)}"
            if d.telemetry_source
            else "No instrumentation attached (zero fabricated scores)"
        )
        domain_cards.append(
            f"""
            <article class="domain-card" data-domain="{_esc(d.domain_id.value)}" data-state="{_esc(d.state.value)}">
              <div class="row-between">
                <h3>{_esc(d.label)}</h3>
                <span class="pill {_domain_badge_class(d.state)}">{_esc(d.status_label)}</span>
              </div>
              <p class="desc">{_esc(d.description)}</p>
              <div class="mono metric-line">{_esc(score_text)}</div>
              <div class="meta-line">{meta}</div>
            </article>
            """
        )

    # Improvement Loop Proposals (Spec §10.2)
    lifecycle_pills = "".join(
        f'<span class="stage-chip">{_esc(st.value.replace("_", " ").title())}</span>'
        for st in _LIFECYCLE_ORDER
    )
    if snapshot.proposals:
        proposal_rows = []
        for p in snapshot.proposals:
            proposal_rows.append(
                f"""
                <article class="proposal-card" data-proposal-id="{_esc(p.proposal_id)}">
                  <div class="row-between">
                    <div>
                      <span class="mono id-tag">{_esc(p.proposal_id)} · v{p.version}</span>
                      <h3>{_esc(p.title)}</h3>
                    </div>
                    <span class="pill {_stage_badge_class(p.stage)}">{_esc(p.stage.value)}</span>
                  </div>
                  <p class="desc">{_esc(p.problem_statement)}</p>
                  <div class="kv-grid">
                    <div><span class="kv-label">Subsystem</span><span class="mono">{_esc(p.affected_subsystem)}</span></div>
                    <div><span class="kv-label">Isolated Branch</span><span class="mono">{_esc(p.isolated_branch or "not started")}</span></div>
                    <div><span class="kv-label">Evaluation Dataset</span><span class="mono">{_esc(p.evaluation_dataset)}</span></div>
                    <div><span class="kv-label">Approval</span><span class="mono">{_esc(p.human_approved_by or "pending human approval")}</span></div>
                  </div>
                  <div class="rollback-box"><strong>Rollback Plan:</strong> {_esc(p.rollback_plan)}</div>
                </article>
                """
            )
        proposals_html = "".join(proposal_rows)
    else:
        proposals_html = (
            '<div class="empty-state">No evolution proposals recorded yet. '
            "Submit an evidence-backed proposal via <code>POST /api/v1/ux/evolution/proposals</code>.</div>"
        )

    # Evaluation Dashboard (Spec §10.4 — Strict Model vs Product-Quality Separation)
    def _render_eval_table(runs: list[EvaluationBenchmarkRun], empty_msg: str) -> str:
        if not runs:
            return f'<div class="empty-state">{_esc(empty_msg)}</div>'
        rows = []
        for r in runs:
            cost_str = f"${r.cost_usd:.4f}" if r.cost_usd is not None else "n/a"
            lat_str = f"{r.latency_ms:.0f} ms" if r.latency_ms is not None else "n/a"
            rows.append(
                f"""
                <tr>
                  <td class="mono">{_esc(r.run_id)}</td>
                  <td>{_esc(r.dataset_id)} <span class="mono">({_esc(r.dataset_version)})</span></td>
                  <td>{_esc(r.baseline_label)} &rarr; {_esc(r.candidate_label)}</td>
                  <td class="mono">{r.baseline_pass_rate:.1%} &rarr; {r.candidate_pass_rate:.1%} ({r.pass_rate_delta:+.1%})</td>
                  <td class="mono">{_esc(cost_str)} / {_esc(lat_str)}</td>
                  <td><span class="pill pill-sky">{_esc(r.decision)}</span></td>
                </tr>
                """
            )
        return (
            "<table><thead><tr>"
            "<th>Run ID</th><th>Dataset</th><th>Baseline &rarr; Candidate</th>"
            "<th>Pass Rate</th><th>Cost / Latency</th><th>Decision</th>"
            "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
        )

    model_eval_html = _render_eval_table(
        snapshot.evaluation_dashboard.model_benchmark_runs,
        "No model benchmark runs recorded yet.",
    )
    eng_eval_html = _render_eval_table(
        snapshot.evaluation_dashboard.engineering_quality_runs,
        "No engineering product-quality evaluation runs recorded yet.",
    )

    guard = snapshot.safe_modification_status
    protected_branches_str = ", ".join(guard.protected_branches)
    l3_list = ", ".join(snapshot.l3_capabilities_reused)

    return f"""<!DOCTYPE html>
<html lang="en" data-theme="{theme_attr}">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>ENVIOR — Evolution: Engineering Control Plane (UI-22)</title>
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
      --focus-ring: #06b6d4;
    }}
    [data-theme="light"] {{
      --bg-canvas: #f4f4f5;
      --bg-surface: #ffffff;
      --bg-elevated: #e4e4e7;
      --border-subtle: #e5e5e5;
      --border-strong: #d4d4d8;
      --text-primary: #0d0d0d;
      --text-secondary: #52525b;
      --text-muted: #71717a;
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
    a:focus-visible, button:focus-visible {{ outline: 3px solid var(--focus-ring); outline-offset: 2px; }}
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
    .brand {{ font-weight: 700; font-size: 16px; display: flex; align-items: center; gap: 10px; }}
    .tabbar {{
      padding: 10px 24px;
      background: var(--bg-surface);
      border-bottom: 1px solid var(--border-subtle);
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
    }}
    .tab-link {{
      text-decoration: none;
      color: var(--text-secondary);
      padding: 6px 12px;
      border-radius: 8px;
      font-size: 12.5px;
      font-weight: 600;
      border: 1px solid transparent;
    }}
    .tab-link.active {{ background: var(--accent); color: #ffffff; }}
    .container {{ max-width: 1280px; margin: 0 auto; padding: 24px; display: flex; flex-direction: column; gap: 18px; }}
    .kpi-strip {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr)); gap: 12px; }}
    .kpi-card, .panel {{
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: 12px;
      padding: 18px;
    }}
    .kpi-label {{ font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em; color: var(--text-secondary); }}
    .kpi-value {{ font-size: 22px; font-weight: 700; margin-top: 4px; }}
    .domain-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 12px; }}
    .domain-card, .proposal-card {{
      background: var(--bg-elevated);
      border: 1px solid var(--border-subtle);
      border-radius: 10px;
      padding: 14px;
      display: flex;
      flex-direction: column;
      gap: 8px;
    }}
    .row-between {{ display: flex; align-items: center; justify-content: space-between; gap: 8px; }}
    h2 {{ margin: 0 0 12px 0; font-size: 16px; }}
    h3 {{ margin: 0; font-size: 14px; }}
    .desc {{ margin: 0; color: var(--text-secondary); font-size: 13px; }}
    .meta-line {{ font-size: 12px; color: var(--text-muted); }}
    .metric-line {{ font-weight: 700; color: var(--text-primary); }}
    .pill {{
      display: inline-block;
      padding: 2px 10px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 700;
      text-transform: uppercase;
    }}
    .pill-emerald {{ background: rgba(16, 185, 129, 0.16); color: var(--emerald); border: 1px solid var(--emerald); }}
    .pill-amber {{ background: rgba(217, 119, 6, 0.16); color: var(--amber); border: 1px solid var(--amber); }}
    .pill-rose {{ background: rgba(244, 63, 94, 0.16); color: var(--rose); border: 1px solid var(--rose); }}
    .pill-sky {{ background: rgba(6, 182, 212, 0.16); color: var(--sky); border: 1px solid var(--sky); }}
    .pill-muted {{ background: rgba(107, 114, 128, 0.18); color: var(--text-secondary); border: 1px solid var(--border-strong); }}
    .stage-strip {{ display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 14px; }}
    .stage-chip {{
      background: var(--bg-elevated);
      border: 1px solid var(--border-subtle);
      border-radius: 6px;
      padding: 4px 8px;
      font-size: 11.5px;
      color: var(--text-secondary);
    }}
    .kv-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 8px; }}
    .kv-label {{ display: block; font-size: 11px; color: var(--text-muted); text-transform: uppercase; }}
    .rollback-box, .notice-banner {{
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-left: 3px solid var(--sky);
      border-radius: 6px;
      padding: 8px 12px;
      font-size: 12.5px;
    }}
    .eval-split {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap: 16px; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; }}
    th, td {{ text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--border-subtle); }}
    th {{ color: var(--text-secondary); font-size: 11px; text-transform: uppercase; }}
    .empty-state {{ color: var(--text-secondary); font-size: 13px; padding: 12px 0; }}
    .guard-list {{ margin: 0; padding-left: 18px; display: grid; gap: 6px; color: var(--text-secondary); }}
  </style>
</head>
<body>
  <header class="topbar">
    <div class="brand">
      <span>ENVIOR · Evolution: Engineering Control Plane</span>
      <span class="pill pill-emerald">Safe Self-Modification Enforced</span>
    </div>
    <div class="mono">UI-22 · Simulated telemetry: {str(snapshot.simulated_telemetry).lower()}</div>
  </header>
  <nav class="tabbar" aria-label="Evolution Control Plane Sections">
    {tab_links}
  </nav>
  <main class="container">
    <section class="kpi-strip" aria-label="Control Plane Summary">
      <div class="kpi-card">
        <div class="kpi-label">Instrumented Domains</div>
        <div class="kpi-value mono">{snapshot.instrumented_domain_count} / {len(snapshot.monitored_domains)}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Uninstrumented Domains</div>
        <div class="kpi-value mono">{snapshot.uninstrumented_domain_count}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Evolution Proposals</div>
        <div class="kpi-value mono">{len(snapshot.proposals)}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Failed Experiment Evidence</div>
        <div class="kpi-value mono">{len(snapshot.failed_experiment_evidence)}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Blocked Policy Mutations</div>
        <div class="kpi-value mono">{guard.blocked_policy_mutation_attempts}</div>
      </div>
    </section>

    <section class="panel" id="monitored-domains">
      <h2>10.1 Monitored Domains (Real Telemetry Only)</h2>
      <div class="domain-grid">{"".join(domain_cards)}</div>
    </section>

    <section class="panel" id="improvement-loop">
      <h2>10.2 Controlled Improvement Loop</h2>
      <div class="stage-strip" aria-label="Lifecycle Stages">{lifecycle_pills}</div>
      <div style="display:flex;flex-direction:column;gap:12px;">{proposals_html}</div>
    </section>

    <section class="panel" id="evaluation-dashboard">
      <h2>10.4 Evaluation Dashboard</h2>
      <div class="notice-banner">{_esc(snapshot.evaluation_dashboard.separation_notice)}</div>
      <div class="eval-split" style="margin-top:14px;">
        <div>
          <h3>Model Benchmarks (Speed / Latency / Model-Level)</h3>
          {model_eval_html}
        </div>
        <div>
          <h3>Engineering Product-Quality Evaluations</h3>
          {eng_eval_html}
        </div>
      </div>
    </section>

    <section class="panel" id="safe-self-modification">
      <h2>10.3 Safe Self-Modification Invariants</h2>
      <ul class="guard-list">
        <li>Isolated branches &amp; environments enforced (protected branches: <span class="mono">{_esc(protected_branches_str)}</span>).</li>
        <li>Approval policy self-modification &amp; safety check disabling blocked server-side.</li>
        <li>Tests + independent verification + server-side RBAC human approval required before promotion.</li>
        <li>Rollback plan required for every release; failed experiments preserved as immutable evidence.</li>
        <li>Learning claims rejected unless measurable evaluation proves a positive future delta.</li>
        <li>L3-verified ENVIOR capabilities reused: <span class="mono">{_esc(l3_list)}</span>.</li>
      </ul>
    </section>
  </main>
</body>
</html>
"""
