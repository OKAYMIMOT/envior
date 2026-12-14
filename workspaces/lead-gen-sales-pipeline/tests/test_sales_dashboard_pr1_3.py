"""Unit & API tests for PR 1.3 — Conversion Analytics & Interactive Sales Dashboard UI."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

APP_MAIN_PATH = Path(__file__).resolve().parent.parent / "app" / "main.py"


def _load_app_module():
    spec = importlib.util.spec_from_file_location("lead_gen_sales_pipeline_main", APP_MAIN_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def client(tmp_path: Path):
    mod = _load_app_module()
    mod.DATA_FILE = tmp_path / "sales_pipeline_state.json"
    return TestClient(mod.app), mod


def test_analytics_returns_expected_kpis_and_capabilities(client):
    test_client, _ = client
    resp = test_client.get("/api/v1/analytics")
    assert resp.status_code == 200
    data = resp.json()

    assert data["total_leads"] == 4
    assert data["qualified_leads"] == 3
    assert data["qualified_rate"] == 75.0
    assert data["outreach_sent"] == 2
    assert data["replies"] == 2
    assert data["demos"] == 1
    assert data["won"] == 0
    assert data["projected_pipeline_value"] > 0
    assert data["stage_breakdown"]["Demo"] == 1
    assert data["stage_breakdown"]["New"] == 1

    for cap in (
        "instructor-container-blueprint",
        "instructor-data-models",
        "instructor-api-subsystem",
        "resend-python-container-blueprint",
        "openai-swarm-data-models",
        "qdrant-client-data-models",
        "unleash-client-python-container-blueprint",
        "stripe-python-api-subsystem",
    ):
        assert cap in data["reused_capabilities"]


def test_analytics_empty_state_edge_case(client):
    test_client, mod = client
    mod.save_state({"products": [], "leads": [], "sequences": [], "pipeline_logs": []})
    resp = test_client.get("/api/v1/analytics")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_leads"] == 0
    assert data["qualified_rate"] == 0.0
    assert data["outreach_sent"] == 0
    assert data["replies"] == 0
    assert data["projected_pipeline_value"] == 0.0


def test_analytics_updates_after_lead_lifecycle_and_pipeline_run(client):
    test_client, _ = client

    # Create a new high-fit lead
    create_resp = test_client.post(
        "/api/v1/leads",
        json={
            "name": "Alex Rivera",
            "company": "Apex Systems",
            "role": "CTO",
            "industry": "FinTech",
            "pain_point": "Need automated POC validation and faster delivery",
            "email": "alex@apex.io",
            "product_id": "prod-envior",
            "intent_signal": "demo-request",
        },
    )
    assert create_resp.status_code == 201
    lead = create_resp.json()
    assert lead["icp_score"] >= 70
    assert lead["stage"] == "New"

    # Run autonomous pipeline -> qualifies New high-fit leads & sends outreach
    run_resp = test_client.post("/api/v1/pipeline/run")
    assert run_resp.status_code == 200
    run_data = run_resp.json()
    assert run_data["qualified_count"] >= 1
    assert run_data["outreach_generated"] >= 1
    assert run_data["analytics"]["total_leads"] == 5
    assert run_data["analytics"]["qualified_rate"] == 100.0

    # Advance lead to Won and verify projected value increases
    before_value = run_data["analytics"]["projected_pipeline_value"]
    patch_resp = test_client.patch(f"/api/v1/leads/{lead['id']}/stage", json={"stage": "Won"})
    assert patch_resp.status_code == 200
    assert patch_resp.json()["stage"] == "Won"

    after_analytics = test_client.get("/api/v1/analytics").json()
    assert after_analytics["won"] == 1
    assert after_analytics["projected_pipeline_value"] > before_value


def test_products_and_sequences_endpoints(client):
    test_client, _ = client
    prod_resp = test_client.post(
        "/api/v1/products",
        json={
            "name": "HarborLight",
            "value_prop": "Cloud cost & telemetry guardrails",
            "price_monthly": 299.0,
            "target_icp": "Platform Engineering",
        },
    )
    assert prod_resp.status_code == 201
    prod = prod_resp.json()

    seq_resp = test_client.post(
        "/api/v1/sequences",
        json={
            "lead_id": "lead-101",
            "product_id": prod["id"],
            "channel": "email",
            "subject": "HarborLight intro",
            "body": "Quick note on cloud cost guardrails.",
            "mode": "auto-send",
        },
    )
    assert seq_resp.status_code == 201
    assert seq_resp.json()["status"] == "sent"


def test_dashboard_ui_and_rule_001_button_link_integrity(client):
    test_client, _ = client
    resp = test_client.get("/")
    assert resp.status_code == 200
    html = resp.text

    # Verify required PR 1.3 UI sections
    assert "Envior Sales Pipeline — Conversion Analytics" in html
    assert 'aria-label="KPI Cards"' in html
    assert "Lead Composer" in html
    assert "Product Offer Catalog" in html
    assert "Outreach Sequencer" in html
    assert "Run Autonomous Lead Pipeline" in html

    # Rule 001 UI Button & Link Integrity Gate: no dead href="#" links, all buttons have explicit type
    assert 'href="#"' not in html
    buttons = re.findall(r"<button\b[^>]*>", html)
    assert len(buttons) >= 5
    for btn_tag in buttons:
        assert 'type="button"' in btn_tag or 'type="submit"' in btn_tag
