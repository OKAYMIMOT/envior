"""Unit and API tests for PR 1.28 — PR 01: CI recovery and security gate."""

from __future__ import annotations

import pytest
from app.ci_recovery_gate import (
    REQUIRED_CI_STAGES,
    ci_recovery_gate_service,
    scan_python_source,
)
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture(autouse=True)
def reset_ci_recovery_state() -> None:
    ci_recovery_gate_service.reset()


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def test_live_static_scan_of_app_is_clean_of_bandit_b310(client: TestClient) -> None:
    resp = client.get("/api/v1/ci-recovery/scan")
    assert resp.status_code == 200
    data = resp.json()
    assert data["bandit_b310_clean"] is True
    assert data["clean"] is True
    assert data["finding_count"] == 0


def test_static_scanner_detects_b310_eval_shell_and_global_nosec() -> None:
    unsafe_source = (
        "import urllib.request\n"
        "import subprocess\n"
        "urllib.request.urlopen('http://example.com')  # nosec\n"
        "eval('1 + 1')\n"
        "subprocess.run('echo hi', shell=True)\n"
    )
    findings = scan_python_source(unsafe_source, file_path="synthetic_unsafe.py")
    rule_ids = {f.rule_id for f in findings}
    assert "B310" in rule_ids
    assert "B307" in rule_ids
    assert "B602" in rule_ids
    assert "POLICY-NOSEC" in rule_ids


def test_static_scanner_allows_narrow_rule_specific_nosec() -> None:
    narrow_source = "x = 1  # nosec: B101\n"
    findings = scan_python_source(narrow_source, file_path="narrow.py")
    assert findings == []


def test_ci_stages_transition_gate_from_degraded_to_pass_and_fail(client: TestClient) -> None:
    initial = client.get("/api/v1/ci-recovery/status").json()
    assert initial["pr"] == "PR 1.28"
    assert initial["logical_pr"] == "PR 01"
    assert initial["gate_status"] == "degraded"
    assert len(initial["stages"]) == len(REQUIRED_CI_STAGES)

    for stage_id, _, _ in REQUIRED_CI_STAGES:
        resp = client.post(
            f"/api/v1/ci-recovery/stages/{stage_id}",
            json={
                "status": "pass",
                "commit_sha": "abc1234",
                "workflow_url": "https://github.com/OKAYMIMOT/harborlight/actions/runs/1001",
                "duration_seconds": 12.5,
                "detail": "Passed cleanly",
            },
        )
        assert resp.status_code == 200

    passed = client.get("/api/v1/ci-recovery/status").json()
    assert passed["gate_status"] == "pass"

    fail_resp = client.post(
        "/api/v1/ci-recovery/stages/unit_integration_tests",
        json={"status": "fail", "detail": "Auth fixture regression"},
    )
    assert fail_resp.status_code == 200
    failed = client.get("/api/v1/ci-recovery/status").json()
    assert failed["gate_status"] == "fail"


def test_unknown_stage_returns_404(client: TestClient) -> None:
    resp = client.post("/api/v1/ci-recovery/stages/nonexistent", json={"status": "pass"})
    assert resp.status_code == 404


def test_finding_disposition_rejects_global_suppression_and_lowered_gates(client: TestClient) -> None:
    for forbidden in ("global_suppression", "lowered_gate"):
        resp = client.post(
            "/api/v1/ci-recovery/findings",
            json={
                "finding_id": "F-001",
                "rule_id": "B310",
                "title": "Gemini HTTP transport",
                "root_cause": "Used urllib.request.urlopen",
                "disposition": forbidden,
                "justification": "Trying to bypass CI",
                "evidence_ref": "ci/run/1",
            },
        )
        assert resp.status_code == 422

    ok_resp = client.post(
        "/api/v1/ci-recovery/findings",
        json={
            "finding_id": "F-001",
            "rule_id": "B310",
            "title": "Gemini HTTP transport",
            "root_cause": "Replaced urllib.request.urlopen with validated HTTPS httpx client",
            "disposition": "fixed",
            "justification": "HTTPS-only allowlist, explicit timeout, header API key, deterministic fallback",
            "evidence_ref": "https://github.com/OKAYMIMOT/harborlight/actions/runs/1001",
        },
    )
    assert ok_resp.status_code == 200
    assert ok_resp.json()["disposition"] == "fixed"


def test_gemini_transport_verify_endpoint(client: TestClient) -> None:
    ok_resp = client.post(
        "/api/v1/ci-recovery/gemini-transport/verify",
        json={
            "model": "gemini-2.5-flash",
            "timeout_seconds": 15.0,
            "api_key_in_header": True,
            "ai_enabled": True,
            "sample_payload": {"candidates": [{"content": {"parts": [{"text": "Advisory summary"}]}}]},
        },
    )
    assert ok_resp.status_code == 200
    data = ok_resp.json()
    assert data["valid"] is True
    assert data["advisory_only"] is True
    assert data["fallback_used"] is False
    assert data["output_preview"] == "Advisory summary"

    bad_key_resp = client.post(
        "/api/v1/ci-recovery/gemini-transport/verify",
        json={"model": "gemini-2.5-flash", "api_key_in_header": False},
    )
    assert bad_key_resp.status_code == 400

    bad_model_resp = client.post(
        "/api/v1/ci-recovery/gemini-transport/verify",
        json={"model": "../evil?key=123"},
    )
    assert bad_model_resp.status_code == 400


def test_ci_recovery_ui_renders_cleanly(client: TestClient) -> None:
    resp = client.get("/ui/ci-recovery")
    assert resp.status_code == 200
    assert "Harborlight CI Recovery &amp; Security Gate (PR 1.28 / PR 01)" in resp.text
    assert "Bandit B310: CLEAN" in resp.text
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["X-Frame-Options"] == "DENY"
