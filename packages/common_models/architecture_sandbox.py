"""Canonical versioned schemas for P6-05 Architecture Sandbox & Assembly Floor.

Reuses P3-01 ArchitectureOptionSet / ComponentDataFlowDiagram models and
AssemblyFloor compatibility contracts to power interactive architecture
alternatives, editable component diagrams, dependency/data-flow views,
compatibility warnings, reuse/adapted/generated code breakdowns, file links,
and preview-vs-commit impact analysis.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from packages.common_models.architecture_options import (
    ArchitectureStyle,
    ComponentDataFlowDiagram,
    DataFlowEdge,
)

ARCHITECTURE_SANDBOX_SCHEMA_VERSION = "1.0.0"


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


class EditMode(StrEnum):
    """Whether a user diagram edit mutates the project plan or is preview-only."""

    PREVIEW_ONLY = "preview_only"
    COMMIT_TO_PLAN = "commit_to_plan"


class CodeOrigin(StrEnum):
    """Origin classification for each assembled architecture component."""

    REUSED = "reused"
    ADAPTED = "adapted"
    GENERATED = "generated"


class DiagramEditOperation(StrEnum):
    """Supported structured edit operations on the architecture component diagram."""

    ADD_COMPONENT = "add_component"
    REMOVE_COMPONENT = "remove_component"
    UPDATE_COMPONENT = "update_component"
    SWAP_CAPABILITY = "swap_capability"
    ADD_EDGE = "add_edge"
    REMOVE_EDGE = "remove_edge"


class DiagramEditRequest(BaseModel):
    """User edit request against the Architecture Sandbox component diagram."""

    operation: DiagramEditOperation
    mode: EditMode = EditMode.PREVIEW_ONLY
    component_id: str | None = None
    name: str | None = None
    node_type: str | None = None
    trust_zone: str | None = None
    source: str | None = None
    capability_id: str | None = None
    source_id: str | None = None
    target_id: str | None = None
    relation: str | None = None
    protocol: str | None = None
    data_classification: str | None = None
    crosses_trust_boundary: bool | None = None


class CompatibilityWarning(BaseModel):
    """Actionable compatibility or architecture hygiene warning."""

    warning_id: str = Field(..., min_length=1)
    severity: str = Field(default="warning")  # "error" | "warning" | "info"
    status: str = Field(default="partial")  # "compatible" | "partial" | "incompatible" | "unknown"
    source_id: str = Field(..., min_length=1)
    target_id: str = Field(..., min_length=1)
    reason: str = Field(..., min_length=1)
    remediation: str = Field(default="")


class AssemblyFileLink(BaseModel):
    """Links an assembled component to its source provenance and generated workspace files."""

    component_id: str = Field(..., min_length=1)
    component_name: str = Field(..., min_length=1)
    origin: CodeOrigin
    capability_id: str | None = None
    maturity: str = Field(default="L0")
    source_files: list[str] = Field(default_factory=list)
    generated_files: list[str] = Field(default_factory=list)


class CodeOriginBreakdown(BaseModel):
    """Reuse / adapted / generated code breakdown across all architecture components."""

    total_components: int = 0
    reused_count: int = 0
    adapted_count: int = 0
    generated_count: int = 0
    reused_pct: float = 0.0
    adapted_pct: float = 0.0
    generated_pct: float = 0.0
    items: list[AssemblyFileLink] = Field(default_factory=list)


class DependencyView(BaseModel):
    """Structured component dependency graph derived from the active diagram."""

    adjacency: dict[str, list[str]] = Field(default_factory=dict)
    reverse_adjacency: dict[str, list[str]] = Field(default_factory=dict)
    cycles: list[list[str]] = Field(default_factory=list)
    orphan_components: list[str] = Field(default_factory=list)
    mermaid: str = Field(default="")


class DataFlowView(BaseModel):
    """Structured data-flow and trust-boundary crossing view derived from the diagram."""

    edges: list[DataFlowEdge] = Field(default_factory=list)
    trust_boundary_crossings: list[DataFlowEdge] = Field(default_factory=list)
    classifications: dict[str, int] = Field(default_factory=dict)
    mermaid: str = Field(default="")


class ImpactPreview(BaseModel):
    """Result of previewing or committing a diagram edit."""

    valid: bool
    applied_to_plan: bool
    mode: EditMode
    plan_revision: int
    explanation: str
    validation_errors: list[str] = Field(default_factory=list)
    affected_components: list[str] = Field(default_factory=list)
    affected_edges: list[str] = Field(default_factory=list)
    added_warnings: list[CompatibilityWarning] = Field(default_factory=list)
    resolved_warnings: list[CompatibilityWarning] = Field(default_factory=list)
    reuse_pct_delta: float = 0.0
    resulting_diagram: ComponentDataFlowDiagram | None = None


class ArchitectureAlternativeSummary(BaseModel):
    """Summary of an architecture alternative available inside the sandbox."""

    option_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    style: ArchitectureStyle
    summary: str = Field(..., min_length=1)
    viable: bool = True
    score: float = 0.0
    reuse_ratio: float = 0.0
    component_count: int = 0
    edge_count: int = 0
    recommended: bool = False


class SandboxSession(BaseModel):
    """Full Architecture Sandbox & Assembly Floor session state."""

    schema_version: str = ARCHITECTURE_SANDBOX_SCHEMA_VERSION
    sandbox_id: str = Field(default_factory=lambda: _new_id("sandbox"), min_length=1)
    project_id: str = Field(..., min_length=1)
    project_name: str = Field(..., min_length=1)
    option_set_id: str = Field(..., min_length=1)
    active_option_id: str = Field(..., min_length=1)
    plan_revision: int = 1
    updated_at: datetime = Field(default_factory=_utcnow)
    alternatives: list[ArchitectureAlternativeSummary] = Field(default_factory=list)
    diagram: ComponentDataFlowDiagram
    dependency_view: DependencyView
    data_flow_view: DataFlowView
    compatibility_warnings: list[CompatibilityWarning] = Field(default_factory=list)
    code_breakdown: CodeOriginBreakdown
    file_links: list[AssemblyFileLink] = Field(default_factory=list)
    edit_history: list[dict[str, Any]] = Field(default_factory=list)
