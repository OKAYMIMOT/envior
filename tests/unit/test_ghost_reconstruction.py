"""Unit tests for GHOST process reconstruction (PR 8.3)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from packages.ghost import (
    ProcessInstance,
    StepOrigin,
    WorkflowEvent,
    WorkflowEventLog,
    reconstruct_process,
)


def _ts(minutes: int) -> datetime:
    return datetime(2026, 12, 1, 9, 0, tzinfo=UTC) + timedelta(minutes=minutes)


def _seeded_log() -> WorkflowEventLog:
    instances = [
        ProcessInstance(instance_id="inst-1", workflow_name="support_triage"),
        ProcessInstance(instance_id="inst-2", workflow_name="support_triage"),
        ProcessInstance(instance_id="inst-3", workflow_name="support_triage"),
    ]
    events = [
        # inst-1: submitted -> triaged -> resolved (happy path, 10m + 20m = 30m)
        WorkflowEvent(
            event_id="e1",
            process_instance_id="inst-1",
            event_type="ticket_created",
            actor_role="requester",
            timestamp=_ts(0),
            state_from="new",
            state_to="submitted",
        ),
        WorkflowEvent(
            event_id="e2",
            process_instance_id="inst-1",
            event_type="ticket_triaged",
            actor_role="triage_agent",
            timestamp=_ts(10),
            state_from="submitted",
            state_to="triaged",
        ),
        WorkflowEvent(
            event_id="e3",
            process_instance_id="inst-1",
            event_type="ticket_resolved",
            actor_role="engineer",
            timestamp=_ts(30),
            state_from="triaged",
            state_to="resolved",
        ),
        # inst-2: same happy path (5m + 15m = 20m)
        WorkflowEvent(
            event_id="e4",
            process_instance_id="inst-2",
            event_type="ticket_created",
            actor_role="requester",
            timestamp=_ts(0),
            state_from="new",
            state_to="submitted",
        ),
        WorkflowEvent(
            event_id="e5",
            process_instance_id="inst-2",
            event_type="ticket_triaged",
            actor_role="triage_agent",
            timestamp=_ts(5),
            state_from="submitted",
            state_to="triaged",
        ),
        WorkflowEvent(
            event_id="e6",
            process_instance_id="inst-2",
            event_type="ticket_resolved",
            actor_role="engineer",
            timestamp=_ts(20),
            state_from="triaged",
            state_to="resolved",
        ),
        # inst-3: escalation variant (submitted -> triaged -> escalated -> resolved)
        WorkflowEvent(
            event_id="e7",
            process_instance_id="inst-3",
            event_type="ticket_created",
            actor_role="requester",
            timestamp=_ts(0),
            state_from="new",
            state_to="submitted",
        ),
        WorkflowEvent(
            event_id="e8",
            process_instance_id="inst-3",
            event_type="ticket_triaged",
            actor_role="triage_agent",
            timestamp=_ts(10),
            state_from="submitted",
            state_to="triaged",
        ),
        WorkflowEvent(
            event_id="e9",
            process_instance_id="inst-3",
            event_type="ticket_escalated",
            actor_role="triage_agent",
            timestamp=_ts(25),
            state_from="triaged",
            state_to="escalated",
        ),
        WorkflowEvent(
            event_id="e10",
            process_instance_id="inst-3",
            event_type="ticket_resolved",
            actor_role="senior_engineer",
            timestamp=_ts(55),
            state_from="escalated",
            state_to="resolved",
        ),
    ]
    return WorkflowEventLog(log_id="log-seeded", process_instances=instances, events=events)


def test_reconstruct_process_matches_seeded_fixtures() -> None:
    result = reconstruct_process(_seeded_log())

    assert result.log_id == "log-seeded"
    assert len(result.instances) == 3
    assert result.total_observed_steps == 10
    assert result.total_inferred_steps == 0

    # Variants ordered by frequency descending
    assert len(result.variants) == 2
    assert result.variants[0].frequency == 2
    assert result.variants[0].path == ("new", "submitted", "triaged", "resolved")
    assert result.variants[0].instance_ids == ["inst-1", "inst-2"]
    assert result.variants[0].avg_duration_seconds == 1500.0  # (1800 + 1200) / 2

    assert result.variants[1].frequency == 1
    assert result.variants[1].path == ("new", "submitted", "triaged", "escalated", "resolved")
    assert result.variants[1].instance_ids == ["inst-3"]
    assert result.variants[1].avg_duration_seconds == 3300.0

    # Handoffs
    assert result.handoff_counts == {
        "requester -> triage_agent": 3,
        "triage_agent -> engineer": 2,
        "triage_agent -> senior_engineer": 1,
    }

    # Edges
    edge_map = {(e.state_from, e.state_to): e for e in result.edges}
    assert edge_map[("submitted", "triaged")].count == 3
    assert edge_map[("submitted", "triaged")].observed_count == 3
    assert edge_map[("submitted", "triaged")].inferred_count == 0
    assert edge_map[("triaged", "resolved")].avg_waiting_seconds == 1050.0  # (1200 + 900) / 2


def test_reconstruct_distinguishes_observed_and_inferred_steps() -> None:
    log = WorkflowEventLog(
        log_id="log-inferred",
        process_instances=[ProcessInstance(instance_id="inst-gap", workflow_name="onboarding")],
        events=[
            WorkflowEvent(
                event_id="e1",
                process_instance_id="inst-gap",
                event_type="form_submitted",
                actor_role="applicant",
                timestamp=_ts(0),
                state_from="draft",
                state_to="submitted",
                observed=True,
            ),
            # Gap between submitted -> verified (missing triage step) + non-observed event
            WorkflowEvent(
                event_id="e2",
                process_instance_id="inst-gap",
                event_type="background_verified",
                actor_role="verifier",
                timestamp=_ts(30),
                state_from="triaged",
                state_to="verified",
                observed=False,
            ),
        ],
    )

    result = reconstruct_process(log)
    inst = result.instances[0]

    assert inst.observed_step_count == 1
    assert inst.inferred_step_count == 2
    assert inst.state_path == ("draft", "submitted", "triaged", "verified")

    assert inst.steps[0].origin == StepOrigin.OBSERVED
    assert inst.steps[1].origin == StepOrigin.INFERRED
    assert inst.steps[1].inference_reason == "state_gap_bridge"
    assert inst.steps[1].state_from == "submitted"
    assert inst.steps[1].state_to == "triaged"

    assert inst.steps[2].origin == StepOrigin.INFERRED
    assert inst.steps[2].inference_reason == "non_observed_event"
    assert inst.steps[2].waiting_seconds == 1800.0

    assert len(inst.handoffs) == 1
    assert inst.handoffs[0].origin == StepOrigin.INFERRED


def test_reconstruct_empty_log_and_unlisted_instance() -> None:
    empty_result = reconstruct_process(WorkflowEventLog(log_id="empty"))
    assert empty_result.instances == []
    assert empty_result.variants == []
    assert empty_result.edges == []
    assert empty_result.avg_waiting_seconds == 0.0

    unlisted_log = WorkflowEventLog(
        log_id="unlisted",
        events=[
            WorkflowEvent(
                event_id="e1",
                process_instance_id="inst-unlisted",
                event_type="created",
                actor_role="system",
                timestamp=_ts(0),
                state_to="open",
            )
        ],
    )
    unlisted_result = reconstruct_process(unlisted_log)
    assert len(unlisted_result.instances) == 1
    assert unlisted_result.instances[0].workflow_name == "unknown"
    assert unlisted_result.instances[0].state_path == ("open",)
