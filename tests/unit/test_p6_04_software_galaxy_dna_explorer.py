"""Unit and API tests for P6-04 — Software Galaxy and DNA Explorer."""

from __future__ import annotations

import json
import time
from collections.abc import Generator

import pytest
from app.capability_routes import CapabilityRecord
from app.galaxy_explorer_routes import router as galaxy_router
from app.intelligence_routes import RepositoryRecord, SoftwareDnaRecord
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app as control_plane_app
from packages.foundry_ui.software_galaxy import (
    EdgeKind,
    GalaxyEdge,
    GalaxyNode,
    NodeKind,
    SoftwareGalaxyService,
)
from packages.network_orchestration.software_dna_explorer import L3_VERIFIED_CAPABILITIES


def _build_catalog_service() -> SoftwareGalaxyService:
    repositories = [
        {
            "id": "repo-instructor",
            "name": "instructor",
            "source_url": "https://github.com/jxnl/instructor",
            "commit_sha": "abc1234567890",
            "license": "MIT",
            "status": "ANALYZED",
        },
        {
            "id": "repo-stripe",
            "name": "stripe-python",
            "source_url": "https://github.com/stripe/stripe-python",
            "commit_sha": "def9876543210",
            "license": "MIT",
            "status": "ANALYZED",
        },
        {
            "id": "repo-experimental",
            "name": "experimental-ui",
            "source_url": "https://github.com/example/experimental-ui",
            "commit_sha": "000111222333",
            "license": "Apache-2.0",
            "status": "REGISTERED",
        },
    ]
    dna_by_repo_id = {
        "repo-instructor": {
            "languages": ["python"],
            "frameworks": ["fastapi", "pydantic"],
            "architecture_style": "modular",
            "maturity_level": "L3",
            "test_coverage": 92.0,
        },
        "repo-stripe": {
            "languages": ["python"],
            "frameworks": ["httpx"],
            "architecture_style": "sdk",
            "maturity_level": "L3",
            "test_coverage": 89.0,
        },
        "repo-experimental": {
            "languages": ["typescript"],
            "frameworks": ["react"],
            "architecture_style": "spa",
            "maturity_level": "L1",
            "test_coverage": 25.0,
        },
    }
    capabilities = [
        {
            "id": "cap-inst-models",
            "name": "instructor-data-models",
            "level": "component",
            "summary": "Typed Pydantic output models for structured LLM extraction.",
            "source_repo": "https://github.com/jxnl/instructor",
            "source_commit": "abc1234567890",
            "license": "MIT",
            "maturity": "L3",
            "tests_passed": True,
            "critical_findings": 0,
            "quarantined": False,
            "contract": {
                "supported_stacks": ["python"],
                "frameworks": ["pydantic"],
                "evidence_refs": ["pytest:instructor-models#pass"],
                "source_files": [{"path": "instructor/models.py"}],
            },
        },
        {
            "id": "cap-inst-api",
            "name": "instructor-api-subsystem",
            "level": "subsystem",
            "summary": "FastAPI subsystem wrapping instructor structured outputs.",
            "source_repo": "https://github.com/jxnl/instructor",
            "source_commit": "abc1234567890",
            "license": "MIT",
            "maturity": "L3",
            "tests_passed": True,
            "critical_findings": 0,
            "quarantined": False,
            "contract": {
                "supported_stacks": ["python"],
                "frameworks": ["fastapi", "pydantic"],
                "dependencies": ["instructor-data-models"],
                "evidence_refs": ["pytest:instructor-api#pass"],
            },
        },
        {
            "id": "cap-stripe-api",
            "name": "stripe-python-api-subsystem",
            "level": "subsystem",
            "summary": "Billing API subsystem reusing stripe-python.",
            "source_repo": "https://github.com/stripe/stripe-python",
            "source_commit": "def9876543210",
            "license": "MIT",
            "maturity": "L3",
            "tests_passed": True,
            "critical_findings": 0,
            "quarantined": False,
            "contract": {
                "supported_stacks": ["python"],
                "frameworks": ["httpx"],
                "dependencies": ["instructor-api-subsystem"],
                "evidence_refs": ["pytest:stripe-api#pass"],
            },
        },
        {
            "id": "cap-unverified-widget",
            "name": "experimental-ui-widget",
            "level": "component",
            "summary": "Draft widget without verification tests.",
            "source_repo": "https://github.com/example/experimental-ui",
            "source_commit": "000111222333",
            "license": "Apache-2.0",
            "maturity": "L1",
            "tests_passed": False,
            "critical_findings": 0,
            "quarantined": False,
            "contract": {
                "supported_stacks": ["typescript"],
                "frameworks": ["react"],
                "dependencies": ["instructor-data-models"],
            },
        },
        {
            "id": "cap-quarantined",
            "name": "legacy-unsafe-connector",
            "level": "component",
            "summary": "Quarantined connector with critical findings.",
            "source_repo": "https://github.com/example/experimental-ui",
            "source_commit": "000111222333",
            "license": "GPL-3.0",
            "maturity": "L0",
            "tests_passed": False,
            "critical_findings": 2,
            "quarantined": True,
            "quarantine_reason": "Unresolved critical security findings",
            "contract": {
                "supported_stacks": ["python"],
                "frameworks": ["fastapi"],
            },
        },
    ]
    return SoftwareGalaxyService.build_from_catalog(
        repositories=repositories,
        capabilities=capabilities,
        dna_by_repo_id=dna_by_repo_id,
    )


def test_every_node_maps_to_real_catalog_record_and_edges_have_provenance() -> None:
    service = _build_catalog_service()
    graph = service.get_graph()

    assert graph.summary["total_nodes"] == 8
    for node in graph.nodes:
        assert node.catalog_record_id is not None
        assert node.catalog_record_type in {"repository", "capability"}
        assert node.source_evidence is not None
        assert node.source_evidence.catalog_record_id == node.catalog_record_id

    assert len(graph.edges) > 0
    for edge in graph.edges:
        assert edge.provenance is not None
        assert edge.provenance.source_record_id
        assert edge.provenance.derivation in {
            "repository_extraction",
            "catalog_contract",
            "compatibility_check",
        }


def test_unverified_and_quarantined_capabilities_are_visually_distinct() -> None:
    service = _build_catalog_service()
    verified_node = service.get_node("cap:cap-inst-models")
    unverified_node = service.get_node("cap:cap-unverified-widget")
    quarantined_node = service.get_node("cap:cap-quarantined")

    assert verified_node is not None and verified_node.visual_style == "verified"
    assert unverified_node is not None and unverified_node.visual_style == "unverified"
    assert quarantined_node is not None and quarantined_node.visual_style == "quarantined"

    graph = service.get_graph()
    assert graph.summary["verified_count"] >= 4
    assert graph.summary["unverified_count"] >= 2
    assert graph.summary["quarantined_count"] == 1


def test_filters_for_language_framework_maturity_license_and_validation() -> None:
    service = _build_catalog_service()

    py_fastapi = service.get_graph(
        language="python",
        framework="fastapi",
        maturity="L3",
        license_name="MIT",
        validated=True,
    )
    ids = {n.node_id for n in py_fastapi.nodes}
    assert "repo:repo-instructor" in ids
    assert "cap:cap-inst-api" in ids
    assert "cap:cap-unverified-widget" not in ids
    assert "cap:cap-quarantined" not in ids

    ts_unverified = service.get_graph(language="typescript", validated=False)
    ts_ids = {n.node_id for n in ts_unverified.nodes}
    assert "cap:cap-unverified-widget" in ts_ids
    assert "repo:repo-experimental" in ts_ids
    assert "cap:cap-inst-models" not in ts_ids

    apache_only = service.get_graph(license_name="Apache-2.0")
    assert all(n.license == "Apache-2.0" for n in apache_only.nodes)
    assert len(apache_only.nodes) == 2


def test_dependency_and_compatibility_overlays() -> None:
    service = _build_catalog_service()

    dep_graph = service.get_graph(overlay="dependency")
    assert len(dep_graph.edges) > 0
    assert all(
        e.kind in {EdgeKind.CONTAINS, EdgeKind.DEPENDS_ON, EdgeKind.IMPLEMENTS}
        for e in dep_graph.edges
    )

    compat_graph = service.get_graph(overlay="compatibility")
    assert len(compat_graph.edges) > 0
    assert all(
        e.kind in {EdgeKind.COMPATIBLE_WITH, EdgeKind.INTEGRATES_WITH}
        for e in compat_graph.edges
    )
    # stripe repo (python) should be compatible with instructor-data-models (python, L3, MIT)
    compat_pairs = {(e.source_id, e.target_id) for e in compat_graph.edges}
    assert ("repo:repo-stripe", "cap:cap-inst-models") in compat_pairs
    # quarantined capability must NOT receive a verified compatibility edge
    assert ("repo:repo-stripe", "cap:cap-quarantined") not in compat_pairs


def test_source_evidence_on_node_selection() -> None:
    service = _build_catalog_service()
    inspection = service.inspect_node("cap:cap-inst-models")

    assert inspection.source_evidence.catalog_record_id == "cap-inst-models"
    assert inspection.source_evidence.commit_sha == "abc1234567890"
    assert "pytest:instructor-models#pass" in inspection.source_evidence.evidence_refs
    assert "instructor/models.py" in inspection.source_evidence.source_files
    assert inspection.dna_profile is not None
    assert inspection.dna_profile.repo_id == "repo-instructor"
    assert len(inspection.connected_edges) > 0


def test_search_and_compare_nodes_with_dna_and_l3_recommendations() -> None:
    service = _build_catalog_service()

    results = service.search_nodes("stripe")
    assert any(n.node_id == "cap:cap-stripe-api" for n in results)

    comparison = service.compare_nodes("repo:repo-instructor", "cap:cap-stripe-api")
    assert "python" in comparison.shared_languages
    assert comparison.both_validated is True
    assert comparison.license_match is True
    assert comparison.compatibility_outcome == "verified"
    assert any("L3-verified" in rec for rec in comparison.recommendations)

    # Comparing two repositories also populates SoftwareDNAExplorer comparison
    repo_comp = service.compare_nodes("repo:repo-instructor", "repo:repo-stripe")
    assert repo_comp.dna_comparison is not None
    assert repo_comp.dna_comparison.left_repo_id == "repo-instructor"
    assert repo_comp.dna_comparison.right_repo_id == "repo-stripe"


def test_impact_visualization_transitive_and_risk_detection() -> None:
    service = _build_catalog_service()
    # cap-inst-models <- cap-inst-api <- cap-stripe-api, plus cap-unverified-widget -> cap-inst-models
    impact = service.compute_impact("cap:cap-inst-models", max_depth=4)

    downstream_ids = {entry.node_id for entry in impact.downstream_dependents}
    assert "cap:cap-inst-api" in downstream_ids
    assert "cap:cap-stripe-api" in downstream_ids
    assert "cap:cap-unverified-widget" in downstream_ids
    assert "cap:cap-unverified-widget" in impact.unverified_risk_nodes
    assert impact.total_affected_nodes >= 3
    assert impact.impact_score > 0.0
    assert len(impact.affected_edge_ids) >= 3


def test_large_graph_navigability_and_performance() -> None:
    service = SoftwareGalaxyService()
    t0 = time.perf_counter()
    node_count = 600
    for i in range(node_count):
        service.add_node(
            GalaxyNode(
                node_id=f"cap:node-{i}",
                label=f"capability-{i}",
                kind=NodeKind.CAPABILITY,
                catalog_record_id=f"node-{i}",
                catalog_record_type="capability",
                languages=["python"] if i % 2 == 0 else ["typescript"],
                frameworks=["fastapi"] if i % 3 == 0 else ["react"],
                maturity="L3" if i % 2 == 0 else "L1",
                license="MIT",
                validated=(i % 2 == 0),
            )
        )
        if i > 0:
            service.add_edge(
                GalaxyEdge(
                    edge_id=f"dep:{i}->{i - 1}",
                    source_id=f"cap:node-{i}",
                    target_id=f"cap:node-{i - 1}",
                    kind=EdgeKind.DEPENDS_ON,
                )
            )

    page = service.get_graph(language="python", limit=50, offset=100)
    impact = service.compute_impact("cap:node-599", max_depth=4)
    elapsed = time.perf_counter() - t0

    assert len(page.nodes) == 50
    assert page.summary["total_matching_nodes"] == 300
    assert page.summary["truncated"] == 1
    assert len(impact.upstream_dependencies) == 4
    assert elapsed < 1.5, f"Large graph operations took too long: {elapsed:.3f}s"


@pytest.fixture()
def galaxy_api_client() -> Generator[TestClient, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    # Seed real catalog records into SQLite test DB
    with TestingSession() as db:
        repo = RepositoryRecord(
            id="db-repo-1",
            name="instructor",
            source_url="https://github.com/jxnl/instructor",
            local_path="/repos/instructor",
            commit_sha="aaabbbccc111",
            license="MIT",
            status="ANALYZED",
        )
        db.add(repo)
        db.flush()

        dna = SoftwareDnaRecord(
            id="db-dna-1",
            repository_id="db-repo-1",
            commit_sha="aaabbbccc111",
            analyzer_version="1.0.0",
            dna_json=json.dumps(
                {
                    "languages": ["python"],
                    "frameworks": ["fastapi", "pydantic"],
                    "architecture_style": "modular",
                    "maturity_level": "L3",
                }
            ),
        )
        db.add(dna)

        cap1 = CapabilityRecord(
            id="db-cap-1",
            name="instructor-data-models",
            version="1.0.0",
            level="component",
            summary="Structured Pydantic data models",
            source_repo="https://github.com/jxnl/instructor",
            source_commit="aaabbbccc111",
            license="MIT",
            maturity="L3",
            tests_passed=True,
            critical_findings=0,
            quarantined=False,
            contract_json=json.dumps(
                {
                    "supported_stacks": ["python"],
                    "frameworks": ["pydantic"],
                    "evidence_refs": ["pytest:db-cap-1"],
                }
            ),
        )
        cap2 = CapabilityRecord(
            id="db-cap-2",
            name="instructor-api-subsystem",
            version="1.0.0",
            level="subsystem",
            summary="FastAPI subsystem depending on instructor-data-models",
            source_repo="https://github.com/jxnl/instructor",
            source_commit="aaabbbccc111",
            license="MIT",
            maturity="L1",
            tests_passed=False,
            critical_findings=0,
            quarantined=False,
            contract_json=json.dumps(
                {
                    "supported_stacks": ["python"],
                    "frameworks": ["fastapi"],
                    "dependencies": ["instructor-data-models"],
                }
            ),
        )
        db.add_all([cap1, cap2])
        db.commit()

    def _override_db() -> Generator[Session, None, None]:
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    test_app = FastAPI()
    test_app.include_router(galaxy_router)
    test_app.dependency_overrides[get_db] = _override_db
    try:
        with TestClient(test_app) as client:
            yield client
    finally:
        test_app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_galaxy_routes_registered_on_control_plane_app() -> None:
    paths = set(control_plane_app.openapi().get("paths", {}).keys())
    assert "/api/v1/galaxy/graph" in paths
    assert "/api/v1/galaxy/search" in paths
    assert "/api/v1/galaxy/compare" in paths
    assert "/api/v1/galaxy/nodes/{node_id}" in paths
    assert "/api/v1/galaxy/nodes/{node_id}/impact" in paths
    assert "/api/v1/galaxy/capabilities/l3" in paths


def test_galaxy_api_endpoints_end_to_end(galaxy_api_client: TestClient) -> None:
    # 1. L3 capability list
    l3_res = galaxy_api_client.get("/api/v1/galaxy/capabilities/l3")
    assert l3_res.status_code == 200
    l3_payload = l3_res.json()
    assert l3_payload["count"] == len(L3_VERIFIED_CAPABILITIES)
    assert "instructor-data-models" in l3_payload["capabilities"]

    # 2. Filtered graph
    graph_res = galaxy_api_client.get("/api/v1/galaxy/graph?language=python&overlay=dependency")
    assert graph_res.status_code == 200
    graph_data = graph_res.json()
    assert graph_data["summary"]["total_nodes"] == 3
    assert graph_data["summary"]["verified_count"] == 2
    assert graph_data["summary"]["unverified_count"] == 1
    assert graph_data["facets"]["languages"] == ["python"]

    # 3. Search
    search_res = galaxy_api_client.get("/api/v1/galaxy/search?q=Structured")
    assert search_res.status_code == 200
    assert search_res.json()["count"] == 1
    assert search_res.json()["nodes"][0]["node_id"] == "cap:db-cap-1"

    # 4. Node inspection with source evidence
    inspect_res = galaxy_api_client.get("/api/v1/galaxy/nodes/cap:db-cap-1")
    assert inspect_res.status_code == 200
    inspect_data = inspect_res.json()
    assert inspect_data["source_evidence"]["catalog_record_id"] == "db-cap-1"
    assert inspect_data["source_evidence"]["commit_sha"] == "aaabbbccc111"
    assert inspect_data["dna_profile"]["repo_id"] == "db-repo-1"

    # 5. Impact visualization
    impact_res = galaxy_api_client.get("/api/v1/galaxy/nodes/cap:db-cap-1/impact?max_depth=3")
    assert impact_res.status_code == 200
    impact_data = impact_res.json()
    assert any(d["node_id"] == "cap:db-cap-2" for d in impact_data["downstream_dependents"])
    assert "cap:db-cap-2" in impact_data["unverified_risk_nodes"]

    # 6. Compare
    compare_res = galaxy_api_client.get(
        "/api/v1/galaxy/compare?left_id=cap:db-cap-1&right_id=cap:db-cap-2"
    )
    assert compare_res.status_code == 200
    compare_data = compare_res.json()
    assert compare_data["both_validated"] is False
    assert compare_data["maturity_delta"] == 2

    # 7. 404 on unknown node
    missing_res = galaxy_api_client.get("/api/v1/galaxy/nodes/cap:does-not-exist")
    assert missing_res.status_code == 404
