"""Unit tests for PR 1.7 — Investigation event system."""

from __future__ import annotations

from pathlib import Path

from packages.discovery_contracts import (
    InvestigationEventStore,
    InvestigationEventType,
)


def test_investigation_event_lifecycle_ordering_and_replay(tmp_path: Path) -> None:
    log_path = tmp_path / "investigation_events.jsonl"
    store = InvestigationEventStore(storage_path=log_path)
    inv_id = "inv-001"

    events = [
        store.record_event(
            investigation_id=inv_id,
            event_type=InvestigationEventType.INVESTIGATION_CREATED,
            actor="orchestrator",
            payload={"title": "Explore grid storage"},
        ),
        store.record_event(
            investigation_id=inv_id,
            event_type=InvestigationEventType.PLAN_RECORDED,
            actor="planner",
            payload={"steps": ["literature", "synthesis"]},
        ),
        store.record_event(
            investigation_id=inv_id,
            event_type=InvestigationEventType.TASK_RECORDED,
            actor="orchestrator",
            payload={"task_id": "t-1", "assigned_to": "specialist-a"},
        ),
        store.record_event(
            investigation_id=inv_id,
            event_type=InvestigationEventType.SPECIALIST_OUTPUT,
            actor="specialist-a",
            payload={"summary": "Found 3 candidate chemistries"},
        ),
        store.record_event(
            investigation_id=inv_id,
            event_type=InvestigationEventType.DECISION_RECORDED,
            actor="lead-researcher",
            payload={"decision": "pursue_sodium_ion"},
        ),
        store.record_event(
            investigation_id=inv_id,
            event_type=InvestigationEventType.APPROVAL_RECORDED,
            actor="reviewer",
            payload={"approved": True},
        ),
        store.record_event(
            investigation_id=inv_id,
            event_type=InvestigationEventType.ERROR_RECORDED,
            actor="worker-2",
            payload={"error": "transient_timeout", "retried": True},
        ),
        store.record_event(
            investigation_id=inv_id,
            event_type=InvestigationEventType.INVESTIGATION_COMPLETED,
            actor="orchestrator",
            payload={"outcome": "success"},
        ),
    ]

    assert [e.sequence for e in events] == list(range(1, 9))
    assert store.verify_audit_trail(inv_id) is True

    # Partial replay up to task_recorded
    mid_state = store.replay(inv_id, up_to_sequence=3)
    assert mid_state["status"] == "in_progress"
    assert mid_state["event_count"] == 3
    assert mid_state["completed"] is False

    # Full replay
    full_state = store.replay(inv_id)
    assert full_state["status"] == "completed"
    assert full_state["completed"] is True
    assert full_state["event_count"] == 8
    assert len(full_state["plans"]) == 1
    assert len(full_state["tasks"]) == 1
    assert len(full_state["specialist_outputs"]) == 1
    assert len(full_state["decisions"]) == 1
    assert len(full_state["approvals"]) == 1
    assert len(full_state["errors"]) == 1

    # Durability across reload
    reloaded = InvestigationEventStore(storage_path=log_path)
    assert len(reloaded.get_history(inv_id)) == 8
    assert reloaded.verify_audit_trail(inv_id) is True


def test_investigation_event_idempotency_and_tamper_detection() -> None:
    store = InvestigationEventStore()
    inv_id = "inv-002"

    first = store.record_event(
        investigation_id=inv_id,
        event_type=InvestigationEventType.INVESTIGATION_CREATED,
        actor="orchestrator",
        payload={"title": "Idempotency check"},
        idempotency_key="idem-key-1234",
    )
    duplicate = store.record_event(
        investigation_id=inv_id,
        event_type=InvestigationEventType.INVESTIGATION_CREATED,
        actor="orchestrator",
        payload={"title": "Idempotency check"},
        idempotency_key="idem-key-1234",
    )

    assert duplicate.envelope.event_id == first.envelope.event_id
    assert len(store.get_history(inv_id)) == 1
    assert store.verify_audit_trail(inv_id) is True

    # Tamper with payload and verify audit trail detects it
    store._events_by_investigation[inv_id][0].envelope.payload["title"] = "Tampered"
    assert store.verify_audit_trail(inv_id) is False
