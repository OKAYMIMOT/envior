"""Tests for PR 1.15: Shared workspace/API/CLI."""

from __future__ import annotations

from fastapi.testclient import TestClient

from packages.dscvrysrch.app import create_app
from packages.dscvrysrch.evidence_ledger import EvidenceLedgerStore
from packages.dscvrysrch.experiments import ExperimentRegistryStore
from packages.dscvrysrch.registries import ProblemQuestionHypothesisStore
from packages.dscvrysrch.sources import SourceRegistry
from packages.envior_cli.cli import build_parser
from packages.envior_cli.discovery_cli import execute_discovery_command


def _build_test_app():
    src_reg = SourceRegistry()
    ev_store = EvidenceLedgerStore()
    reg_store = ProblemQuestionHypothesisStore()
    exp_store = ExperimentRegistryStore()

    prob = reg_store.create_problem(
        tenant_id="tenant-a",
        title="Cold start latency",
        statement="API cold start exceeds 2s",
    )
    q = reg_store.create_question(
        tenant_id="tenant-a",
        problem_id=prob.problem_id,
        question="Does pre-warming reduce cold start p95?",
    )
    reg_store.create_hypothesis(
        tenant_id="tenant-a",
        question_id=q.question_id,
        statement="Pre-warming reduces p95 below 500ms",
        prediction="p95 < 500ms",
    )

    app = create_app(
        source_registry=src_reg,
        evidence_ledger_store=ev_store,
        registries_store=reg_store,
        experiment_store=exp_store,
    )
    return app


def test_workspace_api_investigations_and_review() -> None:
    app = _build_test_app()
    client = TestClient(app)

    inv = client.get("/api/v1/workspace/investigations?tenant_id=tenant-a")
    assert inv.status_code == 200
    inv_data = inv.json()
    assert inv_data["tenant_id"] == "tenant-a"
    assert inv_data["summary"]["problems"] == 1
    assert inv_data["summary"]["hypotheses"] == 1

    rev = client.get("/api/v1/workspace/review?tenant_id=tenant-a")
    assert rev.status_code == 200
    rev_data = rev.json()
    assert rev_data["review_counts"]["candidate_problems"] == 1
    assert rev_data["review_counts"]["pending_hypotheses"] == 1


def test_cli_and_api_share_same_service_logic() -> None:
    app = _build_test_app()
    client = TestClient(app)
    parser = build_parser()

    for argv, api_path in [
        (
            ["discovery", "--local", "workspace", "investigations", "--tenant-id", "tenant-a"],
            "/api/v1/workspace/investigations?tenant_id=tenant-a",
        ),
        (
            ["discovery", "--local", "workspace", "review", "--tenant-id", "tenant-a"],
            "/api/v1/workspace/review?tenant_id=tenant-a",
        ),
    ]:
        args = parser.parse_args(argv)
        cli_result = execute_discovery_command(
            args,
            lambda *_a, **_kw: None,
            workspace_service=app.state.workspace_service,
        )
        api_result = client.get(api_path).json()
        assert cli_result == api_result


def test_cli_list_commands_local_and_remote_paths() -> None:
    app = _build_test_app()
    parser = build_parser()

    for resource in ("source", "evidence", "problem", "hypothesis", "experiment"):
        local_args = parser.parse_args(["discovery", "--local", resource, "list"])
        local_res = execute_discovery_command(
            local_args,
            lambda *_a, **_kw: None,
            workspace_service=app.state.workspace_service,
        )
        assert isinstance(local_res, list)

        called: list[tuple[str, str]] = []
        remote_args = parser.parse_args(["discovery", resource, "list"])
        execute_discovery_command(
            remote_args,
            lambda method, path, _body, _called=called: _called.append((method, path)) or [],
        )
        assert len(called) == 1
        assert called[0][0] == "GET"
        assert called[0][1].startswith("/api/v1/")
