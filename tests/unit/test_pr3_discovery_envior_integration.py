"""PR 3.0: Discovery Connectivity, Contracts & Persistence tests."""

from __future__ import annotations

import sys
import types
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.envior_integration.adapter import (
    CredentialProvider,
    EnviorIntegrationAdapter,
    EnviorIntegrationError,
    PermissionDeniedError,
    PermissionScope,
    RetryPolicy,
    ServiceIdentity,
)
from packages.envior_integration.request_contract import (
    CONTRACT_SCHEMA_VERSION,
    ApprovalRequirement,
    BudgetLimit,
    DataClassification,
    EngineeringRequest,
    EngineeringRequestValidator,
    RequestStatus,
)

# Ensure apps/control-plane is importable for actual FastAPI service boundary tests
_CP_ROOT = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")

_CP_APP_DIR = Path(__file__).resolve().parents[2] / "apps" / "control-plane" / "app"
_cp_app = types.ModuleType("app")
_cp_app.__path__ = [str(_CP_APP_DIR)]
sys.modules["app"] = _cp_app

from app.discovery_routes import router as discovery_router  # noqa: E402

from app import discovery_routes  # noqa: E402
from packages.common_models.rbac import Role  # noqa: E402


def _make_valid_request(request_id: str = "req-pr3-001") -> EngineeringRequest:
    return EngineeringRequest(
        request_id=request_id,
        correlation_id="corr-pr3-001",
        investigation_id="inv-001",
        problem_id="prob-001",
        project_id="prj-001",
        problem="Build a durable Discovery-to-ENVIOR integration pipeline with idempotency.",
        requirements=["Durable SQLite persistence", "Scoped service auth"],
        constraints=["No host_shell", "Latency < 2s"],
        acceptance_criteria=["Round-trip passes", "State survives restart"],
        evidence_references=["ev-001"],
        confidence=0.92,
        risk_class="standard",
        data_classification=DataClassification.INTERNAL,
        allowed_tools=["pytest", "ruff"],
        budget=BudgetLimit(max_cost_usd=5.0, max_duration_seconds=300, max_tokens=50000),
        approval=ApprovalRequirement(required=False),
        requester_id="discovery-service",
    )


def _build_test_app() -> FastAPI:
    app = FastAPI()
    app.include_router(discovery_router)
    _any_role = next(iter(Role))
    app.dependency_overrides[discovery_routes.WriteRole.__metadata__[0].dependency] = lambda: (
        _any_role
    )
    app.dependency_overrides[discovery_routes.ReadRole.__metadata__[0].dependency] = lambda: (
        _any_role
    )
    return app


def test_contract_schema_version_and_validation() -> None:
    req = _make_valid_request()
    assert req.schema_version == CONTRACT_SCHEMA_VERSION
    result = EngineeringRequestValidator().validate(req)
    assert result.is_accepted
    assert result.status == RequestStatus.VALID

    bad_req = _make_valid_request()
    bad_req.allowed_tools = ["host_shell"]
    bad_result = EngineeringRequestValidator().validate(bad_req)
    assert not bad_result.is_accepted
    assert bad_result.status == RequestStatus.REJECTED


def test_adapter_denies_missing_scope() -> None:
    identity = ServiceIdentity(
        service_id="discovery-svc",
        tenant_id="tenant-a",
        allowed_scopes=frozenset({PermissionScope.HEALTH_READ}),
    )
    adapter = EnviorIntegrationAdapter(
        base_url="http://testserver",
        identity=identity,
        credentials=CredentialProvider("secret-token"),
    )
    with pytest.raises(PermissionDeniedError):
        adapter.submit_engineering_request(_make_valid_request())


def test_round_trip_idempotency_persistence_and_tenant_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "discovery_pr3.db"
    monkeypatch.setenv("ENVIOR_DISCOVERY_DB_PATH", str(db_file))

    app = _build_test_app()
    client = TestClient(app)

    identity = ServiceIdentity(
        service_id="discovery-svc",
        tenant_id="tenant-alpha",
        allowed_scopes=frozenset(
            {
                PermissionScope.HEALTH_READ,
                PermissionScope.JOB_SUBMIT,
                PermissionScope.JOB_READ,
            }
        ),
    )
    adapter = EnviorIntegrationAdapter(
        base_url="http://testserver",
        identity=identity,
        credentials=CredentialProvider("secret-token"),
        http_client=client,  # type: ignore[arg-type]
    )

    assert adapter.liveness_check()["status"] == "live"
    assert adapter.readiness_check()["status"] == "ready"

    req = _make_valid_request("req-roundtrip-1")
    res1 = adapter.submit_engineering_request(
        req, idempotency_key="idem-1", correlation_id="corr-1"
    )
    assert res1.request_id == "req-roundtrip-1"
    assert res1.project_id == "prj-001"
    assert res1.status == "queued"
    assert res1.correlation_id == "corr-1"

    # Duplicate submission with same idempotency key returns same job_id
    res2 = adapter.submit_engineering_request(
        req, idempotency_key="idem-1", correlation_id="corr-1"
    )
    assert res2.job_id == res1.job_id

    # Simulate process restart: new FastAPI app + new adapter pointing to same SQLite DB
    app2 = _build_test_app()
    client2 = TestClient(app2)
    adapter2 = EnviorIntegrationAdapter(
        base_url="http://testserver",
        identity=identity,
        credentials=CredentialProvider("secret-token"),
        http_client=client2,  # type: ignore[arg-type]
    )
    fetched = adapter2.get_engineering_result("req-roundtrip-1")
    assert fetched.job_id == res1.job_id
    assert fetched.project_id == "prj-001"

    # Cross-tenant isolation: different tenant gets 403 Forbidden
    other_identity = ServiceIdentity(
        service_id="discovery-svc",
        tenant_id="tenant-beta",
        allowed_scopes=frozenset({PermissionScope.JOB_READ}),
    )
    other_adapter = EnviorIntegrationAdapter(
        base_url="http://testserver",
        identity=other_identity,
        credentials=CredentialProvider("secret-token"),
        http_client=client2,  # type: ignore[arg-type]
    )
    with pytest.raises(EnviorIntegrationError):
        other_adapter.get_engineering_result("req-roundtrip-1")


def test_adapter_retries_transient_503() -> None:
    attempts = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] < 2:
            return httpx.Response(503, json={"detail": "Service Unavailable"})
        return httpx.Response(200, json={"status": "live", "service": "envior-discovery-api"})

    transport = httpx.MockTransport(handler)
    client = httpx.Client(transport=transport, base_url="http://testserver")
    identity = ServiceIdentity(
        service_id="discovery-svc",
        tenant_id="default",
        allowed_scopes=frozenset({PermissionScope.HEALTH_READ}),
    )
    adapter = EnviorIntegrationAdapter(
        base_url="http://testserver",
        identity=identity,
        credentials=CredentialProvider("secret-token"),
        retry_policy=RetryPolicy(max_attempts=3, backoff_seconds=0.0),
        http_client=client,
        sleep_fn=lambda _: None,
    )
    res = adapter.liveness_check()
    assert res["status"] == "live"
    assert attempts["count"] == 2


def test_adapter_sqlite_persistence_survives_restart_and_correlates_discovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PR 3: Adapter audit log and idempotency cache survive restart via SQLite."""
    db_file = tmp_path / "adapter_state.db"
    cp_db = tmp_path / "cp_discovery.db"
    monkeypatch.setenv("ENVIOR_DISCOVERY_DB_PATH", str(cp_db))

    cp_app = _build_test_app()
    test_client = TestClient(cp_app)

    identity = ServiceIdentity(
        service_id="discovery-svc",
        tenant_id="tenant-pr3",
        allowed_scopes=frozenset(
            {
                PermissionScope.HEALTH_READ,
                PermissionScope.JOB_SUBMIT,
                PermissionScope.JOB_READ,
            }
        ),
    )

    req = _make_valid_request("req-persist-e2e-1")

    adapter1 = EnviorIntegrationAdapter(
        base_url="http://testserver",
        identity=identity,
        credentials=CredentialProvider("secret-token"),
        http_client=test_client,  # type: ignore[arg-type]
        db_path=db_file,
    )
    first_res = adapter1.submit_engineering_request(req, idempotency_key="idem-persist-e2e-1")
    assert first_res.request_id == "req-persist-e2e-1"
    assert len(adapter1.audit_logger.events) >= 1

    # Simulate process restart: brand-new adapter reading from the same SQLite db_path
    adapter2 = EnviorIntegrationAdapter(
        base_url="http://testserver",
        identity=identity,
        credentials=CredentialProvider("secret-token"),
        http_client=test_client,  # type: ignore[arg-type]
        db_path=db_file,
    )
    second_res = adapter2.submit_engineering_request(req, idempotency_key="idem-persist-e2e-1")
    assert second_res.request_id == first_res.request_id
    assert any(ev.status == "idempotent_hit" for ev in adapter2.audit_logger.events)
    assert len(adapter2.audit_logger.events) >= 2


def test_full_discovery_to_envior_to_discovery_round_trip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PR 3: Full Discovery -> ENVIOR -> Discovery correlated round trip with restart."""
    from packages.dscvrysrch.app import create_app as create_discovery_app

    ds_db = tmp_path / "ds_state.db"
    cp_db = tmp_path / "cp_discovery.db"
    adapter_db = tmp_path / "adapter_state.db"
    monkeypatch.setenv("ENVIOR_DISCOVERY_DB_PATH", str(cp_db))

    # 1. Start Discovery service and register a Source + Problem
    ds_app = create_discovery_app(state_db_path=ds_db)
    ds_client = TestClient(ds_app)
    src_resp = ds_client.post(
        "/api/v1/sources",
        json={
            "name": "Grid Outage Telemetry",
            "connector_type": "public_http",
            "uri": "https://example.org/grid-outage",
            "provenance": {
                "source_owner": "grid-ops",
                "source_version": "1.0.0",
                "license": "CC-BY-4.0",
            },
        },
    )
    assert src_resp.status_code == 201
    source_id = src_resp.json()["source_id"]

    prob_resp = ds_client.post(
        "/api/v1/problems",
        json={
            "title": "Substation feeder telemetry dropouts",
            "domain": "energy-grid",
            "statement": "Feeder sensors drop packets during peak load switching.",
            "affected_groups": ["grid operators"],
            "evidence_ids": [source_id],
        },
    )
    assert prob_resp.status_code == 201
    prob_data = prob_resp.json()
    problem_id = prob_data.get("problem_id") or prob_data.get("id")

    # 2. Submit correlated EngineeringRequest to ENVIOR Control Plane
    cp_client = TestClient(_build_test_app())
    identity = ServiceIdentity(
        service_id="dscvrysrch",
        tenant_id="tenant-roundtrip",
        allowed_scopes=frozenset(
            {PermissionScope.HEALTH_READ, PermissionScope.JOB_SUBMIT, PermissionScope.JOB_READ}
        ),
    )
    adapter = EnviorIntegrationAdapter(
        base_url="http://testserver",
        identity=identity,
        credentials=CredentialProvider("roundtrip-secret"),
        http_client=cp_client,  # type: ignore[arg-type]
        db_path=adapter_db,
    )
    req = _make_valid_request(f"req-{problem_id}")
    submitted = adapter.submit_engineering_request(req, idempotency_key=f"idem-{problem_id}")
    assert submitted.request_id == f"req-{problem_id}"

    # 3. Fetch correlated result from ENVIOR after simulated adapter restart
    adapter_restarted = EnviorIntegrationAdapter(
        base_url="http://testserver",
        identity=identity,
        credentials=CredentialProvider("roundtrip-secret"),
        http_client=cp_client,  # type: ignore[arg-type]
        db_path=adapter_db,
    )
    fetched = adapter_restarted.get_engineering_result(submitted.request_id)
    assert fetched.request_id == submitted.request_id
    assert fetched.correlation_id == req.correlation_id

    # 4. Restart Discovery service and confirm source + problem survived
    ds_restarted = TestClient(create_discovery_app(state_db_path=ds_db))
    assert ds_restarted.get(f"/api/v1/sources/{source_id}").status_code == 200
    assert ds_restarted.get(f"/api/v1/problems/{problem_id}").status_code == 200
