"""P3-06 — Real Multi-Architecture Factory unit, proving-suite, and API tests."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from workers.foundry.multi_arch_factory import (
    ArchitectureClass,
    FactoryProjectSpec,
    build_multi_arch_project,
    build_proving_suite,
    select_architecture_class,
    verify_generated_workspace,
)

L3_EXPECTED_POOL = {
    "instructor-container-blueprint",
    "instructor-data-models",
    "instructor-api-subsystem",
    "resend-python-container-blueprint",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
    "unleash-client-python-container-blueprint",
    "stripe-python-api-subsystem",
}


def test_requirement_driven_architecture_selection() -> None:
    ops_class, ops_sel = select_architecture_class(
        FactoryProjectSpec(
            project_name="LedgerCore",
            requirements=[
                "Relational migrations",
                "RBAC enforcement",
                "Hash-chained audit reporting",
            ],
        )
    )
    ai_class, ai_sel = select_architecture_class(
        FactoryProjectSpec(
            project_name="CiteEngine",
            requirements=[
                "Vector retrieval with citations",
                "Model routing fallback",
                "Guardrails and evaluation telemetry",
            ],
        )
    )
    evt_class, evt_sel = select_architecture_class(
        FactoryProjectSpec(
            project_name="FlowQueue",
            requirements=[
                "Event-driven queues",
                "Idempotency keys and retries",
                "Dead-letter queue recovery",
            ],
        )
    )

    assert ops_class == ArchitectureClass.DATA_CENTRIC_OPS
    assert ai_class == ArchitectureClass.AI_KNOWLEDGE
    assert evt_class == ArchitectureClass.EVENT_WORKFLOW
    assert ops_sel.selected_alternative_id == "data_centric_ops"
    assert ai_sel.selected_alternative_id == "ai_knowledge"
    assert evt_sel.selected_alternative_id == "event_workflow"


def test_proving_suite_builds_three_materially_distinct_verified_apps(tmp_path: Path) -> None:
    reports = build_proving_suite(tmp_path, run_verification=True)
    assert len(reports) == 3

    classes = [r.architecture_class for r in reports]
    assert classes == [
        ArchitectureClass.DATA_CENTRIC_OPS,
        ArchitectureClass.AI_KNOWLEDGE,
        ArchitectureClass.EVENT_WORKFLOW,
    ]

    # Materially distinct data flows, dependencies, and module sets
    flow_sets = [tuple(r.data_flow_stages) for r in reports]
    dep_sets = [tuple(r.dependencies) for r in reports]
    app_module_sets = [
        frozenset(g.path for g in r.code_inventory.generated if g.path.startswith("app/"))
        for r in reports
    ]
    assert len(set(flow_sets)) == 3
    assert len(set(dep_sets)) == 3
    assert len(set(app_module_sets)) == 3

    all_reused_caps: set[str] = set()
    for report in reports:
        ws = Path(report.workspace_path)
        assert ws.is_dir()
        assert (ws / "DESIGN.md").is_file()
        assert (ws / "assembly.manifest.json").is_file()
        assert (ws / "build_report.json").is_file()

        # Independent verification succeeded with executed pytest
        assert report.tests_passed is True
        assert report.verification.verified is True
        assert report.verification.test_execution.executed is True
        assert report.verification.test_execution.returncode == 0
        assert report.verification.test_execution.passed_count >= 1
        assert report.verification.test_execution.failed_count == 0

        # Build report distinguishes reused, adapted, and generated code
        inv = report.code_inventory
        assert inv.reused_capability_count >= 4
        assert inv.adapted_file_count == inv.reused_capability_count
        assert inv.generated_file_count >= 6
        assert inv.adapted_lines > 0
        assert inv.generated_lines > 0

        reused_names = {c.capability_name for c in inv.reused}
        assert reused_names.issubset(L3_EXPECTED_POOL)
        all_reused_caps.update(reused_names)

        # Persisted build_report.json matches in-memory code inventory
        disk_report = json.loads((ws / "build_report.json").read_text(encoding="utf-8"))
        assert disk_report["tests_passed"] is True
        assert len(disk_report["code_inventory"]["reused"]) == inv.reused_capability_count
        assert len(disk_report["code_inventory"]["adapted"]) == inv.adapted_file_count
        assert len(disk_report["code_inventory"]["generated"]) == inv.generated_file_count

    # Across the 3 proving builds, all 8 L3-verified ENVIOR capabilities are reused
    assert all_reused_caps == L3_EXPECTED_POOL


def test_factory_never_sets_tests_passed_without_executing_tests(tmp_path: Path) -> None:
    spec = FactoryProjectSpec(
        project_name="UnverifiedOps",
        requirements=["Relational migrations", "RBAC", "Audit reporting"],
    )
    report = build_multi_arch_project(spec, tmp_path, run_verification=False)

    assert report.tests_passed is False
    assert report.verification.verified is False
    assert report.verification.test_execution.executed is False
    assert report.verification.verification_status == "not_executed"

    # Running independent verification afterward executes tests and flips to passed
    verified = verify_generated_workspace(Path(report.workspace_path), execute_tests=True)
    assert verified.test_execution.executed is True
    assert verified.tests_passed is True
    assert verified.verified is True


def test_independent_verifier_catches_failing_generated_tests(tmp_path: Path) -> None:
    spec = FactoryProjectSpec(
        project_name="BrokenFlow",
        requirements=["Event-driven durable queue", "Idempotency", "DLQ recovery"],
    )
    report = build_multi_arch_project(spec, tmp_path, run_verification=False)
    ws = Path(report.workspace_path)
    (ws / "tests" / "test_domain_workflow.py").write_text(
        "def test_intentional_failure() -> None:\n    assert 1 == 2\n",
        encoding="utf-8",
    )

    verified = verify_generated_workspace(ws, execute_tests=True)
    assert verified.test_execution.executed is True
    assert verified.test_execution.returncode != 0
    assert verified.test_execution.failed_count >= 1
    assert verified.tests_passed is False
    assert verified.verified is False
    assert verified.verification_status == "failed"


def test_control_plane_multi_arch_factory_api(tmp_path: Path, monkeypatch) -> None:
    routes_path = (
        Path(__file__).resolve().parents[1] / "apps" / "control-plane" / "app" / "factory_routes.py"
    )
    spec = importlib.util.spec_from_file_location("p3_06_factory_routes", routes_path)
    assert spec is not None and spec.loader is not None
    factory_routes = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = factory_routes
    spec.loader.exec_module(factory_routes)

    monkeypatch.setattr(factory_routes, "_DEFAULT_OUTPUT_ROOT", tmp_path.resolve())
    api_app = FastAPI()
    api_app.include_router(factory_routes.router)
    client = TestClient(api_app)

    sel_resp = client.post(
        "/api/v1/factory/multi-arch/select",
        json={
            "project_name": "KnowledgeHub",
            "requirements": [
                "Vector retrieval",
                "Model routing fallback",
                "Guardrails and telemetry",
            ],
        },
    )
    assert sel_resp.status_code == 200
    assert sel_resp.json()["architecture_class"] == "ai_knowledge"

    build_resp = client.post(
        "/api/v1/factory/multi-arch/build",
        json={
            "project_name": "KnowledgeHub",
            "requirements": [
                "Vector retrieval",
                "Model routing fallback",
                "Guardrails and telemetry",
            ],
            "run_verification": True,
        },
    )
    assert build_resp.status_code == 201
    built = build_resp.json()
    assert built["architecture_class"] == "ai_knowledge"
    assert built["tests_passed"] is True
    assert built["code_inventory"]["reused_capability_count"] >= 4

    verify_resp = client.post(
        "/api/v1/factory/multi-arch/verify",
        json={"project_slug": built["project_slug"], "execute_tests": True},
    )
    assert verify_resp.status_code == 200
    assert verify_resp.json()["verified"] is True
    assert verify_resp.json()["tests_passed"] is True
