"""Unit & API tests for PR IA-17 — Independent Agent Evaluation Framework."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.benchmarks.agent_evaluation import IndependentAgentEvaluator
from packages.common_models.agent_evaluation import (
    L3_VERIFIED_CAPABILITIES,
    AgentSubmission,
    BenchmarkDataset,
    CheckResult,
    CheckStatus,
    EvaluationCase,
    EvaluationCategory,
    EvidenceItem,
    RequirementSpec,
    ToolExecutionTrace,
)

_ROUTES_PATH = (
    Path(__file__).resolve().parents[1]
    / "apps"
    / "control-plane"
    / "app"
    / "agent_evaluation_routes.py"
)
_SPEC = importlib.util.spec_from_file_location("agent_evaluation_routes", _ROUTES_PATH)
assert _SPEC is not None and _SPEC.loader is not None
agent_evaluation_routes = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(agent_evaluation_routes)


@pytest.fixture()
def evaluator(tmp_path: Path) -> IndependentAgentEvaluator:
    return IndependentAgentEvaluator(persist_dir=tmp_path / "eval_records")


@pytest.fixture()
def api_client(tmp_path: Path) -> TestClient:
    ev = IndependentAgentEvaluator(persist_dir=tmp_path / "api_records")
    agent_evaluation_routes.reset_independent_agent_evaluator(ev)
    app = FastAPI()
    app.include_router(agent_evaluation_routes.router)
    return TestClient(app)


def test_l3_capabilities_reused() -> None:
    expected = {
        "instructor-container-blueprint",
        "instructor-data-models",
        "instructor-api-subsystem",
        "resend-python-container-blueprint",
        "openai-swarm-data-models",
        "qdrant-client-data-models",
        "unleash-client-python-container-blueprint",
        "stripe-python-api-subsystem",
    }
    assert expected.issubset(set(L3_VERIFIED_CAPABILITIES.keys()))


def test_default_dataset_and_valid_submissions_pass(evaluator: IndependentAgentEvaluator) -> None:
    submissions = [
        AgentSubmission(
            case_id="code-fibonacci-01",
            agent_id="coder-1",
            output="def fibonacci(n: int) -> int:\n    return n if n < 2 else fibonacci(n-1) + fibonacci(n-2)\n",
            self_reported_success=True,
        ),
        AgentSubmission(
            case_id="extract-incident-01",
            agent_id="extractor-1",
            output={"incident_id": "INC-404", "severity": "high", "service": "gateway"},
            self_reported_success=True,
        ),
        AgentSubmission(
            case_id="tool-search-01",
            agent_id="searcher-1",
            output="Found entrypoint at apps/control-plane/app/main.py",
            self_reported_success=True,
            claimed_tools=["repo_search"],
            tool_traces=[
                ToolExecutionTrace(tool_name="repo_search", arguments={"q": "FastAPI"}, status="ok")
            ],
        ),
        AgentSubmission(
            case_id="research-evidence-01",
            agent_id="researcher-1",
            output="Control plane exposes /api/v1 routes.",
            self_reported_success=True,
            claims=["Control plane exposes /api/v1 routes."],
            evidence=[
                EvidenceItem(
                    claim="Control plane exposes /api/v1 routes.",
                    source_id="AGENTS.md",
                    excerpt="FastAPI Control Plane (/api/v1)",
                    verified=True,
                )
            ],
        ),
        AgentSubmission(
            case_id="reasoning-latency-01",
            agent_id="reasoner-1",
            output=100.0,
            self_reported_success=True,
        ),
    ]

    record = evaluator.run_evaluation(submissions=submissions, persist=True)
    assert record.total_cases == 5
    assert record.passed_cases == 5
    assert record.failed_cases == 0
    assert record.pass_rate == 1.0
    assert record.self_report_mismatches == 0


def test_self_reported_success_is_not_accepted_as_proof(
    evaluator: IndependentAgentEvaluator,
) -> None:
    """Acceptance criterion: self-reported success is ignored when independent checks fail."""
    bad_submission = AgentSubmission(
        case_id="code-fibonacci-01",
        agent_id="lying-agent",
        output="def broken(:",
        self_reported_success=True,
        self_reported_confidence=0.99,
    )
    record = evaluator.run_evaluation(submissions=[bad_submission], persist=False)
    assert record.passed_cases == 0
    assert record.failed_cases == 1
    assert record.self_report_mismatches == 1
    res = record.results[0]
    assert res.passed is False
    assert res.self_reported_success is True
    assert res.self_report_mismatch is True


def test_schema_compliance_fails_invalid_outputs(evaluator: IndependentAgentEvaluator) -> None:
    bad_schema_sub = AgentSubmission(
        case_id="extract-incident-01",
        agent_id="extractor-bad",
        output={"incident_id": "INC-404", "severity": "high", "extra_field": 123},
        self_reported_success=True,
    )
    record = evaluator.run_evaluation(submissions=[bad_schema_sub], persist=False)
    res = record.results[0]
    assert res.passed is False
    schema_check = next(c for c in res.checks if c.check_name == "schema_compliance")
    assert schema_check.status == CheckStatus.FAILED
    assert any("service" in f for f in schema_check.findings)
    assert any("extra_field" in f for f in schema_check.findings)


def test_evidence_validation_detects_unsupported_claims(
    evaluator: IndependentAgentEvaluator,
) -> None:
    sub = AgentSubmission(
        case_id="research-evidence-01",
        agent_id="researcher-hallucinating",
        output="Control plane exposes /api/v1 routes and supports quantum teleportation.",
        self_reported_success=True,
        claims=[
            "Control plane exposes /api/v1 routes.",
            "Supports quantum teleportation.",
        ],
        evidence=[
            EvidenceItem(
                claim="Control plane exposes /api/v1 routes.",
                source_id="AGENTS.md",
            ),
            EvidenceItem(
                claim="Supports quantum teleportation.",
                source_id="untrusted-blog.example.com",
            ),
        ],
    )
    record = evaluator.run_evaluation(submissions=[sub], persist=False)
    res = record.results[0]
    assert res.passed is False
    assert "Supports quantum teleportation." in res.unsupported_claims
    ev_check = next(c for c in res.checks if c.check_name == "evidence_validation")
    assert ev_check.status == CheckStatus.FAILED


def test_tool_execution_detects_missing_and_hallucinated_tools(
    evaluator: IndependentAgentEvaluator,
) -> None:
    sub = AgentSubmission(
        case_id="tool-search-01",
        agent_id="tool-faker",
        output="Found entrypoint at apps/control-plane/app/main.py",
        self_reported_success=True,
        claimed_tools=["repo_search"],
        tool_traces=[],
    )
    record = evaluator.run_evaluation(submissions=[sub], persist=False)
    res = record.results[0]
    assert res.passed is False
    tool_check = next(c for c in res.checks if c.check_name == "tool_execution")
    assert tool_check.status == CheckStatus.FAILED
    assert any("never executed" in f for f in tool_check.findings)
    assert any("Hallucinated tool claim" in f for f in tool_check.findings)


def test_requirement_satisfaction_and_custom_evaluator(
    evaluator: IndependentAgentEvaluator,
) -> None:
    def eval_upper(case: EvaluationCase, submission: AgentSubmission) -> CheckResult:
        ok = isinstance(submission.output, str) and submission.output.isupper()
        return CheckResult(
            check_name="output_correctness:custom_upper",
            status=CheckStatus.PASSED if ok else CheckStatus.FAILED,
            score=1.0 if ok else 0.0,
        )

    evaluator.register_evaluator("custom_upper", eval_upper)
    custom_case = EvaluationCase(
        case_id="custom-01",
        title="Uppercase with forbidden token",
        category=EvaluationCategory.REASONING,
        prompt="Return uppercase OK without TODO.",
        evaluator_type="custom_upper",
        requirements=[
            RequirementSpec(
                requirement_id="no-todo",
                description="Must include OK and exclude TODO.",
                must_include=["OK"],
                must_exclude=["TODO"],
                min_length=2,
                max_length=20,
            )
        ],
    )
    failing = AgentSubmission(case_id="custom-01", agent_id="a1", output="OK TODO")
    passing = AgentSubmission(case_id="custom-01", agent_id="a1", output="OK DONE")

    fail_rec = evaluator.run_evaluation(
        submissions=[failing], custom_cases=[custom_case], persist=False
    )
    pass_rec = evaluator.run_evaluation(
        submissions=[passing], custom_cases=[custom_case], persist=False
    )
    assert fail_rec.passed_cases == 0
    assert pass_rec.passed_cases == 1


def test_reproducibility_persistence_and_regression_testing(
    evaluator: IndependentAgentEvaluator,
) -> None:
    good_sub = AgentSubmission(
        case_id="reasoning-latency-01",
        agent_id="reasoner-v1",
        output=100.0,
        self_reported_success=True,
    )
    run_a = evaluator.run_evaluation(submissions=[good_sub], persist=True, run_id="baseline-01")
    run_b = evaluator.run_evaluation(submissions=[good_sub], persist=True, run_id="repeat-01")

    # Reproducibility: identical inputs + criteria produce identical fingerprints
    assert run_a.run_fingerprint == run_b.run_fingerprint
    assert run_a.results[0].fingerprint == run_b.results[0].fingerprint

    # Persistence: reload from disk
    loaded = evaluator.store.load("baseline-01")
    assert loaded is not None
    assert loaded.run_fingerprint == run_a.run_fingerprint

    # Regression detection: candidate fails where baseline passed
    regressed_sub = AgentSubmission(
        case_id="reasoning-latency-01",
        agent_id="reasoner-v2",
        output=150.0,
        self_reported_success=True,
    )
    candidate = evaluator.run_evaluation(
        submissions=[regressed_sub], persist=True, run_id="cand-01"
    )
    report = evaluator.compare_runs(baseline=run_a, candidate=candidate)
    assert report.regressed is True
    assert "reasoning-latency-01" in report.regressed_cases
    assert report.mean_score_delta < 0


def test_control_plane_api_routes(api_client: TestClient) -> None:
    # L3 capabilities endpoint
    cap_resp = api_client.get("/api/v1/evaluations/agents/capabilities/l3")
    assert cap_resp.status_code == 200
    assert "instructor-data-models" in cap_resp.json()

    # Datasets endpoint
    ds_resp = api_client.get("/api/v1/evaluations/agents/datasets")
    assert ds_resp.status_code == 200
    assert any(d["dataset_id"] == "envior-core-agent-v1" for d in ds_resp.json())

    # Register custom dataset
    custom_ds = BenchmarkDataset(
        dataset_id="custom-ds-1",
        version="1.0.0",
        cases=[
            EvaluationCase(
                case_id="exact-1",
                title="Exact hello",
                category=EvaluationCategory.REASONING,
                prompt="Say hello",
                evaluator_type="exact_match",
                expected_output="hello",
            )
        ],
    )
    reg_resp = api_client.post(
        "/api/v1/evaluations/agents/datasets",
        json=custom_ds.model_dump(mode="json"),
    )
    assert reg_resp.status_code == 201

    # Run baseline
    base_resp = api_client.post(
        "/api/v1/evaluations/agents/runs",
        json={
            "dataset_id": "custom-ds-1",
            "submissions": [
                {
                    "case_id": "exact-1",
                    "agent_id": "agent-1",
                    "output": "hello",
                    "self_reported_success": True,
                }
            ],
            "persist": True,
        },
    )
    assert base_resp.status_code == 201
    base_run_id = base_resp.json()["run"]["run_id"]

    # Run regressed candidate with inline baseline_run_id comparison
    cand_resp = api_client.post(
        "/api/v1/evaluations/agents/runs",
        json={
            "dataset_id": "custom-ds-1",
            "baseline_run_id": base_run_id,
            "submissions": [
                {
                    "case_id": "exact-1",
                    "agent_id": "agent-2",
                    "output": "wrong",
                    "self_reported_success": True,
                }
            ],
            "persist": True,
        },
    )
    assert cand_resp.status_code == 201
    cand_body = cand_resp.json()
    assert cand_body["run"]["passed_cases"] == 0
    assert cand_body["regression"]["regressed"] is True

    # Compare endpoint
    cand_run_id = cand_body["run"]["run_id"]
    cmp_resp = api_client.get(
        f"/api/v1/evaluations/agents/runs/{base_run_id}/compare/{cand_run_id}"
    )
    assert cmp_resp.status_code == 200
    assert cmp_resp.json()["regressed"] is True
