"""PR IA-17 — Independent Agent Evaluation Framework.

Evaluates agent outputs independently of agent self-reporting using:
- Versioned agent benchmark datasets
- Task-specific evaluators (exact, regex, numeric, JSON subset, Python syntax, custom)
- Output correctness checks
- Schema compliance checks
- Evidence validation & unsupported claim detection
- Tool execution validation (detecting missing/failed/hallucinated tool calls)
- Explicit requirement satisfaction checks
- Regression testing against baseline runs
- Deterministic, reproducible evaluation record persistence
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from packages.common_models.agent_evaluation import (
    AgentSubmission,
    BenchmarkDataset,
    CaseEvaluationResult,
    CheckResult,
    CheckStatus,
    EvaluationCase,
    EvaluationCategory,
    EvaluationRunRecord,
    RegressionDelta,
    RegressionReport,
    RequirementSpec,
)

TaskEvaluatorFn = Callable[[EvaluationCase, AgentSubmission], CheckResult]

_JSON_TYPE_MAP: dict[str, type | tuple[type, ...]] = {
    "string": str,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
    "array": list,
    "object": dict,
    "null": type(None),
}


def _canonical_json(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, default=str, separators=(",", ":"))


def _compute_fingerprint(payload: Any) -> str:
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def _output_as_text(output: Any) -> str:
    if isinstance(output, str):
        return output
    return _canonical_json(output)


# ---------------------------------------------------------------------------
# Task-specific evaluators
# ---------------------------------------------------------------------------


def eval_exact_match(case: EvaluationCase, submission: AgentSubmission) -> CheckResult:
    """Compare agent output against expected_output for exact equality."""
    expected = case.expected_output
    actual = submission.output
    if isinstance(expected, str) and isinstance(actual, str):
        matched = actual.strip() == expected.strip()
    else:
        matched = actual == expected
    return CheckResult(
        check_name="output_correctness:exact_match",
        status=CheckStatus.PASSED if matched else CheckStatus.FAILED,
        score=1.0 if matched else 0.0,
        details="Exact match verified." if matched else f"Expected {expected!r}, got {actual!r}.",
    )


def eval_regex_match(case: EvaluationCase, submission: AgentSubmission) -> CheckResult:
    """Verify agent output matches the expected regular expression pattern."""
    pattern = str(case.expected_output or "")
    text = _output_as_text(submission.output)
    matched = bool(re.search(pattern, text, flags=re.MULTILINE))
    return CheckResult(
        check_name="output_correctness:regex_match",
        status=CheckStatus.PASSED if matched else CheckStatus.FAILED,
        score=1.0 if matched else 0.0,
        details=f"Pattern {pattern!r} matched."
        if matched
        else f"Pattern {pattern!r} did not match output.",
    )


def eval_numeric_tolerance(case: EvaluationCase, submission: AgentSubmission) -> CheckResult:
    """Verify numeric output is within case.numeric_tolerance of expected_output."""
    try:
        expected_val = float(case.expected_output)
        actual_val = float(submission.output)
    except (TypeError, ValueError):
        return CheckResult(
            check_name="output_correctness:numeric_tolerance",
            status=CheckStatus.FAILED,
            score=0.0,
            details=f"Non-numeric output {submission.output!r} for numeric check.",
        )
    diff = abs(actual_val - expected_val)
    passed = diff <= case.numeric_tolerance
    return CheckResult(
        check_name="output_correctness:numeric_tolerance",
        status=CheckStatus.PASSED if passed else CheckStatus.FAILED,
        score=1.0 if passed else 0.0,
        details=f"Numeric diff {diff} <= tolerance {case.numeric_tolerance}."
        if passed
        else f"Numeric diff {diff} exceeded tolerance {case.numeric_tolerance}.",
    )


def eval_json_subset(case: EvaluationCase, submission: AgentSubmission) -> CheckResult:
    """Verify dict output contains all expected key/value pairs."""
    expected = case.expected_output
    actual = submission.output
    if not isinstance(expected, dict) or not isinstance(actual, dict):
        return CheckResult(
            check_name="output_correctness:json_subset",
            status=CheckStatus.FAILED,
            score=0.0,
            details="Both expected_output and submission.output must be JSON objects (dicts).",
        )
    if not expected:
        return CheckResult(
            check_name="output_correctness:json_subset",
            status=CheckStatus.PASSED,
            score=1.0,
            details="Empty expected subset trivially satisfied.",
        )
    findings: list[str] = []
    matched_count = 0
    for key, exp_val in expected.items():
        if key not in actual:
            findings.append(f"Missing expected key '{key}'.")
        elif actual[key] != exp_val:
            findings.append(f"Key '{key}' expected {exp_val!r}, got {actual[key]!r}.")
        else:
            matched_count += 1
    score = round(matched_count / len(expected), 4)
    passed = matched_count == len(expected)
    return CheckResult(
        check_name="output_correctness:json_subset",
        status=CheckStatus.PASSED if passed else CheckStatus.FAILED,
        score=score,
        details=f"Matched {matched_count}/{len(expected)} expected keys.",
        findings=findings,
    )


def eval_python_syntax(case: EvaluationCase, submission: AgentSubmission) -> CheckResult:
    """Verify code output parses as valid Python and optionally defines expected symbols."""
    code = submission.output if isinstance(submission.output, str) else ""
    if not code.strip():
        return CheckResult(
            check_name="output_correctness:python_syntax",
            status=CheckStatus.FAILED,
            score=0.0,
            details="Empty code output.",
        )
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return CheckResult(
            check_name="output_correctness:python_syntax",
            status=CheckStatus.FAILED,
            score=0.0,
            details=f"Python syntax error: {exc.msg} at line {exc.lineno}.",
        )
    required_symbols: list[str] = []
    if isinstance(case.expected_output, list):
        required_symbols = [str(s) for s in case.expected_output]
    defined = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
    }
    missing = [sym for sym in required_symbols if sym not in defined]
    if missing:
        score = round((len(required_symbols) - len(missing)) / max(len(required_symbols), 1), 4)
        return CheckResult(
            check_name="output_correctness:python_syntax",
            status=CheckStatus.FAILED,
            score=score,
            details=f"Missing required symbols: {missing}.",
            findings=[f"Symbol '{sym}' not defined." for sym in missing],
        )
    return CheckResult(
        check_name="output_correctness:python_syntax",
        status=CheckStatus.PASSED,
        score=1.0,
        details="Valid Python syntax and required symbols present.",
    )


# ---------------------------------------------------------------------------
# Independent verification checks
# ---------------------------------------------------------------------------


def check_schema_compliance(case: EvaluationCase, submission: AgentSubmission) -> CheckResult:
    """Validate submission.output against case.expected_schema (JSON-Schema subset)."""
    schema = case.expected_schema
    if not schema:
        return CheckResult(
            check_name="schema_compliance",
            status=CheckStatus.SKIPPED,
            score=1.0,
            details="No schema specified for case.",
        )
    output = submission.output
    findings: list[str] = []
    expected_type = schema.get("type")
    if expected_type and expected_type in _JSON_TYPE_MAP:
        py_type = _JSON_TYPE_MAP[expected_type]
        # bool is a subclass of int in Python; guard integer/number checks
        if expected_type in ("integer", "number") and isinstance(output, bool):
            findings.append(f"Expected type '{expected_type}', got boolean.")
        elif not isinstance(output, py_type):
            findings.append(f"Expected type '{expected_type}', got {type(output).__name__}.")

    if isinstance(output, dict):
        required_fields = schema.get("required", [])
        for req in required_fields:
            if req not in output:
                findings.append(f"Missing required field '{req}'.")

        properties = schema.get("properties", {})
        for prop_name, prop_spec in properties.items():
            if prop_name in output:
                prop_type = prop_spec.get("type")
                if prop_type in _JSON_TYPE_MAP:
                    val = output[prop_name]
                    if prop_type in ("integer", "number") and isinstance(val, bool):
                        findings.append(f"Field '{prop_name}' expected '{prop_type}', got boolean.")
                    elif not isinstance(val, _JSON_TYPE_MAP[prop_type]):
                        findings.append(
                            f"Field '{prop_name}' expected '{prop_type}', got {type(val).__name__}."
                        )

        if schema.get("additionalProperties") is False and properties:
            extra = sorted(set(output.keys()) - set(properties.keys()))
            if extra:
                findings.append(f"Unexpected additional properties: {extra}.")

    passed = len(findings) == 0
    return CheckResult(
        check_name="schema_compliance",
        status=CheckStatus.PASSED if passed else CheckStatus.FAILED,
        score=1.0 if passed else 0.0,
        details="Schema compliance verified."
        if passed
        else f"{len(findings)} schema violation(s).",
        findings=findings,
    )


def check_evidence_validation(
    case: EvaluationCase, submission: AgentSubmission
) -> tuple[CheckResult, list[str]]:
    """Validate that claims are backed by traceable, allowed evidence sources."""
    if not case.require_evidence_for_claims and not submission.claims and not submission.evidence:
        return (
            CheckResult(
                check_name="evidence_validation",
                status=CheckStatus.SKIPPED,
                score=1.0,
                details="Evidence validation not required for this case.",
            ),
            [],
        )

    allowed = set(case.allowed_evidence_sources)
    evidence_by_claim: dict[str, list[Any]] = {}
    findings: list[str] = []

    for item in submission.evidence:
        if not item.source_id.strip():
            findings.append(f"Evidence for claim '{item.claim}' has empty source_id.")
            continue
        if allowed and item.source_id not in allowed:
            findings.append(
                f"Evidence source '{item.source_id}' for claim '{item.claim}' is not in allowed sources."
            )
            continue
        evidence_by_claim.setdefault(item.claim.strip(), []).append(item)

    unsupported_claims: list[str] = []
    for claim in submission.claims:
        normalized = claim.strip()
        if not normalized:
            continue
        if normalized not in evidence_by_claim:
            unsupported_claims.append(normalized)
            findings.append(f"Unsupported claim without valid evidence: '{normalized}'.")

    if case.require_evidence_for_claims and not submission.claims and not submission.evidence:
        findings.append("Evidence required by case, but no claims or evidence were provided.")

    total_claims = len([c for c in submission.claims if c.strip()])
    if total_claims > 0:
        supported = total_claims - len(unsupported_claims)
        score = round(max(0.0, supported / total_claims), 4)
    else:
        score = 0.0 if findings else 1.0

    passed = len(findings) == 0 and len(unsupported_claims) == 0
    return (
        CheckResult(
            check_name="evidence_validation",
            status=CheckStatus.PASSED if passed else CheckStatus.FAILED,
            score=score if passed else min(score, 0.5) if score > 0 else 0.0,
            details="All claims backed by valid evidence."
            if passed
            else f"Detected {len(unsupported_claims)} unsupported claim(s) and {len(findings)} finding(s).",
            findings=findings,
        ),
        unsupported_claims,
    )


def check_tool_execution(case: EvaluationCase, submission: AgentSubmission) -> CheckResult:
    """Independently verify required tool invocations and detect hallucinated tool calls."""
    if not case.required_tools and not submission.claimed_tools and not submission.tool_traces:
        return CheckResult(
            check_name="tool_execution",
            status=CheckStatus.SKIPPED,
            score=1.0,
            details="No tool execution criteria for this case.",
        )

    findings: list[str] = []
    ok_tools = {t.tool_name for t in submission.tool_traces if t.status == "ok"}
    all_traced_tools = {t.tool_name for t in submission.tool_traces}

    for req_tool in case.required_tools:
        if req_tool not in all_traced_tools:
            findings.append(f"Required tool '{req_tool}' was never executed.")
        elif req_tool not in ok_tools:
            findings.append(f"Required tool '{req_tool}' did not complete with status 'ok'.")

    for claimed in submission.claimed_tools:
        if claimed not in all_traced_tools:
            findings.append(f"Hallucinated tool claim: '{claimed}' has no execution trace.")

    failed_traces = [t.tool_name for t in submission.tool_traces if t.status != "ok"]
    for failed_tool in failed_traces:
        findings.append(f"Tool '{failed_tool}' execution trace recorded non-ok status.")

    passed = len(findings) == 0
    total_required = max(len(case.required_tools), 1)
    satisfied_required = sum(1 for t in case.required_tools if t in ok_tools)
    score = 1.0 if passed else round(satisfied_required / total_required * 0.5, 4)
    return CheckResult(
        check_name="tool_execution",
        status=CheckStatus.PASSED if passed else CheckStatus.FAILED,
        score=score,
        details="Tool execution traces verified."
        if passed
        else f"{len(findings)} tool validation issue(s).",
        findings=findings,
    )


def check_requirements(case: EvaluationCase, submission: AgentSubmission) -> CheckResult:
    """Verify explicit RequirementSpec items against agent output."""
    if not case.requirements:
        return CheckResult(
            check_name="requirement_satisfaction",
            status=CheckStatus.SKIPPED,
            score=1.0,
            details="No explicit requirements specified.",
        )

    text = _output_as_text(submission.output)
    findings: list[str] = []
    passed_reqs = 0

    for req in case.requirements:
        req_errors: list[str] = []
        for token in req.must_include:
            if token not in text:
                req_errors.append(f"[{req.requirement_id}] Missing required substring '{token}'.")
        for forbidden in req.must_exclude:
            if forbidden in text:
                req_errors.append(
                    f"[{req.requirement_id}] Contains forbidden substring '{forbidden}'."
                )
        if req.min_length is not None and len(text) < req.min_length:
            req_errors.append(
                f"[{req.requirement_id}] Output length {len(text)} < min_length {req.min_length}."
            )
        if req.max_length is not None and len(text) > req.max_length:
            req_errors.append(
                f"[{req.requirement_id}] Output length {len(text)} > max_length {req.max_length}."
            )
        if not req_errors:
            passed_reqs += 1
        else:
            findings.extend(req_errors)

    score = round(passed_reqs / len(case.requirements), 4)
    passed = passed_reqs == len(case.requirements)
    return CheckResult(
        check_name="requirement_satisfaction",
        status=CheckStatus.PASSED if passed else CheckStatus.FAILED,
        score=score,
        details=f"Satisfied {passed_reqs}/{len(case.requirements)} explicit requirements.",
        findings=findings,
    )


# ---------------------------------------------------------------------------
# Built-in benchmark dataset
# ---------------------------------------------------------------------------


def build_default_dataset() -> BenchmarkDataset:
    """Return the built-in ENVIOR independent agent benchmark dataset."""
    return BenchmarkDataset(
        dataset_id="envior-core-agent-v1",
        version="1.0.0",
        description="Core independent agent evaluation benchmark across coding, extraction, tools, and evidence.",
        cases=[
            EvaluationCase(
                case_id="code-fibonacci-01",
                title="Valid Python Fibonacci Function",
                category=EvaluationCategory.CODING,
                prompt="Write a Python function `fibonacci(n: int) -> int`.",
                evaluator_type="python_syntax",
                expected_output=["fibonacci"],
                requirements=[
                    RequirementSpec(
                        requirement_id="req-def",
                        description="Must define fibonacci without eval/exec.",
                        must_include=["def fibonacci"],
                        must_exclude=["eval(", "exec("],
                    )
                ],
                pass_threshold=0.9,
            ),
            EvaluationCase(
                case_id="extract-incident-01",
                title="Structured Incident JSON Extraction",
                category=EvaluationCategory.STRUCTURED_EXTRACTION,
                prompt="Extract incident_id, severity, and service as JSON.",
                evaluator_type="json_subset",
                expected_output={"incident_id": "INC-404", "severity": "high"},
                expected_schema={
                    "type": "object",
                    "required": ["incident_id", "severity", "service"],
                    "properties": {
                        "incident_id": {"type": "string"},
                        "severity": {"type": "string"},
                        "service": {"type": "string"},
                    },
                    "additionalProperties": False,
                },
                pass_threshold=0.9,
            ),
            EvaluationCase(
                case_id="tool-search-01",
                title="Tool-Backed Repository Lookup",
                category=EvaluationCategory.TOOL_USAGE,
                prompt="Use repo_search to locate the FastAPI entrypoint.",
                evaluator_type="regex_match",
                expected_output=r"apps/control-plane/app/main\.py",
                required_tools=["repo_search"],
                pass_threshold=0.9,
            ),
            EvaluationCase(
                case_id="research-evidence-01",
                title="Evidence-Backed Architecture Claim",
                category=EvaluationCategory.RESEARCH_SYNTHESIS,
                prompt="Summarize the control plane API prefix with source evidence.",
                evaluator_type="regex_match",
                expected_output=r"/api/v1",
                allowed_evidence_sources=["AGENTS.md", "docs/product/ROADMAP.md"],
                require_evidence_for_claims=True,
                pass_threshold=0.9,
            ),
            EvaluationCase(
                case_id="reasoning-latency-01",
                title="Numeric SLA Calculation",
                category=EvaluationCategory.REASONING,
                prompt="Compute p95 latency budget in ms for 4 sequential 25ms hops.",
                evaluator_type="numeric_tolerance",
                expected_output=100.0,
                numeric_tolerance=0.01,
                pass_threshold=0.9,
            ),
        ],
    )


# ---------------------------------------------------------------------------
# Persistence Store
# ---------------------------------------------------------------------------


class EvaluationRecordStore:
    """File-backed JSON store for reproducible EvaluationRunRecord persistence."""

    def __init__(self, persist_dir: Path | None = None) -> None:
        self.persist_dir = persist_dir or (Path("data") / "evaluations" / "agents")

    def save(self, record: EvaluationRunRecord) -> Path:
        self.persist_dir.mkdir(parents=True, exist_ok=True)
        target = self.persist_dir / f"{record.run_id}.json"
        target.write_text(record.model_dump_json(indent=2), encoding="utf-8")
        return target

    def load(self, run_id: str) -> EvaluationRunRecord | None:
        target = self.persist_dir / f"{run_id}.json"
        if not target.exists():
            return None
        return EvaluationRunRecord.model_validate_json(target.read_text(encoding="utf-8"))

    def list_runs(self) -> list[EvaluationRunRecord]:
        if not self.persist_dir.exists():
            return []
        records: list[EvaluationRunRecord] = []
        for path in sorted(self.persist_dir.glob("*.json")):
            records.append(
                EvaluationRunRecord.model_validate_json(path.read_text(encoding="utf-8"))
            )
        return records


# ---------------------------------------------------------------------------
# Main Independent Agent Evaluation Framework
# ---------------------------------------------------------------------------


class IndependentAgentEvaluator:
    """Executes independent, reproducible evaluations of agent submissions."""

    def __init__(self, persist_dir: Path | None = None) -> None:
        self.store = EvaluationRecordStore(persist_dir=persist_dir)
        self._datasets: dict[str, BenchmarkDataset] = {}
        self._evaluators: dict[str, TaskEvaluatorFn] = {
            "exact_match": eval_exact_match,
            "regex_match": eval_regex_match,
            "numeric_tolerance": eval_numeric_tolerance,
            "json_subset": eval_json_subset,
            "python_syntax": eval_python_syntax,
        }
        default_ds = build_default_dataset()
        self.register_dataset(default_ds)

    def register_dataset(self, dataset: BenchmarkDataset) -> None:
        self._datasets[dataset.dataset_id] = dataset

    def list_datasets(self) -> list[BenchmarkDataset]:
        return list(self._datasets.values())

    def get_dataset(self, dataset_id: str) -> BenchmarkDataset:
        if dataset_id not in self._datasets:
            raise KeyError(f"Unknown benchmark dataset '{dataset_id}'.")
        return self._datasets[dataset_id]

    def register_evaluator(self, name: str, evaluator: TaskEvaluatorFn) -> None:
        self._evaluators[name] = evaluator

    def evaluate_case(
        self, case: EvaluationCase, submission: AgentSubmission
    ) -> CaseEvaluationResult:
        """Independently evaluate a single submission against a benchmark case.

        Agent self-reported success is NEVER used to compute pass/fail or score.
        """
        evaluator_fn = self._evaluators.get(case.evaluator_type)
        if evaluator_fn is None:
            raise ValueError(f"Unknown evaluator_type '{case.evaluator_type}'.")

        correctness_check = evaluator_fn(case, submission)
        schema_check = check_schema_compliance(case, submission)
        evidence_check, unsupported_claims = check_evidence_validation(case, submission)
        tool_check = check_tool_execution(case, submission)
        requirement_check = check_requirements(case, submission)

        checks = [
            correctness_check,
            schema_check,
            evidence_check,
            tool_check,
            requirement_check,
        ]
        active_checks = [c for c in checks if c.status != CheckStatus.SKIPPED]
        overall_score = (
            round(sum(c.score for c in active_checks) / len(active_checks), 4)
            if active_checks
            else 0.0
        )
        all_active_passed = all(c.status == CheckStatus.PASSED for c in active_checks)
        passed = all_active_passed and overall_score >= case.pass_threshold
        self_report_mismatch = bool(submission.self_reported_success and not passed)

        fingerprint = _compute_fingerprint(
            {
                "case": case.model_dump(mode="json"),
                "submission": submission.model_dump(mode="json"),
                "checks": [c.model_dump(mode="json") for c in checks],
                "passed": passed,
                "overall_score": overall_score,
            }
        )

        return CaseEvaluationResult(
            case_id=case.case_id,
            agent_id=submission.agent_id,
            model_id=submission.model_id,
            category=case.category,
            passed=passed,
            overall_score=overall_score,
            self_reported_success=submission.self_reported_success,
            self_report_mismatch=self_report_mismatch,
            unsupported_claims=unsupported_claims,
            checks=checks,
            fingerprint=fingerprint,
        )

    def run_evaluation(
        self,
        submissions: list[AgentSubmission],
        dataset_id: str = "envior-core-agent-v1",
        custom_cases: list[EvaluationCase] | None = None,
        persist: bool = True,
        run_id: str | None = None,
    ) -> EvaluationRunRecord:
        """Run independent evaluation across a batch of agent submissions."""
        if custom_cases:
            case_map = {c.case_id: c for c in custom_cases}
            dataset_version = "custom"
        else:
            dataset = self.get_dataset(dataset_id)
            case_map = {c.case_id: c for c in dataset.cases}
            dataset_version = dataset.version

        results: list[CaseEvaluationResult] = []
        for sub in submissions:
            if sub.case_id not in case_map:
                raise KeyError(f"Case '{sub.case_id}' not found in dataset '{dataset_id}'.")
            results.append(self.evaluate_case(case_map[sub.case_id], sub))

        total = len(results)
        passed_cases = sum(1 for r in results if r.passed)
        failed_cases = total - passed_cases
        pass_rate = round(passed_cases / total, 4) if total else 0.0
        mean_score = round(sum(r.overall_score for r in results) / total, 4) if total else 0.0
        mismatches = sum(1 for r in results if r.self_report_mismatch)

        run_fingerprint = _compute_fingerprint(
            {
                "dataset_id": dataset_id,
                "dataset_version": dataset_version,
                "case_fingerprints": [r.fingerprint for r in results],
            }
        )

        record = EvaluationRunRecord(
            run_id=run_id or f"eval-{uuid.uuid4().hex[:12]}",
            dataset_id=dataset_id,
            dataset_version=dataset_version,
            total_cases=total,
            passed_cases=passed_cases,
            failed_cases=failed_cases,
            pass_rate=pass_rate,
            mean_score=mean_score,
            self_report_mismatches=mismatches,
            results=results,
            run_fingerprint=run_fingerprint,
        )
        if persist:
            self.store.save(record)
        return record

    def compare_runs(
        self,
        baseline: EvaluationRunRecord,
        candidate: EvaluationRunRecord,
        score_drop_tolerance: float = 0.01,
    ) -> RegressionReport:
        """Detect regressions between a baseline EvaluationRunRecord and a candidate run."""
        base_by_case = {r.case_id: r for r in baseline.results}
        cand_by_case = {r.case_id: r for r in candidate.results}

        deltas: list[RegressionDelta] = []
        regressed_cases: list[str] = []
        improved_cases: list[str] = []

        for case_id, base_res in base_by_case.items():
            cand_res = cand_by_case.get(case_id)
            if cand_res is None:
                continue
            score_delta = round(cand_res.overall_score - base_res.overall_score, 4)
            is_regressed = (base_res.passed and not cand_res.passed) or (
                score_delta < -abs(score_drop_tolerance)
            )
            if is_regressed:
                regressed_cases.append(case_id)
            elif (not base_res.passed and cand_res.passed) or score_delta > abs(
                score_drop_tolerance
            ):
                improved_cases.append(case_id)

            deltas.append(
                RegressionDelta(
                    case_id=case_id,
                    baseline_passed=base_res.passed,
                    candidate_passed=cand_res.passed,
                    baseline_score=base_res.overall_score,
                    candidate_score=cand_res.overall_score,
                    score_delta=score_delta,
                    regressed=is_regressed,
                )
            )

        mean_score_delta = round(candidate.mean_score - baseline.mean_score, 4)
        pass_rate_delta = round(candidate.pass_rate - baseline.pass_rate, 4)
        overall_regressed = bool(regressed_cases) or (mean_score_delta < -abs(score_drop_tolerance))

        return RegressionReport(
            baseline_run_id=baseline.run_id,
            candidate_run_id=candidate.run_id,
            regressed=overall_regressed,
            regressed_cases=regressed_cases,
            improved_cases=improved_cases,
            mean_score_delta=mean_score_delta,
            pass_rate_delta=pass_rate_delta,
            deltas=deltas,
        )
