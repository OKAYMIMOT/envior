"""UI-14 — Intelligence Environment unit, API, provenance, and DESIGN.md tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from app.intelligence_environment_routes import (
    reset_intelligence_engine,
)
from app.intelligence_environment_routes import (
    router as intelligence_environment_router,
)
from fastapi import FastAPI
from fastapi.testclient import TestClient

from packages.common_models.intelligence_environment import (
    AttachCapabilityRequest,
    CapabilitySummary,
    DiscoverySourceMode,
    DiscoverySummary,
    IntelligenceExperienceMode,
    IntelligenceSearchRequest,
    IntelligenceTab,
    MaturityLevel,
    MemorySummary,
    MemoryValidationState,
    RepositoryAnalysisState,
    RepositorySummary,
)
from packages.foundry_ui.intelligence_environment import (
    L3_VERIFIED_CAPABILITIES,
    MATURITY_DEFINITIONS,
    IntelligenceEnvironmentEngine,
    IntelligenceNotFoundError,
    IntelligenceValidationError,
    render_intelligence_environment_html,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _reset_engine() -> None:
    reset_intelligence_engine()


def test_l3_capabilities_reused_complete() -> None:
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
    for cap_id in expected:
        assert L3_VERIFIED_CAPABILITIES[cap_id]["maturity"] == "L3"


def test_maturity_definitions_require_evidence_not_score_alone() -> None:
    levels = [d.level for d in MATURITY_DEFINITIONS]
    assert levels == [
        MaturityLevel.L0,
        MaturityLevel.L1,
        MaturityLevel.L2,
        MaturityLevel.L3,
        MaturityLevel.L4,
        MaturityLevel.L5,
    ]
    for definition in MATURITY_DEFINITIONS:
        assert definition.score_alone_sufficient is False
        assert len(definition.required_evidence) >= 2


def test_l3_capability_without_evidence_rejected() -> None:
    engine = IntelligenceEnvironmentEngine()
    with pytest.raises(IntelligenceValidationError, match="maturity_evidence"):
        engine.upsert_capability(
            CapabilitySummary(
                capability_id="cap-no-evidence",
                name="Unverified Claim",
                maturity=MaturityLevel.L3,
                maturity_evidence=[],
            )
        )


def test_analyzed_vs_discovered_repositories_and_search_filter() -> None:
    engine = IntelligenceEnvironmentEngine()
    engine.upsert_repository(
        RepositorySummary(
            repository_id="repo-analyzed",
            name="instructor-core",
            pinned_commit="a1b2c3d4",
            license="MIT",
            compliance_status="approved",
            analysis_state=RepositoryAnalysisState.ANALYZED,
            languages=["Python"],
            analyzer_version="dna-v2",
        )
    )
    engine.upsert_repository(
        RepositorySummary(
            repository_id="repo-discovered",
            name="instructor-experimental",
            analysis_state=RepositoryAnalysisState.DISCOVERED,
            languages=["Python"],
        )
    )

    state = engine.get_state(tab=IntelligenceTab.REPOSITORIES)
    assert state.metrics.repositories_total == 2
    assert state.metrics.repositories_analyzed == 1
    assert state.metrics.repositories_discovered_only == 1

    filtered = engine.search(
        IntelligenceSearchRequest(
            query="instructor",
            tabs=[IntelligenceTab.REPOSITORIES],
            only_analyzed_repositories=True,
        )
    )
    assert filtered.total_hits == 1
    assert filtered.hits[0].entity_id == "repo-analyzed"
    assert filtered.hits[0].status_badge == "ANALYZED"


def test_memory_contradictions_surface_uncertainty() -> None:
    engine = IntelligenceEnvironmentEngine()
    saved = engine.upsert_memory(
        MemorySummary(
            memory_id="mem-1",
            statement="Always enable connection pooling on SQLite",
            source_project_id="proj-alpha",
            confidence=0.82,
            validation_state=MemoryValidationState.VERIFIED,
            contradictions=["Caused lock contention in multi-worker test run #42"],
        )
    )
    assert saved.validation_state == MemoryValidationState.CONTRADICTED
    state = engine.get_state()
    assert state.metrics.memories_total == 1
    assert state.metrics.memories_conflicted_or_stale == 1


def test_discovery_separates_live_from_simulated_research() -> None:
    engine = IntelligenceEnvironmentEngine()
    engine.upsert_discovery(
        DiscoverySummary(
            opportunity_id="disc-live",
            title="API Governance Automation",
            source_mode=DiscoverySourceMode.LIVE,
            source_count=5,
            source_freshness="2026-12-14",
            corroborating_evidence=["customer-interview-01"],
        )
    )
    engine.upsert_discovery(
        DiscoverySummary(
            opportunity_id="disc-sim",
            title="Simulated Market Fixture",
            source_mode=DiscoverySourceMode.SIMULATED,
            source_count=2,
            source_freshness="fixture-v1",
        )
    )

    with_sim = engine.search(
        IntelligenceSearchRequest(tabs=[IntelligenceTab.DISCOVERY], include_simulated=True)
    )
    assert with_sim.total_hits == 2
    assert with_sim.simulated_hits == 1

    without_sim = engine.search(
        IntelligenceSearchRequest(tabs=[IntelligenceTab.DISCOVERY], include_simulated=False)
    )
    assert without_sim.total_hits == 1
    assert without_sim.simulated_hits == 0
    assert without_sim.hits[0].entity_id == "disc-live"


def test_blueprint_attachment_and_shared_provenance_chain() -> None:
    engine = IntelligenceEnvironmentEngine()
    engine.upsert_repository(
        RepositorySummary(
            repository_id="repo-1",
            name="instructor",
            pinned_commit="deadbeef1234",
            license="MIT",
            compliance_status="approved",
            analysis_state=RepositoryAnalysisState.ANALYZED,
            extracted_capability_ids=["cap-1"],
            analyzer_version="dna-v2",
        )
    )
    engine.upsert_capability(
        CapabilitySummary(
            capability_id="cap-1",
            name="instructor-data-models",
            maturity=MaturityLevel.L3,
            maturity_evidence=["pytest:42-passed", "semgrep:0-critical"],
            source_repository_id="repo-1",
            source_commit="deadbeef1234",
            source_files=["packages/common_models/schemas.py"],
            license="MIT",
            compatibility_status="compatible",
        )
    )
    engine.upsert_memory(
        MemorySummary(
            memory_id="mem-proj",
            statement="Pydantic v2 strict mode prevents silent coercion",
            source_project_id="proj-42",
            validation_state=MemoryValidationState.VERIFIED,
            supporting_evidence=["unit-test-19"],
        )
    )
    engine.upsert_discovery(
        DiscoverySummary(
            opportunity_id="disc-42",
            title="Structured Output Reliability",
            source_mode=DiscoverySourceMode.LIVE,
            linked_brief_project_id="proj-42",
        )
    )

    attachment = engine.attach_capability_to_blueprint(
        AttachCapabilityRequest(
            project_id="proj-42",
            capability_id="cap-1",
            architecture_node_id="node-schema-layer",
            adapter_notes="Bound to FastAPI request layer",
            actor="architect-agent",
        )
    )
    assert attachment.source_commit == "deadbeef1234"
    assert attachment.maturity == MaturityLevel.L3

    chain = engine.resolve_provenance_chain("node-schema-layer")
    assert chain.root_entity_id == "node-schema-layer"
    assert [r.repository_id for r in chain.source_repositories] == ["repo-1"]
    assert [c.capability_id for c in chain.capabilities] == ["cap-1"]
    assert [m.memory_id for m in chain.related_memories] == ["mem-proj"]
    assert [d.opportunity_id for d in chain.related_discoveries] == ["disc-42"]
    assert chain.completeness_warnings == []


def test_quarantined_capability_cannot_attach_and_missing_raises() -> None:
    engine = IntelligenceEnvironmentEngine()
    engine.upsert_capability(
        CapabilitySummary(
            capability_id="cap-bad",
            name="Vulnerable Package",
            maturity=MaturityLevel.L1,
            quarantined=True,
        )
    )
    with pytest.raises(IntelligenceValidationError, match="quarantined"):
        engine.attach_capability_to_blueprint(
            AttachCapabilityRequest(
                project_id="proj-1",
                capability_id="cap-bad",
                architecture_node_id="node-1",
            )
        )
    with pytest.raises(IntelligenceNotFoundError):
        engine.resolve_provenance_chain("nonexistent-entity")


def test_progressive_disclosure_preserves_one_source_of_truth() -> None:
    engine = IntelligenceEnvironmentEngine()
    engine.upsert_repository(
        RepositorySummary(
            repository_id="repo-shared",
            name="shared-repo",
            analysis_state=RepositoryAnalysisState.ANALYZED,
            pinned_commit="abc123",
        )
    )
    guided = engine.get_state(
        mode=IntelligenceExperienceMode.GUIDED, project_id="proj-ctx"
    )
    expert = engine.get_state(
        mode=IntelligenceExperienceMode.EXPERT, project_id="proj-ctx"
    )
    assert guided.active_project_id == "proj-ctx"
    assert expert.active_project_id == "proj-ctx"
    assert guided.repositories == expert.repositories
    assert "raw_provenance_graph" not in guided.disclosed_sections
    assert "raw_provenance_graph" in expert.disclosed_sections


def test_html_renderer_escapes_untrusted_content_and_has_a11y_landmarks() -> None:
    engine = IntelligenceEnvironmentEngine()
    engine.upsert_repository(
        RepositorySummary(
            repository_id="repo-xss",
            name='<script>alert("xss")</script>',
            analysis_state=RepositoryAnalysisState.DISCOVERED,
        )
    )
    state = engine.get_state(project_id="proj-<img src=x onerror=alert(1)>")
    html_out = render_intelligence_environment_html(state)
    assert "<script>alert" not in html_out
    assert "&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;" in html_out
    assert 'href="#main-content"' in html_out
    assert '<main id="main-content">' in html_out
    assert 'aria-label="Intelligence Environment Tabs"' in html_out


def test_fastapi_routes_end_to_end() -> None:
    test_app = FastAPI()
    test_app.include_router(intelligence_environment_router)
    client = TestClient(test_app)

    main_src = (REPO_ROOT / "apps" / "control-plane" / "app" / "main.py").read_text(
        encoding="utf-8"
    )
    assert "app.include_router(intelligence_environment_router)" in main_src

    l3_resp = client.get("/api/v1/ux/intelligence/capabilities/l3")
    assert l3_resp.status_code == 200
    assert "qdrant-client-data-models" in l3_resp.json()

    mat_resp = client.get("/api/v1/ux/intelligence/maturity-definitions")
    assert mat_resp.status_code == 200
    assert len(mat_resp.json()) == 6

    bad_cap = client.post(
        "/api/v1/ux/intelligence/capabilities",
        json={
            "capability_id": "cap-invalid",
            "name": "No Proof",
            "maturity": "L4",
            "maturity_evidence": [],
        },
    )
    assert bad_cap.status_code == 400

    repo_resp = client.post(
        "/api/v1/ux/intelligence/repositories",
        json={
            "repository_id": "repo-api",
            "name": "qdrant-client",
            "pinned_commit": "f00ba7",
            "license": "Apache-2.0",
            "analysis_state": "analyzed",
        },
    )
    assert repo_resp.status_code == 201

    cap_resp = client.post(
        "/api/v1/ux/intelligence/capabilities",
        json={
            "capability_id": "cap-qdrant",
            "name": "qdrant-client-data-models",
            "maturity": "L3",
            "maturity_evidence": ["pytest:pass"],
            "source_repository_id": "repo-api",
            "source_commit": "f00ba7",
            "license": "Apache-2.0",
        },
    )
    assert cap_resp.status_code == 201

    attach_resp = client.post(
        "/api/v1/ux/intelligence/provenance/attach",
        json={
            "project_id": "proj-e2e",
            "capability_id": "cap-qdrant",
            "architecture_node_id": "node-vector-store",
        },
    )
    assert attach_resp.status_code == 201

    prov_resp = client.get("/api/v1/ux/intelligence/provenance/node-vector-store")
    assert prov_resp.status_code == 200
    assert prov_resp.json()["capabilities"][0]["capability_id"] == "cap-qdrant"

    search_resp = client.post(
        "/api/v1/ux/intelligence/search",
        json={"query": "qdrant"},
    )
    assert search_resp.status_code == 200
    assert search_resp.json()["total_hits"] == 2

    ws_resp = client.get(
        "/api/v1/ux/intelligence/workspace",
        params={"project_id": "proj-e2e", "mode": "expert"},
    )
    assert ws_resp.status_code == 200
    assert ws_resp.json()["active_project_id"] == "proj-e2e"
    assert ws_resp.json()["metrics"]["blueprint_attachments_total"] == 1

    ui_resp = client.get(
        "/api/v1/ux/intelligence/ui",
        params={"project_id": "proj-e2e", "tab": "capabilities"},
    )
    assert ui_resp.status_code == 200
    assert "text/html" in ui_resp.headers["content-type"]
    assert "qdrant-client-data-models" in ui_resp.text


def test_design_md_documents_ui14_tokens_and_layout() -> None:
    design_md = (REPO_ROOT / "DESIGN.md").read_text(encoding="utf-8")
    assert "UI-14" in design_md
    assert "Intelligence Environment" in design_md
    assert "#0b0c0e" in design_md
    assert "#315c4b" in design_md
    assert "JetBrains Mono" in design_md
