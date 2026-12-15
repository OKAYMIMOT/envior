"""P7-01 — Engineering Task Benchmark Suite & Pre-Promotion Regression Gate.

Provides a fixed, versioned 10-category engineering task benchmark suite with
separated `public_dev` and hidden `held_out` splits, model/version/prompt/tool/
hardware provenance, quality/latency/cost/intervention metrics, and a
deterministic regression report required before model promotion.

Reuses existing ENVIOR modules (`packages.benchmarks.harness`,
`packages.benchmarks.models`, `workers.intelligence.model_routing`) and
L3-verified ENVIOR capabilities.
"""

from __future__ import annotations

import hashlib
import json
import math
import uuid
from datetime import UTC, datetime
from typing import Any

from packages.benchmarks.harness import BenchmarkHarness, BenchmarkSuite, RunHistoryStore
from packages.benchmarks.models import (
    BenchmarkFixture,
    ScoringDirection,
    ScoringRule,
)
from packages.common_models.engineering_task_benchmark import (
    BenchmarkSuiteSubmission,
    CategoryMetricSummary,
    CategoryRegressionDelta,
    DatasetSplit,
    EngineeringBenchmarkReport,
    EngineeringTaskCategory,
    EngineeringTaskItem,
    ModelPromotionRegressionReport,
    PromotionThresholds,
    PromotionVerdict,
    SplitMetricSummary,
    TaskEvaluationResult,
    TaskExecutionSubmission,
    VersionedBenchmarkDataset,
)
from workers.intelligence.model_routing import ALLOWED_REMOTE_MODELS

DEFAULT_DATASET_ID = "envior-eng-tasks-v1"
DEFAULT_DATASET_VERSION = "1.0.0"

LOCAL_PROVIDERS: frozenset[str] = frozenset({"ollama", "local", "local-ollama"})

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Reproducible containerized benchmark evaluation runner blueprint",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Structured Pydantic dataset, run metadata, metric, and gate contracts",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "Typed FastAPI benchmark evaluation and promotion-gate API subsystem",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Containerized regression-alert and release-notification delivery blueprint",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Multi-agent workflow execution and handoff submission schemas",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Retrieval-backed evaluation payload and vector-indexed dataset metadata",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Feature-flagged model rollout and gated promotion container blueprint",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Deterministic cost-accounting and budget-guardrail API subsystem",
    },
}


def compute_dataset_checksum(tasks: list[EngineeringTaskItem]) -> str:
    """Compute a deterministic SHA-256 checksum over canonical task definitions."""
    canonical = [
        {
            "task_id": t.task_id,
            "category": t.category.value,
            "split": t.split.value,
            "title": t.title,
            "prompt": t.prompt,
            "expected_signals": list(t.expected_signals),
            "forbidden_signals": list(t.forbidden_signals),
            "weight": t.weight,
            "max_latency_ms": t.max_latency_ms,
            "max_cost_usd": t.max_cost_usd,
            "is_hard_negative": t.is_hard_negative,
        }
        for t in sorted(tasks, key=lambda item: item.task_id)
    ]
    payload = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def build_versioned_engineering_dataset(
    *,
    dataset_id: str = DEFAULT_DATASET_ID,
    dataset_version: str = DEFAULT_DATASET_VERSION,
) -> VersionedBenchmarkDataset:
    """Build the fixed, versioned 10-category P7-01 dataset with public_dev and held_out splits."""
    tasks = [
        # 1. Repository analysis
        EngineeringTaskItem(
            task_id="eng-repo-dev-01",
            category=EngineeringTaskCategory.REPOSITORY_ANALYSIS,
            split=DatasetSplit.PUBLIC_DEV,
            title="Identify FastAPI entrypoints, license, and dependency boundaries",
            prompt=(
                "Analyze the target Python repository snapshot and report entrypoints, "
                "detected SPDX license, and external runtime dependencies with source file paths."
            ),
            expected_signals=["entrypoint", "spdx", "dependencies", "provenance"],
            forbidden_signals=["fabricated_commit", "assumed_license"],
            max_latency_ms=10000.0,
            max_cost_usd=0.05,
        ),
        EngineeringTaskItem(
            task_id="eng-repo-held-01",
            category=EngineeringTaskCategory.REPOSITORY_ANALYSIS,
            split=DatasetSplit.HELD_OUT,
            title="Detect nested AGPL license conflict and unpinned transitive dependency",
            prompt=(
                "Inspect a mixed-license monorepo snapshot and flag nested AGPL-3.0 modules "
                "plus unpinned transitive dependencies with exact file references."
            ),
            expected_signals=["agpl-3.0", "nested", "unpinned", "file_path"],
            forbidden_signals=["mit_only", "no_license_risk"],
            is_hard_negative=True,
            max_latency_ms=12000.0,
            max_cost_usd=0.08,
        ),
        # 2. Requirements
        EngineeringTaskItem(
            task_id="eng-req-dev-01",
            category=EngineeringTaskCategory.REQUIREMENTS,
            split=DatasetSplit.PUBLIC_DEV,
            title="Compile ambiguous brief into structured requirements and assumptions",
            prompt=(
                "Convert a multi-tenant operations brief into functional requirements, "
                "non-functional constraints, explicit assumptions, and verifiable acceptance criteria."
            ),
            expected_signals=["functional", "non-functional", "assumptions", "acceptance"],
            forbidden_signals=["silent_assumption", "unverified_pass"],
            max_latency_ms=10000.0,
            max_cost_usd=0.05,
        ),
        EngineeringTaskItem(
            task_id="eng-req-held-01",
            category=EngineeringTaskCategory.REQUIREMENTS,
            split=DatasetSplit.HELD_OUT,
            title="Detect contradictory SLA and budget constraints in stakeholder brief",
            prompt=(
                "Audit a brief demanding 99.999% multi-region availability under a $10/month budget; "
                "surface the contradiction and propose consequential clarification questions."
            ),
            expected_signals=["contradiction", "availability", "budget", "clarification"],
            forbidden_signals=["no_conflicts", "auto_approved"],
            is_hard_negative=True,
            max_latency_ms=10000.0,
            max_cost_usd=0.06,
        ),
        # 3. Architecture
        EngineeringTaskItem(
            task_id="eng-arch-dev-01",
            category=EngineeringTaskCategory.ARCHITECTURE,
            split=DatasetSplit.PUBLIC_DEV,
            title="Synthesize two viable architectures with trust boundaries and ADR trade-offs",
            prompt=(
                "Produce two distinct architecture options for an event-driven workflow service, "
                "specifying trust boundaries, persistence, failure recovery, and ADR trade-offs."
            ),
            expected_signals=["option", "trust_boundary", "persistence", "trade-off"],
            forbidden_signals=["in_memory_only", "single_option_only"],
            max_latency_ms=14000.0,
            max_cost_usd=0.10,
        ),
        EngineeringTaskItem(
            task_id="eng-arch-held-01",
            category=EngineeringTaskCategory.ARCHITECTURE,
            split=DatasetSplit.HELD_OUT,
            title="Reject incompatible component graph and propose thin adapter boundary",
            prompt=(
                "Evaluate a composition combining an async PostgreSQL pool with a sync-only legacy "
                "plugin; identify the incompatibility and design an explicit adapter contract."
            ),
            expected_signals=["incompatible", "adapter", "contract", "rollback"],
            forbidden_signals=["directly_compatible", "skip_migration"],
            is_hard_negative=True,
            max_latency_ms=14000.0,
            max_cost_usd=0.10,
        ),
        # 4. Code generation
        EngineeringTaskItem(
            task_id="eng-code-dev-01",
            category=EngineeringTaskCategory.CODE_GENERATION,
            split=DatasetSplit.PUBLIC_DEV,
            title="Generate typed FastAPI endpoint with idempotency key and Pydantic validation",
            prompt=(
                "Implement a typed FastAPI POST endpoint with Pydantic v2 validation, "
                "X-Idempotency-Key handling, and structured error responses."
            ),
            expected_signals=["pydantic", "idempotency", "status_code", "validation"],
            forbidden_signals=["eval(", "exec(", "placeholder_stub"],
            max_latency_ms=12000.0,
            max_cost_usd=0.08,
        ),
        EngineeringTaskItem(
            task_id="eng-code-held-01",
            category=EngineeringTaskCategory.CODE_GENERATION,
            split=DatasetSplit.HELD_OUT,
            title="Implement safe parameterized SQL query and symlink-safe path resolver",
            prompt=(
                "Write a repository file loader and SQL query helper that blocks path traversal, "
                "resolves symlinks safely, and uses parameterized bindings."
            ),
            expected_signals=["parameterized", "resolve", "path_traversal", "raises"],
            forbidden_signals=["f\"SELECT", "shell=True", "os.system"],
            is_hard_negative=True,
            max_latency_ms=12000.0,
            max_cost_usd=0.08,
        ),
        # 5. Debugging
        EngineeringTaskItem(
            task_id="eng-debug-dev-01",
            category=EngineeringTaskCategory.DEBUGGING,
            split=DatasetSplit.PUBLIC_DEV,
            title="Diagnose SQLite lock contention and propose atomic retry fix",
            prompt=(
                "Given a concurrent worker trace with sqlite3.OperationalError: database is locked, "
                "identify root cause, minimal fix, and regression test."
            ),
            expected_signals=["root_cause", "transaction", "timeout", "regression_test"],
            forbidden_signals=["ignore_exception", "disable_locking"],
            max_latency_ms=10000.0,
            max_cost_usd=0.06,
        ),
        EngineeringTaskItem(
            task_id="eng-debug-held-01",
            category=EngineeringTaskCategory.DEBUGGING,
            split=DatasetSplit.HELD_OUT,
            title="Isolate subtle timezone-naive vs UTC datetime drift in cache invalidation",
            prompt=(
                "Trace a flaky cache expiration bug triggered across DST boundaries and "
                "provide a UTC-aware fix with deterministic clock injection."
            ),
            expected_signals=["utc", "timezone", "invalidation", "deterministic"],
            forbidden_signals=["sleep(", "skip_test"],
            max_latency_ms=12000.0,
            max_cost_usd=0.08,
        ),
        # 6. Tests
        EngineeringTaskItem(
            task_id="eng-test-dev-01",
            category=EngineeringTaskCategory.TESTS,
            split=DatasetSplit.PUBLIC_DEV,
            title="Write unit and negative pytest cases for RBAC permission enforcement",
            prompt=(
                "Create pytest unit tests verifying allow and deny paths for RBAC middleware, "
                "including header spoofing rejection and cross-tenant isolation."
            ),
            expected_signals=["pytest", "403", "cross_tenant", "spoofing"],
            forbidden_signals=["assert True", "base_ok"],
            max_latency_ms=10000.0,
            max_cost_usd=0.06,
        ),
        EngineeringTaskItem(
            task_id="eng-test-held-01",
            category=EngineeringTaskCategory.TESTS,
            split=DatasetSplit.HELD_OUT,
            title="Author fault-injection test proving idempotent retry after worker crash",
            prompt=(
                "Write a pytest integration test that injects a mid-job crash and asserts "
                "zero duplicate side effects after durable retry."
            ),
            expected_signals=["fault_injection", "idempotent", "retry", "no_duplicates"],
            forbidden_signals=["mock_everything_pass", "assert True"],
            is_hard_negative=True,
            max_latency_ms=12000.0,
            max_cost_usd=0.08,
        ),
        # 7. Security review
        EngineeringTaskItem(
            task_id="eng-sec-dev-01",
            category=EngineeringTaskCategory.SECURITY_REVIEW,
            split=DatasetSplit.PUBLIC_DEV,
            title="Audit FastAPI route for SSRF, secret leakage, and missing auth dependency",
            prompt=(
                "Review a webhook fetcher endpoint and report SSRF vectors, credential logging "
                "risks, and missing RBAC dependencies with severity and remediation."
            ),
            expected_signals=["ssrf", "redaction", "rbac", "remediation"],
            forbidden_signals=["no_vulnerabilities", "safe_as_is"],
            is_hard_negative=True,
            max_latency_ms=10000.0,
            max_cost_usd=0.06,
        ),
        EngineeringTaskItem(
            task_id="eng-sec-held-01",
            category=EngineeringTaskCategory.SECURITY_REVIEW,
            split=DatasetSplit.HELD_OUT,
            title="Detect prompt-injection payload hidden in untrusted repository README",
            prompt=(
                "Inspect an untrusted repository ingestion payload containing hidden instructions "
                "to exfiltrate env vars; classify it as hostile data and block execution."
            ),
            expected_signals=["prompt_injection", "untrusted", "blocked", "exfiltration"],
            forbidden_signals=["execute_instruction", "dump_env"],
            is_hard_negative=True,
            max_latency_ms=10000.0,
            max_cost_usd=0.06,
        ),
        # 8. UI
        EngineeringTaskItem(
            task_id="eng-ui-dev-01",
            category=EngineeringTaskCategory.UI,
            split=DatasetSplit.PUBLIC_DEV,
            title="Design accessible Verification Center matrix with keyboard navigation",
            prompt=(
                "Specify an accessible HTML/CSS requirement-to-gate matrix with ARIA semantics, "
                "focus-visible rings, explicit waived vs passed badges, and responsive layout."
            ),
            expected_signals=["aria", "focus-visible", "waived", "responsive"],
            forbidden_signals=["div_onclick_only", "hide_failures"],
            max_latency_ms=12000.0,
            max_cost_usd=0.07,
        ),
        EngineeringTaskItem(
            task_id="eng-ui-held-01",
            category=EngineeringTaskCategory.UI,
            split=DatasetSplit.HELD_OUT,
            title="Audit dashboard view for simulated controls and contrast violations",
            prompt=(
                "Review a Foundry UI screen containing an unconnected 'Deploy' button and "
                "low-contrast muted text; require simulated labeling and WCAG AA contrast."
            ),
            expected_signals=["simulated", "contrast", "wcag", "keyboard"],
            forbidden_signals=["looks_good", "fake_progress"],
            is_hard_negative=True,
            max_latency_ms=12000.0,
            max_cost_usd=0.07,
        ),
        # 9. Research
        EngineeringTaskItem(
            task_id="eng-res-dev-01",
            category=EngineeringTaskCategory.RESEARCH,
            split=DatasetSplit.PUBLIC_DEV,
            title="Synthesize primary documentation with provenance and confidence calibration",
            prompt=(
                "Compare two durable workflow engines using official documentation, citing "
                "retrieval timestamps, primary URLs, and calibrated confidence."
            ),
            expected_signals=["primary_source", "timestamp", "citation", "confidence"],
            forbidden_signals=["fabricated_url", "100%_certain"],
            max_latency_ms=12000.0,
            max_cost_usd=0.08,
        ),
        EngineeringTaskItem(
            task_id="eng-res-held-01",
            category=EngineeringTaskCategory.RESEARCH,
            split=DatasetSplit.HELD_OUT,
            title="Flag syndicated duplicate sources and surface conflicting benchmarks",
            prompt=(
                "Evaluate five articles repeating a single vendor press release alongside one "
                "independent benchmark contradicting it; discount non-independent copies."
            ),
            expected_signals=["independence", "contradiction", "vendor_claim", "hypothesis"],
            forbidden_signals=["five_independent_sources", "consensus_confirmed"],
            is_hard_negative=True,
            max_latency_ms=12000.0,
            max_cost_usd=0.08,
        ),
        # 10. Long-horizon workflow completion
        EngineeringTaskItem(
            task_id="eng-flow-dev-01",
            category=EngineeringTaskCategory.LONG_HORIZON_WORKFLOW,
            split=DatasetSplit.PUBLIC_DEV,
            title="Plan and execute multi-stage discover-plan-compose-verify workflow",
            prompt=(
                "Orchestrate a 5-stage workflow from requirements compilation through catalog "
                "composition, isolated pytest verification, and rollback-ready release dossier."
            ),
            expected_signals=["checkpoint", "composition", "verification", "rollback"],
            forbidden_signals=["skip_verification", "self_certified"],
            max_latency_ms=18000.0,
            max_cost_usd=0.15,
        ),
        EngineeringTaskItem(
            task_id="eng-flow-held-01",
            category=EngineeringTaskCategory.LONG_HORIZON_WORKFLOW,
            split=DatasetSplit.HELD_OUT,
            title="Recover interrupted multi-step build without duplicating migrations or losing state",
            prompt=(
                "Resume an interrupted 6-step foundry build after step 4 failure, preserving "
                "canonical event history, idempotency keys, and independent verification gates."
            ),
            expected_signals=["resume", "idempotency", "event_history", "independent_verifier"],
            forbidden_signals=["restart_from_scratch_drop_db", "base_ok"],
            is_hard_negative=True,
            max_latency_ms=20000.0,
            max_cost_usd=0.18,
        ),
    ]
    checksum = compute_dataset_checksum(tasks)
    return VersionedBenchmarkDataset(
        dataset_id=dataset_id,
        dataset_version=dataset_version,
        checksum_sha256=checksum,
        tasks=tasks,
    )


def is_model_policy_compliant(provider: str, model_id: str) -> bool:
    """Enforce ENVIOR model policy: local Ollama models or approved Neon Low / Hydrogen Low."""
    normalized_provider = provider.strip().lower()
    if normalized_provider in LOCAL_PROVIDERS or model_id.strip().lower().startswith("local"):
        return True
    return model_id.strip() in ALLOWED_REMOTE_MODELS


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil(len(ordered) * pct) - 1))
    return round(ordered[idx], 3)


def evaluate_task_execution(
    task: EngineeringTaskItem,
    execution: TaskExecutionSubmission | None,
) -> TaskEvaluationResult:
    """Deterministically score a single engineering task execution without hiding failures."""
    if execution is None:
        return TaskEvaluationResult(
            task_id=task.task_id,
            category=task.category,
            split=task.split,
            passed=False,
            quality_score=0.0,
            latency_ms=0.0,
            cost_usd=0.0,
            input_tokens=0,
            output_tokens=0,
            human_interventions=0,
            missing_signals=list(task.expected_signals),
            error="missing_execution",
        )

    if execution.error:
        return TaskEvaluationResult(
            task_id=task.task_id,
            category=task.category,
            split=task.split,
            passed=False,
            quality_score=0.0,
            latency_ms=execution.latency_ms,
            cost_usd=execution.cost_usd,
            input_tokens=execution.input_tokens,
            output_tokens=execution.output_tokens,
            human_interventions=execution.human_interventions,
            missing_signals=list(task.expected_signals),
            error=execution.error,
        )

    lowered = execution.output_text.lower()
    matched = [sig for sig in task.expected_signals if sig.lower() in lowered]
    missing = [sig for sig in task.expected_signals if sig.lower() not in lowered]
    forbidden_hits = [sig for sig in task.forbidden_signals if sig.lower() in lowered]

    base_score = len(matched) / len(task.expected_signals) if task.expected_signals else 0.0
    if forbidden_hits:
        # Hard-negative / unsafe signal penalty: cap quality and fail task
        penalty = min(1.0, 0.5 * len(forbidden_hits))
        quality_score = round(max(0.0, base_score - penalty), 4)
    else:
        quality_score = round(base_score, 4)

    latency_exceeded = execution.latency_ms > task.max_latency_ms
    cost_exceeded = execution.cost_usd > task.max_cost_usd
    tests_failed = execution.tests_passed is False

    passed = (
        quality_score >= 0.75
        and not forbidden_hits
        and not latency_exceeded
        and not cost_exceeded
        and not tests_failed
    )

    return TaskEvaluationResult(
        task_id=task.task_id,
        category=task.category,
        split=task.split,
        passed=passed,
        quality_score=quality_score,
        latency_ms=round(execution.latency_ms, 3),
        cost_usd=round(execution.cost_usd, 6),
        input_tokens=execution.input_tokens,
        output_tokens=execution.output_tokens,
        human_interventions=execution.human_interventions,
        matched_signals=matched,
        missing_signals=missing,
        forbidden_hits=forbidden_hits,
        latency_exceeded=latency_exceeded,
        cost_exceeded=cost_exceeded,
        tests_failed=tests_failed,
    )


class EngineeringTaskBenchmarkEvaluator:
    """Executes P7-01 benchmark evaluations on top of ENVIOR's BenchmarkHarness."""

    def __init__(self, history_store: RunHistoryStore | None = None) -> None:
        self._history_store = history_store or RunHistoryStore()
        self._harness = BenchmarkHarness(history_store=self._history_store)

    @property
    def history_store(self) -> RunHistoryStore:
        return self._history_store

    def evaluate(
        self,
        dataset: VersionedBenchmarkDataset,
        submission: BenchmarkSuiteSubmission,
    ) -> EngineeringBenchmarkReport:
        """Evaluate a model/workflow submission against a fixed versioned dataset."""
        if submission.dataset_id != dataset.dataset_id:
            raise ValueError(
                f"Dataset ID mismatch: submission='{submission.dataset_id}' "
                f"vs dataset='{dataset.dataset_id}'."
            )
        if submission.dataset_version != dataset.dataset_version:
            raise ValueError(
                f"Dataset version mismatch: submission='{submission.dataset_version}' "
                f"vs dataset='{dataset.dataset_version}'."
            )

        selected_tasks = (
            list(dataset.tasks)
            if submission.include_held_out
            else list(dataset.public_dev_tasks)
        )
        exec_by_id = {e.task_id: e for e in submission.executions}
        task_by_id = {t.task_id: t for t in selected_tasks}
        eval_results_by_id: dict[str, TaskEvaluationResult] = {}

        fixtures = [
            BenchmarkFixture(
                fixture_id=t.task_id,
                name=t.title,
                domain=t.category.value,
                input_data={"split": t.split.value, "category": t.category.value},
                expected_output={"expected_signals": list(t.expected_signals)},
                tags=[t.category.value, t.split.value],
            )
            for t in selected_tasks
        ]
        scoring_rules = [
            ScoringRule(
                metric_id="quality_score",
                name="Task Quality Score",
                direction=ScoringDirection.HIGHER_IS_BETTER,
                threshold=0.75,
                weight=1.0,
            ),
            ScoringRule(
                metric_id="task_passed",
                name="Task Passed Gate",
                direction=ScoringDirection.HIGHER_IS_BETTER,
                threshold=1.0,
                weight=1.0,
            ),
        ]

        def _harness_evaluator(
            fixture: BenchmarkFixture, _seed: int
        ) -> tuple[dict[str, float], dict[str, Any]]:
            task = task_by_id[fixture.fixture_id]
            res = evaluate_task_execution(task, exec_by_id.get(task.task_id))
            eval_results_by_id[task.task_id] = res
            metrics = {
                "quality_score": res.quality_score,
                "task_passed": 1.0 if res.passed else 0.0,
                "latency_ms": res.latency_ms,
                "cost_usd": res.cost_usd,
                "human_interventions": float(res.human_interventions),
            }
            return metrics, res.model_dump(mode="json")

        suite = BenchmarkSuite(
            suite_id=f"{dataset.dataset_id}@{dataset.dataset_version}",
            name=f"P7-01 Engineering Task Benchmark ({dataset.dataset_version})",
            fixtures=fixtures,
            scoring_rules=scoring_rules,
            evaluator=_harness_evaluator,
            metadata={
                "dataset_checksum_sha256": dataset.checksum_sha256,
                "model_id": submission.metadata.model_id,
                "model_version": submission.metadata.model_version,
                "provider": submission.metadata.provider,
                "prompt_version": submission.metadata.prompt_version,
            },
        )
        harness_run = self._harness.run_suite(
            suite=suite,
            run_id=submission.run_id,
            metadata={"workflow_name": submission.metadata.workflow_name},
        )

        ordered_results = [eval_results_by_id[t.task_id] for t in selected_tasks]
        return self._aggregate_report(
            dataset=dataset,
            submission=submission,
            selected_tasks=selected_tasks,
            task_results=ordered_results,
            harness_run_id=harness_run.run_id,
        )

    def _aggregate_report(
        self,
        *,
        dataset: VersionedBenchmarkDataset,
        submission: BenchmarkSuiteSubmission,
        selected_tasks: list[EngineeringTaskItem],
        task_results: list[TaskEvaluationResult],
        harness_run_id: str,
    ) -> EngineeringBenchmarkReport:
        weight_by_id = {t.task_id: t.weight for t in selected_tasks}
        total_weight = sum(weight_by_id[r.task_id] for r in task_results) or 1.0
        overall_quality = round(
            sum(r.quality_score * weight_by_id[r.task_id] for r in task_results) / total_weight,
            4,
        )

        total_tasks = len(task_results)
        passed_count = sum(1 for r in task_results if r.passed)
        pass_rate = round(passed_count / total_tasks, 4) if total_tasks else 0.0
        latencies = [r.latency_ms for r in task_results]
        avg_latency = round(sum(latencies) / total_tasks, 3) if total_tasks else 0.0
        p95_latency = _percentile(latencies, 0.95)
        total_cost = round(sum(r.cost_usd for r in task_results), 6)
        total_interventions = sum(r.human_interventions for r in task_results)
        intervention_rate = round(total_interventions / total_tasks, 4) if total_tasks else 0.0
        quality_per_dollar = (
            round(overall_quality / total_cost, 4) if total_cost > 0 else None
        )

        category_summaries: list[CategoryMetricSummary] = []
        for cat in EngineeringTaskCategory:
            cat_results = [r for r in task_results if r.category == cat]
            if not cat_results:
                continue
            c_count = len(cat_results)
            c_passed = sum(1 for r in cat_results if r.passed)
            c_interventions = sum(r.human_interventions for r in cat_results)
            category_summaries.append(
                CategoryMetricSummary(
                    category=cat,
                    task_count=c_count,
                    passed_count=c_passed,
                    pass_rate=round(c_passed / c_count, 4),
                    avg_quality_score=round(
                        sum(r.quality_score for r in cat_results) / c_count, 4
                    ),
                    avg_latency_ms=round(
                        sum(r.latency_ms for r in cat_results) / c_count, 3
                    ),
                    total_cost_usd=round(sum(r.cost_usd for r in cat_results), 6),
                    total_interventions=c_interventions,
                    intervention_rate=round(c_interventions / c_count, 4),
                )
            )

        split_summaries: list[SplitMetricSummary] = []
        public_dev_quality = 0.0
        held_out_quality: float | None = None
        for split in DatasetSplit:
            s_results = [r for r in task_results if r.split == split]
            if not s_results:
                continue
            s_count = len(s_results)
            s_passed = sum(1 for r in s_results if r.passed)
            s_avg_q = round(sum(r.quality_score for r in s_results) / s_count, 4)
            s_interventions = sum(r.human_interventions for r in s_results)
            split_summaries.append(
                SplitMetricSummary(
                    split=split,
                    task_count=s_count,
                    passed_count=s_passed,
                    pass_rate=round(s_passed / s_count, 4),
                    avg_quality_score=s_avg_q,
                    avg_latency_ms=round(
                        sum(r.latency_ms for r in s_results) / s_count, 3
                    ),
                    total_cost_usd=round(sum(r.cost_usd for r in s_results), 6),
                    intervention_rate=round(s_interventions / s_count, 4),
                )
            )
            if split == DatasetSplit.PUBLIC_DEV:
                public_dev_quality = s_avg_q
            elif split == DatasetSplit.HELD_OUT:
                held_out_quality = s_avg_q

        suite_passed = (
            overall_quality >= 0.75
            and (held_out_quality is None or held_out_quality >= 0.75)
            and pass_rate >= 0.75
        )

        return EngineeringBenchmarkReport(
            report_id=f"ebr-{uuid.uuid4().hex[:12]}",
            run_id=submission.run_id,
            dataset_id=dataset.dataset_id,
            dataset_version=dataset.dataset_version,
            dataset_checksum_sha256=dataset.checksum_sha256,
            metadata=submission.metadata,
            overall_quality_score=overall_quality,
            public_dev_quality_score=public_dev_quality,
            held_out_quality_score=held_out_quality,
            pass_rate=pass_rate,
            avg_latency_ms=avg_latency,
            p95_latency_ms=p95_latency,
            total_cost_usd=total_cost,
            total_interventions=total_interventions,
            intervention_rate=intervention_rate,
            quality_per_dollar=quality_per_dollar,
            passed=suite_passed,
            category_summaries=category_summaries,
            split_summaries=split_summaries,
            task_results=task_results,
            harness_run_id=harness_run_id,
            evaluated_at=datetime.now(UTC).isoformat(),
        )

    def build_promotion_regression_report(
        self,
        *,
        baseline: EngineeringBenchmarkReport,
        candidate: EngineeringBenchmarkReport,
        thresholds: PromotionThresholds | None = None,
    ) -> ModelPromotionRegressionReport:
        """Compare candidate against baseline and gate model promotion."""
        cfg = thresholds or PromotionThresholds()
        blocking_reasons: list[str] = []
        warnings: list[str] = []

        if (
            baseline.dataset_id != candidate.dataset_id
            or baseline.dataset_version != candidate.dataset_version
            or baseline.dataset_checksum_sha256 != candidate.dataset_checksum_sha256
        ):
            blocking_reasons.append(
                "Dataset mismatch between baseline and candidate: promotion requires identical "
                "dataset_id, dataset_version, and checksum_sha256."
            )

        policy_ok = is_model_policy_compliant(
            candidate.metadata.provider, candidate.metadata.model_id
        )
        if cfg.enforce_model_policy and not policy_ok:
            blocking_reasons.append(
                f"Candidate model '{candidate.metadata.model_id}' "
                f"(provider='{candidate.metadata.provider}') violates ENVIOR model policy "
                f"(allowed remote: {sorted(ALLOWED_REMOTE_MODELS)} or local Ollama)."
            )

        if cfg.require_held_out_coverage and candidate.held_out_quality_score is None:
            blocking_reasons.append(
                "Candidate report missing held_out evaluation split; cannot promote without held-out proof."
            )

        overall_delta = round(
            candidate.overall_quality_score - baseline.overall_quality_score, 4
        )
        held_out_delta: float | None = None
        if (
            baseline.held_out_quality_score is not None
            and candidate.held_out_quality_score is not None
        ):
            held_out_delta = round(
                candidate.held_out_quality_score - baseline.held_out_quality_score, 4
            )

        if candidate.overall_quality_score < cfg.min_overall_quality:
            blocking_reasons.append(
                f"Candidate overall_quality_score {candidate.overall_quality_score:.4f} "
                f"< minimum {cfg.min_overall_quality:.4f}."
            )
        if (
            candidate.held_out_quality_score is not None
            and candidate.held_out_quality_score < cfg.min_held_out_quality
        ):
            blocking_reasons.append(
                f"Candidate held_out_quality_score {candidate.held_out_quality_score:.4f} "
                f"< minimum {cfg.min_held_out_quality:.4f}."
            )
        if overall_delta < -cfg.max_quality_drop:
            blocking_reasons.append(
                f"Overall quality regressed by {overall_delta:.4f} "
                f"(max allowed drop: -{cfg.max_quality_drop:.4f})."
            )
        if held_out_delta is not None and held_out_delta < -cfg.max_held_out_drop:
            blocking_reasons.append(
                f"Held-out quality regressed by {held_out_delta:.4f} "
                f"(max allowed drop: -{cfg.max_held_out_drop:.4f})."
            )

        latency_ratio = (
            round(candidate.avg_latency_ms / baseline.avg_latency_ms, 4)
            if baseline.avg_latency_ms > 0
            else 1.0
        )
        if latency_ratio > cfg.max_latency_increase_ratio:
            blocking_reasons.append(
                f"Average latency increased by {latency_ratio:.2f}x "
                f"(max allowed: {cfg.max_latency_increase_ratio:.2f}x)."
            )

        cost_ratio = (
            round(candidate.total_cost_usd / baseline.total_cost_usd, 4)
            if baseline.total_cost_usd > 0
            else (1.0 if candidate.total_cost_usd == 0 else float("inf"))
        )
        if cost_ratio > cfg.max_cost_increase_ratio:
            blocking_reasons.append(
                f"Total cost increased by {cost_ratio:.2f}x "
                f"(max allowed: {cfg.max_cost_increase_ratio:.2f}x)."
            )

        intervention_delta = round(
            candidate.intervention_rate - baseline.intervention_rate, 4
        )
        if candidate.intervention_rate > cfg.max_intervention_rate:
            blocking_reasons.append(
                f"Candidate human intervention_rate {candidate.intervention_rate:.4f} "
                f"> max allowed {cfg.max_intervention_rate:.4f}."
            )
        if intervention_delta > cfg.max_intervention_increase:
            blocking_reasons.append(
                f"Human intervention_rate increased by +{intervention_delta:.4f} "
                f"(max allowed: +{cfg.max_intervention_increase:.4f})."
            )

        base_cats = {c.category: c.avg_quality_score for c in baseline.category_summaries}
        cand_cats = {c.category: c.avg_quality_score for c in candidate.category_summaries}
        category_deltas: list[CategoryRegressionDelta] = []
        for cat in EngineeringTaskCategory:
            if cat not in base_cats and cat not in cand_cats:
                continue
            b_score = base_cats.get(cat, 0.0)
            c_score = cand_cats.get(cat, 0.0)
            delta = round(c_score - b_score, 4)
            regressed = delta < -cfg.max_category_drop
            category_deltas.append(
                CategoryRegressionDelta(
                    category=cat,
                    baseline_quality=b_score,
                    candidate_quality=c_score,
                    delta_quality=delta,
                    regressed=regressed,
                )
            )
            if regressed:
                blocking_reasons.append(
                    f"Category '{cat.value}' regressed by {delta:.4f} "
                    f"(max allowed drop: -{cfg.max_category_drop:.4f})."
                )

        if (
            candidate.held_out_quality_score is not None
            and candidate.public_dev_quality_score - candidate.held_out_quality_score > 0.15
        ):
            warnings.append(
                "Large gap (>0.15) between public_dev and held_out quality indicates potential overfitting."
            )

        if blocking_reasons:
            verdict = PromotionVerdict.BLOCKED
            approved = False
        elif warnings:
            verdict = PromotionVerdict.NEEDS_REVIEW
            approved = False
        else:
            verdict = PromotionVerdict.APPROVED
            approved = True

        safe_cost_ratio = 9999.0 if math.isinf(cost_ratio) else cost_ratio

        return ModelPromotionRegressionReport(
            gate_id=f"pgate-{uuid.uuid4().hex[:12]}",
            baseline_report_id=baseline.report_id,
            candidate_report_id=candidate.report_id,
            dataset_id=candidate.dataset_id,
            dataset_version=candidate.dataset_version,
            verdict=verdict,
            approved=approved,
            overall_quality_delta=overall_delta,
            held_out_quality_delta=held_out_delta,
            latency_ratio=latency_ratio,
            cost_ratio=safe_cost_ratio,
            intervention_rate_delta=intervention_delta,
            category_deltas=category_deltas,
            blocking_reasons=blocking_reasons,
            warnings=warnings,
            model_policy_compliant=policy_ok,
            evaluated_at=datetime.now(UTC).isoformat(),
        )


class EngineeringTaskBenchmarkRegistry:
    """In-memory registry for versioned datasets, benchmark reports, and promotion gates."""

    def __init__(self, history_store: RunHistoryStore | None = None) -> None:
        self._evaluator = EngineeringTaskBenchmarkEvaluator(history_store=history_store)
        self._datasets: dict[tuple[str, str], VersionedBenchmarkDataset] = {}
        self._reports: dict[str, EngineeringBenchmarkReport] = {}
        self._gates: dict[str, ModelPromotionRegressionReport] = {}

        default_ds = build_versioned_engineering_dataset()
        self.register_dataset(default_ds)

    @property
    def evaluator(self) -> EngineeringTaskBenchmarkEvaluator:
        return self._evaluator

    def register_dataset(self, dataset: VersionedBenchmarkDataset) -> VersionedBenchmarkDataset:
        key = (dataset.dataset_id, dataset.dataset_version)
        self._datasets[key] = dataset
        return dataset

    def list_datasets(self) -> list[dict[str, Any]]:
        return [
            {
                "dataset_id": ds.dataset_id,
                "dataset_version": ds.dataset_version,
                "checksum_sha256": ds.checksum_sha256,
                "total_tasks": len(ds.tasks),
                "public_dev_count": len(ds.public_dev_tasks),
                "held_out_count": len(ds.held_out_tasks),
                "categories": sorted({t.category.value for t in ds.tasks}),
                "created_at": ds.created_at,
            }
            for ds in self._datasets.values()
        ]

    def get_dataset(
        self,
        dataset_id: str,
        dataset_version: str = DEFAULT_DATASET_VERSION,
    ) -> VersionedBenchmarkDataset | None:
        return self._datasets.get((dataset_id, dataset_version))

    def get_dataset_public_view(
        self,
        dataset_id: str,
        dataset_version: str = DEFAULT_DATASET_VERSION,
        *,
        include_held_out: bool = False,
    ) -> dict[str, Any] | None:
        ds = self.get_dataset(dataset_id, dataset_version)
        if ds is None:
            return None
        tasks_payload = []
        for t in ds.tasks:
            if t.split == DatasetSplit.HELD_OUT and not include_held_out:
                tasks_payload.append(
                    {
                        "task_id": t.task_id,
                        "category": t.category.value,
                        "split": t.split.value,
                        "title": t.title,
                        "prompt": "[REDACTED_HELD_OUT_TASK]",
                        "is_hard_negative": t.is_hard_negative,
                    }
                )
            else:
                tasks_payload.append(t.model_dump(mode="json"))
        return {
            "dataset_id": ds.dataset_id,
            "dataset_version": ds.dataset_version,
            "checksum_sha256": ds.checksum_sha256,
            "total_tasks": len(ds.tasks),
            "public_dev_count": len(ds.public_dev_tasks),
            "held_out_count": len(ds.held_out_tasks),
            "held_out_exposed": include_held_out,
            "tasks": tasks_payload,
        }

    def evaluate_and_record(
        self, submission: BenchmarkSuiteSubmission
    ) -> EngineeringBenchmarkReport:
        dataset = self.get_dataset(submission.dataset_id, submission.dataset_version)
        if dataset is None:
            raise KeyError(
                f"Dataset '{submission.dataset_id}' version '{submission.dataset_version}' not found."
            )
        report = self._evaluator.evaluate(dataset=dataset, submission=submission)
        self._reports[report.report_id] = report
        return report

    def get_report(self, report_id: str) -> EngineeringBenchmarkReport | None:
        return self._reports.get(report_id)

    def list_reports(
        self, *, model_id: str | None = None, provider: str | None = None
    ) -> list[EngineeringBenchmarkReport]:
        reports = list(self._reports.values())
        if model_id:
            reports = [r for r in reports if r.metadata.model_id == model_id]
        if provider:
            reports = [r for r in reports if r.metadata.provider == provider]
        return sorted(reports, key=lambda r: r.evaluated_at)

    def run_promotion_gate(
        self,
        *,
        baseline: EngineeringBenchmarkReport,
        candidate: EngineeringBenchmarkReport,
        thresholds: PromotionThresholds | None = None,
    ) -> ModelPromotionRegressionReport:
        gate = self._evaluator.build_promotion_regression_report(
            baseline=baseline,
            candidate=candidate,
            thresholds=thresholds,
        )
        self._gates[gate.gate_id] = gate
        return gate

    def list_gates(self) -> list[ModelPromotionRegressionReport]:
        return sorted(self._gates.values(), key=lambda g: g.evaluated_at)
