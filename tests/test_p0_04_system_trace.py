"""Unit tests for P0-04: End-to-end system trace and architecture ownership map."""

from __future__ import annotations

from pathlib import Path

from workers.intelligence.system_trace import (
    CANONICAL_STAGE_ORDER,
    build_canonical_system_trace,
    validate_system_trace,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_canonical_trace_covers_all_13_stages_in_order() -> None:
    trace = build_canonical_system_trace()
    assert len(trace.transitions) == 13
    assert tuple(t.stage for t in trace.transitions) == CANONICAL_STAGE_ORDER
    assert trace.transitions[-1].next_stage is None


def test_validate_system_trace_passes_against_repo() -> None:
    trace = build_canonical_system_trace()
    errors = validate_system_trace(trace, REPO_ROOT)
    assert errors == [], f"Unexpected trace validation errors: {errors}"


def test_duplicate_state_stores_and_storage_policy_documented() -> None:
    trace = build_canonical_system_trace()
    duplicates = [s for s in trace.state_stores if s.is_duplicate_or_parallel]
    assert len(duplicates) >= 5
    assert "SQLite" in trace.storage_policy.local_store
    assert "RDS" in trace.storage_policy.production_store
    assert "SQS" in trace.storage_policy.queue_transport


def test_api_contracts_and_ui_findings_serialized() -> None:
    trace = build_canonical_system_trace()
    payload = trace.to_dict()
    assert payload["version"] == "1.0.0"
    assert len(payload["api_event_contracts"]) >= 3
    assert len(payload["ui_audit_findings"]) >= 3


def test_architecture_doc_exists_with_required_sections() -> None:
    doc_path = REPO_ROOT / "docs" / "architecture" / "SYSTEM_TRACE_AND_OWNERSHIP_MAP.md"
    assert doc_path.exists()
    content = doc_path.read_text(encoding="utf-8")
    for heading in (
        "## 1. End-to-End Pipeline Trace",
        "## 2. Duplicate / Parallel State Stores & Undocumented Handoffs",
        "## 3. Local SQLite vs Production RDS/SQS Ownership & Synchronization",
        "## 4. API & Event Contracts and Versioning",
        "## 5. Flagged Disconnected UI Controls & Simulated Features",
    ):
        assert heading in content
