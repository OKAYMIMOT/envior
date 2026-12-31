"""PR 1.12 — Modular Monolith First unit and live API tests."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

CONTROL_PLANE_DIR = Path(__file__).resolve().parents[1] / "apps" / "control-plane"
if str(CONTROL_PLANE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE_DIR))

from app.modular_monolith_engine import ModularMonolithEngine  # noqa: E402

from app.main import app  # noqa: E402

client = TestClient(app)


def test_overview_lists_canonical_modules_and_authoritative_core() -> None:
    engine = ModularMonolithEngine()
    overview = engine.get_overview()
    assert overview["principle"] == "Modular monolith first"
    assert overview["authoritative_security_module"] == "platform_core"
    assert overview["authoritative_tenant_module"] == "platform_core"
    assert overview["registered_module_count"] >= 5
    module_ids = {m["module_id"] for m in overview["modules"]}
    assert {
        "platform_core",
        "resource_engine",
        "operations_engine",
        "intelligence_engine",
        "integration_engine",
    } <= module_ids


def test_audit_detects_duplicated_security_and_rls_bypass(tmp_path: Path) -> None:
    # Create a clean module and a violating module
    bad_file = tmp_path / "resource_network_bad.py"
    bad_file.write_text(
        "import jwt\n"
        "def verify(tok):\n"
        "    return jwt.decode(tok, 'secret', algorithms=['HS256'])\n"
        "SQL = 'SET row_security = off'\n",
        encoding="utf-8",
    )

    engine = ModularMonolithEngine()
    report = engine.audit_directory(tmp_path)
    assert report.status == "violation"
    assert report.compliance_score < 100
    kinds = {v["kind"] for v in report.violations}
    assert "duplicated_security_logic" in kinds
    assert "duplicated_tenant_logic" in kinds


def test_audit_passes_clean_directory(tmp_path: Path) -> None:
    clean_file = tmp_path / "clean_service.py"
    clean_file.write_text(
        "def compute_total(a: int, b: int) -> int:\n    return a + b\n",
        encoding="utf-8",
    )
    engine = ModularMonolithEngine()
    report = engine.audit_directory(tmp_path)
    assert report.status == "compliant"
    assert report.compliance_score == 100
    assert report.violations == []


def test_split_evaluator_defaults_to_keep_monolith() -> None:
    engine = ModularMonolithEngine()
    result = engine.evaluate_microservice_split(
        service_name="donations-service",
        independent_scaling_required=False,
        hard_security_isolation_required=False,
        shared_database_tables=True,
        stable_contract_defined=False,
    )
    assert result.decision == "keep_monolith"
    assert len(result.reasons_for_monolith) >= 3
    assert len(result.required_prerequisites) >= 2


def test_split_evaluator_allows_justified_extraction() -> None:
    engine = ModularMonolithEngine()
    result = engine.evaluate_microservice_split(
        service_name="movingon-external-gateway",
        independent_scaling_required=True,
        hard_security_isolation_required=True,
        different_runtime_required=True,
        independent_team_release_cadence=True,
        shared_database_tables=False,
        stable_contract_defined=True,
    )
    assert result.decision == "justified_extraction"
    assert result.score >= 70


def test_live_api_endpoints_mounted_on_control_plane(tmp_path: Path) -> None:
    resp_overview = client.get("/api/v1/modular-monolith/overview")
    assert resp_overview.status_code == 200
    assert resp_overview.json()["principle"] == "Modular monolith first"

    resp_modules = client.get("/api/v1/modular-monolith/modules")
    assert resp_modules.status_code == 200
    assert resp_modules.json()["count"] >= 5

    resp_audit = client.post(
        "/api/v1/modular-monolith/audit",
        json={"target_path": str(tmp_path)},
    )
    assert resp_audit.status_code == 200
    assert resp_audit.json()["status"] == "compliant"

    resp_split = client.post(
        "/api/v1/modular-monolith/check-split",
        json={
            "service_name": "analytics-worker",
            "independent_scaling_required": False,
            "shared_database_tables": True,
        },
    )
    assert resp_split.status_code == 200
    assert resp_split.json()["decision"] == "keep_monolith"
