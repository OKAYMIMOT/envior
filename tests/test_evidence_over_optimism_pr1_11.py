"""Tests for PR 1.11 — Evidence over optimism engine and live FastAPI routes."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

CONTROL_PLANE_DIR = Path(__file__).resolve().parents[1] / "apps" / "control-plane"
if str(CONTROL_PLANE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE_DIR))

from app.evidence_over_optimism_engine import EvidenceOverOptimismEngine  # noqa: E402

from app.main import app  # noqa: E402

client = TestClient(app)


def test_unit_test_does_not_prove_e2e_workflow() -> None:
    engine = EvidenceOverOptimismEngine()
    res = engine.evaluate_claim(
        feature="Donation intake to inventory",
        claim_domain="e2e_workflow",
        claimed_status="verified",
        provided_proofs=["unit_test"],
        what_was_tested="pytest unit tests",
        where_it_ran="local-sqlite",
        unverified_gaps=["PostgreSQL E2E run"],
    )
    assert res["downgraded"] is True
    assert res["effective_status"] == "tested"
    assert "unit_test_vs_e2e" in res["violated_rule_ids"]
    assert "e2e_workflow_run" in res["missing_proofs"]


def test_configured_service_does_not_prove_delivery() -> None:
    engine = EvidenceOverOptimismEngine()
    res = engine.evaluate_claim(
        feature="Email notification delivery",
        claim_domain="service_delivery",
        claimed_status="verified",
        provided_proofs=["service_config"],
        what_was_tested="SMTP env vars loaded",
        where_it_ran="staging-config-check",
    )
    assert res["downgraded"] is True
    assert res["effective_status"] == "implemented"
    assert "configured_vs_delivered" in res["violated_rule_ids"]
    assert "provider_delivery_confirmation" in res["missing_proofs"]


def test_backup_script_does_not_prove_recoverability() -> None:
    engine = EvidenceOverOptimismEngine()
    res = engine.evaluate_claim(
        feature="Nightly DB backup",
        claim_domain="disaster_recovery",
        claimed_status="verified",
        provided_proofs=["backup_script"],
        what_was_tested="pg_dump script dry-run",
        where_it_ran="ci-runner",
    )
    assert res["downgraded"] is True
    assert res["effective_status"] == "implemented"
    assert "backup_script_vs_restore" in res["violated_rule_ids"]


def test_export_endpoint_does_not_prove_immutable_replication() -> None:
    engine = EvidenceOverOptimismEngine()
    res = engine.evaluate_claim(
        feature="Audit log replication",
        claim_domain="audit_replication",
        claimed_status="verified",
        provided_proofs=["export_endpoint"],
        what_was_tested="GET /audit/export returns 200",
        where_it_ran="local-dev",
    )
    assert res["downgraded"] is True
    assert res["effective_status"] == "implemented"
    assert "export_vs_immutable_replication" in res["violated_rule_ids"]


def test_ui_control_does_not_prove_action_works() -> None:
    engine = EvidenceOverOptimismEngine()
    res = engine.evaluate_claim(
        feature="Approve donation button",
        claim_domain="ui_action",
        claimed_status="verified",
        provided_proofs=["ui_control_rendered"],
        what_was_tested="Component renders button",
        where_it_ran="vitest-jsdom",
    )
    assert res["downgraded"] is True
    assert res["effective_status"] == "implemented"
    assert "ui_control_vs_action" in res["violated_rule_ids"]


def test_production_ready_downgraded_when_unverified_gaps_exist() -> None:
    engine = EvidenceOverOptimismEngine()
    res = engine.evaluate_claim(
        feature="Restore drill",
        claim_domain="disaster_recovery",
        claimed_status="production_ready",
        provided_proofs=["isolated_restore_verification"],
        what_was_tested="Restored snapshot into isolated PostgreSQL",
        where_it_ran="disposable-pg-sandbox",
        unverified_gaps=["Multi-region failover timing"],
    )
    assert res["downgraded"] is True
    assert res["effective_status"] == "verified"


def test_verified_claim_accepted_with_required_proof() -> None:
    engine = EvidenceOverOptimismEngine()
    res = engine.evaluate_claim(
        feature="Approve donation button",
        claim_domain="ui_action",
        claimed_status="verified",
        provided_proofs=["ui_control_rendered", "browser_action_verification"],
        what_was_tested="Playwright click persisted state and updated table",
        where_it_ran="playwright-chromium-ci",
        unverified_gaps=[],
    )
    assert res["downgraded"] is False
    assert res["effective_status"] == "verified"
    assert res["violated_rule_ids"] == []


def test_live_api_endpoints_mounted_in_main() -> None:
    summary_res = client.get("/api/v1/evidence-over-optimism/summary")
    assert summary_res.status_code == 200
    summary = summary_res.json()
    assert summary["principle"] == "Evidence over optimism"
    assert len(summary["rules"]) == 5

    rules_res = client.get("/api/v1/evidence-over-optimism/rules")
    assert rules_res.status_code == 200
    assert rules_res.json()["count"] == 5

    eval_res = client.post(
        "/api/v1/evidence-over-optimism/evaluate-claim",
        json={
            "feature": "MovingOn webhook delivery",
            "claim_domain": "service_delivery",
            "claimed_status": "verified",
            "provided_proofs": ["service_config"],
            "what_was_tested": "Config parsed",
            "where_it_ran": "local-pytest",
            "unverified_gaps": ["Live webhook delivery"],
        },
    )
    assert eval_res.status_code == 200
    assert eval_res.json()["downgraded"] is True
    assert eval_res.json()["effective_status"] == "implemented"

    rec_res = client.post(
        "/api/v1/evidence-over-optimism/records",
        json={
            "feature": "Audit replication checkpoint",
            "claim_domain": "audit_replication",
            "claimed_status": "verified",
            "provided_proofs": ["continuous_replication_checkpoint"],
            "what_was_tested": "Verified ordered S3 object-lock checkpoint",
            "where_it_ran": "staging-aws",
            "unverified_gaps": [],
            "recorded_by": "qa-lead",
        },
    )
    assert rec_res.status_code == 200
    rec = rec_res.json()
    assert rec["downgraded"] is False
    assert rec["effective_status"] == "verified"
    assert rec["record_id"].startswith("ev-")
