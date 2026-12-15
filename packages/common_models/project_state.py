"""Canonical project state, explicit lifecycle transitions, and append-only event history (P1-05).

Ensures UI, agents, Discovery, and workflows share one canonical project truth with:
- Versioned project state model with optimistic concurrency control
- Explicit lifecycle state transitions and validation
- Append-only, hash-chained event history for consequential changes
- Idempotency key deduplication so replayed events never duplicate actions
- Derived read models for UI and reporting
- Deterministic state reconstruction, migration, and recovery rules
"""

from __future__ import annotations

import hashlib
import json
import threading
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from packages.common_models.lifecycle import InvalidStateTransitionError

PROJECT_STATE_SCHEMA_VERSION = "1.0.0"
SUPPORTED_PROJECT_STATE_VERSIONS: frozenset[str] = frozenset({"1.0.0"})


class ProjectLifecycleState(StrEnum):
    """Canonical lifecycle states for an ENVIOR project."""

    DRAFT = "draft"
    DISCOVERY = "discovery"
    CONTRACT_REVIEW = "contract_review"
    PLANNING = "planning"
    BUILDING = "building"
    VERIFYING = "verifying"
    READY = "ready"
    DEPLOYED = "deployed"
    PAUSED = "paused"
    FAILED = "failed"
    ARCHIVED = "archived"


ALLOWED_PROJECT_TRANSITIONS: dict[ProjectLifecycleState, frozenset[ProjectLifecycleState]] = {
    ProjectLifecycleState.DRAFT: frozenset(
        {
            ProjectLifecycleState.DISCOVERY,
            ProjectLifecycleState.CONTRACT_REVIEW,
            ProjectLifecycleState.PLANNING,
            ProjectLifecycleState.PAUSED,
            ProjectLifecycleState.ARCHIVED,
        }
    ),
    ProjectLifecycleState.DISCOVERY: frozenset(
        {
            ProjectLifecycleState.CONTRACT_REVIEW,
            ProjectLifecycleState.PLANNING,
            ProjectLifecycleState.PAUSED,
            ProjectLifecycleState.FAILED,
            ProjectLifecycleState.ARCHIVED,
        }
    ),
    ProjectLifecycleState.CONTRACT_REVIEW: frozenset(
        {
            ProjectLifecycleState.DISCOVERY,
            ProjectLifecycleState.PLANNING,
            ProjectLifecycleState.PAUSED,
            ProjectLifecycleState.FAILED,
            ProjectLifecycleState.ARCHIVED,
        }
    ),
    ProjectLifecycleState.PLANNING: frozenset(
        {
            ProjectLifecycleState.CONTRACT_REVIEW,
            ProjectLifecycleState.BUILDING,
            ProjectLifecycleState.PAUSED,
            ProjectLifecycleState.FAILED,
            ProjectLifecycleState.ARCHIVED,
        }
    ),
    ProjectLifecycleState.BUILDING: frozenset(
        {
            ProjectLifecycleState.VERIFYING,
            ProjectLifecycleState.PLANNING,
            ProjectLifecycleState.PAUSED,
            ProjectLifecycleState.FAILED,
        }
    ),
    ProjectLifecycleState.VERIFYING: frozenset(
        {
            ProjectLifecycleState.READY,
            ProjectLifecycleState.BUILDING,
            ProjectLifecycleState.PAUSED,
            ProjectLifecycleState.FAILED,
        }
    ),
    ProjectLifecycleState.READY: frozenset(
        {
            ProjectLifecycleState.DEPLOYED,
            ProjectLifecycleState.PLANNING,
            ProjectLifecycleState.BUILDING,
            ProjectLifecycleState.PAUSED,
            ProjectLifecycleState.ARCHIVED,
        }
    ),
    ProjectLifecycleState.DEPLOYED: frozenset(
        {
            ProjectLifecycleState.PLANNING,
            ProjectLifecycleState.BUILDING,
            ProjectLifecycleState.PAUSED,
            ProjectLifecycleState.FAILED,
            ProjectLifecycleState.ARCHIVED,
        }
    ),
    ProjectLifecycleState.PAUSED: frozenset(
        {
            ProjectLifecycleState.DISCOVERY,
            ProjectLifecycleState.CONTRACT_REVIEW,
            ProjectLifecycleState.PLANNING,
            ProjectLifecycleState.BUILDING,
            ProjectLifecycleState.VERIFYING,
            ProjectLifecycleState.READY,
            ProjectLifecycleState.ARCHIVED,
        }
    ),
    ProjectLifecycleState.FAILED: frozenset(
        {
            ProjectLifecycleState.DISCOVERY,
            ProjectLifecycleState.CONTRACT_REVIEW,
            ProjectLifecycleState.PLANNING,
            ProjectLifecycleState.BUILDING,
            ProjectLifecycleState.PAUSED,
            ProjectLifecycleState.ARCHIVED,
        }
    ),
    ProjectLifecycleState.ARCHIVED: frozenset(),
}

TERMINAL_PROJECT_STATES: frozenset[ProjectLifecycleState] = frozenset(
    {ProjectLifecycleState.ARCHIVED}
)


class EventSource(StrEnum):
    """Origin subsystem emitting a consequential project event."""

    UI = "ui"
    AGENT = "agent"
    DISCOVERY = "discovery"
    WORKFLOW = "workflow"
    SYSTEM = "system"


class ProjectEventType(StrEnum):
    """Canonical append-only event types for project history."""

    PROJECT_CREATED = "project.created"
    STATE_TRANSITIONED = "project.state_transitioned"
    CONTRACT_ATTACHED = "project.contract_attached"
    METADATA_UPDATED = "project.metadata_updated"
    WORKFLOW_ATTACHED = "project.workflow_attached"
    DISCOVERY_LINKED = "project.discovery_linked"
    STATE_MIGRATED = "project.state_migrated"
    STATE_RECOVERED = "project.state_recovered"


class InvalidProjectTransitionError(InvalidStateTransitionError):
    """Raised when a project attempts a disallowed lifecycle transition."""


class ConcurrencyConflictError(RuntimeError):
    """Raised when an optimistic concurrency check fails (stale expected_version)."""

    def __init__(self, project_id: str, expected_version: int, actual_version: int) -> None:
        self.project_id = project_id
        self.expected_version = expected_version
        self.actual_version = actual_version
        super().__init__(
            f"Concurrency conflict for project '{project_id}': "
            f"expected version {expected_version}, actual version {actual_version}."
        )


class ProjectNotFoundError(KeyError):
    """Raised when a project does not exist in the canonical state store."""


class ProjectAlreadyExistsError(ValueError):
    """Raised when attempting to create a project that already exists."""


class EventHistoryIntegrityError(ValueError):
    """Raised when event history sequence or hash chain validation fails."""


def validate_project_transition(
    current: ProjectLifecycleState,
    target: ProjectLifecycleState,
) -> None:
    """Validate that transitioning a project from current to target is permitted."""
    if target not in ALLOWED_PROJECT_TRANSITIONS[current]:
        raise InvalidProjectTransitionError(
            f"Project transition from '{current.value}' to '{target.value}' is not allowed."
        )


def _compute_event_hash(
    *,
    event_id: str,
    project_id: str,
    seq: int,
    event_type: ProjectEventType,
    actor: str,
    source: EventSource,
    idempotency_key: str | None,
    from_state: ProjectLifecycleState | None,
    to_state: ProjectLifecycleState | None,
    payload: dict[str, Any],
    timestamp: datetime,
    prev_event_hash: str,
) -> str:
    canonical = json.dumps(
        {
            "event_id": event_id,
            "project_id": project_id,
            "seq": seq,
            "event_type": event_type.value,
            "actor": actor,
            "source": source.value,
            "idempotency_key": idempotency_key,
            "from_state": from_state.value if from_state is not None else None,
            "to_state": to_state.value if to_state is not None else None,
            "payload": payload,
            "timestamp": timestamp.isoformat(),
            "prev_event_hash": prev_event_hash,
        },
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class ProjectEvent(BaseModel):
    """Immutable append-only record of a consequential change to a project."""

    model_config = ConfigDict(frozen=True)

    event_id: str = Field(default_factory=lambda: str(uuid4()))
    project_id: str
    seq: int = Field(ge=1)
    event_type: ProjectEventType
    actor: str = Field(min_length=1)
    source: EventSource = EventSource.SYSTEM
    idempotency_key: str | None = None
    expected_version: int = Field(ge=0)
    resulting_version: int = Field(ge=1)
    from_state: ProjectLifecycleState | None = None
    to_state: ProjectLifecycleState | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    prev_event_hash: str = "GENESIS"
    event_hash: str = ""

    def compute_hash(self) -> str:
        return _compute_event_hash(
            event_id=self.event_id,
            project_id=self.project_id,
            seq=self.seq,
            event_type=self.event_type,
            actor=self.actor,
            source=self.source,
            idempotency_key=self.idempotency_key,
            from_state=self.from_state,
            to_state=self.to_state,
            payload=self.payload,
            timestamp=self.timestamp,
            prev_event_hash=self.prev_event_hash,
        )


class ProjectState(BaseModel):
    """Canonical versioned project state shared across UI, agents, Discovery, and workflows."""

    schema_version: str = PROJECT_STATE_SCHEMA_VERSION
    project_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    lifecycle_state: ProjectLifecycleState = ProjectLifecycleState.DRAFT
    version: int = Field(default=1, ge=1)
    contract_id: str | None = None
    contract_version: str | None = None
    discovery_id: str | None = None
    workflow_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    last_event_id: str | None = None
    last_event_seq: int = Field(default=0, ge=0)
    last_event_hash: str = "GENESIS"
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ProjectMutationResult(BaseModel):
    """Result returned by canonical state mutations."""

    state: ProjectState
    event: ProjectEvent
    deduplicated: bool = False


class ProjectUIReadModel(BaseModel):
    """UI read model strictly derived from canonical ProjectState and event history."""

    project_id: str
    name: str
    lifecycle_state: ProjectLifecycleState
    allowed_next_states: list[ProjectLifecycleState]
    version: int
    contract_id: str | None
    discovery_id: str | None
    workflow_id: str | None
    event_count: int
    last_event_type: ProjectEventType | None
    last_actor: str | None
    last_source: EventSource | None
    last_updated_at: datetime
    is_terminal: bool
    health_status: str


class ProjectReportReadModel(BaseModel):
    """Audit and reporting read model derived from canonical state and event history."""

    project_id: str
    name: str
    schema_version: str
    current_state: ProjectLifecycleState
    version: int
    total_events: int
    transition_history: list[dict[str, Any]]
    actors_involved: list[str]
    sources_involved: list[str]
    chain_valid: bool


def verify_event_chain(events: list[ProjectEvent]) -> bool:
    """Verify sequence continuity and cryptographic hash chain of a project's event log."""
    expected_prev = "GENESIS"
    for idx, event in enumerate(events, start=1):
        if event.seq != idx:
            return False
        if event.prev_event_hash != expected_prev:
            return False
        if event.event_hash != event.compute_hash():
            return False
        expected_prev = event.event_hash
    return True


def apply_event_to_state(state: ProjectState | None, event: ProjectEvent) -> ProjectState:
    """Deterministically apply a single ProjectEvent to produce the next ProjectState."""
    if event.event_type == ProjectEventType.PROJECT_CREATED:
        name = str(event.payload.get("name") or event.project_id)
        initial_state = event.to_state or ProjectLifecycleState.DRAFT
        return ProjectState(
            schema_version=str(event.payload.get("schema_version") or PROJECT_STATE_SCHEMA_VERSION),
            project_id=event.project_id,
            name=name,
            lifecycle_state=initial_state,
            version=event.resulting_version,
            contract_id=event.payload.get("contract_id"),
            contract_version=event.payload.get("contract_version"),
            discovery_id=event.payload.get("discovery_id"),
            workflow_id=event.payload.get("workflow_id"),
            metadata=dict(event.payload.get("metadata") or {}),
            last_event_id=event.event_id,
            last_event_seq=event.seq,
            last_event_hash=event.event_hash,
            created_at=event.timestamp,
            updated_at=event.timestamp,
        )

    if state is None:
        raise EventHistoryIntegrityError(
            f"Cannot apply {event.event_type.value} (seq={event.seq}) without an initial PROJECT_CREATED event."
        )

    updates: dict[str, Any] = {
        "version": event.resulting_version,
        "last_event_id": event.event_id,
        "last_event_seq": event.seq,
        "last_event_hash": event.event_hash,
        "updated_at": event.timestamp,
    }

    if event.event_type == ProjectEventType.STATE_TRANSITIONED:
        if event.to_state is None:
            raise EventHistoryIntegrityError("STATE_TRANSITIONED event missing to_state.")
        updates["lifecycle_state"] = event.to_state
    elif event.event_type == ProjectEventType.CONTRACT_ATTACHED:
        updates["contract_id"] = event.payload.get("contract_id", state.contract_id)
        updates["contract_version"] = event.payload.get("contract_version", state.contract_version)
    elif event.event_type == ProjectEventType.DISCOVERY_LINKED:
        updates["discovery_id"] = event.payload.get("discovery_id", state.discovery_id)
    elif event.event_type == ProjectEventType.WORKFLOW_ATTACHED:
        updates["workflow_id"] = event.payload.get("workflow_id", state.workflow_id)
    elif event.event_type == ProjectEventType.METADATA_UPDATED:
        merged_meta = dict(state.metadata)
        merged_meta.update(event.payload.get("metadata") or {})
        updates["metadata"] = merged_meta
        if "name" in event.payload and event.payload["name"]:
            updates["name"] = str(event.payload["name"])
    elif event.event_type in (ProjectEventType.STATE_MIGRATED, ProjectEventType.STATE_RECOVERED):
        if event.to_state is not None:
            updates["lifecycle_state"] = event.to_state
        if "schema_version" in event.payload:
            updates["schema_version"] = str(event.payload["schema_version"])
        if "metadata" in event.payload:
            merged_meta = dict(state.metadata)
            merged_meta.update(event.payload["metadata"] or {})
            updates["metadata"] = merged_meta

    return state.model_copy(update=updates)


def reconstruct_project_state(events: list[ProjectEvent]) -> ProjectState:
    """Reconstruct canonical ProjectState deterministically from its append-only event history."""
    if not events:
        raise EventHistoryIntegrityError("Cannot reconstruct project state from empty event list.")
    if not verify_event_chain(events):
        raise EventHistoryIntegrityError(
            f"Event chain integrity check failed for project '{events[0].project_id}'."
        )
    state: ProjectState | None = None
    for event in events:
        state = apply_event_to_state(state, event)
    assert state is not None
    return state


def build_ui_read_model(
    state: ProjectState,
    events: list[ProjectEvent] | None = None,
) -> ProjectUIReadModel:
    """Build a UI read model strictly from canonical ProjectState and optional event history."""
    history = events or []
    last_event = history[-1] if history else None
    allowed_next = sorted(
        ALLOWED_PROJECT_TRANSITIONS[state.lifecycle_state],
        key=lambda item: item.value,
    )
    if state.lifecycle_state == ProjectLifecycleState.FAILED:
        health = "error"
    elif state.lifecycle_state == ProjectLifecycleState.PAUSED:
        health = "paused"
    elif state.lifecycle_state in (ProjectLifecycleState.READY, ProjectLifecycleState.DEPLOYED):
        health = "healthy"
    elif state.lifecycle_state == ProjectLifecycleState.ARCHIVED:
        health = "archived"
    else:
        health = "active"

    return ProjectUIReadModel(
        project_id=state.project_id,
        name=state.name,
        lifecycle_state=state.lifecycle_state,
        allowed_next_states=allowed_next,
        version=state.version,
        contract_id=state.contract_id,
        discovery_id=state.discovery_id,
        workflow_id=state.workflow_id,
        event_count=len(history) if history else state.last_event_seq,
        last_event_type=last_event.event_type if last_event else None,
        last_actor=last_event.actor if last_event else None,
        last_source=last_event.source if last_event else None,
        last_updated_at=state.updated_at,
        is_terminal=state.lifecycle_state in TERMINAL_PROJECT_STATES,
        health_status=health,
    )


def build_report_read_model(
    state: ProjectState,
    events: list[ProjectEvent],
) -> ProjectReportReadModel:
    """Build an audit/reporting read model from canonical state and event history."""
    transitions = [
        {
            "seq": ev.seq,
            "event_id": ev.event_id,
            "from_state": ev.from_state.value if ev.from_state else None,
            "to_state": ev.to_state.value if ev.to_state else None,
            "actor": ev.actor,
            "source": ev.source.value,
            "timestamp": ev.timestamp.isoformat(),
        }
        for ev in events
        if ev.event_type == ProjectEventType.STATE_TRANSITIONED
    ]
    actors = sorted({ev.actor for ev in events})
    sources = sorted({ev.source.value for ev in events})
    return ProjectReportReadModel(
        project_id=state.project_id,
        name=state.name,
        schema_version=state.schema_version,
        current_state=state.lifecycle_state,
        version=state.version,
        total_events=len(events),
        transition_history=transitions,
        actors_involved=actors,
        sources_involved=sources,
        chain_valid=verify_event_chain(events),
    )


_LEGACY_STATUS_MAP: dict[str, ProjectLifecycleState] = {
    "new": ProjectLifecycleState.DRAFT,
    "draft": ProjectLifecycleState.DRAFT,
    "discovering": ProjectLifecycleState.DISCOVERY,
    "discovery": ProjectLifecycleState.DISCOVERY,
    "review": ProjectLifecycleState.CONTRACT_REVIEW,
    "contract_review": ProjectLifecycleState.CONTRACT_REVIEW,
    "planned": ProjectLifecycleState.PLANNING,
    "planning": ProjectLifecycleState.PLANNING,
    "active": ProjectLifecycleState.BUILDING,
    "building": ProjectLifecycleState.BUILDING,
    "in_progress": ProjectLifecycleState.BUILDING,
    "testing": ProjectLifecycleState.VERIFYING,
    "verifying": ProjectLifecycleState.VERIFYING,
    "ready": ProjectLifecycleState.READY,
    "completed": ProjectLifecycleState.READY,
    "deployed": ProjectLifecycleState.DEPLOYED,
    "paused": ProjectLifecycleState.PAUSED,
    "failed": ProjectLifecycleState.FAILED,
    "error": ProjectLifecycleState.FAILED,
    "archived": ProjectLifecycleState.ARCHIVED,
}


def migrate_project_state_record(raw: dict[str, Any]) -> ProjectState:
    """Migrate a legacy or unversioned project record into canonical v1.0.0 ProjectState."""
    project_id = str(raw.get("project_id") or raw.get("id") or "").strip()
    if not project_id:
        raise ValueError("Legacy project record is missing 'project_id' or 'id'.")

    name = str(raw.get("name") or raw.get("title") or project_id).strip()
    raw_status = str(raw.get("lifecycle_state") or raw.get("status") or "draft").strip().lower()
    lifecycle_state = _LEGACY_STATUS_MAP.get(raw_status, ProjectLifecycleState.DRAFT)

    version = max(1, int(raw.get("version") or 1))
    metadata = dict(raw.get("metadata") or {})
    if "schema_version" not in raw or raw.get("schema_version") != PROJECT_STATE_SCHEMA_VERSION:
        metadata["migrated_from_schema"] = str(raw.get("schema_version") or "legacy")

    return ProjectState(
        schema_version=PROJECT_STATE_SCHEMA_VERSION,
        project_id=project_id,
        name=name,
        lifecycle_state=lifecycle_state,
        version=version,
        contract_id=raw.get("contract_id"),
        contract_version=raw.get("contract_version"),
        discovery_id=raw.get("discovery_id"),
        workflow_id=raw.get("workflow_id"),
        metadata=metadata,
        last_event_id=raw.get("last_event_id"),
        last_event_seq=int(raw.get("last_event_seq") or 0),
        last_event_hash=str(raw.get("last_event_hash") or "GENESIS"),
    )


class CanonicalProjectStateStore:
    """Thread-safe canonical project state store with append-only event log.

    Supports both in-memory execution and optional durable directory storage so
    local and production execution share identical semantics.
    """

    def __init__(self, storage_dir: Path | str | None = None) -> None:
        self._lock = threading.RLock()
        self._storage_dir = Path(storage_dir) if storage_dir is not None else None
        self._states: dict[str, ProjectState] = {}
        self._events: dict[str, list[ProjectEvent]] = {}
        self._idempotency_index: dict[str, dict[str, ProjectEvent]] = {}
        if self._storage_dir is not None:
            self._storage_dir.mkdir(parents=True, exist_ok=True)
            self._load_from_disk()

    def _project_events_path(self, project_id: str) -> Path:
        assert self._storage_dir is not None
        return self._storage_dir / f"{project_id}.events.jsonl"

    def _project_snapshot_path(self, project_id: str) -> Path:
        assert self._storage_dir is not None
        return self._storage_dir / f"{project_id}.state.json"

    def _persist_event_and_state(self, event: ProjectEvent, state: ProjectState) -> None:
        if self._storage_dir is None:
            return
        events_path = self._project_events_path(event.project_id)
        with events_path.open("a", encoding="utf-8") as fh:
            fh.write(event.model_dump_json() + "\n")
        snapshot_path = self._project_snapshot_path(event.project_id)
        tmp_path = snapshot_path.with_suffix(".state.json.tmp")
        tmp_path.write_text(state.model_dump_json(indent=2), encoding="utf-8")
        tmp_path.replace(snapshot_path)

    def _load_from_disk(self) -> None:
        assert self._storage_dir is not None
        for events_file in sorted(self._storage_dir.glob("*.events.jsonl")):
            loaded_events: list[ProjectEvent] = []
            for line in events_file.read_text(encoding="utf-8").splitlines():
                stripped = line.strip()
                if stripped:
                    loaded_events.append(ProjectEvent.model_validate_json(stripped))
            if not loaded_events:
                continue
            reconstructed = reconstruct_project_state(loaded_events)
            pid = reconstructed.project_id
            self._events[pid] = loaded_events
            self._states[pid] = reconstructed
            self._idempotency_index[pid] = {
                ev.idempotency_key: ev for ev in loaded_events if ev.idempotency_key is not None
            }

    def _build_event(
        self,
        *,
        project_id: str,
        seq: int,
        event_type: ProjectEventType,
        actor: str,
        source: EventSource,
        idempotency_key: str | None,
        expected_version: int,
        resulting_version: int,
        from_state: ProjectLifecycleState | None,
        to_state: ProjectLifecycleState | None,
        payload: dict[str, Any],
        prev_event_hash: str,
    ) -> ProjectEvent:
        event_id = str(uuid4())
        ts = datetime.now(UTC)
        event_hash = _compute_event_hash(
            event_id=event_id,
            project_id=project_id,
            seq=seq,
            event_type=event_type,
            actor=actor,
            source=source,
            idempotency_key=idempotency_key,
            from_state=from_state,
            to_state=to_state,
            payload=payload,
            timestamp=ts,
            prev_event_hash=prev_event_hash,
        )
        return ProjectEvent(
            event_id=event_id,
            project_id=project_id,
            seq=seq,
            event_type=event_type,
            actor=actor,
            source=source,
            idempotency_key=idempotency_key,
            expected_version=expected_version,
            resulting_version=resulting_version,
            from_state=from_state,
            to_state=to_state,
            payload=payload,
            timestamp=ts,
            prev_event_hash=prev_event_hash,
            event_hash=event_hash,
        )

    def create_project(
        self,
        *,
        project_id: str,
        name: str,
        actor: str,
        source: EventSource = EventSource.SYSTEM,
        initial_state: ProjectLifecycleState = ProjectLifecycleState.DRAFT,
        contract_id: str | None = None,
        contract_version: str | None = None,
        discovery_id: str | None = None,
        workflow_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> ProjectMutationResult:
        """Create a new canonical project and append its genesis PROJECT_CREATED event."""
        with self._lock:
            if project_id in self._states:
                if (
                    idempotency_key is not None
                    and idempotency_key in self._idempotency_index.get(project_id, {})
                ):
                    existing_event = self._idempotency_index[project_id][idempotency_key]
                    return ProjectMutationResult(
                        state=self._states[project_id],
                        event=existing_event,
                        deduplicated=True,
                    )
                raise ProjectAlreadyExistsError(f"Project '{project_id}' already exists.")

            event = self._build_event(
                project_id=project_id,
                seq=1,
                event_type=ProjectEventType.PROJECT_CREATED,
                actor=actor,
                source=source,
                idempotency_key=idempotency_key,
                expected_version=0,
                resulting_version=1,
                from_state=None,
                to_state=initial_state,
                payload={
                    "schema_version": PROJECT_STATE_SCHEMA_VERSION,
                    "name": name,
                    "contract_id": contract_id,
                    "contract_version": contract_version,
                    "discovery_id": discovery_id,
                    "workflow_id": workflow_id,
                    "metadata": dict(metadata or {}),
                },
                prev_event_hash="GENESIS",
            )
            state = apply_event_to_state(None, event)
            self._states[project_id] = state
            self._events[project_id] = [event]
            self._idempotency_index[project_id] = {}
            if idempotency_key is not None:
                self._idempotency_index[project_id][idempotency_key] = event
            self._persist_event_and_state(event, state)
            return ProjectMutationResult(state=state, event=event, deduplicated=False)

    def transition_state(
        self,
        *,
        project_id: str,
        target_state: ProjectLifecycleState,
        expected_version: int,
        actor: str,
        source: EventSource = EventSource.SYSTEM,
        reason: str = "",
        idempotency_key: str | None = None,
    ) -> ProjectMutationResult:
        """Transition a project to target_state with optimistic concurrency and idempotency."""
        with self._lock:
            state = self._states.get(project_id)
            if state is None:
                raise ProjectNotFoundError(f"Project '{project_id}' not found.")

            if (
                idempotency_key is not None
                and idempotency_key in self._idempotency_index[project_id]
            ):
                existing_event = self._idempotency_index[project_id][idempotency_key]
                return ProjectMutationResult(
                    state=state,
                    event=existing_event,
                    deduplicated=True,
                )

            if state.version != expected_version:
                raise ConcurrencyConflictError(project_id, expected_version, state.version)

            validate_project_transition(state.lifecycle_state, target_state)

            event = self._build_event(
                project_id=project_id,
                seq=state.last_event_seq + 1,
                event_type=ProjectEventType.STATE_TRANSITIONED,
                actor=actor,
                source=source,
                idempotency_key=idempotency_key,
                expected_version=expected_version,
                resulting_version=state.version + 1,
                from_state=state.lifecycle_state,
                to_state=target_state,
                payload={"reason": reason} if reason else {},
                prev_event_hash=state.last_event_hash,
            )
            new_state = apply_event_to_state(state, event)
            self._states[project_id] = new_state
            self._events[project_id].append(event)
            if idempotency_key is not None:
                self._idempotency_index[project_id][idempotency_key] = event
            self._persist_event_and_state(event, new_state)
            return ProjectMutationResult(state=new_state, event=event, deduplicated=False)

    def record_event(
        self,
        *,
        project_id: str,
        event_type: ProjectEventType,
        expected_version: int,
        actor: str,
        source: EventSource = EventSource.SYSTEM,
        payload: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> ProjectMutationResult:
        """Append a non-transition consequential event (contract, discovery, workflow, metadata)."""
        if event_type in (ProjectEventType.PROJECT_CREATED, ProjectEventType.STATE_TRANSITIONED):
            raise ValueError(
                f"Use create_project() or transition_state() for '{event_type.value}'."
            )
        with self._lock:
            state = self._states.get(project_id)
            if state is None:
                raise ProjectNotFoundError(f"Project '{project_id}' not found.")

            if (
                idempotency_key is not None
                and idempotency_key in self._idempotency_index[project_id]
            ):
                existing_event = self._idempotency_index[project_id][idempotency_key]
                return ProjectMutationResult(
                    state=state,
                    event=existing_event,
                    deduplicated=True,
                )

            if state.version != expected_version:
                raise ConcurrencyConflictError(project_id, expected_version, state.version)

            event = self._build_event(
                project_id=project_id,
                seq=state.last_event_seq + 1,
                event_type=event_type,
                actor=actor,
                source=source,
                idempotency_key=idempotency_key,
                expected_version=expected_version,
                resulting_version=state.version + 1,
                from_state=state.lifecycle_state,
                to_state=state.lifecycle_state,
                payload=dict(payload or {}),
                prev_event_hash=state.last_event_hash,
            )
            new_state = apply_event_to_state(state, event)
            self._states[project_id] = new_state
            self._events[project_id].append(event)
            if idempotency_key is not None:
                self._idempotency_index[project_id][idempotency_key] = event
            self._persist_event_and_state(event, new_state)
            return ProjectMutationResult(state=new_state, event=event, deduplicated=False)

    def get_state(self, project_id: str) -> ProjectState:
        with self._lock:
            state = self._states.get(project_id)
            if state is None:
                raise ProjectNotFoundError(f"Project '{project_id}' not found.")
            return state

    def get_events(self, project_id: str, *, after_seq: int = 0) -> list[ProjectEvent]:
        with self._lock:
            if project_id not in self._events:
                raise ProjectNotFoundError(f"Project '{project_id}' not found.")
            return [ev for ev in self._events[project_id] if ev.seq > after_seq]

    def recover_state(self, project_id: str) -> ProjectState:
        """Reconstruct and restore canonical state from the append-only event log."""
        with self._lock:
            events = self._events.get(project_id)
            if not events:
                raise ProjectNotFoundError(f"Project '{project_id}' not found.")
            reconstructed = reconstruct_project_state(events)
            self._states[project_id] = reconstructed
            return reconstructed

    def get_ui_read_model(self, project_id: str) -> ProjectUIReadModel:
        with self._lock:
            state = self.get_state(project_id)
            events = self.get_events(project_id)
            return build_ui_read_model(state, events)

    def get_report_read_model(self, project_id: str) -> ProjectReportReadModel:
        with self._lock:
            state = self.get_state(project_id)
            events = self.get_events(project_id)
            return build_report_read_model(state, events)
