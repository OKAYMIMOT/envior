"""P0-03 unit tests: Engineering memory audit, quality controls, and dry-run cleanup."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from workers.intelligence.durable_memory import DurableEngineeringMemory
from workers.intelligence.memory_audit import audit_engineering_memory


def test_memory_write_policy_propose_and_promote(tmp_path: Path) -> None:
    mem = DurableEngineeringMemory(tmp_path / "memory.db")

    # Agents may propose memory, but confidence is capped and verified=False until promoted
    proposed = mem.propose_lesson(
        project_name="envior-core",
        requirement="Cache capability embeddings",
        architecture="qdrant-client-data-models + sqlite",
        evidence_refs=["pytest://tests/unit/test_qdrant.py"],
        confidence=0.95,
    )
    assert proposed.verified is False
    assert proposed.promotion_status == "proposed"
    assert proposed.confidence <= 0.5

    # Unsupported claim without outcome_links cannot be promoted
    with pytest.raises(ValueError, match="outcome_link"):
        mem.promote_lesson(proposed.lesson_id, outcome_links=[])

    # Unverified high-confidence direct insert is rejected
    with pytest.raises(ValueError, match="high-confidence"):
        mem.record_lesson(
            project_name="envior-core",
            requirement="Unverified claim",
            architecture="none",
            evidence_refs=["note://unverified"],
            verified=False,
            confidence=0.9,
        )

    # Promoting with verified outcome_links succeeds
    promoted = mem.promote_lesson(
        proposed.lesson_id,
        outcome_links=["test://pytest-pass-100", "capability://qdrant-client-data-models"],
        confidence=0.9,
    )
    assert promoted["verified"] is True
    assert promoted["promotion_status"] == "promoted"
    assert promoted["confidence"] == 0.9
    assert "test://pytest-pass-100" in promoted["outcome_links"]


def test_private_memory_separation_from_shared_retrieval_and_export(tmp_path: Path) -> None:
    mem = DurableEngineeringMemory(tmp_path / "memory.db")

    shared = mem.record_lesson(
        project_name="shared-foundry",
        requirement="Use instructor-data-models for structured extraction",
        architecture="instructor-data-models",
        evidence_refs=["pr://123"],
        verified=True,
        confidence=0.88,
        scope="shared",
        outcome_links=["project://shared-foundry"],
    )
    private_user = mem.record_lesson(
        project_name="user-secret-app",
        requirement="User PII token rotation rule",
        architecture="vault",
        evidence_refs=["incident://user-1"],
        verified=True,
        confidence=0.85,
        scope="private_user",
        outcome_links=["incident://user-1"],
    )

    # Default shared retrieval must NOT expose private user data
    shared_results = mem.query_lessons(verified_only=True)
    ids = {r["lesson_id"] for r in shared_results}
    assert shared.lesson_id in ids
    assert private_user.lesson_id not in ids

    # Shared export must NOT expose private user data
    exported = mem.export_memory(include_private=False)
    exported_ids = {e["lesson_id"] for e in exported["entries"]}
    assert shared.lesson_id in exported_ids
    assert private_user.lesson_id not in exported_ids


def test_audit_detects_duplicates_contradictions_stale_unsupported_and_dry_run(
    tmp_path: Path,
) -> None:
    mem = DurableEngineeringMemory(tmp_path / "memory.db")
    now = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    old_ts = (now - timedelta(days=120)).isoformat()
    expired_ts = (now - timedelta(days=1)).isoformat()

    # Duplicate pair
    dup1 = mem.record_lesson(
        project_name="billing-svc",
        requirement="Stripe webhook idempotency",
        architecture="stripe-python-api-subsystem",
        evidence_refs=["test://webhook-1"],
        verified=True,
        confidence=0.9,
        outcome_links=["test://webhook-1"],
        created_at=now.isoformat(),
    )
    dup2 = mem.record_lesson(
        project_name="billing-svc",
        requirement="Stripe webhook idempotency",
        architecture="stripe-python-api-subsystem",
        evidence_refs=["test://webhook-2"],
        verified=True,
        confidence=0.85,
        outcome_links=["test://webhook-2"],
        created_at=now.isoformat(),
    )

    # Contradictory pair (retained and surfaced)
    c1 = mem.record_lesson(
        project_name="notify-svc",
        requirement="Email retry policy",
        architecture="resend-python-container-blueprint",
        successful_fixes=["exponential backoff with jitter"],
        evidence_refs=["test://retry-a"],
        verified=True,
        confidence=0.8,
        outcome_links=["test://retry-a"],
        created_at=now.isoformat(),
    )
    c2 = mem.record_lesson(
        project_name="notify-svc",
        requirement="Email retry policy",
        architecture="resend-python-container-blueprint",
        failed_approaches=["exponential backoff with jitter"],
        evidence_refs=["incident://retry-b"],
        verified=True,
        confidence=0.8,
        outcome_links=["incident://retry-b"],
        created_at=now.isoformat(),
    )
    mem.mark_contradiction(c1.lesson_id, c2.lesson_id)

    # Stale + unsupported (promoted without outcome_links, and expired/old)
    stale_unsupported = mem.record_lesson(
        project_name="legacy-svc",
        requirement="Legacy queue polling",
        architecture="worker-loop",
        evidence_refs=["log://old"],
        verified=True,
        confidence=0.75,
        outcome_links=[],
        created_at=old_ts,
        expires_at=expired_ts,
    )

    report = audit_engineering_memory(mem, stale_days=90, now=now)

    assert report["total_entries"] == 5
    assert report["private_exposed_in_shared_export"] is False
    assert any(
        set(d["lesson_ids"]) == {dup1.lesson_id, dup2.lesson_id} for d in report["duplicates"]
    )
    assert any(
        set(c["lesson_ids"]) == {c1.lesson_id, c2.lesson_id} and c["retained"]
        for c in report["contradictions"]
    )
    assert any(s["lesson_id"] == stale_unsupported.lesson_id for s in report["stale_entries"])
    assert any(u["lesson_id"] == stale_unsupported.lesson_id for u in report["unsupported_entries"])
    assert report["dry_run_cleanup"]["destructive"] is False
    assert report["dry_run_cleanup"]["total_recommended_actions"] >= 4

    # Verify non-destructive: all 5 records still exist
    assert (
        len(mem.query_lessons(verified_only=False, include_superseded=True, include_private=True))
        == 5
    )


def test_control_plane_memory_audit_export_and_privacy_routes() -> None:
    import sys
    from collections.abc import Iterator

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session, sessionmaker
    from sqlalchemy.pool import StaticPool

    cp_dir = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
    if cp_dir not in sys.path:
        sys.path.insert(0, cp_dir)

    from app.db import Base, get_db
    from app.main import app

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
        client = TestClient(app)
        headers = {"X-User-Role": "platform_admin"}

        # Unsupported high-confidence claim rejected
        bad = client.post(
            "/api/v1/engineering-memory",
            json={
                "category": "execution",
                "title": "Unsupported high confidence claim",
                "summary": "Claim without any evidence",
                "evidence_refs": [],
                "confidence": 0.9,
                "reviewed": False,
            },
            headers=headers,
        )
        assert bad.status_code == 422

        # Shared record
        shared_res = client.post(
            "/api/v1/engineering-memory",
            json={
                "category": "capability",
                "title": "Reuse instructor-api-subsystem",
                "summary": "Verified structured API pattern",
                "evidence_refs": ["test://instructor-api"],
                "outcome_links": ["capability://instructor-api-subsystem"],
                "confidence": 0.9,
                "reviewed": True,
                "scope": "shared",
            },
            headers=headers,
        )
        assert shared_res.status_code == 201

        # Private user record
        priv_res = client.post(
            "/api/v1/engineering-memory",
            json={
                "category": "project",
                "title": "Private user billing config",
                "summary": "Contains tenant-specific preferences",
                "evidence_refs": ["project://tenant-42"],
                "outcome_links": ["project://tenant-42"],
                "confidence": 0.8,
                "reviewed": True,
                "scope": "private_user",
            },
            headers=headers,
        )
        assert priv_res.status_code == 201

        # Shared search & export exclude private_user
        listed = client.get("/api/v1/engineering-memory").json()
        assert all(item["scope"] == "shared" for item in listed)

        exported = client.get("/api/v1/engineering-memory/export").json()
        assert exported["include_private"] is False
        assert all(item["scope"] == "shared" for item in exported["entries"])

        # Audit endpoint returns dry-run cleanup report
        audit = client.get("/api/v1/engineering-memory/audit").json()
        assert audit["shared_entries"] >= 1
        assert audit["private_entries"] >= 1
        assert audit["dry_run_cleanup"]["destructive"] is False
    finally:
        app.dependency_overrides.pop(get_db, None)
