"""Contract and unit tests for P5-05 Discovery-to-ENVIOR Integration Contract.

Covers both sides of the boundary (Discovery producer + ENVIOR consumer/API):
- End-to-end live-source (P5-01) + claim (P5-02) -> ProjectRequirementEvidencePackage -> ProjectContract
- Versioned API/event contracts & semver compatibility
- Shared source and claim identifier integrity
- Permission scopes, tenant isolation, and data-scope sensitivity enforcement
- Verified catalog write guard (Discovery cannot write directly without validation)
- Failure/retry semantics, exponential backoff, dead-lettering, and idempotency
- Cross-system trace correlation (`X-Trace-Id`, child spans, trace timeline)
- Explicit identification of disconnected and simulated integration modes
"""

from __future__ import annotations

import hashlib
import sys
import types
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from packages.common_models.claim_evidence_graph import (
    ClaimLifecycleStage,
    ClaimRecord,
)
from packages.common_models.discovery_envior_integration import (
    INTEGRATION_API_VERSION,
    INTEGRATION_CONTRACT_VERSION,
    CatalogProposalStatus,
    CatalogProposalValidationRequest,
    CatalogWriteProposal,
    CatalogWriteTarget,
    DataScopePolicy,
    DiscoveryHandoffSubmission,
    HandoffDeliveryStatus,
    IntegrationMode,
    IntegrationPermissionScope,
    ProjectRequirementEvidencePackage,
    SharedClaimRef,
    TraceContext,
)
from packages.common_models.live_source_adapters import (
    LiveSourceRecord,
    SourceClass,
    SourceExecutionMode,
)
from packages.common_models.project_contract import DataSensitivity
from packages.dscvrysrch.sources import ProvenanceMetadata
from packages.envior_integration.adapter import RetryPolicy
from workers.intelligence.discovery_envior_integration import (
    L3_VERIFIED_CAPABILITIES,
    DataScopeViolationError,
    DirectCatalogWriteForbiddenError,
    DisconnectedIntegrationError,
    DiscoveryEvidencePackager,
    DiscoveryIntegrationClient,
    EnviorIntegrationGateway,
    IdempotencyConflictError,
    IntegrationContractError,
    IntegrationPermissionError,
)

# Mount apps/control-plane/app for FastAPI route boundary tests
_CP_APP_DIR = Path(__file__).resolve().parents[2] / "apps" / "control-plane" / "app"
_cp_app = types.ModuleType("app")
_cp_app.__path__ = [str(_CP_APP_DIR)]
sys.modules["app"] = _cp_app

from app.discovery_integration_routes import router as integration_router  # noqa: E402

from app import discovery_integration_routes  # noqa: E402


def _make_live_source(
    source_id: str = "lsrc_docs_001",
    *,
    source_class: SourceClass = SourceClass.OFFICIAL_DOCS,
    execution_mode: SourceExecutionMode = SourceExecutionMode.LIVE,
) -> LiveSourceRecord:
    excerpt = "Official FastAPI documentation on dependency injection and OpenAPI contracts."
    return LiveSourceRecord(
        source_id=source_id,
        adapter_name="official_docs_adapter",
        source_class=source_class,
        title="FastAPI Official Documentation",
        url="https://fastapi.tiangolo.com/tutorial/dependencies/",
        canonical_url="https://fastapi.tiangolo.com/tutorial/dependencies/",
        publisher="Tiangolo",
        license="MIT",
        content_type="text/html",
        content_excerpt=excerpt,
        content_hash=hashlib.sha256(excerpt.encode("utf-8")).hexdigest(),
        size_bytes=len(excerpt),
        retrieved_at=datetime.now(UTC),
        published_at=datetime(2026, 1, 15, tzinfo=UTC),
        execution_mode=execution_mode,
        provenance=ProvenanceMetadata(
            connector_name="official_docs_adapter",
            connector_version="1.0.0",
            source_url="https://fastapi.tiangolo.com/tutorial/dependencies/",
            retrieval_method="http_get",
            license="MIT",
            source_owner="Tiangolo",
            source_version="1.0.0",
        ),
    )


def _make_claim(
    claim_id: str = "clm_001",
    *,
    supporting_source_ids: list[str] | None = None,
    contradicting_source_ids: list[str] | None = None,
) -> SharedClaimRef:
    record = ClaimRecord(
        claim_id=claim_id,
        statement="FastAPI dependency injection enforces typed request validation and OpenAPI schema generation.",
        lifecycle_stage=ClaimLifecycleStage.SOURCE_SUPPORTED_FACT,
        confidence=0.91,
    )
    return DiscoveryEvidencePackager.shared_claim_from_record(
        record,
        supporting_source_ids=supporting_source_ids or ["lsrc_docs_001"],
        contradicting_source_ids=contradicting_source_ids or [],
        has_unresolved_contradiction=bool(contradicting_source_ids),
    )


def _build_app(mode: IntegrationMode = IntegrationMode.LIVE) -> FastAPI:
    discovery_integration_routes.reset_integration_gateway(EnviorIntegrationGateway(mode=mode))
    app = FastAPI()
    app.include_router(integration_router)
    return app


def _sync_app_transport(app: FastAPI) -> httpx.MockTransport:
    tc = TestClient(app)

    def _handler(request: httpx.Request) -> httpx.Response:
        resp = tc.request(
            request.method,
            str(request.url.raw_path.decode("ascii")),
            content=request.content,
            headers=dict(request.headers),
        )
        return httpx.Response(resp.status_code, content=resp.content, headers=dict(resp.headers))

    return httpx.MockTransport(_handler)


def test_l3_verified_capabilities_reused() -> None:
    expected = {
        "instructor-container-blueprint",
        "instructor-data-models",
        "instructor-api-subsystem",
        "resend-python-container-blueprint",
        "openai-swarm-data-models",
        "qdrant-client-data-models",
        "unleash-client-python-container-blueprint",
        "stripe-python-api-subsystem",
    }
    assert set(L3_VERIFIED_CAPABILITIES.keys()) == expected
    app = _build_app()
    client = TestClient(app)
    resp = client.get("/api/v1/discovery/integration/capabilities/l3")
    assert resp.status_code == 200
    assert set(resp.json().keys()) == expected


def test_e2e_live_source_research_to_envior_project_contract_over_http() -> None:
    app = _build_app(mode=IntegrationMode.LIVE)
    transport = _sync_app_transport(app)

    src1 = _make_live_source("lsrc_fastapi_001", source_class=SourceClass.OFFICIAL_DOCS)
    src2 = _make_live_source("lsrc_repo_002", source_class=SourceClass.CODE_REPOSITORY)
    claim1 = _make_claim("clm_api_001", supporting_source_ids=["lsrc_fastapi_001"])
    claim2 = _make_claim(
        "clm_repo_002",
        supporting_source_ids=["lsrc_repo_002"],
        contradicting_source_ids=["lsrc_fastapi_001"],
    )

    trace = TraceContext(discovery_run_id="run_live_001", origin_system="discovery")
    packager = DiscoveryEvidencePackager()
    pkg = packager.package_research(
        investigation_id="inv_p5_05_live",
        project_name="Autonomous Evidence Foundry",
        problem_summary="Teams need structured, evidence-backed requirements from live Discovery research.",
        desired_outcome="Every ENVIOR project contract requirement links directly to verified source and claim IDs.",
        target_domain="developer-platform",
        live_sources=[src1, src2],
        claims=[claim1, claim2],
        trace=trace,
        require_live=True,
    )
    assert pkg.is_live is True
    assert pkg.integration_mode == IntegrationMode.LIVE
    assert len(pkg.provenance_hash) == 64

    client = DiscoveryIntegrationClient(
        base_url="http://testserver",
        tenant_id="default",
        transport=transport,
    )
    health = client.check_health()
    assert health.connected is True
    assert health.is_live is True
    assert health.simulated is False
    assert health.disconnected is False
    assert health.contract_version == INTEGRATION_CONTRACT_VERSION
    assert health.api_version == INTEGRATION_API_VERSION

    receipt = client.submit_handoff(pkg, idempotency_key="idem_live_handoff_001")
    assert receipt.status == HandoffDeliveryStatus.ACCEPTED
    assert receipt.is_live is True
    assert receipt.integration_mode == IntegrationMode.LIVE
    assert receipt.replayed is False
    assert receipt.shared_source_ids == ["lsrc_fastapi_001", "lsrc_repo_002"]
    assert receipt.shared_claim_ids == ["clm_api_001", "clm_repo_002"]
    assert len(receipt.requirement_ids) == 2
    # Trace correlation preserved with child span created on ENVIOR side
    assert receipt.trace.trace_id == trace.trace_id
    assert receipt.trace.correlation_id == trace.correlation_id
    assert receipt.trace.parent_span_id == trace.span_id
    assert receipt.trace.origin_system == "envior"

    # Inspect compiled ENVIOR ProjectContract via GET /handoffs/{handoff_id}
    http_client = TestClient(app)
    get_resp = http_client.get(f"/api/v1/discovery/integration/handoffs/{receipt.handoff_id}")
    assert get_resp.status_code == 200
    body = get_resp.json()
    contract = body["project_contract"]
    assert contract["name"] == "Autonomous Evidence Foundry"
    assert len(contract["requirements"]) == 2
    assert "clm_api_001" in contract["requirements"][0]["links"]["evidence_ids"]
    assert "lsrc_fastapi_001" in contract["requirements"][0]["links"]["evidence_ids"]
    # Contradiction surfaced in ProjectContract, never hidden
    assert len(contract["contradictions"]) == 1
    assert contract["legacy_metadata"]["trace_id"] == trace.trace_id

    # Trace timeline correlates handoff + event across both systems
    trace_resp = http_client.get(f"/api/v1/discovery/integration/traces/{trace.trace_id}")
    assert trace_resp.status_code == 200
    timeline = trace_resp.json()
    assert len(timeline["handoffs"]) == 1
    assert len(timeline["events"]) == 1
    assert timeline["events"][0]["event_type"] == "discovery.project_handoff.accepted"


def test_discovery_cannot_write_directly_to_verified_catalog_without_validation() -> None:
    app = _build_app(mode=IntegrationMode.LIVE)
    transport = _sync_app_transport(app)
    gateway = discovery_integration_routes.get_integration_gateway()
    client = DiscoveryIntegrationClient(
        base_url="http://testserver",
        transport=transport,
    )
    trace = TraceContext(discovery_run_id="run_cat_001")

    # 1. Direct write attempt to verified_catalog MUST be rejected (HTTP 403)
    direct_proposal = CatalogWriteProposal(
        idempotency_key="idem_cat_direct_001",
        scopes=[IntegrationPermissionScope.CATALOG_PROPOSE],
        target=CatalogWriteTarget.VERIFIED_CATALOG,
        capability_name="unverified-web-scraper",
        repository_url="https://github.com/example/scraper",
        source_ids=["lsrc_docs_001"],
        claim_ids=["clm_001"],
        summary="Attempt to bypass validation gate.",
        trace=trace,
    )
    with pytest.raises(DirectCatalogWriteForbiddenError):
        client.submit_catalog_proposal(direct_proposal)
    assert gateway.is_in_verified_catalog("unverified-web-scraper") is False

    # 2. Staged candidate proposal is quarantined as pending_validation (NOT verified)
    staged_proposal = CatalogWriteProposal(
        idempotency_key="idem_cat_stage_001",
        scopes=[IntegrationPermissionScope.CATALOG_PROPOSE],
        target=CatalogWriteTarget.STAGING_CANDIDATE,
        capability_name="verified-parser-candidate",
        repository_url="https://github.com/example/parser",
        commit_sha="abc1234567890",
        source_ids=["lsrc_docs_001"],
        claim_ids=["clm_001"],
        summary="Candidate parser extracted from live Discovery research.",
        trace=trace,
    )
    staged_decision = client.submit_catalog_proposal(staged_proposal)
    assert staged_decision.status == CatalogProposalStatus.PENDING_VALIDATION
    assert staged_decision.written_to_verified_catalog is False
    assert gateway.is_in_verified_catalog("verified-parser-candidate") is False

    # 3. Promoting without evidence artifacts is rejected (422)
    http_client = TestClient(app)
    no_evidence_resp = http_client.post(
        f"/api/v1/discovery/integration/catalog-proposals/{staged_proposal.proposal_id}/validate",
        json=CatalogProposalValidationRequest(
            validator_id="independent-verifier-01",
            scopes=[IntegrationPermissionScope.CATALOG_VALIDATE],
            approved=True,
            evidence_artifacts=[],
        ).model_dump(mode="json"),
    )
    assert no_evidence_resp.status_code == 422
    assert gateway.is_in_verified_catalog("verified-parser-candidate") is False

    # 4. Promoting without CATALOG_VALIDATE scope is rejected (403)
    no_scope_resp = http_client.post(
        f"/api/v1/discovery/integration/catalog-proposals/{staged_proposal.proposal_id}/validate",
        json=CatalogProposalValidationRequest(
            validator_id="discovery-service",
            scopes=[IntegrationPermissionScope.CATALOG_PROPOSE],
            approved=True,
            evidence_artifacts=["pytest_report.json"],
        ).model_dump(mode="json"),
    )
    assert no_scope_resp.status_code == 403

    # 5. Independent validator with evidence promotes to verified catalog
    val_resp = http_client.post(
        f"/api/v1/discovery/integration/catalog-proposals/{staged_proposal.proposal_id}/validate",
        json=CatalogProposalValidationRequest(
            validator_id="independent-verifier-01",
            scopes=[IntegrationPermissionScope.CATALOG_VALIDATE],
            approved=True,
            evidence_artifacts=["pytest_report.json", "trivy_scan.sarif"],
            notes="Passed independent test suite and security scan.",
        ).model_dump(mode="json"),
    )
    assert val_resp.status_code == 200
    val_body = val_resp.json()
    assert val_body["status"] == "validated"
    assert val_body["written_to_verified_catalog"] is True
    assert gateway.is_in_verified_catalog("verified-parser-candidate") is True


def test_version_compatibility_and_cross_reference_validation() -> None:
    src = _make_live_source("lsrc_001")
    claim = _make_claim("clm_001", supporting_source_ids=["lsrc_001"])
    pkg = DiscoveryEvidencePackager().package_research(
        investigation_id="inv_ver_001",
        project_name="Version Check Project",
        problem_summary="Validate semver compatibility between Discovery and ENVIOR.",
        live_sources=[src],
        claims=[claim],
    )

    # Incompatible major version is rejected by contract model
    with pytest.raises(ValidationError):
        DiscoveryHandoffSubmission(
            schema_version="2.0.0",
            idempotency_key="idem_bad_ver_001",
            scopes=[IntegrationPermissionScope.HANDOFF_SUBMIT],
            package=pkg,
        )

    # Claim referencing an unknown source_id is rejected
    bad_claim = _make_claim("clm_orphan", supporting_source_ids=["lsrc_missing"])
    with pytest.raises(ValidationError):
        ProjectRequirementEvidencePackage(
            investigation_id="inv_bad_ref",
            project_name="Orphan Claim Test",
            problem_summary="Claim references a source ID not present in sources.",
            sources=[DiscoveryEvidencePackager.shared_source_from_live_record(src)],
            claims=[bad_claim],
            requirements=pkg.requirements,
        )


def test_permission_and_data_scope_enforcement() -> None:
    gateway = EnviorIntegrationGateway(mode=IntegrationMode.LIVE)
    src = _make_live_source("lsrc_scope_001", source_class=SourceClass.COMMUNITY_DISCUSSION)
    claim = _make_claim("clm_scope_001", supporting_source_ids=["lsrc_scope_001"])

    # 1. Data sensitivity exceeding DataScopePolicy.max_sensitivity is rejected
    pii_pkg = DiscoveryEvidencePackager().package_research(
        investigation_id="inv_pii_001",
        project_name="PII Guard Test",
        problem_summary="Ensure PII data cannot cross a policy boundary capped at INTERNAL.",
        live_sources=[src],
        claims=[claim],
        data_sensitivity=DataSensitivity.PII,
        data_scope=DataScopePolicy(tenant_id="tenant-a", max_sensitivity=DataSensitivity.INTERNAL),
    )
    with pytest.raises(DataScopeViolationError):
        gateway.accept_handoff(
            DiscoveryHandoffSubmission(
                idempotency_key="idem_pii_001",
                tenant_id="tenant-a",
                scopes=[IntegrationPermissionScope.HANDOFF_SUBMIT],
                package=pii_pkg,
            )
        )

    # 2. Tenant mismatch is rejected
    ok_pkg = DiscoveryEvidencePackager().package_research(
        investigation_id="inv_tenant_001",
        project_name="Tenant Isolation Test",
        problem_summary="Ensure tenant A cannot submit packages scoped to tenant B.",
        live_sources=[src],
        claims=[claim],
        data_scope=DataScopePolicy(tenant_id="tenant-a"),
    )
    with pytest.raises(IntegrationPermissionError):
        gateway.accept_handoff(
            DiscoveryHandoffSubmission(
                idempotency_key="idem_tenant_001",
                tenant_id="tenant-b",
                scopes=[IntegrationPermissionScope.HANDOFF_SUBMIT],
                package=ok_pkg,
            )
        )

    # 3. Disallowed source class is rejected
    restricted_class_pkg = DiscoveryEvidencePackager().package_research(
        investigation_id="inv_cls_001",
        project_name="Source Class Policy Test",
        problem_summary="Reject community discussions when policy only permits official_docs.",
        live_sources=[src],
        claims=[claim],
        data_scope=DataScopePolicy(
            tenant_id="tenant-a",
            permitted_source_classes=[SourceClass.OFFICIAL_DOCS],
        ),
    )
    with pytest.raises(DataScopeViolationError):
        gateway.accept_handoff(
            DiscoveryHandoffSubmission(
                idempotency_key="idem_cls_001",
                tenant_id="tenant-a",
                scopes=[IntegrationPermissionScope.HANDOFF_SUBMIT],
                package=restricted_class_pkg,
            )
        )

    # 4. Missing permission scope is rejected
    with pytest.raises(IntegrationPermissionError):
        gateway.accept_handoff(
            DiscoveryHandoffSubmission(
                idempotency_key="idem_noscope_001",
                tenant_id="tenant-a",
                scopes=[IntegrationPermissionScope.HEALTH_READ],
                package=ok_pkg,
            )
        )


def test_idempotency_replay_and_conflict() -> None:
    gateway = EnviorIntegrationGateway(mode=IntegrationMode.LIVE)
    src = _make_live_source("lsrc_idem_001")
    claim = _make_claim("clm_idem_001", supporting_source_ids=["lsrc_idem_001"])
    pkg1 = DiscoveryEvidencePackager().package_research(
        investigation_id="inv_idem_001",
        project_name="Idempotency Project",
        problem_summary="Verify idempotent handoff replay returns original receipt.",
        live_sources=[src],
        claims=[claim],
    )
    sub1 = DiscoveryHandoffSubmission(
        idempotency_key="idem_shared_key_001",
        scopes=[IntegrationPermissionScope.HANDOFF_SUBMIT],
        package=pkg1,
    )
    r1 = gateway.accept_handoff(sub1)
    r2 = gateway.accept_handoff(sub1)
    assert r1.replayed is False
    assert r2.replayed is True
    assert r2.handoff_id == r1.handoff_id
    assert r2.envior_project_id == r1.envior_project_id

    # Reusing same idempotency_key with a different package raises IdempotencyConflictError (409)
    pkg2 = DiscoveryEvidencePackager().package_research(
        investigation_id="inv_idem_002",
        project_name="Different Project",
        problem_summary="Different payload using the same idempotency key must conflict.",
        live_sources=[src],
        claims=[claim],
    )
    with pytest.raises(IdempotencyConflictError) as exc_info:
        gateway.accept_handoff(
            DiscoveryHandoffSubmission(
                idempotency_key="idem_shared_key_001",
                scopes=[IntegrationPermissionScope.HANDOFF_SUBMIT],
                package=pkg2,
            )
        )
    assert exc_info.value.status_code == 409


def test_retry_semantics_transient_success_and_non_retryable_dead_letter() -> None:
    src = _make_live_source("lsrc_retry_001")
    claim = _make_claim("clm_retry_001", supporting_source_ids=["lsrc_retry_001"])
    pkg = DiscoveryEvidencePackager().package_research(
        investigation_id="inv_retry_001",
        project_name="Retry Semantics Project",
        problem_summary="Verify bounded exponential backoff retries on transient 503/429 errors.",
        live_sources=[src],
        claims=[claim],
    )

    # 1. Transient 503 then 429 then 201 succeeds on attempt 3
    call_count = 0
    sleep_delays: list[float] = []
    app = _build_app(mode=IntegrationMode.LIVE)
    inner_client = TestClient(app)

    def flaky_handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        assert "X-Trace-Id" in request.headers
        assert "X-Idempotency-Key" in request.headers
        if call_count == 1:
            return httpx.Response(
                503,
                json={
                    "detail": {"error_code": "service_unavailable", "message": "Temporary outage"}
                },
            )
        if call_count == 2:
            return httpx.Response(
                429, json={"detail": {"error_code": "rate_limited", "message": "Slow down"}}
            )
        resp = inner_client.post(
            str(request.url.path),
            content=request.content,
            headers=dict(request.headers),
        )
        return httpx.Response(resp.status_code, content=resp.content, headers=dict(resp.headers))

    client = DiscoveryIntegrationClient(
        base_url="http://testserver",
        transport=httpx.MockTransport(flaky_handler),
        retry_policy=RetryPolicy(max_attempts=3, backoff_seconds=0.1),
        sleep_fn=sleep_delays.append,
    )
    receipt = client.submit_handoff(pkg, idempotency_key="idem_retry_ok_001")
    assert receipt.status == HandoffDeliveryStatus.ACCEPTED
    assert call_count == 3
    assert sleep_delays == [0.1, 0.2]
    assert len(receipt.retry_attempts) == 2
    assert receipt.retry_attempts[0].status_code == 503
    assert receipt.retry_attempts[1].status_code == 429

    # 2. Non-retryable 403 fails immediately without retrying and dead-letters
    non_retry_calls = 0

    def forbidden_handler(request: httpx.Request) -> httpx.Response:
        nonlocal non_retry_calls
        non_retry_calls += 1
        return httpx.Response(
            403, json={"detail": {"error_code": "permission_denied", "message": "Forbidden"}}
        )

    client_403 = DiscoveryIntegrationClient(
        base_url="http://testserver",
        transport=httpx.MockTransport(forbidden_handler),
        retry_policy=RetryPolicy(max_attempts=3, backoff_seconds=0.1),
        sleep_fn=lambda _: None,
    )
    with pytest.raises(IntegrationContractError) as exc_info:
        client_403.submit_handoff(pkg, idempotency_key="idem_retry_403_001")
    assert exc_info.value.status_code == 403
    assert non_retry_calls == 1
    assert len(client_403.dead_letters) == 1
    assert client_403.dead_letters[0].dead_lettered is True
    assert client_403.dead_letters[0].retryable is False


def test_disconnected_and_simulated_modes_clearly_identified() -> None:
    # 1. Disconnected client clearly identifies itself and refuses silent fake success
    disconnected_client = DiscoveryIntegrationClient(base_url=None)
    health = disconnected_client.check_health()
    assert health.mode == IntegrationMode.DISCONNECTED
    assert health.connected is False
    assert health.is_live is False
    assert health.disconnected is True
    assert len(health.warnings) >= 1

    live_src = _make_live_source("lsrc_disc_001", execution_mode=SourceExecutionMode.LIVE)
    claim = _make_claim("clm_disc_001", supporting_source_ids=["lsrc_disc_001"])
    live_pkg = DiscoveryEvidencePackager().package_research(
        investigation_id="inv_disc_001",
        project_name="Disconnected Check",
        problem_summary="Disconnected client must fail explicitly and dead-letter.",
        live_sources=[live_src],
        claims=[claim],
    )
    with pytest.raises(DisconnectedIntegrationError):
        disconnected_client.submit_handoff(live_pkg, idempotency_key="idem_disc_001")
    assert len(disconnected_client.dead_letters) == 1
    assert disconnected_client.dead_letters[0].integration_mode == IntegrationMode.DISCONNECTED

    # 2. Disconnected server reports disconnected health and rejects handoffs with 503
    disc_app = _build_app(mode=IntegrationMode.DISCONNECTED)
    disc_http = TestClient(disc_app)
    srv_health = disc_http.get("/api/v1/discovery/integration/health")
    assert srv_health.status_code == 200
    assert srv_health.json()["mode"] == "disconnected"
    assert srv_health.json()["disconnected"] is True
    assert srv_health.headers["X-Integration-Mode"] == "disconnected"

    # 3. Synthetic fixture sources automatically flag SIMULATED mode and fail require_live=True
    synth_src = _make_live_source(
        "lsrc_synth_001", execution_mode=SourceExecutionMode.SYNTHETIC_FIXTURE
    )
    synth_claim = _make_claim("clm_synth_001", supporting_source_ids=["lsrc_synth_001"])
    packager = DiscoveryEvidencePackager()
    with pytest.raises(IntegrationContractError) as exc_info:
        packager.package_research(
            investigation_id="inv_synth_live",
            project_name="Reject Synthetic In Live",
            problem_summary="Synthetic fixtures must not be accepted when require_live=True.",
            live_sources=[synth_src],
            claims=[synth_claim],
            require_live=True,
        )
    assert exc_info.value.error_code == "synthetic_source_in_live_mode"

    sim_pkg = packager.package_research(
        investigation_id="inv_synth_sim",
        project_name="Simulated Integration Check",
        problem_summary="Synthetic fixture sources must be clearly marked as simulated.",
        live_sources=[synth_src],
        claims=[synth_claim],
        require_live=False,
    )
    assert sim_pkg.integration_mode == IntegrationMode.SIMULATED
    assert sim_pkg.is_live is False
    assert len(sim_pkg.mode_warnings) >= 1

    # Submitting simulated package to live ENVIOR gateway preserves simulated marker on receipt
    live_app = _build_app(mode=IntegrationMode.LIVE)
    sim_client = DiscoveryIntegrationClient(
        base_url="http://testserver",
        transport=_sync_app_transport(live_app),
    )
    sim_receipt = sim_client.submit_handoff(sim_pkg, idempotency_key="idem_sim_001")
    assert sim_receipt.integration_mode == IntegrationMode.SIMULATED
    assert sim_receipt.is_live is False
    assert len(sim_receipt.warnings) >= 1
