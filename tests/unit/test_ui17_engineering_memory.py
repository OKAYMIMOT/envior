"""UI-17 — Engineering Memory unit, API, epistemic uncertainty, HTML, and DESIGN.md tests."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from app.engineering_memory_ui_routes import reset_engineering_memory_ui_overlays
from app.memory_routes import EngineeringMemoryRecord
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.db import Base, get_db
from app.main import app as control_plane_app
from packages.common_models.engineering_memory import (
    MemoryEntry,
    MemoryProvenance,
    OutcomeFeedback,
)
from packages.common_models.intelligence_environment import MemoryValidationState
from packages.foundry_ui.engineering_memory_ui import (
    L3_VERIFIED_CAPABILITIES,
    project_lifecycle_entry_to_detail,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

REQUIRED_L3_CAPABILITIES = {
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
def isolated_client(tmp_path: Path) -> Iterator[tuple[TestClient, sessionmaker[Session]]]:
    """Provide a FastAPI TestClient backed by an isolated SQLite database."""
    reset_engineering_memory_ui_overlays()
    db_path = tmp_path / "ui17_engineering_memory.db"
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False},
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    def _override_get_db() -> Iterator[Session]:
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    control_plane_app.dependency_overrides[get_db] = _override_get_db
    try:
        client = TestClient(control_plane_app, headers={"X-User-Role": "platform_admin"})
        yield client, TestingSessionLocal
    finally:
        control_plane_app.dependency_overrides.pop(get_db, None)
        engine.dispose()
        reset_engineering_memory_ui_overlays()


def _seed_memory(
    session_factory: sessionmaker[Session],
    *,
    title: str,
    summary: str,
    category: str = "architecture",
    evidence_refs: list[str] | None = None,
    outcome_links: list[str] | None = None,
    confidence: float = 0.75,
    status: str = "ACTIVE",
    reviewed: bool = True,
    scope: str = "shared",
    created_at: datetime | None = None,
    expires_at: datetime | None = None,
) -> str:
    with session_factory() as db:
        rec = EngineeringMemoryRecord(
            category=category,
            title=title,
            summary=summary,
            evidence_refs_json=json.dumps(evidence_refs if evidence_refs is not None else []),
            outcome_links_json=json.dumps(outcome_links if outcome_links is not None else []),
            confidence=confidence,
            status=status,
            reviewed=reviewed,
            scope=scope,
            created_at=created_at or datetime.now(UTC),
            expires_at=expires_at,
        )
        db.add(rec)
        db.commit()
        db.refresh(rec)
        return rec.id


def test_l3_verified_capabilities_reused(
    isolated_client: tuple[TestClient, sessionmaker[Session]],
) -> None:
    client, _ = isolated_client
    assert REQUIRED_L3_CAPABILITIES.issubset(set(L3_VERIFIED_CAPABILITIES.keys()))
    resp = client.get("/api/v1/ux/engineering-memory/capabilities/l3")
    assert resp.status_code == 200
    body = resp.json()
    assert REQUIRED_L3_CAPABILITIES.issubset(set(body.keys()))
    for cap_id in REQUIRED_L3_CAPABILITIES:
        assert body[cap_id]["maturity"] == "L3"


def test_lifecycle_entry_projection_surfaces_limitations_and_outcome_impact() -> None:
    now = datetime.now(UTC)
    entry = MemoryEntry(
        memory_id="mem-life-1",
        memory_type="engineering",
        subject="Retry backoff prevents webhook thundering herd",
        summary="Use exponential jittered backoff on Resend webhook delivery retries.",
        reusability="context_specific",
        applicable_conditions=["high-volume webhook fanout"],
        known_failure_conditions=["strict sub-100ms SLA"],
        provenance=MemoryProvenance(
            source="agent",
            actor="builder-agent",
            project_id="proj-alpha",
            run_id="run-42",
            commit_sha="abc1234",
        ),
        evidence_refs=["pytest:tests/unit/test_webhooks.py::test_backoff"],
        outcome_links=["pr-108"],
        verified=True,
        confidence=0.88,
        version=2,
        created_at=now.isoformat(),
        feedback_history=[
            OutcomeFeedback(
                outcome_ref="pr-108",
                helped=True,
                rework_avoided=3,
                cost_saved_usd=42.5,
                notes="Eliminated retry storm in staging.",
            )
        ],
    )
    detail = project_lifecycle_entry_to_detail(entry, applied_projects=["proj-beta"], now=now)
    assert detail.validation_state == MemoryValidationState.VERIFIED
    assert detail.version == "v2"
    assert detail.source_project_id == "proj-alpha"
    assert detail.source_run_id == "run-42"
    assert detail.applied_in_projects == ["proj-alpha", "proj-beta"]
    assert detail.changed_future_decision is True
    assert detail.outcome_impact_status == "changed_outcome_positively"
    assert detail.rework_avoided_total == 3
    assert detail.cost_saved_usd_total == 42.5
    assert "strict sub-100ms SLA" in detail.known_limitations
    assert "bounded by its recorded context" in detail.caution_notice


def test_entries_listing_surfaces_staleness_contradictions_and_private_isolation(
    isolated_client: tuple[TestClient, sessionmaker[Session]],
) -> None:
    client, sf = isolated_client
    now = datetime.now(UTC)

    verified_id = _seed_memory(
        sf,
        title="Pin SQLite foreign keys",
        summary="Enable PRAGMA foreign_keys=ON in test fixtures.",
        evidence_refs=["pytest:test_db.py"],
        outcome_links=["run-1"],
        confidence=0.9,
        reviewed=True,
    )
    stale_id = _seed_memory(
        sf,
        title="Legacy Redis serializer",
        summary="Use pickle for fast cache writes.",
        evidence_refs=["bench:2025-01"],
        confidence=0.45,
        reviewed=False,
        created_at=now - timedelta(days=140),
        expires_at=now - timedelta(days=5),
    )
    _seed_memory(
        sf,
        title="Private user shortcut",
        summary="Prefer compact diffs.",
        evidence_refs=["pref:1"],
        scope="private_user",
    )

    resp = client.get("/api/v1/ux/engineering-memory/entries")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_matching"] == 2
    assert data["metrics"]["verified_entries"] == 1
    assert data["metrics"]["stale_entries"] == 1
    by_id = {e["memory_id"]: e for e in data["entries"]}
    assert by_id[verified_id]["validation_state"] == "verified"
    assert by_id[stale_id]["validation_state"] == "stale"
    assert by_id[stale_id]["is_stale"] is True
    assert "expired" in by_id[stale_id]["uncertainty_flags"]
    assert "low_confidence" in by_id[stale_id]["uncertainty_flags"]

    # Filter only conflicted or stale
    stale_only = client.get(
        "/api/v1/ux/engineering-memory/entries",
        params={"only_conflicted_or_stale": "true"},
    )
    assert stale_only.status_code == 200
    assert [e["memory_id"] for e in stale_only.json()["entries"]] == [stale_id]

    # Include private scope explicitly
    with_priv = client.get(
        "/api/v1/ux/engineering-memory/entries",
        params={"include_private": "true"},
    )
    assert with_priv.status_code == 200
    assert with_priv.json()["total_matching"] == 3


def test_contradiction_outcome_impact_and_revalidation_workflows(
    isolated_client: tuple[TestClient, sessionmaker[Session]],
) -> None:
    client, sf = isolated_client
    now = datetime.now(UTC)

    mem_id = _seed_memory(
        sf,
        title="Batch Qdrant upserts to 256 vectors",
        summary="Upserting 256 vectors per request balances memory and throughput.",
        category="execution",
        evidence_refs=["run:qdrant-bench-1"],
        confidence=0.8,
        reviewed=False,
        created_at=now - timedelta(days=120),
    )

    # 1. Record outcome impact
    impact_resp = client.post(
        f"/api/v1/ux/engineering-memory/entries/{mem_id}/outcome-impact",
        json={
            "project_id": "proj-atlas",
            "outcome_ref": "pr-204",
            "changed_decision": True,
            "rework_avoided": 2,
            "cost_saved_usd": 18.75,
            "notes": "Avoided OOM during ingestion batch.",
            "actor": "qa-engineer",
        },
    )
    assert impact_resp.status_code == 200
    impact = impact_resp.json()
    assert impact["changed_future_decision"] is True
    assert impact["outcome_impact_status"] == "changed_outcome_positively"
    assert "proj-atlas" in impact["applied_in_projects"]
    assert impact["rework_avoided_total"] == 2
    assert impact["cost_saved_usd_total"] == 18.75

    # 2. Revalidate stale memory -> becomes VERIFIED
    reval_resp = client.post(
        f"/api/v1/ux/engineering-memory/entries/{mem_id}/revalidate",
        json={
            "evidence_refs": ["pytest:test_qdrant_batch.py"],
            "outcome_links": ["pr-204"],
            "extend_days": 90,
            "actor": "verifier",
        },
    )
    assert reval_resp.status_code == 200
    reval = reval_resp.json()
    assert reval["is_stale"] is False
    assert reval["validation_state"] == "verified"
    assert "pytest:test_qdrant_batch.py" in reval["supporting_evidence"]

    # 3. Record contradiction -> preserved as CONTRADICTED, never deleted
    contra_resp = client.post(
        f"/api/v1/ux/engineering-memory/entries/{mem_id}/contradictions",
        json={
            "counterexample": "With 3072-dim embeddings, batch size 256 exceeded 4MB payload limit.",
            "source_project_id": "proj-nebula",
            "source_run_id": "run-99",
            "evidence_ref": "incident:inc-77",
            "actor": "sre-agent",
        },
    )
    assert contra_resp.status_code == 200
    contra = contra_resp.json()
    assert contra["validation_state"] == "contradicted"
    assert "contradicted" in contra["uncertainty_flags"]
    assert len(contra["contradictions"]) == 1
    assert "3072-dim embeddings" in contra["contradictions"][0]["counterexample"]

    # 4. Detail endpoint returns 404 for unknown memory
    assert client.get("/api/v1/ux/engineering-memory/entries/does-not-exist").status_code == 404


def test_stitch_html_ui_renders_epistemic_notice_and_escapes_xss(
    isolated_client: tuple[TestClient, sessionmaker[Session]],
) -> None:
    client, sf = isolated_client
    mem_id = _seed_memory(
        sf,
        title="<script>alert('xss')</script> Memory Title",
        summary="Lesson with <b>untrusted</b> markup.",
        evidence_refs=["ev-1"],
    )

    resp = client.get(f"/api/v1/ux/engineering-memory/ui?selected_id={mem_id}")
    assert resp.status_code == 200
    html = resp.text
    assert "Engineering Memory (UI-17)" in html
    assert "not unquestionable truth" in html
    assert "<script>alert('xss')</script>" not in html
    assert "&lt;script&gt;alert(&#x27;xss&#x27;)&lt;/script&gt;" in html


def test_design_md_documents_ui17_stitch_tokens() -> None:
    design_md = (REPO_ROOT / "DESIGN.md").read_text(encoding="utf-8")
    assert "Engineering Memory (`UI-17`)" in design_md
    assert "/api/v1/ux/engineering-memory/ui" in design_md
    assert "#0b0c0e" in design_md
    assert "#315c4b" in design_md
    assert "#f43f5e" in design_md
