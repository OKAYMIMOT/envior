"""UI-04 — Persistent Workspace Shell Engine.

Manages the 4-region ENVIOR persistent workspace shell state (left rail,
central workspace, right contextual inspector, and collapsible bottom activity
area) while preserving active project context and truthful evidence semantics.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from packages.common_models.workspace_shell import (
    ActivityFeedEntry,
    ActivityTab,
    EvidenceStatus,
    InspectorContextPayload,
    InspectorEntityType,
    InspectorField,
    WorkspaceShellState,
    WorkspaceShellUpdateRequest,
)

# L3-verified ENVIOR capabilities reused by UI-04 (reuse-first; never rebuilt).
L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Containerized runtime blueprint serving the persistent workspace shell",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Structured Pydantic v2 contracts for shell panels, inspector views, and activity entries",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI Control Plane API subsystem for /api/v1/ux/workspace-shell",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Notification delivery blueprint backing the Bottom Activity Notifications tab",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Agent task & handoff schema contracts rendered in the Context Inspector",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Capability & provenance search result schemas for inspector detail views",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Progressive disclosure & feature-flag gating for Guided/Builder/Expert shell modes",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Cost/budget attribution schema patterns for agent task & project inspection",
    },
}

_ENTITY_SCHEMA_FIELDS: dict[InspectorEntityType, list[tuple[str, str, bool]]] = {
    InspectorEntityType.ARCHITECTURE_NODE: [
        ("purpose", "Purpose", False),
        ("interfaces", "Interfaces", True),
        ("dependencies", "Dependencies", True),
        ("data_ownership", "Data Ownership", False),
        ("source_capabilities", "Source Capabilities", True),
        ("risks", "Risks", False),
        ("tests", "Tests", True),
        ("alternatives", "Alternatives", False),
    ],
    InspectorEntityType.CAPABILITY: [
        ("source_repository", "Source Repository", True),
        ("commit", "Version / Commit", True),
        ("license", "License", True),
        ("extracted_files", "Extracted Files", True),
        ("maturity", "Maturity", True),
        ("quality_evidence", "Quality Evidence", False),
        ("compatibility", "Compatibility", False),
        ("prior_usage", "Prior Project Usage", False),
        ("limitations", "Limitations", False),
    ],
    InspectorEntityType.REQUIREMENT: [
        ("acceptance_criteria", "Acceptance Criteria", False),
        ("implementation_links", "Implementation Links", True),
        ("test_evidence", "Test Evidence", True),
        ("status", "Status", True),
        ("unresolved_gaps", "Unresolved Gaps", False),
    ],
    InspectorEntityType.AGENT_TASK: [
        ("assigned_role", "Assigned Role", False),
        ("inputs", "Inputs", True),
        ("outputs", "Outputs", True),
        ("model_tool_use", "Model / Tool Use", True),
        ("cost", "Cost", True),
        ("status", "Status", True),
        ("blocker", "Blocker", False),
        ("verification", "Verification", True),
    ],
    InspectorEntityType.FAILED_TEST: [
        ("failure_details", "Failure Details", True),
        ("affected_requirement", "Affected Requirement", True),
        ("likely_component", "Likely Component", True),
        ("related_changes", "Related Changes", True),
        ("repair_options", "Repair Options", False),
    ],
    InspectorEntityType.PROJECT: [
        ("slug", "Slug", True),
        ("owner_team", "Owner Team", False),
        ("description", "Description", False),
        ("environments_count", "Environments", True),
        ("verification_status", "Verification", True),
    ],
    InspectorEntityType.ENVIRONMENT: [
        ("project_id", "Project ID", True),
        ("env_type", "Environment Type", True),
        ("state", "Lifecycle State", True),
        ("updated_at", "Last Updated", True),
    ],
}

_ENTITY_DEFAULT_SECTION: dict[InspectorEntityType, str] = {
    InspectorEntityType.ARCHITECTURE_NODE: "assembly-floor",
    InspectorEntityType.CAPABILITY: "intelligence-library",
    InspectorEntityType.REQUIREMENT: "projects",
    InspectorEntityType.AGENT_TASK: "agent-observatory",
    InspectorEntityType.FAILED_TEST: "tests",
    InspectorEntityType.PROJECT: "projects",
    InspectorEntityType.ENVIRONMENT: "environments",
}


def _format_attr_value(value: Any) -> str:
    if value is None or value == "":
        return "Not recorded"
    if isinstance(value, list):
        if not value:
            return "None"
        return ", ".join(str(item) for item in value)
    return str(value)


def _derive_evidence_status(raw_status: str) -> EvidenceStatus:
    lowered = raw_status.strip().lower()
    if lowered in {"verified", "passed", "pass", "l3", "l4", "l5", "ready"}:
        return EvidenceStatus.VERIFIED
    if lowered in {"failed", "fail", "error", "blocked", "critical"}:
        return EvidenceStatus.FAILED
    if lowered in {"not_run", "pending", "requested", "queued"}:
        return EvidenceStatus.NOT_RUN
    if lowered in {"stale", "degraded"}:
        return EvidenceStatus.STALE
    return EvidenceStatus.UNVERIFIED


class WorkspaceShellEngine:
    """In-memory persistent workspace shell state and inspector resolver."""

    def __init__(self) -> None:
        self._states: dict[str, WorkspaceShellState] = {}

    def get_state(self, workspace_id: str = "default") -> WorkspaceShellState:
        """Return existing shell state or initialize defaults for workspace_id."""
        key = workspace_id.strip() or "default"
        if key not in self._states:
            self._states[key] = WorkspaceShellState(workspace_id=key)
        return self._states[key]

    def update_state(
        self,
        workspace_id: str,
        update: WorkspaceShellUpdateRequest,
    ) -> WorkspaceShellState:
        """Apply a partial update while preserving unspecified context fields."""
        current = self.get_state(workspace_id)
        data = current.model_dump()

        for field_name in (
            "active_project_id",
            "active_section",
            "experience_mode",
            "left_rail_collapsed",
            "inspector_open",
            "inspector_width_px",
            "bottom_drawer_open",
            "bottom_active_tab",
            "bottom_height_px",
            "connection_state",
        ):
            val = getattr(update, field_name)
            if val is not None:
                data[field_name] = val

        if update.clear_inspector_entity:
            data["inspector_entity"] = None
        elif update.inspector_entity is not None:
            data["inspector_entity"] = update.inspector_entity.model_dump()

        data["updated_at"] = datetime.now(UTC).isoformat()
        updated = WorkspaceShellState.model_validate(data)
        self._states[updated.workspace_id] = updated
        return updated

    def resolve_inspector(
        self,
        entity_type: InspectorEntityType,
        entity_id: str,
        title: str | None = None,
        attributes: dict[str, Any] | None = None,
    ) -> InspectorContextPayload:
        """Build a typed, evidence-honest Context Inspector payload (Spec 4.1)."""
        attrs = attributes or {}
        raw_status = str(
            attrs.get("status")
            or attrs.get("state")
            or attrs.get("verification")
            or attrs.get("maturity")
            or "unverified"
        )
        evidence_status = _derive_evidence_status(raw_status)
        tone_map = {
            EvidenceStatus.VERIFIED: "emerald",
            EvidenceStatus.FAILED: "rose",
            EvidenceStatus.NOT_RUN: "amber",
            EvidenceStatus.STALE: "amber",
            EvidenceStatus.UNVERIFIED: "sky",
        }

        fields: list[InspectorField] = []
        for attr_key, label, monospace in _ENTITY_SCHEMA_FIELDS[entity_type]:
            val = _format_attr_value(attrs.get(attr_key))
            tone = (
                tone_map[evidence_status]
                if attr_key in {"status", "state", "verification", "verification_status", "maturity"}
                else "default"
            )
            fields.append(
                InspectorField(
                    label=label,
                    value=val,
                    monospace=monospace,
                    tone=tone,
                )
            )

        source_section = _ENTITY_DEFAULT_SECTION[entity_type]
        return InspectorContextPayload(
            entity_type=entity_type,
            entity_id=entity_id,
            title=title or f"{entity_type.value.replace('_', ' ').title()} {entity_id}",
            subtitle=str(attrs.get("subtitle") or attrs.get("source_repository") or entity_id),
            status=raw_status,
            evidence_status=evidence_status,
            fields=fields,
            links=[
                {
                    "label": f"Open in {source_section.replace('-', ' ').title()}",
                    "href": f"#/{source_section}",
                }
            ],
            source_section=source_section,
        )

    def filter_activity_entries(
        self,
        entries: list[ActivityFeedEntry],
        tab: ActivityTab | None = None,
        project_id: str | None = None,
        limit: int = 50,
    ) -> list[ActivityFeedEntry]:
        """Filter real activity entries by tab and optional project_id without fabricating items."""
        filtered = entries
        if tab is not None:
            filtered = [e for e in filtered if e.tab == tab]
        if project_id:
            filtered = [
                e for e in filtered if e.project_id is None or e.project_id == project_id
            ]
        return filtered[: max(1, min(limit, 200))]
