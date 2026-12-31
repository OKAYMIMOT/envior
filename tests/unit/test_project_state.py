"""Unit tests for P1-05: Canonical project state and event history."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from packages.common_models.project_state import (
    PROJECT_STATE_SCHEMA_VERSION,
    CanonicalProjectStateStore,
    ConcurrencyConflictError,
    EventHistoryIntegrityError,
    EventSource,
    InvalidProjectTransitionError,
    ProjectAlreadyExistsError,
    ProjectEventType,
    ProjectLifecycleState,
    ProjectNotFoundError,
    build_report_read_model,
    build_ui_read_model,
    migrate_project_state_record,
    reconstruct_project_state,
    validate_project_transition,
    verify_event_chain,
)


def test_create_project_and_append_genesis_event() -> None:
    store = CanonicalProjectStateStore()
    result = store.create_project(
        project_id="proj-1",
        name="AtlasDesk",
        actor="user:miles",
        source=EventSource.UI,
        idempotency_key="create-proj-1",
    )

    assert result.deduplicated is False
    assert result.state.schema_version == PROJECT_STATE_SCHEMA_VERSION
    assert result.state.version == 1
    assert result.state.lifecycle_state == ProjectLifecycleState.DRAFT
    assert result.event.seq == 1
    assert result.event.event_type == ProjectEventType.PROJECT_CREATED
    assert result.event.prev_event_hash == "GENESIS"
    assert verify_event_chain(store.get_events("proj-1")) is True


def test_explicit_transitions_and_invalid_transition_rejection() -> None:
    store = CanonicalProjectStateStore()
    store.create_project(project_id="proj-2", name="VaultFlow", actor="agent:planner")

    # Valid path: DRAFT -> DISCOVERY -> CONTRACT_REVIEW -> PLANNING -> BUILDING -> VERIFYING -> READY
    r1 = store.transition_state(
        project_id="proj-2",
        target_state=ProjectLifecycleState.DISCOVERY,
        expected_version=1,
        actor="discovery:core",
        source=EventSource.DISCOVERY,
    )
    assert r1.state.lifecycle_state == ProjectLifecycleState.DISCOVERY
    assert r1.state.version == 2

    # Disallowed jump: DISCOVERY -> DEPLOYED
    with pytest.raises(InvalidProjectTransitionError):
        store.transition_state(
            project_id="proj-2",
            target_state=ProjectLifecycleState.DEPLOYED,
            expected_version=2,
            actor="agent:builder",
            source=EventSource.AGENT,
        )

    # Terminal state ARCHIVED rejects all outgoing transitions
    r_arch = store.transition_state(
        project_id="proj-2",
        target_state=ProjectLifecycleState.ARCHIVED,
        expected_version=2,
        actor="user:miles",
        source=EventSource.UI,
    )
    assert r_arch.state.lifecycle_state == ProjectLifecycleState.ARCHIVED
    with pytest.raises(InvalidProjectTransitionError):
        validate_project_transition(ProjectLifecycleState.ARCHIVED, ProjectLifecycleState.DRAFT)


def test_concurrency_control_prevents_silent_overwrite() -> None:
    store = CanonicalProjectStateStore()
    store.create_project(project_id="proj-3", name="PulseDesk", actor="agent:a")

    # Agent A and Agent B both read version 1; Agent A wins, Agent B gets ConcurrencyConflictError
    store.transition_state(
        project_id="proj-3",
        target_state=ProjectLifecycleState.PLANNING,
        expected_version=1,
        actor="agent:a",
        source=EventSource.AGENT,
    )

    with pytest.raises(ConcurrencyConflictError) as exc_info:
        store.transition_state(
            project_id="proj-3",
            target_state=ProjectLifecycleState.DISCOVERY,
            expected_version=1,
            actor="agent:b",
            source=EventSource.AGENT,
        )

    assert exc_info.value.expected_version == 1
    assert exc_info.value.actual_version == 2
    assert store.get_state("proj-3").lifecycle_state == ProjectLifecycleState.PLANNING


def test_multithreaded_concurrent_agents_single_winner() -> None:
    store = CanonicalProjectStateStore()
    store.create_project(project_id="proj-race", name="RaceCheck", actor="system")

    winners: list[str] = []
    conflicts: list[str] = []
    barrier = threading.Barrier(4)

    def worker(agent_name: str) -> None:
        barrier.wait()
        try:
            store.transition_state(
                project_id="proj-race",
                target_state=ProjectLifecycleState.PLANNING,
                expected_version=1,
                actor=agent_name,
                source=EventSource.AGENT,
            )
            winners.append(agent_name)
        except ConcurrencyConflictError:
            conflicts.append(agent_name)

    threads = [threading.Thread(target=worker, args=(f"agent:{i}",)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(winners) == 1
    assert len(conflicts) == 3
    assert store.get_state("proj-race").version == 2
    assert len(store.get_events("proj-race")) == 2


def test_replayed_events_with_idempotency_key_do_not_duplicate() -> None:
    store = CanonicalProjectStateStore()
    c1 = store.create_project(
        project_id="proj-4",
        name="IdempotentApp",
        actor="user:miles",
        idempotency_key="idem-create-4",
    )
    c2 = store.create_project(
        project_id="proj-4",
        name="IdempotentApp",
        actor="user:miles",
        idempotency_key="idem-create-4",
    )
    assert c2.deduplicated is True
    assert c2.event.event_id == c1.event.event_id
    assert len(store.get_events("proj-4")) == 1

    # Without matching idempotency key, duplicate creation still raises
    with pytest.raises(ProjectAlreadyExistsError):
        store.create_project(project_id="proj-4", name="Dup", actor="user:miles")

    t1 = store.transition_state(
        project_id="proj-4",
        target_state=ProjectLifecycleState.PLANNING,
        expected_version=1,
        actor="agent:planner",
        idempotency_key="idem-plan-4",
    )
    t2 = store.transition_state(
        project_id="proj-4",
        target_state=ProjectLifecycleState.PLANNING,
        expected_version=1,
        actor="agent:planner",
        idempotency_key="idem-plan-4",
    )
    assert t2.deduplicated is True
    assert t2.event.event_id == t1.event.event_id
    assert store.get_state("proj-4").version == 2
    assert len(store.get_events("proj-4")) == 2

    e1 = store.record_event(
        project_id="proj-4",
        event_type=ProjectEventType.CONTRACT_ATTACHED,
        expected_version=2,
        actor="agent:contract",
        payload={"contract_id": "ctr-1", "contract_version": "1.0.0"},
        idempotency_key="idem-ctr-4",
    )
    e2 = store.record_event(
        project_id="proj-4",
        event_type=ProjectEventType.CONTRACT_ATTACHED,
        expected_version=2,
        actor="agent:contract",
        payload={"contract_id": "ctr-1", "contract_version": "1.0.0"},
        idempotency_key="idem-ctr-4",
    )
    assert e2.deduplicated is True
    assert e2.event.event_id == e1.event.event_id
    assert len(store.get_events("proj-4")) == 3


def test_reconstruct_and_audit_from_event_history_and_detect_tampering() -> None:
    store = CanonicalProjectStateStore()
    store.create_project(project_id="proj-5", name="AuditProj", actor="user:miles")
    store.record_event(
        project_id="proj-5",
        event_type=ProjectEventType.DISCOVERY_LINKED,
        expected_version=1,
        actor="discovery:core",
        source=EventSource.DISCOVERY,
        payload={"discovery_id": "disc-42"},
    )
    store.record_event(
        project_id="proj-5",
        event_type=ProjectEventType.WORKFLOW_ATTACHED,
        expected_version=2,
        actor="workflow:engine",
        source=EventSource.WORKFLOW,
        payload={"workflow_id": "wf-99"},
    )
    store.transition_state(
        project_id="proj-5",
        target_state=ProjectLifecycleState.BUILDING,
        expected_version=3,
        actor="agent:builder",
        source=EventSource.AGENT,
    ) if False else None
    store.transition_state(
        project_id="proj-5",
        target_state=ProjectLifecycleState.PLANNING,
        expected_version=3,
        actor="agent:planner",
        source=EventSource.AGENT,
    )
    store.transition_state(
        project_id="proj-5",
        target_state=ProjectLifecycleState.BUILDING,
        expected_version=4,
        actor="agent:builder",
        source=EventSource.AGENT,
    )

    live_state = store.get_state("proj-5")
    events = store.get_events("proj-5")
    reconstructed = reconstruct_project_state(events)

    assert reconstructed == live_state
    assert reconstructed.discovery_id == "disc-42"
    assert reconstructed.workflow_id == "wf-99"
    assert reconstructed.lifecycle_state == ProjectLifecycleState.BUILDING
    assert verify_event_chain(events) is True

    # Tampering with an event breaks the hash chain
    tampered = list(events)
    tampered[1] = tampered[1].model_copy(update={"actor": "attacker"})
    assert verify_event_chain(tampered) is False
    with pytest.raises(EventHistoryIntegrityError):
        reconstruct_project_state(tampered)


def test_local_and_durable_disk_store_have_consistent_semantics(tmp_path: Path) -> None:
    durable_store = CanonicalProjectStateStore(storage_dir=tmp_path)
    durable_store.create_project(
        project_id="proj-disk",
        name="DurableApp",
        actor="user:miles",
        source=EventSource.UI,
        idempotency_key="k1",
    )
    durable_store.transition_state(
        project_id="proj-disk",
        target_state=ProjectLifecycleState.DISCOVERY,
        expected_version=1,
        actor="discovery:core",
        source=EventSource.DISCOVERY,
        idempotency_key="k2",
    )

    # Reload from disk into a fresh store instance (simulating restart / recovery)
    reloaded = CanonicalProjectStateStore(storage_dir=tmp_path)
    assert reloaded.get_state("proj-disk") == durable_store.get_state("proj-disk")
    assert reloaded.get_events("proj-disk") == durable_store.get_events("proj-disk")

    # Idempotency keys survive restart
    replay = reloaded.transition_state(
        project_id="proj-disk",
        target_state=ProjectLifecycleState.DISCOVERY,
        expected_version=1,
        actor="discovery:core",
        source=EventSource.DISCOVERY,
        idempotency_key="k2",
    )
    assert replay.deduplicated is True


def test_ui_and_report_read_models_derive_from_canonical_state() -> None:
    store = CanonicalProjectStateStore()
    store.create_project(
        project_id="proj-ui", name="UIProject", actor="user:miles", source=EventSource.UI
    )
    store.transition_state(
        project_id="proj-ui",
        target_state=ProjectLifecycleState.PLANNING,
        expected_version=1,
        actor="agent:planner",
        source=EventSource.AGENT,
    )

    ui_model = store.get_ui_read_model("proj-ui")
    assert ui_model.project_id == "proj-ui"
    assert ui_model.lifecycle_state == ProjectLifecycleState.PLANNING
    assert ProjectLifecycleState.BUILDING in ui_model.allowed_next_states
    assert ui_model.version == 2
    assert ui_model.event_count == 2
    assert ui_model.last_actor == "agent:planner"
    assert ui_model.health_status == "active"
    assert ui_model.is_terminal is False

    report = store.get_report_read_model("proj-ui")
    assert report.chain_valid is True
    assert report.total_events == 2
    assert len(report.transition_history) == 1
    assert report.actors_involved == ["agent:planner", "user:miles"]
    assert report.sources_involved == ["agent", "ui"]

    # Standalone builders match store helpers
    state = store.get_state("proj-ui")
    events = store.get_events("proj-ui")
    assert build_ui_read_model(state, events) == ui_model
    assert build_report_read_model(state, events) == report


def test_migrate_legacy_project_state_record_and_not_found_errors() -> None:
    legacy = {
        "id": "legacy-42",
        "title": "Legacy App",
        "status": "active",
        "metadata": {"owner": "ops"},
    }
    migrated = migrate_project_state_record(legacy)
    assert migrated.project_id == "legacy-42"
    assert migrated.name == "Legacy App"
    assert migrated.lifecycle_state == ProjectLifecycleState.BUILDING
    assert migrated.schema_version == PROJECT_STATE_SCHEMA_VERSION
    assert migrated.metadata["migrated_from_schema"] == "legacy"

    store = CanonicalProjectStateStore()
    with pytest.raises(ProjectNotFoundError):
        store.get_state("does-not-exist")
