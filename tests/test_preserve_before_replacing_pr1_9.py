"""PR 1.9 — Preserve before replacing unit and API integration tests."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

CONTROL_PLANE_DIR = Path(__file__).resolve().parents[1] / "apps" / "control-plane"
if str(CONTROL_PLANE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE_DIR))

from app.preserve_before_replacing_engine import (  # noqa: E402
    PreserveBeforeReplacingEngine,
)

from app.main import app  # noqa: E402

client = TestClient(app)


def test_targeted_repair_passes_preservation_guard() -> None:
    engine = PreserveBeforeReplacingEngine()
    result = engine.evaluate_proposal(
        proposal_title="Fix validation bug in intake handler",
        files_modified=2,
        files_deleted=0,
        total_module_files=12,
    )
    assert result["verdict"] == "PRESERVE_PASS"
    assert result["violations"] == []


def test_removed_api_endpoint_without_compat_layer_requires_compat() -> None:
    engine = PreserveBeforeReplacingEngine()
    result = engine.evaluate_proposal(
        proposal_title="Drop legacy v1 endpoint",
        files_modified=1,
        files_deleted=0,
        total_module_files=10,
        removed_endpoints=["POST /api/v1/legacy-intake"],
        has_compatibility_layer=False,
    )
    assert result["verdict"] == "REQUIRES_COMPAT_LAYER"
    codes = {v["code"] for v in result["violations"]}
    assert "API_CONTRACT_BREAK" in codes


def test_destructive_db_change_without_migration_is_blocked() -> None:
    engine = PreserveBeforeReplacingEngine()
    result = engine.evaluate_proposal(
        proposal_title="Drop unused column directly",
        db_operations=["DROP COLUMN legacy_status"],
        has_planned_migration=False,
    )
    assert result["verdict"] == "BLOCKED_REWRITE_RISK"
    codes = {v["code"] for v in result["violations"]}
    assert "UNPLANNED_DESTRUCTIVE_DB_CHANGE" in codes


def test_wholesale_rewrite_deletion_ratio_is_blocked() -> None:
    engine = PreserveBeforeReplacingEngine()
    result = engine.evaluate_proposal(
        proposal_title="Rewrite entire module from scratch",
        files_modified=2,
        files_deleted=6,
        total_module_files=10,
    )
    assert result["verdict"] == "BLOCKED_REWRITE_RISK"
    codes = {v["code"] for v in result["violations"]}
    assert "REWRITE_FROM_SCRATCH_RISK" in codes


def test_compatibility_layer_lifecycle_and_safe_retirement() -> None:
    engine = PreserveBeforeReplacingEngine()
    created = engine.register_compatibility_layer(
        name="Legacy Webhook Shim",
        legacy_contract="POST /hooks/v1/movingon",
        target_contract="POST /api/v1/integrations/movingon/events",
        migration_id="mig-2026-04-webhook-shim",
    )
    assert created["status"] == "active"

    # Retiring without verified migration must fail
    try:
        engine.retire_compatibility_layer(created["layer_id"], migration_verified=False)
        raise AssertionError("Expected ValueError when migration_verified=False")
    except ValueError:
        pass

    retired = engine.retire_compatibility_layer(
        created["layer_id"], migration_verified=True
    )
    assert retired["status"] == "retired"
    assert retired["retired_at"] is not None


def test_live_control_plane_preservation_routes() -> None:
    summary_res = client.get("/api/v1/preservation/summary")
    assert summary_res.status_code == 200
    summary = summary_res.json()
    assert summary["pr_code"] == "PR 1.9"
    assert summary["active_compatibility_layers"] >= 1

    eval_res = client.post(
        "/api/v1/preservation/evaluate",
        json={
            "proposal_title": "Incremental adapter for donation payload",
            "files_modified": 2,
            "files_deleted": 0,
            "total_module_files": 10,
            "removed_endpoints": ["POST /api/v1/old-donations"],
            "has_compatibility_layer": True,
        },
    )
    assert eval_res.status_code == 200
    assert eval_res.json()["verdict"] == "PRESERVE_PASS"

    list_res = client.get("/api/v1/preservation/evaluations")
    assert list_res.status_code == 200
    assert len(list_res.json()["evaluations"]) >= 1

    layer_res = client.post(
        "/api/v1/preservation/compatibility-layers",
        json={
            "name": "API v1 Compatibility Shim",
            "legacy_contract": "GET /api/v1/items",
            "target_contract": "GET /api/v2/resources",
            "migration_id": "mig-pr1-9",
        },
    )
    assert layer_res.status_code == 200
    layer_id = layer_res.json()["layer_id"]

    fail_retire = client.post(
        f"/api/v1/preservation/compatibility-layers/{layer_id}/retire",
        json={"migration_verified": False},
    )
    assert fail_retire.status_code == 400

    ok_retire = client.post(
        f"/api/v1/preservation/compatibility-layers/{layer_id}/retire",
        json={"migration_verified": True},
    )
    assert ok_retire.status_code == 200
    assert ok_retire.json()["status"] == "retired"
