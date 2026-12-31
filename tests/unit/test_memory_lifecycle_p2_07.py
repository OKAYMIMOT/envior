"""P2-07: Unit and API tests for Engineering Memory Lifecycle."""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "apps" / "control-plane"))
from app import memory_routes  # noqa: E402
from packages.common_models.engineering_memory import MemoryEntryCreate  # noqa: E402
from workers.intelligence.memory_lifecycle import (  # noqa: E402
    EngineeringMemoryLifecycle,
    run_memory_lifecycle_benchmark,
)

ADMIN = {"X-User-Role": "platform_admin"}


def _client_with_temp_db(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> TestClient:
    monkeypatch.setenv("ENVIOR_MEMORY_LIFECYCLE_DB", str(tmp_path / "lifecycle_api.db"))
    monkeypatch.setenv("ENVIOR_MEMORY_BENCHMARK_DB", str(tmp_path / "benchmark_api.db"))
    app = FastAPI()
    app.include_router(memory_routes.router)
    return TestClient(app)


def test_all_seven_memory_types_validate_and_persist(tmp_path: Path) -> None:
    store = EngineeringMemoryLifecycle(tmp_path / "mem.db")
    samples = [
        (
            "project",
            {"goals": ["ship P2-07"], "constraints": ["sqlite"], "state": "active"},
            "shared",
        ),
        ("engineering", {"pattern_name": "retry", "successful_fixes": ["backoff"]}, "shared"),
        (
            "capability",
            {"capability_id": "instructor-api-subsystem", "outcome": "worked"},
            "shared",
        ),
        (
            "model",
            {"model_id": "gemini-hydrogen-low", "task_type": "repair", "pass_rate": 0.91},
            "shared",
        ),
        (
            "operational",
            {"service": "control-plane", "latency_ms": 42.0, "failure_rate": 0.01},
            "shared",
        ),
        (
            "user_preference",
            {"preference_key": "verbosity", "preference_value": "concise"},
            "private_user",
        ),
        ("evaluation", {"benchmark_id": "bench-v1", "metric_scores": {"f1": 0.94}}, "shared"),
    ]
    for mtype, payload, expected_scope in samples:
        entry = store.write_memory(
            {
                "memory_type": mtype,
                "subject": f"sample-{mtype}",
                "summary": f"Verified lesson for {mtype}",
                "typed_payload": payload,
                "evidence_refs": [f"ev:{mtype}:1"],
                "outcome_links": [f"out:{mtype}:1"],
                "verified": True,
                "confidence": 0.85,
            }
        )
        assert entry.memory_type == mtype
        assert entry.scope == expected_scope
        assert entry.status == "promoted"

    # Invalid typed payload for capability (missing capability_id) must fail
    with pytest.raises(ValidationError):
        MemoryEntryCreate.model_validate(
            {
                "memory_type": "capability",
                "subject": "bad-cap",
                "summary": "Missing required capability_id",
                "typed_payload": {"outcome": "worked"},
                "evidence_refs": ["ev:1"],
            }
        )


def test_failed_attempt_cannot_be_stored_as_successful_pattern(tmp_path: Path) -> None:
    store = EngineeringMemoryLifecycle(tmp_path / "mem.db")

    with pytest.raises(ValidationError, match="successful_pattern"):
        store.write_memory(
            {
                "memory_type": "engineering",
                "subject": "qdrant pool timeout",
                "summary": "Attempted per-request client creation; failed under load.",
                "typed_payload": {"failed_approaches": ["per-request client"]},
                "outcome_type": "failure",
                "pattern_kind": "successful_pattern",
                "evidence_refs": ["log:run-99"],
                "outcome_links": ["outcome:run-99:fail"],
                "verified": True,
                "confidence": 0.8,
            }
        )

    with pytest.raises(ValidationError, match="successful_pattern"):
        store.write_memory(
            {
                "memory_type": "capability",
                "subject": "unleash flag init",
                "summary": "Capability failed to initialize.",
                "typed_payload": {
                    "capability_id": "unleash-client-python-container-blueprint",
                    "outcome": "failed",
                },
                "outcome_type": "partial",
                "pattern_kind": "successful_pattern",
                "evidence_refs": ["log:run-100"],
            }
        )

    # Storing the same failed attempt as a failure_lesson succeeds
    lesson = store.write_memory(
        {
            "memory_type": "engineering",
            "subject": "qdrant pool timeout",
            "summary": "Per-request client creation exhausts sockets.",
            "typed_payload": {"failed_approaches": ["per-request client"]},
            "outcome_type": "failure",
            "pattern_kind": "failure_lesson",
            "evidence_refs": ["log:run-99"],
            "outcome_links": ["outcome:run-99:fail"],
            "verified": True,
            "confidence": 0.85,
        }
    )
    assert lesson.pattern_kind == "failure_lesson"
    assert lesson.outcome_type == "failure"


def test_evidence_backed_write_policy_and_promotion(tmp_path: Path) -> None:
    store = EngineeringMemoryLifecycle(tmp_path / "mem.db")

    # Missing evidence_refs rejected
    with pytest.raises(ValidationError, match="evidence_ref"):
        store.write_memory(
            {
                "memory_type": "engineering",
                "subject": "no evidence",
                "summary": "Unsupported claim",
                "evidence_refs": [],
            }
        )

    # Unverified high-confidence rejected
    with pytest.raises(ValidationError, match="confidence 0.5"):
        store.write_memory(
            {
                "memory_type": "engineering",
                "subject": "unverified high conf",
                "summary": "Claim without verification",
                "evidence_refs": ["note:1"],
                "verified": False,
                "confidence": 0.9,
            }
        )

    # Propose caps at 0.5, then promote with verified outcome_links
    proposed = store.propose_memory(
        {
            "memory_type": "engineering",
            "subject": "stripe raw body",
            "summary": "Pass raw bytes to Stripe webhook verification.",
            "evidence_refs": ["pr:123"],
            "confidence": 0.95,
        }
    )
    assert proposed.verified is False
    assert proposed.confidence <= 0.5
    assert proposed.status == "proposed"

    promoted = store.promote_memory(
        proposed.memory_id,
        outcome_links=["pytest:tests/test_stripe.py::passed"],
        confidence=0.9,
    )
    assert promoted.verified is True
    assert promoted.confidence == 0.9
    assert promoted.status == "promoted"


def test_context_specific_vs_general_reusability_and_ranking(tmp_path: Path) -> None:
    store = EngineeringMemoryLifecycle(tmp_path / "mem.db")

    # Context-specific without applicable_conditions or project_id is rejected
    with pytest.raises(ValidationError, match="Context-specific"):
        store.write_memory(
            {
                "memory_type": "engineering",
                "subject": "windows path separator",
                "summary": "Use pathlib on Windows.",
                "reusability": "context_specific",
                "evidence_refs": ["ev:1"],
            }
        )

    general = store.write_memory(
        {
            "memory_type": "engineering",
            "subject": "webhook signature verification",
            "summary": "Always verify webhook signature using raw body bytes.",
            "reusability": "general",
            "evidence_refs": ["ev:gen1", "ev:gen2"],
            "outcome_links": ["out:gen1"],
            "verified": True,
            "confidence": 0.85,
        }
    )
    ctx_specific = store.write_memory(
        {
            "memory_type": "engineering",
            "subject": "webhook signature verification",
            "summary": "On AWS API Gateway v1, enable binary media types for raw body bytes.",
            "reusability": "context_specific",
            "applicable_conditions": ["aws_api_gateway_v1"],
            "provenance": {"project_id": "proj-gw"},
            "evidence_refs": ["ev:ctx1", "ev:ctx2"],
            "outcome_links": ["out:ctx1"],
            "verified": True,
            "confidence": 0.85,
        }
    )

    # Querying with matching context ranks context-specific higher
    hits_matching = store.retrieve(
        "webhook signature raw body",
        project_id="proj-gw",
        conditions=["aws_api_gateway_v1"],
    )
    assert hits_matching[0].entry.memory_id == ctx_specific.memory_id
    assert hits_matching[0].reusability == "context_specific"
    assert hits_matching[0].evidence_refs == ["ev:ctx1", "ev:ctx2"]
    assert hits_matching[0].confidence == 0.85

    # Querying in a different context ranks generally reusable lesson higher
    hits_other = store.retrieve(
        "webhook signature raw body",
        project_id="proj-other",
        conditions=["gcp_cloud_run"],
    )
    assert hits_other[0].entry.memory_id == general.memory_id
    assert hits_other[0].reusability == "general"


def test_contradictions_coexist_and_scope_isolation(tmp_path: Path) -> None:
    store = EngineeringMemoryLifecycle(tmp_path / "mem.db")

    first = store.write_memory(
        {
            "memory_type": "engineering",
            "subject": "sqlite wal mode",
            "summary": "Enabling WAL mode improved concurrent read throughput.",
            "typed_payload": {"successful_fixes": ["PRAGMA journal_mode=WAL"]},
            "outcome_type": "success",
            "pattern_kind": "successful_pattern",
            "evidence_refs": ["bench:1"],
            "outcome_links": ["out:1"],
            "verified": True,
            "confidence": 0.85,
        }
    )
    second = store.write_memory(
        {
            "memory_type": "engineering",
            "subject": "sqlite wal mode",
            "summary": "WAL mode caused lock errors on NFS mount.",
            "typed_payload": {"failed_approaches": ["PRAGMA journal_mode=WAL"]},
            "outcome_type": "failure",
            "pattern_kind": "failure_lesson",
            "evidence_refs": ["inc:2"],
            "outcome_links": ["out:2"],
            "verified": True,
            "confidence": 0.85,
        }
    )

    # Both records must coexist and link bidirectionally
    refreshed_first = store.get_entry(first.memory_id)
    refreshed_second = store.get_entry(second.memory_id)
    assert refreshed_first is not None and refreshed_second is not None
    assert second.memory_id in refreshed_first.contradicts
    assert first.memory_id in refreshed_second.contradicts
    assert len(store.detect_contradictions()) == 1

    # Private user preference must never leak into shared retrieval
    store.write_memory(
        {
            "memory_type": "user_preference",
            "subject": "sqlite wal mode preference",
            "summary": "Private user note on sqlite wal mode.",
            "typed_payload": {"preference_key": "db", "preference_value": "sqlite"},
            "evidence_refs": ["user:pref:1"],
            "confidence": 0.5,
        }
    )
    shared_hits = store.retrieve("sqlite wal mode", include_private=False)
    assert all(h.entry.scope == "shared" for h in shared_hits)


def test_expiry_decay_consolidation_revalidation_correction_and_feedback(tmp_path: Path) -> None:
    store = EngineeringMemoryLifecycle(tmp_path / "mem.db")
    t0 = datetime(2026, 1, 1, tzinfo=UTC)

    # Write duplicate entries
    d1 = store.write_memory(
        {
            "memory_type": "capability",
            "subject": "resend rate limit",
            "summary": "Use exponential backoff for Resend 429.",
            "typed_payload": {
                "capability_id": "resend-python-container-blueprint",
                "outcome": "worked",
            },
            "evidence_refs": ["ev:1"],
            "outcome_links": ["out:1"],
            "verified": True,
            "confidence": 0.8,
            "revalidation_days": 30,
        },
        now=t0,
    )
    d2 = store.write_memory(
        {
            "memory_type": "capability",
            "subject": "resend rate limit",
            "summary": "Use exponential backoff with jitter for Resend 429.",
            "typed_payload": {
                "capability_id": "resend-python-container-blueprint",
                "outcome": "worked",
            },
            "evidence_refs": ["ev:2"],
            "outcome_links": ["out:2"],
            "verified": True,
            "confidence": 0.82,
            "revalidation_days": 30,
        },
        now=t0,
    )

    assert len(store.detect_duplicates()) == 1
    consolidated = store.consolidate_duplicates(now=t0 + timedelta(days=1))
    assert len(consolidated) == 1
    merged_id = consolidated[0]["new_memory_id"]
    merged = store.get_entry(merged_id)
    assert merged is not None
    assert set(merged.evidence_refs) == {"ev:1", "ev:2"}
    assert store.get_entry(d1.memory_id).superseded_by == merged_id  # type: ignore[union-attr]
    assert store.get_entry(d2.memory_id).superseded_by == merged_id  # type: ignore[union-attr]

    # Correction without losing history
    corrected = store.correct_memory(
        merged_id,
        summary="Use exponential backoff with full jitter (base 0.5s, cap 30s) for Resend 429.",
        evidence_refs=["ev:3"],
        reason="Added exact backoff bounds from prod trace.",
        now=t0 + timedelta(days=2),
    )
    assert corrected.version == merged.version + 1
    assert corrected.supersedes == merged_id
    chain = store.get_history(corrected.memory_id)
    assert len(chain) >= 2
    assert chain[-2].memory_id == merged_id
    assert chain[-1].memory_id == corrected.memory_id

    # Outcome feedback updates confidence
    after_pos = store.record_outcome_feedback(
        corrected.memory_id,
        outcome_ref="run:eval-10",
        helped=True,
        rework_avoided=2,
        cost_saved_usd=0.14,
        now=t0 + timedelta(days=3),
    )
    assert after_pos.confidence > corrected.confidence

    after_neg = store.record_outcome_feedback(
        corrected.memory_id,
        outcome_ref="run:eval-11",
        helped=False,
        now=t0 + timedelta(days=4),
    )
    assert after_neg.confidence < after_pos.confidence

    # Expiry & revalidation
    expiry_report = store.apply_expiry_and_decay(now=t0 + timedelta(days=60))
    assert corrected.memory_id in expiry_report["expired_ids"]
    assert store.retrieve("resend rate limit", now=t0 + timedelta(days=60)) == []

    reval = store.revalidate_memory(
        corrected.memory_id,
        evidence_refs=["ev:reval-1"],
        extend_days=90,
        now=t0 + timedelta(days=60),
    )
    assert reval.status == "promoted"
    hits = store.retrieve("resend rate limit", now=t0 + timedelta(days=61))
    assert len(hits) == 1
    assert hits[0].entry.memory_id == corrected.memory_id


def test_held_out_benchmark_improves_performance_and_reduces_cost(tmp_path: Path) -> None:
    report = run_memory_lifecycle_benchmark(tmp_path / "bench.db")
    assert report["held_out_tasks"] == 4
    assert report["memory_pass_rate"] > report["baseline_pass_rate"]
    assert report["pass_rate_gain"] > 0.0
    assert report["rework_reduction_pct"] > 50.0
    assert report["cost_reduction_pct"] > 50.0
    assert all(t["top_confidence"] > 0.5 and t["top_evidence_count"] >= 1 for t in report["tasks"])


def test_lifecycle_api_routes_end_to_end(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    client = _client_with_temp_db(monkeypatch, tmp_path)

    # Write typed memory
    resp = client.post(
        "/api/v1/engineering-memory/lifecycle",
        headers=ADMIN,
        json={
            "memory_type": "capability",
            "subject": "instructor json retries",
            "summary": "Use max_retries=3 with instructor-api-subsystem.",
            "typed_payload": {"capability_id": "instructor-api-subsystem", "outcome": "worked"},
            "outcome_type": "success",
            "pattern_kind": "successful_pattern",
            "evidence_refs": ["pytest:test_instructor.py"],
            "outcome_links": ["run:api-1"],
            "verified": True,
            "confidence": 0.88,
        },
    )
    assert resp.status_code == 201, resp.text
    mem_id = resp.json()["memory_id"]

    # Retrieve includes confidence and evidence
    ret = client.get(
        "/api/v1/engineering-memory/lifecycle/retrieve", params={"q": "instructor retries"}
    )
    assert ret.status_code == 200
    hits = ret.json()
    assert len(hits) == 1
    assert hits[0]["confidence"] == 0.88
    assert "pytest:test_instructor.py" in hits[0]["evidence_refs"]

    # Correct without losing history
    corr = client.post(
        f"/api/v1/engineering-memory/lifecycle/{mem_id}/correct",
        headers=ADMIN,
        json={
            "summary": "Use max_retries=3 and explicit Pydantic response_model.",
            "reason": "Clarify model",
        },
    )
    assert corr.status_code == 200
    new_id = corr.json()["memory_id"]

    hist = client.get(f"/api/v1/engineering-memory/lifecycle/{new_id}/history")
    assert hist.status_code == 200
    assert len(hist.json()) == 2

    # Feedback & benchmark endpoints
    fb = client.post(
        f"/api/v1/engineering-memory/lifecycle/{new_id}/feedback",
        headers=ADMIN,
        json={
            "outcome_ref": "run:api-2",
            "helped": True,
            "rework_avoided": 1,
            "cost_saved_usd": 0.08,
        },
    )
    assert fb.status_code == 200
    assert fb.json()["confidence"] > 0.88

    bench = client.get("/api/v1/engineering-memory/lifecycle/benchmark")
    assert bench.status_code == 200
    assert bench.json()["pass_rate_gain"] > 0
