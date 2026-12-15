"""P3-07: Unit and API tests for the Existing-Project Evolution Engine."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from packages.common_models.evolution import (
    EvolutionScope,
    ProposedFileChange,
    TestExecutionEvidence,
)
from workers.foundry.evolution import ExistingProjectEvolutionEngine, plan_project_evolution

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "apps" / "control-plane"))
from app.main import app  # noqa: E402


def _create_sample_repo(root: Path) -> Path:
    """Create a realistic multi-module Python repository for evolution testing."""
    (root / "LICENSE").write_text("MIT License\nPermission is hereby granted, free of charge.\n", encoding="utf-8")
    (root / "app").mkdir()
    (root / "app" / "__init__.py").write_text("", encoding="utf-8")
    (root / "app" / "models.py").write_text(
        "from pydantic import BaseModel\n\n"
        "class Invoice(BaseModel):\n"
        "    invoice_id: str\n"
        "    amount_cents: int\n",
        encoding="utf-8",
    )
    (root / "app" / "billing.py").write_text(
        "from app.models import Invoice\n\n"
        "def compute_total(invoice: Invoice) -> int:\n"
        "    return invoice.amount_cents\n",
        encoding="utf-8",
    )
    (root / "app" / "routes.py").write_text(
        "from fastapi import APIRouter\n"
        "from app.billing import compute_total\n"
        "from app.models import Invoice\n\n"
        "router = APIRouter()\n\n"
        "@router.post('/invoices/total')\n"
        "def total_endpoint(inv: Invoice) -> dict:\n"
        "    return {'total': compute_total(inv)}\n",
        encoding="utf-8",
    )
    (root / "app" / "untested_helper.py").write_text(
        "def format_currency(cents: int) -> str:\n"
        "    return f'${cents / 100:.2f}'\n",
        encoding="utf-8",
    )
    (root / "tests").mkdir()
    (root / "tests" / "test_billing.py").write_text(
        "from app.billing import compute_total\n"
        "from app.models import Invoice\n\n"
        "def test_compute_total_basic():\n"
        "    assert compute_total(Invoice(invoice_id='1', amount_cents=500)) == 500\n\n"
        "def test_compute_total_zero():\n"
        "    assert compute_total(Invoice(invoice_id='2', amount_cents=0)) == 0\n",
        encoding="utf-8",
    )
    return root


def test_baseline_architecture_and_behavior_inventory(tmp_path: Path) -> None:
    repo = _create_sample_repo(tmp_path)
    engine = ExistingProjectEvolutionEngine()

    baseline = engine.capture_baseline(repo, project_name="billing-service")
    assert baseline.project_name == "billing-service"
    assert baseline.baseline_id.startswith("base-")
    assert baseline.security_passed is True
    assert "app/billing.py" in baseline.file_hashes
    assert "app/routes.py" in baseline.file_hashes
    layers = {layer.layer for layer in baseline.architecture_layers}
    assert "tests" in layers
    assert "api" in layers or "core_modules" in layers

    inventory = engine.inventory_existing_behavior(repo, baseline)
    assert inventory.captured_before_changes is True
    assert "tests/test_billing.py" in inventory.test_files
    test_ids = {tc.test_id for tc in inventory.test_cases}
    assert "tests/test_billing.py::test_compute_total_basic" in test_ids
    assert "tests/test_billing.py::test_compute_total_zero" in test_ids
    assert "app/untested_helper.py" in inventory.untested_modules
    assert any("/invoices/total" in api for api in inventory.public_apis)


def test_change_impact_analysis_and_out_of_scope_detection(tmp_path: Path) -> None:
    repo = _create_sample_repo(tmp_path)
    engine = ExistingProjectEvolutionEngine()
    baseline = engine.capture_baseline(repo, project_name="billing-service")
    inventory = engine.inventory_existing_behavior(repo, baseline)

    # Approve only app/billing.py; app/routes.py imports app/billing.py so it is transitively impacted
    scope = EvolutionScope(
        goal="Add tax calculation to billing",
        approved_paths=["app/billing.py", "tests/test_billing.py"],
        target_modules=["app/billing.py"],
    )
    impact = engine.analyze_change_impact(baseline, inventory, scope)
    assert impact.directly_affected_files == ["app/billing.py"]
    assert "app/routes.py" in impact.transitively_affected_files
    assert "app/routes.py" in impact.out_of_scope_impacts
    assert "tests/test_billing.py" in impact.affected_tests
    assert impact.risk_level in {"high", "critical"}


def test_migration_plan_rollback_and_incremental_prs(tmp_path: Path) -> None:
    repo = _create_sample_repo(tmp_path)
    scope = EvolutionScope(
        goal="Refactor billing and currency formatting",
        approved_paths=["app/billing.py", "app/untested_helper.py", "tests/"],
        target_modules=["app/billing.py", "app/untested_helper.py"],
        max_files_per_pr=1,
    )
    plan = plan_project_evolution(repo, project_name="billing-service", scope=scope)

    assert plan["project_name"] == "billing-service"
    assert plan["behavior_inventory"]["captured_before_changes"] is True
    assert len(plan["migration_plan"]) >= 3
    # Untested helper triggers a baseline characterization tests step first
    assert plan["migration_plan"][0]["change_type"] == "baseline_tests"
    assert plan["rollback_plan"]["verified_ready"] is True
    assert len(plan["rollback_plan"]["restore_commands"]) >= 1
    assert "app/billing.py" in plan["rollback_plan"]["affected_file_checksums"]

    # Incremental PRs respect max_files_per_pr=1 and chain dependencies
    prs = plan["incremental_prs"]
    assert len(prs) >= 2
    for idx, pr in enumerate(prs, start=1):
        assert pr["pr_index"] == idx
        assert len(pr["scope_files"]) <= 1
        assert pr["rollback_instructions"]
        if idx > 1:
            assert pr["depends_on_pr_indices"] == [idx - 1]


def test_regression_protection_enforces_scope_test_preservation_and_new_tests(
    tmp_path: Path,
) -> None:
    repo = _create_sample_repo(tmp_path)
    engine = ExistingProjectEvolutionEngine()
    baseline = engine.capture_baseline(repo, project_name="billing-service")
    inventory = engine.inventory_existing_behavior(repo, baseline)

    scope = EvolutionScope(
        goal="Update billing calculation",
        approved_paths=["app/billing.py", "tests/"],
        forbidden_paths=["app/routes.py"],
        obsolete_tests={
            "tests/test_billing.py::test_compute_total_zero": "Replaced by parametrized zero/negative test"
        },
        require_new_tests=True,
    )

    # 1. Violates scope (forbidden path), removes non-obsolete test, and adds no new tests
    bad_report = engine.validate_changes(
        baseline=baseline,
        inventory=inventory,
        scope=scope,
        proposed_changes=[
            ProposedFileChange(path="app/routes.py", change_type="modified"),
            ProposedFileChange(
                path="tests/test_billing.py",
                change_type="modified",
                removed_tests=["tests/test_billing.py::test_compute_total_basic"],
            ),
        ],
        after_security_finding_count=baseline.security_finding_count + 1,
    )
    assert bad_report.passed is False
    assert any("app/routes.py" in v for v in bad_report.scope_violations)
    assert "tests/test_billing.py::test_compute_total_basic" in bad_report.removed_tests
    assert bad_report.security_regressions

    # 2. Modifying source without adding any new tests is blocked
    no_tests_report = engine.validate_changes(
        baseline=baseline,
        inventory=inventory,
        scope=scope,
        proposed_changes=[
            ProposedFileChange(path="app/billing.py", change_type="modified"),
        ],
    )
    assert no_tests_report.passed is False
    assert "app/billing.py" in no_tests_report.uncovered_source_changes

    # 3. Scoped source change + authorized obsolete test removal + new test passes
    good_report = engine.validate_changes(
        baseline=baseline,
        inventory=inventory,
        scope=scope,
        proposed_changes=[
            ProposedFileChange(path="app/billing.py", change_type="modified"),
            ProposedFileChange(
                path="tests/test_billing.py",
                change_type="modified",
                removed_tests=["tests/test_billing.py::test_compute_total_zero"],
                added_tests=["tests/test_billing.py::test_compute_total_with_tax"],
            ),
        ],
        after_security_finding_count=baseline.security_finding_count,
    )
    assert good_report.passed is True
    assert good_report.scope_violations == []
    assert good_report.removed_tests == []
    assert "tests/test_billing.py::test_compute_total_zero" in good_report.authorized_obsolete_tests
    assert good_report.new_test_count == 1


def test_before_after_evidence_real_repo_mutation_and_no_fabricated_test_pass(
    tmp_path: Path,
) -> None:
    repo = _create_sample_repo(tmp_path)
    engine = ExistingProjectEvolutionEngine()
    scope = EvolutionScope(
        goal="Support tax rate in compute_total",
        approved_paths=["app/billing.py", "tests/"],
        target_modules=["app/billing.py"],
    )

    before_baseline = engine.capture_baseline(repo, project_name="billing-service")
    before_inventory = engine.inventory_existing_behavior(repo, before_baseline)

    # Apply a clean, scoped change with preserved existing tests + a new test
    (repo / "app" / "billing.py").write_text(
        "from app.models import Invoice\n\n"
        "def compute_total(invoice: Invoice, tax_bps: int = 0) -> int:\n"
        "    return invoice.amount_cents + (invoice.amount_cents * tax_bps) // 10000\n",
        encoding="utf-8",
    )
    (repo / "tests" / "test_billing.py").write_text(
        "from app.billing import compute_total\n"
        "from app.models import Invoice\n\n"
        "def test_compute_total_basic():\n"
        "    assert compute_total(Invoice(invoice_id='1', amount_cents=500)) == 500\n\n"
        "def test_compute_total_zero():\n"
        "    assert compute_total(Invoice(invoice_id='2', amount_cents=0)) == 0\n\n"
        "def test_compute_total_with_tax():\n"
        "    assert compute_total(Invoice(invoice_id='3', amount_cents=1000), tax_bps=1000) == 1100\n",
        encoding="utf-8",
    )

    # Without test_execution, tests_passed MUST remain None (never fabricated as True)
    evidence_no_exec = engine.collect_before_after_evidence(
        before_baseline=before_baseline,
        before_inventory=before_inventory,
        after_repo_path=repo,
        project_name="billing-service",
        scope=scope,
    )
    assert evidence_no_exec.tests_passed is None
    assert evidence_no_exec.evidence_verdict == "approved"
    assert "app/billing.py" in evidence_no_exec.files_modified
    assert "tests/test_billing.py::test_compute_total_basic" in evidence_no_exec.tests_preserved
    assert "tests/test_billing.py::test_compute_total_with_tax" in evidence_no_exec.tests_added
    assert evidence_no_exec.tests_removed == []

    # With actual test execution passing
    evidence_passed = engine.collect_before_after_evidence(
        before_baseline=before_baseline,
        before_inventory=before_inventory,
        after_repo_path=repo,
        project_name="billing-service",
        scope=scope,
        test_execution=TestExecutionEvidence(
            executed=True,
            command="pytest",
            passed_count=3,
            failed_count=0,
            exit_code=0,
        ),
    )
    assert evidence_passed.tests_passed is True
    assert evidence_passed.evidence_verdict == "approved"

    # Mutate an out-of-scope file -> evidence must block
    (repo / "app" / "routes.py").write_text("# unauthorized edit\n", encoding="utf-8")
    evidence_blocked = engine.collect_before_after_evidence(
        before_baseline=before_baseline,
        before_inventory=before_inventory,
        after_repo_path=repo,
        project_name="billing-service",
        scope=scope,
    )
    assert evidence_blocked.scope_compliance_passed is False
    assert evidence_blocked.evidence_verdict == "blocked"
    assert evidence_blocked.blocking_reasons


def test_control_plane_evolution_endpoints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ENVIOR_APPROVED_WORKSPACE_ROOTS", str(tmp_path))
    repo = _create_sample_repo(tmp_path)
    client = TestClient(app)
    headers = {"X-User-Role": "platform_admin"}

    scope_payload = {
        "goal": "Evolve billing safely",
        "approved_paths": ["app/billing.py", "tests/"],
        "target_modules": ["app/billing.py"],
    }
    plan_resp = client.post(
        "/api/v1/compositions/evolution/plan",
        headers=headers,
        json={"repo_path": str(repo), "project_name": "billing-service", "scope": scope_payload},
    )
    assert plan_resp.status_code == 200
    plan = plan_resp.json()
    assert plan["baseline"]["baseline_id"].startswith("base-")
    assert plan["rollback_plan"]["verified_ready"] is True

    # Validate proposed changes via API
    val_resp = client.post(
        "/api/v1/compositions/evolution/validate",
        headers=headers,
        json={
            "baseline": plan["baseline"],
            "behavior_inventory": plan["behavior_inventory"],
            "scope": scope_payload,
            "proposed_changes": [
                {"path": "app/billing.py", "change_type": "modified"},
                {
                    "path": "tests/test_billing.py",
                    "change_type": "modified",
                    "added_tests": ["tests/test_billing.py::test_new_behavior"],
                },
            ],
        },
    )
    assert val_resp.status_code == 200
    assert val_resp.json()["passed"] is True

    # Collect before/after evidence via API
    ev_resp = client.post(
        "/api/v1/compositions/evolution/evidence",
        headers=headers,
        json={
            "project_name": "billing-service",
            "after_repo_path": str(repo),
            "before_baseline": plan["baseline"],
            "before_inventory": plan["behavior_inventory"],
            "scope": scope_payload,
            "rollback_plan": plan["rollback_plan"],
        },
    )
    assert ev_resp.status_code == 200
    assert ev_resp.json()["evidence_verdict"] == "approved"
