"""Unit and Control Plane API tests for P10-01 — Engineering digital twin."""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
CONTROL_PLANE_DIR = ROOT / "apps" / "control-plane"
if str(CONTROL_PLANE_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROL_PLANE_DIR))

from app.digital_twin_routes import (  # noqa: E402
    reset_digital_twin_engine,
)
from app.digital_twin_routes import (  # noqa: E402
    router as digital_twin_router,
)

from packages.common_models.digital_twin import (  # noqa: E402
    L3_VERIFIED_CAPABILITIES,
    CreateTwinRequest,
    EvidenceKind,
    FailureMode,
    FreshnessStatus,
    RecordRuntimeObservationRequest,
    ResourceCostProfile,
    RiskLevel,
    SLOProfile,
    SyncArchitectureRequest,
    TwinEdgeKind,
    TwinEvidenceLink,
    TwinNodeKind,
    UpsertEdgeRequest,
    UpsertNodeRequest,
)
from packages.common_models.knowledge_graph import ValidityInterval  # noqa: E402
from workers.intelligence.digital_twin import (  # noqa: E402
    EngineeringDigitalTwinEngine,
    TwinConflictError,
    TwinNotFoundError,
    TwinValidationError,
)


@pytest.fixture
def engine() -> EngineeringDigitalTwinEngine:
    return EngineeringDigitalTwinEngine()


@pytest.fixture
def client() -> TestClient:
    reset_digital_twin_engine()
    app = FastAPI()
    app.include_router(digital_twin_router)
    return TestClient(app)


def _source_evidence(ev_id: str, path: str = "app/main.py", ts: datetime | None = None) -> TwinEvidenceLink:
    return TwinEvidenceLink(
        evidence_id=ev_id,
        evidence_kind=EvidenceKind.SOURCE_CODE,
        source_uri=f"repo://envior/{path}",
        commit_sha="abc123def",
        file_path=path,
        observed_at=ts or datetime.now(UTC),
    )


def _build_sample_twin(engine: EngineeringDigitalTwinEngine, now: datetime) -> str:
    pid = "atlas-payments"
    engine.create_twin(CreateTwinRequest(project_id=pid, project_name="Atlas Payments"))

    # Data store (core dependency)
    engine.upsert_node(
        pid,
        UpsertNodeRequest(
            node_id="qdrant-client-data-models",
            name="Qdrant Vector & Ledger Store",
            kind=TwinNodeKind.DATA_STORE,
            trust_zone="data",
            owner="data-platform",
            permissions=["db:read", "db:write"],
            slo=SLOProfile(
                p95_latency_ms=80.0,
                observed_p95_latency_ms=140.0,
                saturation_pct=88.0,
            ),
            resource_cost=ResourceCostProfile(
                cpu_cores=4.0,
                memory_mb=8192,
                monthly_cost_usd=420.0,
                requests_per_second=92.0,
                max_rps_capacity=100.0,
            ),
            failure_modes=[
                FailureMode(
                    mode_id="fm-qdrant-oom",
                    description="Vector index OOM under high write burst",
                    severity=RiskLevel.HIGH,
                    mitigation="Enable disk-backed mmap and backpressure",
                )
            ],
            evidence_links=[_source_evidence("ev-db", "infra/qdrant.yaml", ts=now)],
            last_verified_at=now,
            ttl_seconds=3600,
        ),
    )

    # Billing service depends on data store
    engine.upsert_node(
        pid,
        UpsertNodeRequest(
            node_id="stripe-python-api-subsystem",
            name="Billing & Checkout Service",
            kind=TwinNodeKind.SERVICE,
            trust_zone="internal",
            owner="billing-team",
            permissions=["billing:charge"],
            slo=SLOProfile(
                p95_latency_ms=200.0,
                observed_p95_latency_ms=95.0,
                saturation_pct=35.0,
            ),
            resource_cost=ResourceCostProfile(
                cpu_cores=2.0,
                memory_mb=2048,
                monthly_cost_usd=180.0,
                requests_per_second=30.0,
                max_rps_capacity=120.0,
            ),
            evidence_links=[_source_evidence("ev-billing", "services/billing.py", ts=now)],
            last_verified_at=now,
            ttl_seconds=3600,
        ),
    )

    # Edge API depends on billing service
    engine.upsert_node(
        pid,
        UpsertNodeRequest(
            node_id="instructor-api-subsystem",
            name="Public Checkout API",
            kind=TwinNodeKind.INTERFACE,
            trust_zone="edge",
            owner="api-team",
            evidence_links=[_source_evidence("ev-api", "apps/api/routes.py", ts=now)],
            last_verified_at=now,
            ttl_seconds=3600,
        ),
    )

    # Test suites, permission, and deployment target
    engine.upsert_node(
        pid,
        UpsertNodeRequest(
            node_id="test-billing-integration",
            name="Billing Integration Tests",
            kind=TwinNodeKind.TEST_SUITE,
            trust_zone="ci",
            owner="qa-team",
            evidence_links=[_source_evidence("ev-test-billing", "tests/test_billing.py", ts=now)],
            last_verified_at=now,
        ),
    )
    engine.upsert_node(
        pid,
        UpsertNodeRequest(
            node_id="test-db-contract",
            name="Qdrant Schema Contract Tests",
            kind=TwinNodeKind.TEST_SUITE,
            trust_zone="ci",
            owner="data-platform",
            evidence_links=[_source_evidence("ev-test-db", "tests/test_db.py", ts=now)],
            last_verified_at=now,
        ),
    )
    engine.upsert_node(
        pid,
        UpsertNodeRequest(
            node_id="perm-kms-decrypt",
            name="KMS Decrypt Permission",
            kind=TwinNodeKind.PERMISSION,
            trust_zone="security",
            evidence_links=[_source_evidence("ev-perm", "iam/kms.json", ts=now)],
            last_verified_at=now,
        ),
    )
    engine.upsert_node(
        pid,
        UpsertNodeRequest(
            node_id="ecs-prod-us-west-2",
            name="ECS Prod Cluster",
            kind=TwinNodeKind.DEPLOYMENT_TARGET,
            trust_zone="infra",
            evidence_links=[_source_evidence("ev-ecs", "infra/ecs.tf", ts=now)],
            last_verified_at=now,
        ),
    )

    # Wire edges
    engine.upsert_edge(
        pid,
        UpsertEdgeRequest(
            source_id="stripe-python-api-subsystem",
            target_id="qdrant-client-data-models",
            kind=TwinEdgeKind.DEPENDS_ON,
            protocol="grpc",
            evidence_links=[_source_evidence("ev-e1", ts=now)],
            last_verified_at=now,
            ttl_seconds=3600,
        ),
    )
    engine.upsert_edge(
        pid,
        UpsertEdgeRequest(
            source_id="instructor-api-subsystem",
            target_id="stripe-python-api-subsystem",
            kind=TwinEdgeKind.DEPENDS_ON,
            protocol="https",
            evidence_links=[_source_evidence("ev-e2", ts=now)],
            last_verified_at=now,
            ttl_seconds=3600,
        ),
    )
    engine.upsert_edge(
        pid,
        UpsertEdgeRequest(
            source_id="stripe-python-api-subsystem",
            target_id="test-billing-integration",
            kind=TwinEdgeKind.VERIFIED_BY,
            evidence_links=[_source_evidence("ev-e3", ts=now)],
            last_verified_at=now,
        ),
    )
    engine.upsert_edge(
        pid,
        UpsertEdgeRequest(
            source_id="qdrant-client-data-models",
            target_id="test-db-contract",
            kind=TwinEdgeKind.VERIFIED_BY,
            evidence_links=[_source_evidence("ev-e4", ts=now)],
            last_verified_at=now,
        ),
    )
    engine.upsert_edge(
        pid,
        UpsertEdgeRequest(
            source_id="stripe-python-api-subsystem",
            target_id="perm-kms-decrypt",
            kind=TwinEdgeKind.REQUIRES_PERMISSION,
            evidence_links=[_source_evidence("ev-e5", ts=now)],
            last_verified_at=now,
        ),
    )
    engine.upsert_edge(
        pid,
        UpsertEdgeRequest(
            source_id="stripe-python-api-subsystem",
            target_id="ecs-prod-us-west-2",
            kind=TwinEdgeKind.DEPLOYED_TO,
            evidence_links=[_source_evidence("ev-e6", ts=now)],
            last_verified_at=now,
        ),
    )
    return pid


def test_l3_capabilities_reused() -> None:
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
    assert expected.issubset(set(L3_VERIFIED_CAPABILITIES.keys()))
    for cap in expected:
        assert L3_VERIFIED_CAPABILITIES[cap]["maturity"] == "L3"


def test_twin_lifecycle_and_evidence_hashing(engine: EngineeringDigitalTwinEngine) -> None:
    now = datetime.now(UTC)
    pid = _build_sample_twin(engine, now)
    snapshot = engine.get_twin(pid, as_of=now)

    assert snapshot.project_id == pid
    assert snapshot.version > 1
    assert len(snapshot.nodes) == 7
    assert len(snapshot.edges) == 6
    assert "data" in snapshot.trust_boundaries
    assert snapshot.stale_summary is not None
    assert snapshot.stale_summary.freshness_ratio == 1.0

    # Every synced evidence link has deterministic SHA-256 fingerprint and ProvenanceRecord
    db_node = next(n for n in snapshot.nodes if n.node_id == "qdrant-client-data-models")
    assert len(db_node.evidence_links) == 1
    assert len(db_node.evidence_links[0].evidence_hash) == 16
    assert db_node.evidence_links[0].provenance is not None

    # Duplicate twin creation raises conflict
    with pytest.raises(TwinConflictError):
        engine.create_twin(CreateTwinRequest(project_id=pid, project_name="Dup"))

    # Missing endpoint raises validation error
    with pytest.raises(TwinValidationError):
        engine.upsert_edge(
            pid,
            UpsertEdgeRequest(
                source_id="nonexistent",
                target_id="qdrant-client-data-models",
                kind=TwinEdgeKind.DEPENDS_ON,
            ),
        )


def test_sync_from_architecture_reuses_architecture_graph(
    engine: EngineeringDigitalTwinEngine,
) -> None:
    engine.create_twin(CreateTwinRequest(project_id="arch-demo", project_name="Arch Demo"))
    snapshot = engine.sync_from_architecture(
        "arch-demo",
        SyncArchitectureRequest(
            proposed_architecture={
                "selected_capabilities": [
                    "instructor-api-subsystem",
                    "qdrant-client-data-models",
                ],
                "dependencies": [
                    {
                        "source": "instructor-api-subsystem",
                        "target": "qdrant-client-data-models",
                        "relation": "depends_on",
                    }
                ],
            },
            implementation_evidence={
                "implemented_components": [
                    "instructor-api-subsystem",
                    "qdrant-client-data-models",
                ],
                "verified_tests": ["instructor-api-subsystem"],
            },
            commit_sha="deadbeef42",
            source_uri="https://github.com/envior/demo",
        ),
    )

    node_ids = {n.node_id for n in snapshot.nodes}
    assert "instructor-api-subsystem" in node_ids
    assert "qdrant-client-data-models" in node_ids
    assert "test:instructor-api-subsystem" in node_ids

    impact = engine.analyze_change_impact("arch-demo", "qdrant-client-data-models")
    assert "instructor-api-subsystem" in impact.affected_components
    assert "test:instructor-api-subsystem" in impact.affected_tests
    assert impact.evidence_backed_ratio == 1.0


def test_change_impact_identifies_components_tests_and_stale_relationships(
    engine: EngineeringDigitalTwinEngine,
) -> None:
    now = datetime.now(UTC)
    pid = _build_sample_twin(engine, now)

    # Mark the billing -> qdrant edge stale by setting last_verified_at 3 hours ago with 1h TTL
    old_ts = now - timedelta(hours=3)
    engine.upsert_edge(
        pid,
        UpsertEdgeRequest(
            source_id="stripe-python-api-subsystem",
            target_id="qdrant-client-data-models",
            kind=TwinEdgeKind.DEPENDS_ON,
            protocol="grpc",
            last_verified_at=old_ts,
            ttl_seconds=3600,
        ),
    )

    impact = engine.analyze_change_impact(pid, "qdrant-client-data-models", as_of=now)

    assert impact.affected_components == [
        "instructor-api-subsystem",
        "stripe-python-api-subsystem",
    ]
    assert impact.affected_tests == ["test-billing-integration", "test-db-contract"]
    assert "perm-kms-decrypt" in impact.affected_permissions
    assert "billing:charge" in impact.affected_permissions
    assert "ecs-prod-us-west-2" in impact.affected_deployments
    assert len(impact.known_failure_modes) == 1
    assert impact.known_failure_modes[0].mode_id == "fm-qdrant-oom"
    assert [
        "qdrant-client-data-models",
        "stripe-python-api-subsystem",
        "instructor-api-subsystem",
    ] in impact.impact_paths

    # Stale edge must be explicitly visible in the impact result
    stale_edge_ids = [s.fact_id for s in impact.stale_relationships_in_scope if s.fact_type == "edge"]
    assert "stripe-python-api-subsystem--depends_on-->qdrant-client-data-models" in stale_edge_ids
    assert impact.risk_level in {RiskLevel.MEDIUM, RiskLevel.HIGH, RiskLevel.CRITICAL}


def test_stale_detection_covers_expired_and_unverified_facts(
    engine: EngineeringDigitalTwinEngine,
) -> None:
    now = datetime.now(UTC)
    pid = "stale-check"
    engine.create_twin(CreateTwinRequest(project_id=pid, project_name="Stale Check"))

    # Unverified node (no evidence, no last_verified_at)
    engine.upsert_node(
        pid,
        UpsertNodeRequest(node_id="unverified-svc", name="Unverified Service"),
    )
    # Expired node (validity ended in the past)
    engine.upsert_node(
        pid,
        UpsertNodeRequest(
            node_id="expired-svc",
            name="Expired Service",
            evidence_links=[_source_evidence("ev-exp", ts=now - timedelta(days=2))],
            validity=ValidityInterval(
                valid_from=now - timedelta(days=5),
                valid_until=now - timedelta(days=1),
            ),
        ),
    )

    report = engine.get_stale_relationships(pid, as_of=now)
    statuses = {item.fact_id: item.status for item in report.stale_nodes}
    assert statuses["unverified-svc"] == FreshnessStatus.UNVERIFIED
    assert statuses["expired-svc"] == FreshnessStatus.EXPIRED
    assert report.freshness_ratio == 0.0


def test_runtime_observation_and_bottleneck_ranking(
    engine: EngineeringDigitalTwinEngine,
) -> None:
    now = datetime.now(UTC)
    pid = _build_sample_twin(engine, now)

    # Record live runtime telemetry that pushes billing latency down and confirms qdrant is bottleneck
    updated = engine.record_runtime_observation(
        pid,
        RecordRuntimeObservationRequest(
            node_id="qdrant-client-data-models",
            observed_p95_latency_ms=175.0,
            observed_error_rate_pct=1.2,
            saturation_pct=93.0,
            requests_per_second=96.0,
            runtime_collector="otel-collector",
            source_uri="otel://prod/qdrant",
            observed_at=now,
        ),
    )
    assert any(
        ev.evidence_kind == EvidenceKind.RUNTIME_TELEMETRY
        for ev in updated.evidence_links
    )

    bottlenecks = engine.identify_bottlenecks(pid, top_n=3)
    assert len(bottlenecks.bottlenecks) == 3
    top = bottlenecks.bottlenecks[0]
    assert top.node_id == "qdrant-client-data-models"
    assert top.bottleneck_score > bottlenecks.bottlenecks[1].bottleneck_score
    assert any("saturation" in r.lower() for r in top.reasons)


def test_safest_migration_path_ordering_and_test_gates(
    engine: EngineeringDigitalTwinEngine,
) -> None:
    now = datetime.now(UTC)
    pid = _build_sample_twin(engine, now)

    plan = engine.plan_safest_migration(
        pid,
        target_node_ids=[
            "instructor-api-subsystem",
            "stripe-python-api-subsystem",
            "qdrant-client-data-models",
        ],
        as_of=now,
    )

    # Dependency order: qdrant (stage 1) -> stripe billing (stage 2) -> public API (stage 3)
    assert [stage.node_ids for stage in plan.stages] == [
        ["qdrant-client-data-models"],
        ["stripe-python-api-subsystem"],
        ["instructor-api-subsystem"],
    ]
    assert plan.stages[0].required_tests == ["test-db-contract"]
    assert plan.stages[1].required_tests == ["test-billing-integration"]
    # instructor-api-subsystem has no verifying test suite -> flagged as untested
    assert plan.untested_nodes == ["instructor-api-subsystem"]
    assert plan.safe_to_proceed is False

    # Missing node raises not found
    with pytest.raises(TwinNotFoundError):
        engine.plan_safest_migration(pid, ["does-not-exist"])


def test_control_plane_api_routes_end_to_end(client: TestClient) -> None:
    # 1. List L3 capabilities
    cap_resp = client.get("/api/v1/digital-twin/capabilities/l3")
    assert cap_resp.status_code == 200
    assert "instructor-api-subsystem" in cap_resp.json()

    # 2. Create project twin
    create_resp = client.post(
        "/api/v1/digital-twin/projects",
        json={"project_id": "api-twin", "project_name": "API Twin"},
    )
    assert create_resp.status_code == 201
    assert create_resp.json()["project_id"] == "api-twin"

    # Duplicate returns 409
    dup_resp = client.post(
        "/api/v1/digital-twin/projects",
        json={"project_id": "api-twin", "project_name": "API Twin"},
    )
    assert dup_resp.status_code == 409

    # 3. Sync architecture
    sync_resp = client.post(
        "/api/v1/digital-twin/projects/api-twin/sync-architecture",
        json={
            "proposed_architecture": {
                "selected_capabilities": [
                    "instructor-api-subsystem",
                    "qdrant-client-data-models",
                ],
                "dependencies": [
                    {
                        "source": "instructor-api-subsystem",
                        "target": "qdrant-client-data-models",
                        "relation": "depends_on",
                    }
                ],
            },
            "implementation_evidence": {
                "implemented_components": [
                    "instructor-api-subsystem",
                    "qdrant-client-data-models",
                ],
                "verified_tests": ["instructor-api-subsystem", "qdrant-client-data-models"],
            },
            "commit_sha": "1234567",
        },
    )
    assert sync_resp.status_code == 200

    # 4. Record runtime observation
    obs_resp = client.post(
        "/api/v1/digital-twin/projects/api-twin/observations",
        json={
            "node_id": "qdrant-client-data-models",
            "observed_p95_latency_ms": 310.0,
            "saturation_pct": 85.0,
            "requests_per_second": 80.0,
        },
    )
    assert obs_resp.status_code == 200

    # 5. Query change impact, stale facts, bottlenecks, and migration path
    impact_resp = client.post(
        "/api/v1/digital-twin/projects/api-twin/impact",
        json={"target_node_id": "qdrant-client-data-models"},
    )
    assert impact_resp.status_code == 200
    assert "instructor-api-subsystem" in impact_resp.json()["affected_components"]
    assert "test:instructor-api-subsystem" in impact_resp.json()["affected_tests"]

    stale_resp = client.get("/api/v1/digital-twin/projects/api-twin/stale")
    assert stale_resp.status_code == 200
    assert stale_resp.json()["freshness_ratio"] == 1.0

    bottleneck_resp = client.get("/api/v1/digital-twin/projects/api-twin/bottlenecks")
    assert bottleneck_resp.status_code == 200
    assert bottleneck_resp.json()["bottlenecks"][0]["node_id"] == "qdrant-client-data-models"

    mig_resp = client.post(
        "/api/v1/digital-twin/projects/api-twin/migration-path",
        json={"target_node_ids": ["instructor-api-subsystem", "qdrant-client-data-models"]},
    )
    assert mig_resp.status_code == 200
    assert mig_resp.json()["safe_to_proceed"] is True

    # 404 on unknown project
    missing_resp = client.get("/api/v1/digital-twin/projects/unknown")
    assert missing_resp.status_code == 404
