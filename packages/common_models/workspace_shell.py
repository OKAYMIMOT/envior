"""UI-04 — Persistent Workspace Shell typed data contracts.

Reuses L3-verified `instructor-data-models`, `openai-swarm-data-models`, and
`qdrant-client-data-models` Pydantic v2 patterns for the 4-region ENVIOR shell:
- Left navigation rail (collapsible)
- Central workspace
- Right contextual inspector (typed entity views)
- Bottom activity area (Activity, Tasks, Logs, Changes, Notifications)
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class ShellPanelId(StrEnum):
    """Canonical structural regions of the persistent workspace shell."""

    LEFT_RAIL = "left_rail"
    CENTRAL_WORKSPACE = "central_workspace"
    CONTEXT_INSPECTOR = "context_inspector"
    BOTTOM_ACTIVITY = "bottom_activity"


class InspectorEntityType(StrEnum):
    """Supported typed entity views in the right Context Inspector (Spec 4.1)."""

    ARCHITECTURE_NODE = "architecture_node"
    CAPABILITY = "capability"
    REQUIREMENT = "requirement"
    AGENT_TASK = "agent_task"
    FAILED_TEST = "failed_test"
    PROJECT = "project"
    ENVIRONMENT = "environment"


class ActivityTab(StrEnum):
    """Canonical tabs in the collapsible Bottom Activity Area (Spec 4.2)."""

    ACTIVITY = "activity"
    TASKS = "tasks"
    LOGS = "logs"
    CHANGES = "changes"
    NOTIFICATIONS = "notifications"


class EvidenceStatus(StrEnum):
    """Truthful verification state — NOT_RUN is never presented as PASS."""

    VERIFIED = "verified"
    UNVERIFIED = "unverified"
    NOT_RUN = "not_run"
    FAILED = "failed"
    STALE = "stale"


class ConnectionState(StrEnum):
    """Explicit control-plane connection state for honest live/stale UI banners."""

    CONNECTING = "connecting"
    CONNECTED = "connected"
    DEGRADED = "degraded"
    OFFLINE = "offline"


class InspectorField(BaseModel):
    """Single labeled metadata/evidence row inside the Context Inspector."""

    label: str = Field(..., min_length=1, max_length=120)
    value: str = Field(..., max_length=2000)
    monospace: bool = False
    tone: str = Field(
        default="default",
        description="Semantic tone: default | emerald | amber | rose | sky",
    )


class InspectorContextPayload(BaseModel):
    """Context-sensitive typed payload rendered by the right Context Inspector."""

    entity_type: InspectorEntityType
    entity_id: str = Field(..., min_length=1, max_length=200)
    title: str = Field(..., min_length=1, max_length=240)
    subtitle: str = ""
    status: str = "unknown"
    evidence_status: EvidenceStatus = EvidenceStatus.UNVERIFIED
    fields: list[InspectorField] = Field(default_factory=list)
    links: list[dict[str, str]] = Field(default_factory=list)
    source_section: str = "overview"


class InspectorResolveRequest(BaseModel):
    """Request payload for resolving a typed Context Inspector view."""

    entity_type: InspectorEntityType
    entity_id: str = Field(..., min_length=1, max_length=200)
    title: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)


class ActivityFeedEntry(BaseModel):
    """Real activity, task, log, change, or notification entry (never fabricated)."""

    id: str = Field(..., min_length=1, max_length=200)
    tab: ActivityTab
    timestamp: str
    status: str
    actor: str = "system"
    project_id: str | None = None
    run_id: str | None = None
    summary: str
    source_ref: str = ""
    is_stale: bool = False


class WorkspaceShellState(BaseModel):
    """Persisted state of the 4-region persistent workspace shell."""

    workspace_id: str = Field(default="default", min_length=1, max_length=120)
    active_project_id: str = ""
    active_section: str = "overview"
    experience_mode: str = "builder"
    left_rail_collapsed: bool = False
    inspector_open: bool = False
    inspector_width_px: int = Field(default=340, ge=260, le=560)
    inspector_entity: InspectorContextPayload | None = None
    bottom_drawer_open: bool = False
    bottom_active_tab: ActivityTab = ActivityTab.ACTIVITY
    bottom_height_px: int = Field(default=220, ge=140, le=480)
    connection_state: ConnectionState = ConnectionState.CONNECTED
    updated_at: str = Field(
        default_factory=lambda: datetime.now(UTC).isoformat()
    )


class WorkspaceShellUpdateRequest(BaseModel):
    """Partial update to the persistent workspace shell state."""

    active_project_id: str | None = None
    active_section: str | None = None
    experience_mode: str | None = None
    left_rail_collapsed: bool | None = None
    inspector_open: bool | None = None
    inspector_width_px: int | None = Field(default=None, ge=260, le=560)
    inspector_entity: InspectorContextPayload | None = None
    clear_inspector_entity: bool = False
    bottom_drawer_open: bool | None = None
    bottom_active_tab: ActivityTab | None = None
    bottom_height_px: int | None = Field(default=None, ge=140, le=480)
    connection_state: ConnectionState | None = None
