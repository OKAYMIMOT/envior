"""Unit & API tests for UI-16 — Capability Explorer."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from app.capability_explorer_routes import reset_capability_explorer_store
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app

ADMIN_HEADERS = {"X-User-Role": "platform_admin"}

EXPECTED_L3_CAPABILITIES = {
    "instructor-container-blueprint",
    "instructor-data-models",
    "instructor-api-subsystem",
    "resend-python-container-blueprint",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
    "unleash-client-python-container-blueprint",
    "stripe-python-api-subsystem",
}


@pytest.fixture()
def client() -> Iterator[TestClient]:
    reset_capability_explorer_store()
    eng = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=eng)
    testing_session = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    def _override() -> Iterator[Session]:
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()
        reset_capability_explorer_store()


def _register_capability(client: TestClient, payload: dict) -> dict:
    resp = client.post("/api/v1/capabilities", json=payload, headers=ADMIN_HEADERS)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _sample_l3_payload(suffix: str) -> dict:
    return {
        "name": f"payments-stripe-api-{suffix}",
        "version": "2.1.0",
        "level": "subsystem",
        "summary": "Checkout billing and webhook verification subsystem for SaaS subscriptions.",
        "source_repo": "https://github.com/stripe/stripe-python",
        "source_commit": "a1b2c3d4e5f60718",
        "license": "MIT",
        "maturity": "L3",
        "tests_passed": True,
        "critical_findings": 0,
        "evidence_refs": ["pytest:stripe-unit-pass", "semgrep:clean"],
        "supported_stacks": ["python"],
        "contract": {
            "name": f"payments-stripe-api-{suffix}",
            "version": "2.1.0",
            "level": "subsystem",
            "purpose": "Checkout billing and webhook verification subsystem.",
            "interface_contract": {
                "inputs": ["CheckoutSessionRequest"],
                "outputs": ["CheckoutSessionResult"],
                "api_contracts": ["POST /webhooks/stripe", "POST /billing/checkout"],
                "event_contracts": ["invoice.paid"],
                "schema_contracts": ["SubscriptionSchema"],
            },
            "runtime_constraints": {
                "runtime": "python3.12",
                "languages": ["python"],
                "frameworks": ["fastapi"],
                "version_constraints": {"python": ">=3.11"},
                "supported_stacks": ["python"],
            },
            "dependencies": [
                {"name": "stripe", "version_spec": ">=8.0.0", "optional": False},
                {"name": "pydantic", "version_spec": ">=2.0.0", "optional": False},
            ],
            "provenance": {
                "source_repo": "https://github.com/stripe/stripe-python",
                "source_commit": "a1b2c3d4e5f60718",
                "source_files": [
                    {
                        "file_path": "stripe/webhook.py",
                        "symbols": ["Webhook.construct_event"],
                        "start_line": 12,
                        "end_line": 88,
                    }
                ],
                "license": "MIT",
                "attribution": "Stripe Inc.",
            },
            "setup": {
                "configuration": {"webhook_tolerance_sec": "300"},
                "env_vars": ["STRIPE_API_KEY", "STRIPE_WEBHOOK_SECRET"],
                "install_steps": ["pip install stripe"],
            },
            "operations": {
                "failure_modes": ["Webhook signature replay timeout"],
                "operational_burden": "low",
            },
            "verification": {
                "tests_passed": True,
                "test_refs": ["tests/test_webhook.py::test_verify_signature"],
                "benchmarks": ["p95_verify_ms=1.8"],
                "maturity": "L3",
                "confidence": 0.94,
                "evidence_refs": ["pytest:stripe-unit-pass", "semgrep:clean"],
            },
            "adaptation": {
                "adaptation_points": ["customer_id_mapper"],
                "required_adapters": ["billing-tenant-adapter"],
            },
        },
    }


def _sample_l1_payload(suffix: str, *, license_name: str = "Apache-2.0") -> dict:
    return {
        "name": f"vector-search-qdrant-{suffix}",
        "version": "1.0.0",
        "level": "component",
        "summary": "Semantic retrieval component for embedding lookup.",
        "source_repo": "https://github.com/qdrant/qdrant-client",
        "source_commit": "9876543210abcdef",
        "license": license_name,
        "maturity": "L1",
        "tests_passed": False,
        "critical_findings": 0,
        "evidence_refs": [],
        "supported_stacks": ["python", "rust"],
        "contract": {
            "name": f"vector-search-qdrant-{suffix}",
            "version": "1.0.0",
            "level": "component",
            "purpose": "Semantic retrieval component for embedding lookup.",
            "interface_contract": {
                "inputs": ["VectorQuery"],
                "outputs": ["ScoredPointList"],
                "api_contracts": ["POST /vectors/search"],
            },
            "runtime_constraints": {
                "runtime": "python3.12",
                "languages": ["python", "rust"],
                "frameworks": ["grpc"],
                "supported_stacks": ["python", "rust"],
            },
            "dependencies": [
                {"name": "qdrant-client", "version_spec": ">=1.9.0", "optional": False},
                {"name": "pydantic", "version_spec": ">=2.0.0", "optional": False},
            ],
            "provenance": {
                "source_repo": "https://github.com/qdrant/qdrant-client",
                "source_commit": "9876543210abcdef",
                "source_files": [
                    {"file_path": "qdrant_client/client.py", "symbols": ["QdrantClient"]}
                ],
                "license": license_name,
            },
            "verification": {
                "tests_passed": False,
                "maturity": "L1",
                "confidence": 0.4,
            },
        },
    }


def test_l3_capabilities_and_maturity_definitions(client: TestClient) -> None:
    l3_resp = client.get("/api/v1/ux/capability-explorer/capabilities/l3")
    assert l3_resp.status_code == 200
    assert set(l3_resp.json().keys()) == EXPECTED_L3_CAPABILITIES

    mat_resp = client.get("/api/v1/ux/capability-explorer/maturity-definitions")
    assert mat_resp.status_code == 200
    defs = mat_resp.json()
    assert [d["level"] for d in defs] == ["L0", "L1", "L2", "L3", "L4", "L5"]
    assert all(d["score_alone_sufficient"] is False for d in defs)
    assert all(len(d["required_evidence"]) >= 2 for d in defs)


def test_search_filter_and_compatibility_evaluation(client: TestClient) -> None:
    suffix = uuid.uuid4().hex[:6]
    cap_l3 = _register_capability(client, _sample_l3_payload(suffix))
    cap_l1 = _register_capability(client, _sample_l1_payload(suffix))

    # Search by interface contract
    r_iface = client.get("/api/v1/ux/capability-explorer", params={"q": "/webhooks/stripe"})
    assert r_iface.status_code == 200
    ids = [c["capability_id"] for c in r_iface.json()["capabilities"]]
    assert cap_l3["id"] in ids
    assert cap_l1["id"] not in ids

    # Search by dependency name
    r_dep = client.get("/api/v1/ux/capability-explorer", params={"q": "qdrant-client"})
    assert r_dep.status_code == 200
    assert any(c["capability_id"] == cap_l1["id"] for c in r_dep.json()["capabilities"])

    # Filter by maturity + target stack compatibility
    r_compat = client.get(
        "/api/v1/ux/capability-explorer",
        params={
            "maturity": "L3",
            "language": "python",
            "framework": "fastapi",
            "license": "MIT",
            "security_clean": "true",
            "has_evidence": "true",
            "target_language": "python",
            "compatibility_outcome": "verified",
        },
    )
    assert r_compat.status_code == 200
    body = r_compat.json()
    matching = [c for c in body["capabilities"] if c["capability_id"] == cap_l3["id"]]
    assert len(matching) == 1
    assert matching[0]["compatibility"]["outcome"] == "verified"
    assert "billing-tenant-adapter" in matching[0]["compatibility"]["missing_adapters"]
    assert matching[0]["maturity_evidence_verified"] is True

    # Incompatible target stack check
    r_incompat = client.get(
        "/api/v1/ux/capability-explorer",
        params={
            "q": cap_l3["name"],
            "target_language": "go",
            "compatibility_outcome": "incompatible",
        },
    )
    assert r_incompat.status_code == 200
    assert any(c["capability_id"] == cap_l3["id"] for c in r_incompat.json()["capabilities"])


def test_capability_detail_inspector_and_comparison(client: TestClient) -> None:
    suffix = uuid.uuid4().hex[:6]
    cap_l3 = _register_capability(client, _sample_l3_payload(suffix))
    cap_l1 = _register_capability(client, _sample_l1_payload(suffix))

    detail_resp = client.get(
        f"/api/v1/ux/capability-explorer/{cap_l3['id']}",
        params={"target_language": "python"},
    )
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["card"]["source_commit"] == "a1b2c3d4e5f60718"
    assert detail["source_files"][0]["file_path"] == "stripe/webhook.py"
    assert "POST /webhooks/stripe" in detail["interfaces"]["api_contracts"]
    assert any(d["name"] == "stripe" for d in detail["dependencies"])
    assert detail["tests"]["tests_passed"] is True
    assert "STRIPE_API_KEY" in detail["usage_instructions"]["env_vars"]
    assert detail["maturity_evidence"]["score_alone_sufficient"] is False
    assert detail["maturity_evidence"]["evidence_verified"] is True
    assert detail["provenance"]["exact_version_or_commit"] == "a1b2c3d4e5f60718"

    # Compare both capabilities side-by-side
    cmp_resp = client.post(
        "/api/v1/ux/capability-explorer/compare",
        json={
            "capability_ids": [cap_l3["id"], cap_l1["id"]],
            "target_stack": {"language": "python"},
        },
    )
    assert cmp_resp.status_code == 200
    cmp_data = cmp_resp.json()
    assert cmp_data["shared_languages"] == ["python"]
    assert "pydantic" in cmp_data["shared_dependencies"]
    dims = {row["dimension"]: row for row in cmp_data["matrix"]}
    assert dims["Maturity & Evidence"]["differs"] is True
    assert dims["Compatibility"]["values"][cap_l3["id"]] == "verified"
    assert dims["Compatibility"]["values"][cap_l1["id"]] == "unverified"


def test_attach_blueprint_provenance_and_policy_blocks(client: TestClient) -> None:
    suffix = uuid.uuid4().hex[:6]
    cap_l3 = _register_capability(client, _sample_l3_payload(suffix))
    cap_restricted = _register_capability(
        client, _sample_l1_payload(f"gpl-{suffix}", license_name="GPL-3.0")
    )
    cap_quarantined = _register_capability(client, _sample_l1_payload(f"quar-{suffix}"))
    q_resp = client.post(
        f"/api/v1/capabilities/{cap_quarantined['id']}/quarantine",
        json={"reason": "Critical vulnerability CVE-2026-0001"},
        headers=ADMIN_HEADERS,
    )
    assert q_resp.status_code == 200

    # Valid attachment records Blueprint attachment, provenance, and prior project usage
    attach_resp = client.post(
        "/api/v1/ux/capability-explorer/attach-blueprint",
        json={
            "project_id": f"proj-{suffix}",
            "capability_id": cap_l3["id"],
            "architecture_node_id": "node-billing-service",
            "adapter_notes": "Wire tenant ID from auth context",
            "actor": "architect-agent",
            "target_stack": {"language": "python"},
        },
    )
    assert attach_resp.status_code == 201, attach_resp.text
    attached = attach_resp.json()
    assert attached["attachment"]["capability_id"] == cap_l3["id"]
    assert attached["attachment"]["source_commit"] == "a1b2c3d4e5f60718"
    assert attached["provenance"]["entity_kind"] == "architecture_node"
    assert "stripe/webhook.py" in attached["provenance"]["source_files"]

    # Verify project attachments & prior usage visibility
    list_att = client.get(f"/api/v1/ux/capability-explorer/projects/proj-{suffix}/attachments")
    assert list_att.status_code == 200
    assert len(list_att.json()) == 1

    detail_after = client.get(f"/api/v1/ux/capability-explorer/{cap_l3['id']}").json()
    assert detail_after["card"]["prior_project_count"] == 1
    assert detail_after["prior_project_usage"][0]["project_id"] == f"proj-{suffix}"

    # Quarantined capability must be rejected
    q_attach = client.post(
        "/api/v1/ux/capability-explorer/attach-blueprint",
        json={
            "project_id": f"proj-{suffix}",
            "capability_id": cap_quarantined["id"],
            "architecture_node_id": "node-search",
        },
    )
    assert q_attach.status_code == 400
    assert "quarantined" in q_attach.json()["detail"].lower()

    # Restricted license capability must be rejected
    r_attach = client.post(
        "/api/v1/ux/capability-explorer/attach-blueprint",
        json={
            "project_id": f"proj-{suffix}",
            "capability_id": cap_restricted["id"],
            "architecture_node_id": "node-search",
        },
    )
    assert r_attach.status_code == 400
    assert "restricted license" in r_attach.json()["detail"].lower()


def test_capability_explorer_html_ui_and_xss_escaping(client: TestClient) -> None:
    suffix = uuid.uuid4().hex[:6]
    payload = _sample_l1_payload(f"xss-{suffix}")
    payload["summary"] = "<script>alert('xss')</script> safe summary"
    _register_capability(client, payload)

    ui_resp = client.get(
        "/api/v1/ux/capability-explorer/ui",
        params={"project_id": f"proj-{suffix}"},
    )
    assert ui_resp.status_code == 200
    html_body = ui_resp.text
    assert "ENVIOR · Capability Explorer (UI-16)" in html_body
    assert "#0b0c0e" in html_body
    assert "#315c4b" in html_body
    assert f"Project: proj-{suffix}" in html_body
    assert "<script>alert('xss')</script>" not in html_body
    assert "&lt;script&gt;alert(&#x27;xss&#x27;)&lt;/script&gt;" in html_body
