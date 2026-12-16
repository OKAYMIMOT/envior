"""PR 1.25 — Mandatory execution rules and PR compliance governance engine."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field


class ExecutionRule(BaseModel):
    rule_id: str
    number: int
    title: str
    description: str
    category: str
    severity: Literal["blocking"] = "blocking"


CANONICAL_EXECUTION_RULES: tuple[ExecutionRule, ...] = (
    ExecutionRule(
        rule_id="baseline_inspection",
        number=1,
        title="Inspect baseline before starting",
        description=(
            "Inspect current main, open PRs, branches, latest commits, README, project log, "
            "architecture documents, migrations, CI workflows, and production evidence before starting."
        ),
        category="discovery",
    ),
    ExecutionRule(
        rule_id="work_reconciliation",
        number=2,
        title="Reconcile with existing work",
        description=(
            "Reconcile logical work packages with existing and merged work; do not duplicate "
            "already-completed functionality."
        ),
        category="planning",
    ),
    ExecutionRule(
        rule_id="preserve_functioning_code",
        number=3,
        title="Preserve functioning code",
        description=(
            "No from-scratch replacement of functioning code unless an evidence-backed defect "
            "requires it and the replacement is explicitly approved."
        ),
        category="stability",
    ),
    ExecutionRule(
        rule_id="isolated_branch_pr",
        number=4,
        title="Isolated feature branch and PR",
        description=(
            "Every work package runs on an isolated feature branch/worktree and is submitted "
            "as a PR. Never push autonomous changes directly to main."
        ),
        category="workflow",
    ),
    ExecutionRule(
        rule_id="bounded_pr_scope",
        number=5,
        title="Coherent objective, bounded scope, and rollback notes",
        description=(
            "One PR has one coherent objective, bounded scope, tests, acceptance criteria, "
            "and documented rollback notes."
        ),
        category="workflow",
    ),
    ExecutionRule(
        rule_id="no_real_beneficiary_data",
        number=6,
        title="No real beneficiary data in non-production",
        description=(
            "No real beneficiary data in local development, AI prompts, demo environments, "
            "screenshots, or fixtures unless a governed live-data pilot is approved."
        ),
        category="privacy",
    ),
    ExecutionRule(
        rule_id="ai_advisory_only",
        number=7,
        title="AI is strictly advisory",
        description=(
            "AI cannot autonomously determine eligibility, deny service, make irreversible "
            "stock changes, or send sensitive messages."
        ),
        category="safety",
    ),
    ExecutionRule(
        rule_id="no_unapproved_paid_infra",
        number=8,
        title="No unapproved paid infrastructure",
        description=(
            "Do not introduce paid infrastructure without approval and do not assume a hosting "
            "provider is approved."
        ),
        category="governance",
    ),
    ExecutionRule(
        rule_id="no_suppressed_tests_or_gates",
        number=9,
        title="Never suppress tests or weaken security gates",
        description=(
            "Never suppress failing tests, weaken security thresholds, or claim completion "
            "from code presence alone."
        ),
        category="quality",
    ),
    ExecutionRule(
        rule_id="verified_commit_evidence",
        number=10,
        title="Verified tests and CI on exact commit",
        description=(
            "A PR is complete only when target-repository tests and required CI pass on the "
            "exact commit and evidence is recorded."
        ),
        category="verification",
    ),
)

PROTECTED_BRANCHES = frozenset({"main", "master", "production", "prod"})


class PRComplianceEvaluationRequest(BaseModel):
    pr_code: str = Field(..., min_length=1, max_length=64)
    branch_name: str = Field(..., min_length=1, max_length=128)
    target_branch: str = Field(default="main", min_length=1, max_length=64)
    commit_sha: str = Field(default="", max_length=64)
    baseline_inspected: bool = False
    reconciled_existing_work: bool = False
    preserves_functioning_code: bool = True
    replacement_approval_ref: str | None = None
    objective: str = ""
    acceptance_criteria: list[str] = Field(default_factory=list)
    rollback_notes: str = ""
    contains_real_beneficiary_data: bool = False
    live_pilot_approved: bool = False
    ai_autonomous_actions_attempted: list[str] = Field(default_factory=list)
    introduces_paid_infra: bool = False
    paid_infra_approved: bool = False
    suppressed_tests_or_weakened_gates: bool = False
    tests_passed: bool = False
    ci_passed: bool = False
    evidence_ref: str = ""


class RuleEvaluationResult(BaseModel):
    rule_id: str
    number: int
    title: str
    passed: bool
    detail: str


class PRComplianceReport(BaseModel):
    evaluation_id: str
    pr_code: str
    branch_name: str
    commit_sha: str
    evaluated_at: str
    compliant: bool
    passed_count: int
    total_rules: int
    violations: list[str]
    rule_results: list[RuleEvaluationResult]
    readiness_label: Literal["not ready", "demo-ready", "production-ready"]


class ExecutionRulesService:
    """In-memory governance engine for evaluating PRs against the 10 mandatory rules."""

    def __init__(self) -> None:
        self._evaluations: dict[str, PRComplianceReport] = {}

    def reset(self) -> None:
        self._evaluations.clear()

    def list_rules(self) -> list[ExecutionRule]:
        return list(CANONICAL_EXECUTION_RULES)

    def list_evaluations(self) -> list[PRComplianceReport]:
        return list(self._evaluations.values())

    def get_evaluation(self, evaluation_id: str) -> PRComplianceReport | None:
        return self._evaluations.get(evaluation_id)

    def evaluate_pr(self, req: PRComplianceEvaluationRequest) -> PRComplianceReport:
        results: list[RuleEvaluationResult] = []
        violations: list[str] = []

        def record(rule: ExecutionRule, passed: bool, detail: str) -> None:
            results.append(
                RuleEvaluationResult(
                    rule_id=rule.rule_id,
                    number=rule.number,
                    title=rule.title,
                    passed=passed,
                    detail=detail,
                )
            )
            if not passed:
                violations.append(f"Rule {rule.number} ({rule.rule_id}): {detail}")

        rules_by_id = {r.rule_id: r for r in CANONICAL_EXECUTION_RULES}

        # Rule 1: Baseline inspection
        record(
            rules_by_id["baseline_inspection"],
            req.baseline_inspected,
            "Baseline repository state inspected."
            if req.baseline_inspected
            else "Baseline inspection not recorded before starting work.",
        )

        # Rule 2: Reconcile existing work
        record(
            rules_by_id["work_reconciliation"],
            req.reconciled_existing_work,
            "Work package reconciled against existing/merged work."
            if req.reconciled_existing_work
            else "Work package not reconciled with existing or merged work.",
        )

        # Rule 3: Preserve functioning code
        rule3_ok = req.preserves_functioning_code or bool(
            (req.replacement_approval_ref or "").strip()
        )
        record(
            rules_by_id["preserve_functioning_code"],
            rule3_ok,
            "Functioning code preserved (or replacement explicitly approved)."
            if rule3_ok
            else "Replacement of functioning code requires evidence-backed defect and approval reference.",
        )

        # Rule 4: Isolated branch/PR
        branch_clean = req.branch_name.strip().lower()
        rule4_ok = bool(branch_clean) and branch_clean not in PROTECTED_BRANCHES
        record(
            rules_by_id["isolated_branch_pr"],
            rule4_ok,
            f"Isolated branch '{req.branch_name}' targeting '{req.target_branch}'."
            if rule4_ok
            else f"Branch '{req.branch_name}' is protected; autonomous changes must use an isolated feature branch.",
        )

        # Rule 5: Bounded PR scope
        rule5_ok = (
            bool(req.objective.strip())
            and len([c for c in req.acceptance_criteria if c.strip()]) >= 1
            and bool(req.rollback_notes.strip())
        )
        record(
            rules_by_id["bounded_pr_scope"],
            rule5_ok,
            "Objective, acceptance criteria, and rollback notes documented."
            if rule5_ok
            else "PR must document objective, acceptance criteria, and rollback notes.",
        )

        # Rule 6: No real beneficiary data
        rule6_ok = (not req.contains_real_beneficiary_data) or req.live_pilot_approved
        record(
            rules_by_id["no_real_beneficiary_data"],
            rule6_ok,
            "Fabricated data used (or governed live-data pilot approved)."
            if rule6_ok
            else "Real beneficiary data prohibited without governed live-data pilot approval.",
        )

        # Rule 7: AI advisory only
        rule7_ok = len(req.ai_autonomous_actions_attempted) == 0
        record(
            rules_by_id["ai_advisory_only"],
            rule7_ok,
            "AI remains strictly advisory."
            if rule7_ok
            else f"Prohibited autonomous AI actions detected: {', '.join(req.ai_autonomous_actions_attempted)}.",
        )

        # Rule 8: No unapproved paid infrastructure
        rule8_ok = (not req.introduces_paid_infra) or req.paid_infra_approved
        record(
            rules_by_id["no_unapproved_paid_infra"],
            rule8_ok,
            "No unapproved paid infrastructure introduced."
            if rule8_ok
            else "Paid infrastructure introduced without explicit approval.",
        )

        # Rule 9: Never suppress tests or weaken security gates
        rule9_ok = not req.suppressed_tests_or_weakened_gates
        record(
            rules_by_id["no_suppressed_tests_or_gates"],
            rule9_ok,
            "No tests suppressed and security thresholds preserved."
            if rule9_ok
            else "Suppressed failing tests or weakened security thresholds detected.",
        )

        # Rule 10: Verified commit evidence
        rule10_ok = (
            bool(req.commit_sha.strip())
            and req.tests_passed
            and req.ci_passed
            and bool(req.evidence_ref.strip())
        )
        record(
            rules_by_id["verified_commit_evidence"],
            rule10_ok,
            f"Tests and CI verified on commit {req.commit_sha} ({req.evidence_ref})."
            if rule10_ok
            else "Exact commit SHA, passing tests, passing CI, and recorded evidence are required.",
        )

        passed_count = sum(1 for r in results if r.passed)
        total_rules = len(CANONICAL_EXECUTION_RULES)
        compliant = passed_count == total_rules

        if compliant:
            readiness_label: Literal["not ready", "demo-ready", "production-ready"] = (
                "production-ready"
            )
        elif passed_count >= 7 and rule6_ok and rule7_ok and rule9_ok:
            readiness_label = "demo-ready"
        else:
            readiness_label = "not ready"

        report = PRComplianceReport(
            evaluation_id=f"eval-{uuid4().hex[:10]}",
            pr_code=req.pr_code,
            branch_name=req.branch_name,
            commit_sha=req.commit_sha,
            evaluated_at=datetime.now(timezone.utc).isoformat(),
            compliant=compliant,
            passed_count=passed_count,
            total_rules=total_rules,
            violations=violations,
            rule_results=results,
            readiness_label=readiness_label,
        )
        self._evaluations[report.evaluation_id] = report
        return report


execution_rules_service = ExecutionRulesService()
