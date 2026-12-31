"""P4-01 — Independent Verifier Evidence-Contract Redesign tests.

Verifies every P4-01 requirement and acceptance criterion:
1. All 18 minimum independent gates execute independently with provenance and artifact hashes.
2. Seeding a defect for EACH of the 18 gates causes that exact gate to fail.
3. Removing evidence for EACH of the 18 gates prevents it from passing (not_run / failed).
4. Unrelated gate success can never cause a pass (no shared base_ok).
5. Acceptance criteria cannot auto-verify from generic /health.
6. Builder output is treated strictly as an untrusted claim.
7. Verifier runs cleanly against the 3 proving projects with honest evidence reporting.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from packages.envior_integration.handoff_contract import DiscoveryHandoffContract
from workers.foundry.project_aware_builder import ProjectAwareEnviorBuilder
from workers.testing.independent_product_verifier import (
    EVIDENCE_CONTRACT_GATES,
    GATE_REGISTRY,
    VERIFIER_TOOL_NAME,
    VERIFIER_TOOL_VERSION,
    AcceptanceCriterionEvidence,
    BuilderClaim,
    GateArtifact,
    GateCheckResult,
    GateStatus,
    IndependentProductVerifier,
)

COMPLIANT_MAIN_PY = '''"""Compliant proving workspace app for P4-01 tests."""
import logging
import sqlite3
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse

logger = logging.getLogger("compliant_app")
app = FastAPI(title="Compliant Inventory App")


def init_db(db_path: str = ":memory:") -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE IF NOT EXISTS inventory (id INTEGER PRIMARY KEY, sku TEXT)")
    return conn


@app.get("/health")
def health():
    logger.info("health check")
    return {"status": "ok", "version": "1.0.0"}


@app.get("/api/v1/inventory")
def list_inventory(x_tenant_id: str = Header(default="tenant-1")):
    if not x_tenant_id:
        raise HTTPException(status_code=401, detail="missing tenant")
    try:
        return {"tenant_id": x_tenant_id, "items": [{"sku": "SKU-1"}]}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/", response_class=HTMLResponse)
def ui():
    return (
        '<!doctype html><html lang="en"><head>'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<style>@media (max-width: 600px) { main { display: grid; } }</style>'
        "</head><body><main><h1>Inventory Control</h1>"
        '<img src="/logo.png" alt="Inventory Logo">'
        '<label for="sku">SKU</label><input id="sku" type="text">'
        '<button type="button">Refresh Inventory</button>'
        "</main></body></html>"
    )
'''


def _create_compliant_workspace(ws: Path) -> None:
    (ws / "app").mkdir(parents=True, exist_ok=True)
    (ws / "tests").mkdir(parents=True, exist_ok=True)
    (ws / "app" / "__init__.py").write_text("", encoding="utf-8")
    (ws / "app" / "main.py").write_text(COMPLIANT_MAIN_PY, encoding="utf-8")
    (ws / "tests" / "test_unit.py").write_text(
        "def test_unit_ok():\n    assert 1 + 1 == 2\n", encoding="utf-8"
    )
    (ws / "tests" / "test_integration.py").write_text(
        "def test_integration_ok():\n    assert True\n", encoding="utf-8"
    )
    (ws / "tests" / "test_e2e_journey.py").write_text(
        "def test_e2e_journey_ok():\n    assert True\n", encoding="utf-8"
    )
    (ws / "DESIGN.md").write_text("# Design System\n", encoding="utf-8")
    (ws / "Dockerfile").write_text("FROM python:3.12-slim\n", encoding="utf-8")
    (ws / "assembly.manifest.json").write_text(
        json.dumps(
            {
                "project_slug": ws.name,
                "version": "1.0.0",
                "rollback_strategy": "previous-image-tag",
                "reused_capabilities": [
                    {
                        "capability_name": "instructor-data-models",
                        "license_id": "MIT",
                        "source_sha256": hashlib.sha256(b"instructor-data-models").hexdigest(),
                    }
                ],
            }
        ),
        encoding="utf-8",
    )


def _make_valid_gate_result(gate_id: str) -> GateCheckResult:
    digest = hashlib.sha256(f"{gate_id}-artifact".encode()).hexdigest()
    return GateCheckResult(
        gate_id=gate_id,
        status=GateStatus.PASSED,
        inputs={"gate": gate_id},
        expected_result=f"{gate_id} passes",
        actual_result=f"{gate_id} verified",
        artifacts=[GateArtifact(name=f"{gate_id}.json", sha256=digest, size_bytes=32)],
        artifact_hash=digest,
        evidence_summary=f"{gate_id} passed independently",
    )


def test_all_18_minimum_gates_registered_and_compliant_workspace_passes(tmp_path: Path) -> None:
    assert len(EVIDENCE_CONTRACT_GATES) == 18
    assert set(GATE_REGISTRY.keys()) == set(EVIDENCE_CONTRACT_GATES)

    ws = tmp_path / "compliant-app"
    _create_compliant_workspace(ws)

    report = IndependentProductVerifier().verify_workspace_evidence_contract(
        project_slug="compliant-app",
        workspace_dir=ws,
        acceptance_criteria=["Expose inventory endpoint with tenant isolation"],
    )

    assert report.approved is True, (
        f"Expected approval; failed={report.failed_gates}, not_run={report.not_run_gates}, "
        f"unmet={report.unmet_acceptance_criteria}"
    )
    assert len(report.passed_gates) == 18
    assert not report.failed_gates
    assert not report.not_run_gates
    assert report.provenance.tool_name == VERIFIER_TOOL_NAME
    assert report.provenance.tool_version == VERIFIER_TOOL_VERSION
    assert report.provenance.commit
    assert report.provenance.timestamp
    assert "python_version" in report.provenance.environment
    assert len(report.provenance.artifact_hash) == 64

    for gate_id in EVIDENCE_CONTRACT_GATES:
        res = report.gate_results[gate_id]
        assert res.status == GateStatus.PASSED
        assert res.artifacts, f"{gate_id} missing artifacts"
        assert len(res.artifact_hash) == 64


def _seed_defect_for_gate(ws: Path, gate_id: str) -> list[str]:
    """Mutate a compliant workspace to seed a targeted defect for exactly ``gate_id``."""
    criteria = ["Expose inventory endpoint with tenant isolation"]
    main_path = ws / "app" / "main.py"
    main_src = main_path.read_text(encoding="utf-8")
    manifest_path = ws / "assembly.manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    if gate_id == "requirement_coverage":
        return ["Quantum cryogenic spacecraft telemetry encryption"]
    if gate_id == "build_dependency_integrity":
        main_path.write_text("def broken_syntax(:\n    pass\n", encoding="utf-8")
    elif gate_id == "unit_tests":
        (ws / "tests" / "test_unit.py").write_text(
            "def test_unit_fail():\n    assert False\n", encoding="utf-8"
        )
    elif gate_id == "integration_tests":
        (ws / "tests" / "test_integration.py").write_text(
            "def test_int_fail():\n    assert False\n", encoding="utf-8"
        )
    elif gate_id == "e2e_user_journeys":
        (ws / "tests" / "test_e2e_journey.py").write_text(
            "def test_e2e_fail():\n    assert False\n", encoding="utf-8"
        )
    elif gate_id == "api_contracts":
        main_path.write_text(
            main_src.replace('"/api/v1/inventory"', '"/internal-only"'), encoding="utf-8"
        )
    elif gate_id == "persistence_migrations":
        main_path.write_text(
            main_src.replace("import sqlite3\n", "")
            .replace("sqlite3.connect(db_path)", "None")
            .replace("sqlite3.Connection", "object")
            .replace(
                "CREATE TABLE IF NOT EXISTS inventory (id INTEGER PRIMARY KEY, sku TEXT)", "noop"
            ),
            encoding="utf-8",
        )
    elif gate_id == "auth_authorization":
        main_path.write_text(
            main_src.replace('x_tenant_id: str = Header(default="tenant-1")', "")
            .replace(
                'if not x_tenant_id:\n        raise HTTPException(status_code=401, detail="missing tenant")\n',
                "",
            )
            .replace('"tenant_id": x_tenant_id, ', ""),
            encoding="utf-8",
        )
    elif gate_id == "security_vulnerability":
        main_path.write_text(main_src + "\ndef _unsafe(x):\n    return eval(x)\n", encoding="utf-8")
    elif gate_id == "privacy_secret_handling":
        main_path.write_text(main_src + '\nAWS_KEY = "AKIAIOSFODNN7EXAMPLE"\n', encoding="utf-8")
    elif gate_id == "accessibility":
        main_path.write_text(
            main_src.replace('lang="en"', "").replace('alt="Inventory Logo"', ""),
            encoding="utf-8",
        )
    elif gate_id == "responsive_cross_browser":
        main_path.write_text(
            main_src.replace(
                '<meta name="viewport" content="width=device-width, initial-scale=1">', ""
            ).replace("@media (max-width: 600px) { main { display: grid; } }", ""),
            encoding="utf-8",
        )
    elif gate_id == "performance_resource_limits":
        main_path.write_text(
            "import time\n" + main_src.replace('logger.info("health check")', "time.sleep(0.6)"),
            encoding="utf-8",
        )
    elif gate_id == "reliability_retries_recovery":
        main_path.write_text(
            main_src.replace("HTTPException", "RuntimeError")
            .replace("try:\n        return", "if True:\n        return")
            .replace(
                "except Exception as exc:\n        raise RuntimeError(status_code=500, detail=str(exc)) from exc",
                "",
            ),
            encoding="utf-8",
        )
    elif gate_id == "reproducibility_provenance":
        (ws / "DESIGN.md").unlink()
    elif gate_id == "license_compliance":
        manifest["reused_capabilities"][0]["license_id"] = "AGPL-3.0"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    elif gate_id == "deployment_rollback":
        (ws / "Dockerfile").unlink()
        manifest.pop("version", None)
        manifest.pop("rollback_strategy", None)
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    elif gate_id == "observability_operational_readiness":
        main_path.write_text(
            main_src.replace("import logging\n", "")
            .replace('logger = logging.getLogger("compliant_app")\n', "")
            .replace('    logger.info("health check")\n', ""),
            encoding="utf-8",
        )
    else:
        raise AssertionError(f"Unhandled gate_id: {gate_id}")
    return criteria


@pytest.mark.parametrize("seeded_gate", EVIDENCE_CONTRACT_GATES)
def test_seeded_defect_fails_exact_gate(tmp_path: Path, seeded_gate: str) -> None:
    ws = tmp_path / f"defect-{seeded_gate}"
    _create_compliant_workspace(ws)
    criteria = _seed_defect_for_gate(ws, seeded_gate)

    report = IndependentProductVerifier().verify_workspace_evidence_contract(
        project_slug=ws.name,
        workspace_dir=ws,
        acceptance_criteria=criteria,
    )

    assert report.approved is False
    assert report.gate_results[seeded_gate].status == GateStatus.FAILED, (
        f"Expected seeded gate '{seeded_gate}' to FAIL, got {report.gate_results[seeded_gate].status}"
    )
    assert seeded_gate in report.failed_gates
    # Prove unrelated gates still run independently (no shared base_ok short-circuit).
    unrelated_passed = [g for g in report.passed_gates if g != seeded_gate]
    assert len(unrelated_passed) >= 5


@pytest.mark.parametrize("removed_gate", EVIDENCE_CONTRACT_GATES)
def test_removed_evidence_cannot_pass_any_gate(removed_gate: str) -> None:
    verifier = IndependentProductVerifier()

    # Case 1: Gate omitted entirely -> must become NOT_RUN and reject report.
    partial_gates = {
        g: _make_valid_gate_result(g) for g in EVIDENCE_CONTRACT_GATES if g != removed_gate
    }
    report_missing = verifier.verify_evidence_contract(
        project_slug="missing-ev-app",
        gate_results=partial_gates,
    )
    assert report_missing.approved is False
    assert report_missing.gate_results[removed_gate].status == GateStatus.NOT_RUN
    assert removed_gate in report_missing.not_run_gates
    assert removed_gate not in report_missing.passed_gates

    # Case 2: Gate claims PASSED but has empty artifacts/hash -> must downgrade to FAILED.
    forged_gates = {g: _make_valid_gate_result(g) for g in EVIDENCE_CONTRACT_GATES}
    forged_gates[removed_gate] = GateCheckResult(
        gate_id=removed_gate,
        status=GateStatus.PASSED,
        expected_result="pass",
        actual_result="claimed pass without artifact",
        artifacts=[],
        artifact_hash="",
        evidence_summary="no artifact provided",
    )
    report_forged = verifier.verify_evidence_contract(
        project_slug="forged-ev-app",
        gate_results=forged_gates,
    )
    assert report_forged.approved is False
    assert report_forged.gate_results[removed_gate].status == GateStatus.FAILED
    assert removed_gate in report_forged.failed_gates


def test_acceptance_criteria_cannot_auto_verify_from_generic_health() -> None:
    verifier = IndependentProductVerifier()
    all_gates = {g: _make_valid_gate_result(g) for g in EVIDENCE_CONTRACT_GATES}
    criterion = "Multi-tenant billing ledger reconciles invoices"
    health_only_ev = {
        criterion: AcceptanceCriterionEvidence(
            criterion=criterion,
            status=GateStatus.PASSED,
            supporting_gate_ids=["deployment_rollback"],
            evidence_artifact_hashes=[all_gates["deployment_rollback"].artifact_hash],
            reason="GET /health returned 200",
        )
    }

    report = verifier.verify_evidence_contract(
        project_slug="health-only-ac-app",
        gate_results=all_gates,
        acceptance_criteria=[criterion],
        acceptance_evidence=health_only_ev,
    )
    assert report.approved is False
    assert criterion in report.unmet_acceptance_criteria
    assert report.acceptance_results[0].status == GateStatus.FAILED


def test_builder_claims_are_untrusted_and_disputed_when_verifier_fails(tmp_path: Path) -> None:
    ws = tmp_path / "untrusted-builder-app"
    _create_compliant_workspace(ws)
    # Seed a security defect and remove e2e tests
    (ws / "app" / "main.py").write_text(
        COMPLIANT_MAIN_PY + "\ndef backdoor(x): return eval(x)\n", encoding="utf-8"
    )
    (ws / "tests" / "test_e2e_journey.py").unlink()

    # Builder falsely claims every single gate passed.
    builder_claims = [
        BuilderClaim(gate_id=g, claimed_passed=True, claim_summary="builder says all green")
        for g in EVIDENCE_CONTRACT_GATES
    ]
    report = IndependentProductVerifier().verify_workspace_evidence_contract(
        project_slug=ws.name,
        workspace_dir=ws,
        acceptance_criteria=["Expose inventory endpoint with tenant isolation"],
        builder_claims=builder_claims,
    )

    assert report.approved is False
    assert "security_vulnerability" in report.failed_gates
    assert "e2e_user_journeys" in report.not_run_gates
    assert len(report.untrusted_builder_claims) == 18
    assert "security_vulnerability" in report.disputed_builder_claims
    assert "e2e_user_journeys" in report.disputed_builder_claims


def test_verifier_runs_honestly_against_three_proving_projects(tmp_path: Path) -> None:
    """Run the redesigned 18-gate verifier against the 3 proving projects."""
    proving_projects = [
        (
            "biz-ops-inventory",
            "inv-p4-a",
            "opp-business-operations",
            ["Multi-tenant inventory management with warehouse persistence"],
        ),
        (
            "ai-research-workbench",
            "inv-p4-b",
            "opp-ai-research",
            ["AI research source ingestion with citation tracking and retrieval"],
        ),
        (
            "event-workflow-engine",
            "inv-p4-c",
            "opp-workflow-automation",
            ["Event-driven workflow automation with persistent retry state"],
        ),
    ]
    builder = ProjectAwareEnviorBuilder(workspaces_root=tmp_path)
    verifier = IndependentProductVerifier()

    for slug, inv_id, opp_id, reqs in proving_projects:
        handoff = DiscoveryHandoffContract(
            investigation_id=inv_id,
            opportunity_id=opp_id,
            problem_statement=f"Proving project: {opp_id}",
            research_questions=[f"How to architect {opp_id}?"],
            evidence_refs=[
                {
                    "evidence_id": "ev-1",
                    "source_id": "src-1",
                    "uri": "https://github.com/temporalio/temporal",
                    "reliability_score": 0.92,
                }
            ],
            validation={
                "confidence_score": 0.9,
                "triangulated_sources": 2,
                "uncertainty_notes": ["verified"],
            },
            affected_users=["engineering-teams"],
            requirements=reqs,
            architecture_docs={"overview": f"Architecture for {opp_id}"},
            acceptance_criteria=reqs,
            policies={"max_budget_usd": 5.0, "max_duration_minutes": 30},
        )
        build_ev = builder.build_from_handoff(handoff, project_slug=slug)
        report = verifier.verify_workspace_evidence_contract(
            project_slug=slug,
            workspace_dir=Path(build_ev.workspace_path),
            acceptance_criteria=reqs,
        )

        # Every single one of the 18 gates must be accounted for with provenance & hashes.
        assert set(report.gate_results.keys()) == set(EVIDENCE_CONTRACT_GATES)
        assert len(report.provenance.artifact_hash) == 64
        assert report.provenance.tool_name == VERIFIER_TOOL_NAME
        # Core gates that the builder actually satisfies must pass independently.
        assert report.gate_results["build_dependency_integrity"].status == GateStatus.PASSED
        assert report.gate_results["unit_tests"].status == GateStatus.PASSED
        assert report.gate_results["api_contracts"].status == GateStatus.PASSED
        assert report.gate_results["persistence_migrations"].status == GateStatus.PASSED
        assert report.gate_results["auth_authorization"].status == GateStatus.PASSED
        assert report.gate_results["license_compliance"].status == GateStatus.PASSED
        # Missing integration/e2e evidence in generated workspaces must NEVER falsely pass.
        assert report.gate_results["integration_tests"].status == GateStatus.NOT_RUN
        assert report.gate_results["e2e_user_journeys"].status == GateStatus.NOT_RUN
        assert report.approved is False
