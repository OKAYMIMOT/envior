"""PR 3.2 tests: Feature flags, billing hooks, and dark-mode Product Viewer UI."""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_dashboard_html_renders_with_csp_frame_ancestors() -> None:
    resp = client.get("/")
    assert resp.status_code == 200
    assert "#0b0c0e" in resp.text
    assert "frame-ancestors" in resp.headers.get("Content-Security-Policy", "")
    for label in ("Create Discrepancy", "Remediate", "Search", "Toggle Flag", "Checkout"):
        assert label in resp.text


def test_flag_toggle_and_billing_checkout_return_200(monkeypatch) -> None:
    monkeypatch.delenv("STRIPE_API_KEY", raising=False)
    monkeypatch.delenv("UNLEASH_API_TOKEN", raising=False)

    flags_resp = client.get("/api/v1/flags")
    assert flags_resp.status_code == 200
    assert flags_resp.json()["mode"] == "mock"

    toggle_resp = client.post(
        "/api/v1/flags/toggle", json={"name": "auto_remediate"}
    )
    assert toggle_resp.status_code == 200
    assert toggle_resp.json()["name"] == "auto_remediate"

    checkout_resp = client.post(
        "/api/v1/billing/checkout", json={"plan": "pro", "tenant_id": "t1"}
    )
    assert checkout_resp.status_code == 200
    body = checkout_resp.json()
    assert body["mode"] == "mock"
    assert body["amount_cents"] == 0
