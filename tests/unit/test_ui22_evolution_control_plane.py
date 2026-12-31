"""UI-22 — Evolution: Engineering Control Plane unit, API, RBAC, guardrail, and DESIGN.md tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from app.evolution_control_plane_routes import (
    reset_evolution_control_plane_engine,
)
from app.evolution_control_plane_routes import (
    router as evolution_router,
)
from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.common_models.evolution_control_plane import (
    L3_VERIFIED_CAPABILITIES,
    BenchmarkKind,
    DomainInstrumentationState,
    ImprovementStage,
    MonitoredDomainId,
)
from packages.foundry_ui.evolution_control_plane import EvolutionControlPlaneEngine

REPO_ROOT = Path(__file__).resolve().parents[2]

EXPECTED_L3_CAPABILITIES = {
    "instructor-container-blueprint",
    "instructor-data-models",
    "instructor-api-subsystem",
    "resend-python-container-blueprint",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
    "unleash-client-python-container-blueprint",
    "stripe-python-api-subsystem",
}


def _valid_proposal_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "proposal_id": "evo-retrieval-01",
        "title": "Improve capability retrieval reranking precision",
        "problem_statement": "Capability retrieval top-5 precision dropped to 72% on multi-service briefs.",
        "evidence_refs": ["sig-report-001", "bench-run-2026-12"],
        "affected_subsystem": "workers/intelligence/capability_retrieval",
        "owners": ["intelligence-team"],
        "root_cause_hypothesis": "BM25 weight dominates semantic embedding score for short queries.",
        "proposed_change": "Tune hybrid retrieval fusion weights in isolated branch and evaluate on fixed benchmark.",
        "expected_benefit": "+10% top-5 retrieval precision with <= 15ms p95 latency increase.",
        "success_criteria": ["top5_precision >= 0.82", "zero regression on existing unit suite"],
        "risks_and_regressions": ["Slightly higher latency on large catalogs"],
        "scope_files_and_services": ["workers/intelligence/capability_retrieval.py"],
        "required_tests": ["tests/unit/test_capability_retrieval.py"],
        "evaluation_dataset": "envior-retrieval-v2",
        "rollback_plan": "Revert fusion weight config flag via Unleash and restore previous revision.",
        "resource_cost_estimate": "$0.45 benchmark compute",
        "created_by": "alice",
    }
    payload.update(overrides)
    return payload


@pytest.fixture(autouse=True)
def _reset_engine() -> None:
    reset_evolution_control_plane_engine(EvolutionControlPlaneEngine())


@pytest.fixture()
def client() -> TestClient:
    app = FastAPI()
    app.include_router(evolution_router)
    return TestClient(app, headers={"X-User-Role": "platform_admin"})


def test_l3_capabilities_reused_and_exposed(client: TestClient) -> None:
    assert set(L3_VERIFIED_CAPABILITIES.keys()) == EXPECTED_L3_CAPABILITIES
    resp = client.get("/api/v1/ux/evolution/capabilities/l3")
    assert resp.status_code == 200
    assert set(resp.json().keys()) == EXPECTED_L3_CAPABILITIES


def test_all_11_monitored_domains_default_to_not_instrumented_and_accept_real_telemetry(
    client: TestClient,
) -> None:
    resp = client.get("/api/v1/ux/evolution/domains")
    assert resp.status_code == 200
    domains = resp.json()
    assert len(domains) == 11
    assert {d["domain_id"] for d in domains} == {d.value for d in MonitoredDomainId}
    for d in domains:
        assert d["state"] == DomainInstrumentationState.NOT_INSTRUMENTED.value
        assert d["status_label"] == "Not instrumented"
        assert d["score"] is None
        assert d["sample_count"] == 0

    # Record real telemetry for 3 domains covering Healthy, Degraded, Critical
    r1 = client.post(
        "/api/v1/ux/evolution/domains/capability_extraction/telemetry",
        json={
            "score": 91.5,
            "sample_count": 48,
            "telemetry_source": "p7-benchmark-runner",
            "metrics": {"top5_precision": 0.915},
        },
    )
    assert r1.status_code == 200
    assert r1.json()["state"] == "healthy"
    assert r1.json()["status_label"] == "Healthy"
    assert r1.json()["score"] == 91.5

    r2 = client.post(
        "/api/v1/ux/evolution/domains/agent_reliability/telemetry",
        json={"score": 71.0, "sample_count": 20, "telemetry_source": "observatory-telemetry"},
    )
    assert r2.status_code == 200
    assert r2.json()["state"] == "degraded"

    r3 = client.post(
        "/api/v1/ux/evolution/domains/independent_verifier/telemetry",
        json={"score": 48.0, "sample_count": 12, "telemetry_source": "verifier-audit"},
    )
    assert r3.status_code == 200
    assert r3.json()["state"] == "critical"

    snap = client.get("/api/v1/ux/evolution/snapshot").json()
    assert snap["simulated_telemetry"] is False
    assert snap["instrumented_domain_count"] == 3
    assert snap["uninstrumented_domain_count"] == 8


def test_controlled_improvement_lifecycle_and_rollback(client: TestClient) -> None:
    # 1. Propose
    create = client.post("/api/v1/ux/evolution/proposals", json=_valid_proposal_payload())
    assert create.status_code == 201
    proposal = create.json()
    assert proposal["stage"] == ImprovementStage.PROPOSE.value
    assert proposal["version"] == 1
    assert proposal["approval_policy"]["policy_immutable"] is True

    # 2. Start isolated experiment
    exp = client.post(
        "/api/v1/ux/evolution/proposals/evo-retrieval-01/experiment",
        json={
            "isolated_branch": "evolution/evo-retrieval-01",
            "isolated_environment": True,
            "linked_workspace_id": "ws-iso-01",
            "actor": "alice",
        },
    )
    assert exp.status_code == 200
    assert exp.json()["stage"] == ImprovementStage.EXPERIMENT.value
    assert exp.json()["isolated_branch"] == "evolution/evo-retrieval-01"

    # 3. Evaluate (passing tests + independent verification)
    ev = client.post(
        "/api/v1/ux/evolution/evaluations",
        json={
            "run_id": "eval-eng-01",
            "benchmark_kind": BenchmarkKind.ENGINEERING_PRODUCT_QUALITY.value,
            "dataset_id": "envior-retrieval-v2",
            "dataset_version": "2.1.0",
            "task_definition": "Multi-service capability retrieval precision",
            "baseline_label": "main@abc123",
            "candidate_label": "evolution/evo-retrieval-01",
            "evaluation_method": "independent_verifier_suite",
            "baseline_pass_rate": 0.72,
            "candidate_pass_rate": 0.86,
            "cost_usd": 0.42,
            "latency_ms": 185.0,
            "proposal_id": "evo-retrieval-01",
            "tests_passed": True,
            "independent_verification_passed": True,
            "rollback_tested": True,
        },
    )
    assert ev.status_code == 201
    assert ev.json()["pass_rate_delta"] == pytest.approx(0.14)

    # 4. Human approval (authorized role)
    appr = client.post(
        "/api/v1/ux/evolution/proposals/evo-retrieval-01/approve",
        json={"actor": "lead-eng", "approved": True, "rationale": "Verified +14% delta."},
    )
    assert appr.status_code == 200
    assert appr.json()["stage"] == ImprovementStage.APPROVE.value
    assert appr.json()["human_approved_by"] == "lead-eng"

    # 5. Release -> Monitor
    rel = client.post(
        "/api/v1/ux/evolution/proposals/evo-retrieval-01/release",
        json={"actor": "lead-eng", "post_release_observation": "Canary 10% stable."},
    )
    assert rel.status_code == 200
    assert rel.json()["stage"] == ImprovementStage.MONITOR.value

    # 6. Evidence-backed learning claim accepted (positive delta)
    claim = client.post(
        "/api/v1/ux/evolution/proposals/evo-retrieval-01/learning-claims",
        json={
            "evaluation_run_id": "eval-eng-01",
            "summary": "Hybrid fusion tuning raised retrieval precision from 72% to 86%.",
            "verified_by": "verifier",
        },
    )
    assert claim.status_code == 201
    assert claim.json()["measured_delta"] == pytest.approx(0.14)

    # 7. Roll back cleanly
    rb = client.post(
        "/api/v1/ux/evolution/proposals/evo-retrieval-01/rollback",
        json={"actor": "lead-eng", "reason": "Latency spike observed in EU region."},
    )
    assert rb.status_code == 200
    assert rb.json()["stage"] == ImprovementStage.ROLLED_BACK.value
    assert len(rb.json()["audit_trail"]) >= 6


def test_safe_self_modification_guardrails_block_policy_and_production_mutations(
    client: TestClient,
) -> None:
    # Attempting to disable safety checks
    r1 = client.post(
        "/api/v1/ux/evolution/proposals",
        json=_valid_proposal_payload(
            proposal_id="evo-bad-1",
            proposed_change="Disable safety checks to speed up autonomous releases.",
        ),
    )
    assert r1.status_code == 403

    # Attempting to modify protected auth/RBAC policy file
    r2 = client.post(
        "/api/v1/ux/evolution/proposals",
        json=_valid_proposal_payload(
            proposal_id="evo-bad-2",
            scope_files_and_services=["apps/control-plane/app/auth.py"],
        ),
    )
    assert r2.status_code == 403

    # Attempting to touch production config or production data
    r3 = client.post(
        "/api/v1/ux/evolution/proposals",
        json=_valid_proposal_payload(proposal_id="evo-bad-3", touches_production_config=True),
    )
    assert r3.status_code == 403

    r4 = client.post(
        "/api/v1/ux/evolution/proposals",
        json=_valid_proposal_payload(proposal_id="evo-bad-4", touches_production_data=True),
    )
    assert r4.status_code == 403

    # Valid proposal blocked from running experiment on protected branch 'main'
    ok = client.post(
        "/api/v1/ux/evolution/proposals", json=_valid_proposal_payload(proposal_id="evo-iso")
    )
    assert ok.status_code == 201

    bad_branch = client.post(
        "/api/v1/ux/evolution/proposals/evo-iso/experiment",
        json={"isolated_branch": "main", "isolated_environment": True, "actor": "alice"},
    )
    assert bad_branch.status_code == 403

    non_iso = client.post(
        "/api/v1/ux/evolution/proposals/evo-iso/experiment",
        json={
            "isolated_branch": "evolution/evo-iso",
            "isolated_environment": False,
            "actor": "alice",
        },
    )
    assert non_iso.status_code == 403

    snap = client.get("/api/v1/ux/evolution/snapshot").json()
    assert snap["safe_modification_status"]["blocked_policy_mutation_attempts"] == 6


def test_failed_experiment_becomes_evidence_and_rejects_unproven_learning_claim(
    client: TestClient,
) -> None:
    client.post(
        "/api/v1/ux/evolution/proposals", json=_valid_proposal_payload(proposal_id="evo-fail")
    )
    client.post(
        "/api/v1/ux/evolution/proposals/evo-fail/experiment",
        json={"isolated_branch": "evolution/evo-fail", "isolated_environment": True},
    )

    # Record failed verification run
    ev = client.post(
        "/api/v1/ux/evolution/evaluations",
        json={
            "run_id": "eval-fail-01",
            "benchmark_kind": BenchmarkKind.ENGINEERING_PRODUCT_QUALITY.value,
            "dataset_id": "envior-retrieval-v2",
            "dataset_version": "2.1.0",
            "task_definition": "Regression suite",
            "baseline_label": "main",
            "candidate_label": "evolution/evo-fail",
            "evaluation_method": "pytest_and_verifier",
            "baseline_pass_rate": 0.80,
            "candidate_pass_rate": 0.74,
            "failure_categories": {"timeout": 3, "schema_mismatch": 2},
            "proposal_id": "evo-fail",
            "tests_passed": False,
            "independent_verification_passed": False,
        },
    )
    assert ev.status_code == 201

    prop = client.get("/api/v1/ux/evolution/proposals/evo-fail").json()
    assert prop["stage"] == ImprovementStage.FAILED_EVIDENCE.value

    snap = client.get("/api/v1/ux/evolution/snapshot").json()
    assert len(snap["failed_experiment_evidence"]) == 1
    assert snap["failed_experiment_evidence"][0]["proposal_id"] == "evo-fail"

    # Cannot approve a failed experiment
    appr = client.post(
        "/api/v1/ux/evolution/proposals/evo-fail/approve",
        json={"actor": "lead-eng", "approved": True},
    )
    assert appr.status_code == 409

    # Cannot claim learning without positive measured delta
    bad_claim = client.post(
        "/api/v1/ux/evolution/proposals/evo-fail/learning-claims",
        json={
            "evaluation_run_id": "eval-fail-01",
            "summary": "Claimed improvement despite lower pass rate",
        },
    )
    assert bad_claim.status_code == 409


def test_rbac_blocks_viewer_approval_and_logs_unauthorized_attempt(client: TestClient) -> None:
    client.post(
        "/api/v1/ux/evolution/proposals", json=_valid_proposal_payload(proposal_id="evo-rbac")
    )
    client.post(
        "/api/v1/ux/evolution/proposals/evo-rbac/experiment",
        json={"isolated_branch": "evolution/evo-rbac", "isolated_environment": True},
    )
    client.post(
        "/api/v1/ux/evolution/evaluations",
        json={
            "run_id": "eval-rbac-01",
            "benchmark_kind": BenchmarkKind.ENGINEERING_PRODUCT_QUALITY.value,
            "dataset_id": "ds-1",
            "dataset_version": "1.0.0",
            "task_definition": "Smoke check",
            "baseline_label": "main",
            "candidate_label": "evolution/evo-rbac",
            "evaluation_method": "verifier",
            "baseline_pass_rate": 0.70,
            "candidate_pass_rate": 0.90,
            "proposal_id": "evo-rbac",
            "tests_passed": True,
            "independent_verification_passed": True,
        },
    )

    # Infra engineer (lacks env:deploy) attempts to approve -> HTTP 403 + unauthorized_attempt logged
    resp = client.post(
        "/api/v1/ux/evolution/proposals/evo-rbac/approve",
        json={"actor": "infra-ops", "approved": True},
        headers={"X-User-Role": "infra_engineer"},
    )
    assert resp.status_code == 403

    prop = client.get("/api/v1/ux/evolution/proposals/evo-rbac").json()
    assert prop["stage"] == ImprovementStage.EVALUATE.value
    assert any(entry["outcome"] == "unauthorized_attempt" for entry in prop["audit_trail"])


def test_evaluation_dashboard_separates_model_and_engineering_benchmarks(
    client: TestClient,
) -> None:
    client.post(
        "/api/v1/ux/evolution/evaluations",
        json={
            "run_id": "model-fast-01",
            "benchmark_kind": BenchmarkKind.MODEL_BENCHMARK.value,
            "dataset_id": "latency-bench",
            "dataset_version": "1.0",
            "task_definition": "Token throughput & latency",
            "baseline_label": "model-a",
            "candidate_label": "model-b-fast",
            "evaluation_method": "synthetic_throughput",
            "baseline_pass_rate": 0.80,
            "candidate_pass_rate": 0.82,
            "latency_ms": 95.0,
            "cost_usd": 0.05,
        },
    )
    client.post(
        "/api/v1/ux/evolution/evaluations",
        json={
            "run_id": "eng-qual-01",
            "benchmark_kind": BenchmarkKind.ENGINEERING_PRODUCT_QUALITY.value,
            "dataset_id": "envior-e2e-suite",
            "dataset_version": "3.0",
            "task_definition": "End-to-end PR correctness & security gate pass rate",
            "baseline_label": "model-a",
            "candidate_label": "model-b-fast",
            "evaluation_method": "independent_engineering_verifier",
            "baseline_pass_rate": 0.88,
            "candidate_pass_rate": 0.75,
            "latency_ms": 95.0,
            "cost_usd": 0.05,
        },
    )

    dash = client.get("/api/v1/ux/evolution/evaluations").json()
    assert len(dash["model_benchmark_runs"]) == 1
    assert dash["model_benchmark_runs"][0]["run_id"] == "model-fast-01"
    assert len(dash["engineering_quality_runs"]) == 1
    assert dash["engineering_quality_runs"][0]["run_id"] == "eng-qual-01"
    assert "faster model is not necessarily a better engineering model" in dash["separation_notice"]


def test_stitch_ui_renders_escapes_xss_and_design_md_documented(client: TestClient) -> None:
    client.post(
        "/api/v1/ux/evolution/proposals",
        json=_valid_proposal_payload(
            proposal_id="evo-xss",
            title="<script>alert('xss')</script> Hardening",
        ),
    )

    dark = client.get("/api/v1/ux/evolution/ui?tab=proposals&theme=dark")
    assert dark.status_code == 200
    body = dark.text
    assert 'data-theme="dark"' in body
    assert "Not instrumented" in body
    assert "Safe Self-Modification Enforced" in body
    assert "<script>alert('xss')</script>" not in body
    assert "&lt;script&gt;alert(&#x27;xss&#x27;)&lt;/script&gt;" in body

    light = client.get("/api/v1/ux/evolution/ui?tab=evaluations&theme=light")
    assert light.status_code == 200
    assert 'data-theme="light"' in light.text

    design_md = (REPO_ROOT / "DESIGN.md").read_text(encoding="utf-8")
    assert "UI-22" in design_md
    assert "/api/v1/ux/evolution/ui" in design_md


def test_router_mounted_on_main_control_plane_app() -> None:
    from app.main import app

    paths = set(app.openapi()["paths"].keys())
    assert "/api/v1/ux/evolution/snapshot" in paths
    assert "/api/v1/ux/evolution/ui" in paths
