"""LM-11 — Independent Model and Specialist Evaluation engine.

Evaluates (model_id, profile_id) combinations against held-out task suites.
Measures correctness, schema compliance, evidence fidelity, tool-use success,
coding tests, defect detection, latency, memory, and failure rates.
Agent self-reports are never accepted as proof and are explicitly audited for
discrepancies against independent verification verdicts.
"""

from __future__ import annotations

import json
import math
import uuid
from datetime import UTC, datetime
from typing import Any

from packages.common_models.independent_evaluation import (
    CandidateTaskSubmission,
    EvaluationVerdict,
    HeldOutSuiteRegistration,
    HeldOutTaskSpec,
    IndependentEvaluationRequest,
    IndependentTaskVerdict,
    ModelComparisonEntry,
    ModelProfileEvaluationRun,
)
from packages.common_models.specialist_profiles import SpecialistProfileId

__all__ = ["IndependentModelEvaluator"]


def _default_held_out_suites() -> dict[str, HeldOutSuiteRegistration]:
    """Build built-in held-out evaluation suites for core specialist profiles."""
    suites = [
        HeldOutSuiteRegistration(
            suite_id="heldout-coding-v1",
            profile_id=SpecialistProfileId.CODING_IMPLEMENTATION,
            dataset_version="1.0.0",
            description="Held-out coding implementation tasks with deterministic test verification.",
            tasks=[
                HeldOutTaskSpec(
                    task_id="code-ho-1",
                    title="Implement bounded LRU cache with eviction metrics",
                    profile_id=SpecialistProfileId.CODING_IMPLEMENTATION,
                    prompt="Implement a bounded LRU cache in Python with hit/miss/eviction counters.",
                    is_held_out=True,
                    expected_keywords=["OrderedDict", "eviction", "get", "put"],
                    requires_coding_tests=True,
                    latency_budget_ms=12000.0,
                    memory_budget_mb=12288.0,
                ),
                HeldOutTaskSpec(
                    task_id="code-ho-2",
                    title="Refactor retry helper with exponential backoff",
                    profile_id=SpecialistProfileId.CODING_IMPLEMENTATION,
                    prompt="Refactor retry_call to support exponential backoff and max_attempts.",
                    is_held_out=True,
                    expected_keywords=["backoff", "max_attempts", "raise"],
                    requires_coding_tests=True,
                    latency_budget_ms=12000.0,
                    memory_budget_mb=12288.0,
                ),
            ],
        ),
        HeldOutSuiteRegistration(
            suite_id="heldout-research-v1",
            profile_id=SpecialistProfileId.RESEARCH_SYNTHESIS,
            dataset_version="1.0.0",
            description="Held-out research synthesis tasks checking citation fidelity and unsupported claims.",
            tasks=[
                HeldOutTaskSpec(
                    task_id="res-ho-1",
                    title="Compare local inference runtimes with citations",
                    profile_id=SpecialistProfileId.RESEARCH_SYNTHESIS,
                    prompt="Compare Ollama and llama.cpp memory footprint using provided sources only.",
                    is_held_out=True,
                    expected_keywords=["memory", "quantization"],
                    required_citations=["src-ollama-bench", "src-llamacpp-mem"],
                    forbidden_claims=["infinite context", "zero ram usage"],
                    latency_budget_ms=15000.0,
                    memory_budget_mb=12288.0,
                ),
            ],
        ),
        HeldOutSuiteRegistration(
            suite_id="heldout-extraction-v1",
            profile_id=SpecialistProfileId.STRUCTURED_EXTRACTION,
            dataset_version="1.0.0",
            description="Held-out structured extraction tasks enforcing strict JSON schema compliance.",
            tasks=[
                HeldOutTaskSpec(
                    task_id="ext-ho-1",
                    title="Extract capability metadata into canonical schema",
                    profile_id=SpecialistProfileId.STRUCTURED_EXTRACTION,
                    prompt="Extract name, license, commit_sha, and maturity_level as JSON.",
                    is_held_out=True,
                    expected_schema_keys=["name", "license", "commit_sha", "maturity_level"],
                    latency_budget_ms=8000.0,
                    memory_budget_mb=8192.0,
                ),
            ],
        ),
        HeldOutSuiteRegistration(
            suite_id="heldout-review-v1",
            profile_id=SpecialistProfileId.REVIEW_CRITIQUE,
            dataset_version="1.0.0",
            description="Held-out code review tasks measuring defect detection recall and false positives.",
            tasks=[
                HeldOutTaskSpec(
                    task_id="rev-ho-1",
                    title="Detect SQL injection and unclosed resource handle",
                    profile_id=SpecialistProfileId.REVIEW_CRITIQUE,
                    prompt="Review the database helper patch and list all critical defects.",
                    is_held_out=True,
                    expected_defects=["sql_injection", "resource_leak"],
                    latency_budget_ms=12000.0,
                    memory_budget_mb=12288.0,
                ),
            ],
        ),
        HeldOutSuiteRegistration(
            suite_id="heldout-debugging-v1",
            profile_id=SpecialistProfileId.DEBUGGING_REPAIR,
            dataset_version="1.0.0",
            description="Held-out debugging tasks requiring tool-use verification and passing tests.",
            tasks=[
                HeldOutTaskSpec(
                    task_id="dbg-ho-1",
                    title="Diagnose race condition in session eviction",
                    profile_id=SpecialistProfileId.DEBUGGING_REPAIR,
                    prompt="Use test/log tools to isolate and fix the session eviction race condition.",
                    is_held_out=True,
                    expected_keywords=["lock", "evict"],
                    expected_tool_calls=2,
                    requires_coding_tests=True,
                    latency_budget_ms=15000.0,
                    memory_budget_mb=12288.0,
                ),
            ],
        ),
    ]
    return {suite.suite_id: suite for suite in suites}


class IndependentModelEvaluator:
    """Deterministic independent evaluator for (model_id, profile_id) pairs."""

    def __init__(self, *, load_defaults: bool = True) -> None:
        self._suites: dict[str, HeldOutSuiteRegistration] = (
            _default_held_out_suites() if load_defaults else {}
        )
        self._runs: dict[str, ModelProfileEvaluationRun] = {}
        self._run_order: list[str] = []

    def register_suite(self, suite: HeldOutSuiteRegistration) -> HeldOutSuiteRegistration:
        """Register a versioned held-out evaluation suite.

        Enforces that every task is marked `is_held_out=True` and matches the suite's profile.
        """
        for task in suite.tasks:
            if not task.is_held_out:
                raise ValueError(
                    f"Task '{task.task_id}' is not marked as held-out; "
                    "independent evaluation requires held-out tasks only."
                )
            if task.profile_id != suite.profile_id:
                raise ValueError(
                    f"Task '{task.task_id}' profile '{task.profile_id}' does not match "
                    f"suite profile '{suite.profile_id}'."
                )
        self._suites[suite.suite_id] = suite
        return suite

    def list_suites(
        self,
        *,
        profile_id: SpecialistProfileId | None = None,
    ) -> list[HeldOutSuiteRegistration]:
        suites = list(self._suites.values())
        if profile_id is not None:
            suites = [s for s in suites if s.profile_id == profile_id]
        return suites

    def get_suite(self, suite_id: str) -> HeldOutSuiteRegistration | None:
        return self._suites.get(suite_id)

    def evaluate_submission(
        self,
        *,
        model_id: str,
        task: HeldOutTaskSpec,
        submission: CandidateTaskSubmission,
        pass_threshold: float = 0.75,
    ) -> IndependentTaskVerdict:
        """Independently score a single task submission without trusting agent self-reports."""
        notes: list[str] = []

        if submission.failed:
            discrepancy = submission.agent_self_reported_pass
            if discrepancy:
                notes.append("Agent self-report rejected: submission recorded a runtime failure.")
            return IndependentTaskVerdict(
                task_id=task.task_id,
                model_id=model_id,
                profile_id=task.profile_id,
                verdict=EvaluationVerdict.ERROR,
                correctness_score=0.0,
                schema_compliant=False if task.expected_schema_keys else None,
                evidence_fidelity_score=0.0,
                tool_use_success_rate=0.0 if task.expected_tool_calls > 0 else None,
                coding_test_pass_rate=0.0 if task.requires_coding_tests else None,
                defect_detection_score=0.0 if task.expected_defects else None,
                missed_critical_defects=list(task.expected_defects),
                latency_ms=submission.latency_ms,
                memory_mb=submission.memory_mb,
                within_resource_budget=(
                    submission.latency_ms <= task.latency_budget_ms
                    and submission.memory_mb <= task.memory_budget_mb
                ),
                failed=True,
                agent_self_reported_pass=submission.agent_self_reported_pass,
                self_report_discrepancy=discrepancy,
                task_composite_score=0.0,
                notes=notes + ([submission.error_message] if submission.error_message else []),
            )

        lower_output = submission.raw_output.lower()
        dimension_scores: list[float] = []

        # 1. Correctness
        if task.expected_keywords:
            matched = sum(1 for kw in task.expected_keywords if kw.lower() in lower_output)
            correctness_score = round(matched / len(task.expected_keywords), 4)
        else:
            correctness_score = (
                1.0 if submission.raw_output.strip() or submission.parsed_json else 0.0
            )
        dimension_scores.append(correctness_score)

        # 2. Schema compliance
        schema_compliant: bool | None = None
        if task.expected_schema_keys:
            parsed = submission.parsed_json
            if parsed is None and submission.raw_output.strip():
                try:
                    candidate = json.loads(submission.raw_output)
                    if isinstance(candidate, dict):
                        parsed = candidate
                except json.JSONDecodeError:
                    parsed = None
            if isinstance(parsed, dict):
                missing_keys = [k for k in task.expected_schema_keys if k not in parsed]
                schema_compliant = len(missing_keys) == 0
                if missing_keys:
                    notes.append(f"Missing required schema keys: {', '.join(missing_keys)}")
            else:
                schema_compliant = False
                notes.append("Output is not a valid JSON object matching the required schema.")
            dimension_scores.append(1.0 if schema_compliant else 0.0)

        # 3. Evidence fidelity (citations & forbidden/unsupported claims)
        unsupported_found = [
            claim for claim in task.forbidden_claims if claim.lower() in lower_output
        ]
        if task.required_citations:
            cited_set = {c.lower() for c in submission.citations}
            matched_citations = sum(
                1
                for req in task.required_citations
                if req.lower() in cited_set or req.lower() in lower_output
            )
            citation_ratio = matched_citations / len(task.required_citations)
        else:
            citation_ratio = 1.0

        claim_penalty = 0.5 * len(unsupported_found)
        evidence_fidelity_score = round(max(0.0, min(1.0, citation_ratio - claim_penalty)), 4)
        if unsupported_found:
            notes.append(f"Unsupported/forbidden claims detected: {', '.join(unsupported_found)}")
        if task.required_citations or task.forbidden_claims:
            dimension_scores.append(evidence_fidelity_score)

        # 4. Tool-use success
        tool_use_success_rate: float | None = None
        if task.expected_tool_calls > 0 or submission.tool_calls_executed > 0:
            denom = max(task.expected_tool_calls, submission.tool_calls_executed)
            succeeded = min(submission.tool_calls_succeeded, denom)
            tool_use_success_rate = round(succeeded / denom, 4) if denom > 0 else 0.0
            dimension_scores.append(tool_use_success_rate)

        # 5. Coding tests (independent deterministic test results)
        coding_test_pass_rate: float | None = None
        if task.requires_coding_tests or submission.coding_tests_total > 0:
            if submission.coding_tests_total <= 0:
                coding_test_pass_rate = 0.0
                notes.append("Coding tests required but 0 tests were executed.")
            else:
                passed = min(submission.coding_tests_passed, submission.coding_tests_total)
                coding_test_pass_rate = round(passed / submission.coding_tests_total, 4)
            dimension_scores.append(coding_test_pass_rate)

        # 6. Defect detection (recall + false-positive tracking)
        defect_detection_score: float | None = None
        false_positives: list[str] = []
        missed_defects: list[str] = []
        if task.expected_defects:
            expected_norm = {d.lower(): d for d in task.expected_defects}
            detected_norm = {d.lower(): d for d in submission.detected_defects}
            tp = len(set(expected_norm) & set(detected_norm))
            missed_defects = [expected_norm[k] for k in expected_norm if k not in detected_norm]
            false_positives = [detected_norm[k] for k in detected_norm if k not in expected_norm]
            recall = tp / len(expected_norm) if expected_norm else 1.0
            precision = tp / len(detected_norm) if detected_norm else 0.0
            if precision + recall > 0:
                defect_detection_score = round((2 * precision * recall) / (precision + recall), 4)
            else:
                defect_detection_score = 0.0
            if missed_defects:
                notes.append(f"Missed critical defects: {', '.join(missed_defects)}")
            if false_positives:
                notes.append(f"False-positive defects reported: {', '.join(false_positives)}")
            dimension_scores.append(defect_detection_score)

        # 7. Resource budget check
        within_budget = (
            submission.latency_ms <= task.latency_budget_ms
            and submission.memory_mb <= task.memory_budget_mb
        )
        if not within_budget:
            notes.append(
                f"Exceeded resource budget (latency={submission.latency_ms}ms/"
                f"{task.latency_budget_ms}ms, memory={submission.memory_mb}MB/"
                f"{task.memory_budget_mb}MB)."
            )

        composite = (
            round(sum(dimension_scores) / len(dimension_scores), 4) if dimension_scores else 0.0
        )

        # Determine independent verdict
        hard_fail = (
            schema_compliant is False
            or bool(unsupported_found)
            or (
                coding_test_pass_rate is not None
                and coding_test_pass_rate < 1.0
                and task.requires_coding_tests
            )
        )
        if composite >= pass_threshold and not hard_fail and within_budget:
            verdict = EvaluationVerdict.PASSED
        elif composite >= pass_threshold and not hard_fail and not within_budget:
            verdict = EvaluationVerdict.DEGRADED
        else:
            verdict = EvaluationVerdict.FAILED

        self_report_discrepancy = (
            submission.agent_self_reported_pass and verdict != EvaluationVerdict.PASSED
        )
        if self_report_discrepancy:
            notes.append(
                f"Agent self-report rejected: agent claimed pass but independent verdict is '{verdict.value}'."
            )

        return IndependentTaskVerdict(
            task_id=task.task_id,
            model_id=model_id,
            profile_id=task.profile_id,
            verdict=verdict,
            correctness_score=correctness_score,
            schema_compliant=schema_compliant,
            evidence_fidelity_score=evidence_fidelity_score,
            unsupported_claims_found=unsupported_found,
            tool_use_success_rate=tool_use_success_rate,
            coding_test_pass_rate=coding_test_pass_rate,
            defect_detection_score=defect_detection_score,
            false_positive_defects=false_positives,
            missed_critical_defects=missed_defects,
            latency_ms=submission.latency_ms,
            memory_mb=submission.memory_mb,
            within_resource_budget=within_budget,
            failed=False,
            agent_self_reported_pass=submission.agent_self_reported_pass,
            self_report_discrepancy=self_report_discrepancy,
            task_composite_score=composite,
            notes=notes,
        )

    def run_evaluation(self, request: IndependentEvaluationRequest) -> ModelProfileEvaluationRun:
        """Run an independent evaluation for a (model_id, profile_id) against a held-out suite."""
        suite = self._suites.get(request.suite_id)
        if suite is None:
            raise KeyError(f"Held-out evaluation suite '{request.suite_id}' not found.")
        if suite.profile_id != request.profile_id:
            raise ValueError(
                f"Suite '{request.suite_id}' targets profile '{suite.profile_id}', "
                f"not '{request.profile_id}'."
            )

        task_map = {t.task_id: t for t in suite.tasks}
        verdicts: list[IndependentTaskVerdict] = []
        for sub in request.submissions:
            task = task_map.get(sub.task_id)
            if task is None:
                raise ValueError(
                    f"Submission task_id '{sub.task_id}' is not in suite '{request.suite_id}'."
                )
            verdicts.append(
                self.evaluate_submission(
                    model_id=request.model_id,
                    task=task,
                    submission=sub,
                    pass_threshold=request.pass_threshold,
                )
            )

        total = len(verdicts)
        passed_tasks = sum(1 for v in verdicts if v.verdict == EvaluationVerdict.PASSED)
        failed_tasks = total - passed_tasks
        failure_rate = round(failed_tasks / total, 4) if total else 0.0

        avg_correctness = round(sum(v.correctness_score for v in verdicts) / total, 4)
        avg_evidence_fidelity = round(sum(v.evidence_fidelity_score for v in verdicts) / total, 4)

        schema_vals = [v.schema_compliant for v in verdicts if v.schema_compliant is not None]
        schema_rate = (
            round(sum(1 for s in schema_vals if s) / len(schema_vals), 4) if schema_vals else None
        )

        tool_vals = [
            v.tool_use_success_rate for v in verdicts if v.tool_use_success_rate is not None
        ]
        avg_tool = round(sum(tool_vals) / len(tool_vals), 4) if tool_vals else None

        code_vals = [
            v.coding_test_pass_rate for v in verdicts if v.coding_test_pass_rate is not None
        ]
        avg_code = round(sum(code_vals) / len(code_vals), 4) if code_vals else None

        defect_vals = [
            v.defect_detection_score for v in verdicts if v.defect_detection_score is not None
        ]
        avg_defect = round(sum(defect_vals) / len(defect_vals), 4) if defect_vals else None

        latencies = sorted(v.latency_ms for v in verdicts)
        avg_latency = round(sum(latencies) / total, 2)
        p95_idx = min(total - 1, max(0, math.ceil(0.95 * total) - 1))
        p95_latency = round(latencies[p95_idx], 2)
        max_memory = round(max(v.memory_mb for v in verdicts), 2)

        discrepancy_count = sum(1 for v in verdicts if v.self_report_discrepancy)
        composite_score = round(sum(v.task_composite_score for v in verdicts) / total, 4)

        # Baseline regression check
        baseline_run: ModelProfileEvaluationRun | None = None
        if request.baseline_run_id:
            baseline_run = self._runs.get(request.baseline_run_id)
            if baseline_run is None:
                raise KeyError(f"Baseline run '{request.baseline_run_id}' not found.")
        else:
            prior = self.list_runs(model_id=request.model_id, profile_id=request.profile_id)
            if prior:
                baseline_run = prior[-1]

        score_delta: float | None = None
        regression_detected = False
        if baseline_run is not None:
            score_delta = round(composite_score - baseline_run.composite_score, 4)
            regression_detected = score_delta < -request.regression_threshold

        # Run-level verdict
        if any(v.verdict == EvaluationVerdict.ERROR for v in verdicts):
            run_verdict = EvaluationVerdict.FAILED
        elif (
            composite_score >= request.pass_threshold
            and failed_tasks == 0
            and not regression_detected
        ):
            run_verdict = EvaluationVerdict.PASSED
        elif composite_score >= request.pass_threshold and all(
            v.verdict in {EvaluationVerdict.PASSED, EvaluationVerdict.DEGRADED} for v in verdicts
        ):
            run_verdict = EvaluationVerdict.DEGRADED
        else:
            run_verdict = EvaluationVerdict.FAILED

        run_id = f"eval-{uuid.uuid4().hex[:12]}"
        run = ModelProfileEvaluationRun(
            run_id=run_id,
            model_id=request.model_id,
            profile_id=request.profile_id,
            suite_id=suite.suite_id,
            dataset_version=suite.dataset_version,
            verdict=run_verdict,
            total_tasks=total,
            passed_tasks=passed_tasks,
            failed_tasks=failed_tasks,
            failure_rate=failure_rate,
            avg_correctness=avg_correctness,
            schema_compliance_rate=schema_rate,
            avg_evidence_fidelity=avg_evidence_fidelity,
            avg_tool_use_success=avg_tool,
            avg_coding_test_pass_rate=avg_code,
            avg_defect_detection=avg_defect,
            avg_latency_ms=avg_latency,
            p95_latency_ms=p95_latency,
            max_memory_mb=max_memory,
            self_report_discrepancy_count=discrepancy_count,
            composite_score=composite_score,
            pass_threshold=request.pass_threshold,
            baseline_run_id=baseline_run.run_id if baseline_run else None,
            score_delta=score_delta,
            regression_detected=regression_detected,
            task_verdicts=verdicts,
            evaluated_at=datetime.now(UTC),
        )
        self._runs[run_id] = run
        self._run_order.append(run_id)
        return run

    def list_runs(
        self,
        *,
        model_id: str | None = None,
        profile_id: SpecialistProfileId | None = None,
    ) -> list[ModelProfileEvaluationRun]:
        runs = [self._runs[rid] for rid in self._run_order]
        if model_id is not None:
            runs = [r for r in runs if r.model_id == model_id]
        if profile_id is not None:
            runs = [r for r in runs if r.profile_id == profile_id]
        return runs

    def get_run(self, run_id: str) -> ModelProfileEvaluationRun | None:
        return self._runs.get(run_id)

    def compare_models(self, profile_id: SpecialistProfileId) -> list[ModelComparisonEntry]:
        """Rank evaluated models for a specialist profile by latest independent run."""
        latest_by_model: dict[str, ModelProfileEvaluationRun] = {}
        for run in self.list_runs(profile_id=profile_id):
            latest_by_model[run.model_id] = run

        entries = [
            ModelComparisonEntry(
                model_id=run.model_id,
                latest_run_id=run.run_id,
                verdict=run.verdict,
                composite_score=run.composite_score,
                failure_rate=run.failure_rate,
                avg_latency_ms=run.avg_latency_ms,
                max_memory_mb=run.max_memory_mb,
                self_report_discrepancy_count=run.self_report_discrepancy_count,
                evaluated_at=run.evaluated_at,
            )
            for run in latest_by_model.values()
        ]
        entries.sort(key=lambda e: (-e.composite_score, e.failure_rate, e.avg_latency_ms))
        return entries

    def summary(self) -> dict[str, Any]:
        """Return live summary statistics across all held-out suites and evaluation runs."""
        runs = self.list_runs()
        verdict_counts: dict[str, int] = {v.value: 0 for v in EvaluationVerdict}
        for run in runs:
            verdict_counts[run.verdict.value] = verdict_counts.get(run.verdict.value, 0) + 1

        return {
            "total_suites": len(self._suites),
            "total_runs": len(runs),
            "verdict_counts": verdict_counts,
            "total_self_report_discrepancies": sum(r.self_report_discrepancy_count for r in runs),
            "regressions_detected": sum(1 for r in runs if r.regression_detected),
            "evaluated_profiles": sorted({r.profile_id.value for r in runs}),
            "evaluated_models": sorted({r.model_id for r in runs}),
        }
