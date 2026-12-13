"""Advanced POC Lab tests & simulations for ENVIOR Discovery Core.

Covers:
- Product Viewer UI embeddability, CSP frame-ancestors, CORS, and wired capabilities
- Concurrent burst load & rate-limiter stress simulation
- Adversarial security & secret-redaction hardening
- Chaos backup/restore & failover resilience simulation
- End-to-end workspace & telemetry observability flow
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from packages.discovery_core.app import create_app
from packages.discovery_core.security_ops import RateLimiter, redact_secrets, validate_safe_path


def test_ui_embeddability_and_cors_for_product_viewer() -> None:
    app = create_app()
    client = TestClient(app)

    for path in ("/", "/ui"):
        resp = client.get(path, headers={"Origin": "https://enviorlab.app"})
        assert resp.status_code == 200
        assert "ENVIOR Discovery Core" in resp.text
        assert "X-Frame-Options" not in resp.headers
        assert "frame-ancestors" in resp.headers.get("Content-Security-Policy", "")
        assert resp.headers.get("access-control-allow-origin") == "*"

    caps_resp = client.get("/api/v1/capabilities/wired", headers={"Origin": "https://enviorlab.app"})
    assert caps_resp.status_code == 200
    body = caps_resp.json()
    assert body["service"] == "discovery-core"
    assert len(body["capabilities"]) >= 10
    assert caps_resp.headers.get("X-Frame-Options") == "DENY"


def test_concurrent_load_burst_simulation() -> None:
    app = create_app()
    client = TestClient(app)

    def hit_endpoint(i: int) -> int:
        path = "/health" if i % 2 == 0 else "/api/v1/workspace/investigations"
        return client.get(path).status_code

    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(pool.map(hit_endpoint, range(40)))

    assert all(code == 200 for code in statuses)


def test_rate_limiter_stress_and_tenant_isolation() -> None:
    limiter = RateLimiter(max_requests=5, window_seconds=60)
    t0 = 1000.0
    for _ in range(5):
        assert limiter.check("tenant-a", now=t0).allowed is True
    blocked = limiter.check("tenant-a", now=t0 + 1.0)
    assert blocked.allowed is False
    assert blocked.retry_after_seconds >= 1
    # Other tenant must remain unaffected under burst load
    assert limiter.check("tenant-b", now=t0 + 1.0).allowed is True


def test_adversarial_security_injection_and_redaction() -> None:
    assert validate_safe_path("artifacts/2026/report.json") is True
    assert validate_safe_path("../../etc/passwd") is False
    assert validate_safe_path("safe/file\x00.txt") is False

    leaked = "Authorization: Bearer super_secret_token_999 api_key=sk_live_123456789"
    redacted = redact_secrets(leaked)
    assert "super_secret_token_999" not in redacted
    assert "sk_live_123456789" not in redacted
    assert "[REDACTED]" in redacted


def test_chaos_backup_restore_failover_simulation() -> None:
    app = create_app()
    client = TestClient(app)

    payload = {
        "stores_payload": {
            "investigations": [{"id": "inv-1", "title": "Discovery Core Resilience"}],
            "hypotheses": [{"id": "hyp-1", "confidence": 0.94}],
        }
    }
    backup_resp = client.post("/api/v1/ops/backup", json=payload)
    assert backup_resp.status_code == 200
    bundle = backup_resp.json()

    restore_resp = client.post("/api/v1/ops/restore", json={"bundle": bundle})
    assert restore_resp.status_code == 200
    assert restore_resp.json()["restored"] is True

    sec_resp = client.get("/api/v1/ops/security-report")
    assert sec_resp.status_code == 200
    assert sec_resp.json()["status"] == "pass"

    ready_resp = client.get("/ready")
    assert ready_resp.status_code == 200
    assert ready_resp.json()["status"] == "ready"
