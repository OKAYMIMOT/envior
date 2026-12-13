"""Unit tests for PR 8.1 — GHOST Workflow event model."""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from packages.ghost import (
    ProcessInstance,
    RecordOrigin,
    WorkflowEvent,
    WorkflowEventLog,
)


def test_workflow_event_log_reconstructs_states_in_order() -> None:
    t0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    instance = ProcessInstance(
        instance_id="inst-001",
        workflow_name="pr_review",
        record_origin=RecordOrigin.SYNTHETIC,
        started_at=t0,
        ended_at=t0 + timedelta(minutes=30),
    )
    e2 = WorkflowEvent(
        event_id="evt-2",
        process_instance_id="inst-001",
        event_type="approve",
        actor_role="reviewer",
        actor_pseudonym="rev_02",
        timestamp=t0 + timedelta(minutes=20),
        state_from="in_review",
        state_to="approved",
        resource_id="pr-42",
        resource_type="pull_request",
        record_origin=RecordOrigin.SYNTHETIC,
    )
    e1 = WorkflowEvent(
        event_id="evt-1",
        process_instance_id="inst-001",
        event_type="open_pr",
        actor_role="author",
        timestamp=t0,
        state_from="draft",
        state_to="in_review",
        resource_id="pr-42",
        resource_type="pull_request",
        record_origin=RecordOrigin.SYNTHETIC,
    )
    log = WorkflowEventLog(
        log_id="log-1",
        process_instances=[instance],
        events=[e2, e1],
    )

    ordered = log.events_for_instance("inst-001")
    assert [e.event_id for e in ordered] == ["evt-1", "evt-2"]
    assert log.reconstruct_states("inst-001") == ["draft", "in_review", "approved"]
    assert log.reconstruct_states("missing") == []


def test_privacy_rejects_email_in_actor_role_or_pseudonym() -> None:
    t0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    with pytest.raises(ValidationError, match="Personal identity"):
        WorkflowEvent(
            event_id="evt-1",
            process_instance_id="inst-001",
            event_type="triage",
            actor_role="alice@example.com",
            timestamp=t0,
            state_to="triaged",
            record_origin=RecordOrigin.ANONYMIZED,
        )

    with pytest.raises(ValidationError, match="Personal identity"):
        WorkflowEvent(
            event_id="evt-2",
            process_instance_id="inst-001",
            event_type="triage",
            actor_role="triage_lead",
            actor_pseudonym="bob@example.com",
            timestamp=t0,
            state_to="triaged",
            record_origin=RecordOrigin.ANONYMIZED,
        )


def test_privacy_rejects_personal_identity_on_synthetic_or_anonymized() -> None:
    t0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    for origin in (RecordOrigin.SYNTHETIC, RecordOrigin.ANONYMIZED):
        with pytest.raises(ValidationError, match="cannot be True"):
            WorkflowEvent(
                event_id="evt-1",
                process_instance_id="inst-001",
                event_type="audit",
                actor_role="auditor",
                timestamp=t0,
                state_to="audited",
                record_origin=origin,
                personal_identity_justified=True,
                personal_identity_reason="Compliance",
            )


def test_authorized_live_requires_reason_when_personal_identity_justified() -> None:
    t0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    with pytest.raises(ValidationError, match="personal_identity_reason is required"):
        WorkflowEvent(
            event_id="evt-1",
            process_instance_id="inst-001",
            event_type="signoff",
            actor_role="approver",
            timestamp=t0,
            state_to="signed",
            record_origin=RecordOrigin.AUTHORIZED_LIVE,
            personal_identity_justified=True,
        )

    evt = WorkflowEvent(
        event_id="evt-2",
        process_instance_id="inst-001",
        event_type="signoff",
        actor_role="approver",
        actor_pseudonym="approver@example.com",
        timestamp=t0,
        state_to="signed",
        record_origin=RecordOrigin.AUTHORIZED_LIVE,
        personal_identity_justified=True,
        personal_identity_reason="SOX compliance audit",
    )
    assert evt.personal_identity_justified is True


def test_process_instance_time_bounds_and_utc_normalization() -> None:
    t0 = datetime(2026, 12, 1, 10, 0)  # naive
    evt = WorkflowEvent(
        event_id="evt-1",
        process_instance_id="inst-001",
        event_type="start",
        actor_role="system",
        timestamp=t0,
        state_to="started",
    )
    assert evt.timestamp.tzinfo == UTC

    with pytest.raises(ValidationError, match="ended_at must not be earlier"):
        ProcessInstance(
            instance_id="inst-001",
            workflow_name="deploy",
            started_at=datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
            ended_at=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
        )
