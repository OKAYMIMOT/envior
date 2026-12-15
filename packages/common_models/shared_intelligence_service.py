"""Pydantic models for PR IA-15 — Shared Intelligence Service Integration.

Connects ENVIOR and DscvrySrch to a single shared intelligence infrastructure
(model gateway, agent runtime, context assembly, shared memory, tracing, and health).
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

from packages.common_models.shared_intelligence_memory import (
    MemoryDomain,
    ProductScope,
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


class ComponentHealthStatus(StrEnum):
    """Health status of a shared intelligence subsystem."""

    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"


class ProductPermissionBoundary(BaseModel):
    """Enforced permission boundary for a product using the shared intelligence service."""

    product: ProductScope
    allowed_memory_read_domains: list[MemoryDomain] = Field(default_factory=list)
    allowed_memory_write_domains: list[MemoryDomain] = Field(default_factory=list)
    allowed_workflows: list[str] = Field(default_factory=list)
    allowed_tools: list[str] = Field(default_factory=list)
    allow_cross_product_read: bool = False
    allow_cross_product_write: bool = False
    max_context_tokens: int = Field(default=8192, ge=256)


class ProductTaskMetadata(BaseModel):
    """Product-specific metadata attached to every shared intelligence operation."""

    product: ProductScope
    workflow_name: str = Field(..., min_length=1)
    task_id: str = Field(default_factory=lambda: f"task-{uuid4().hex[:12]}")
    trace_id: str = Field(default_factory=lambda: f"trace-{uuid4().hex[:12]}")
    project_id: str | None = None
    specialist_role: str = "general"
    tags: dict[str, str] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=_utc_now)


class WorkflowTraceSpan(BaseModel):
    """Single traced operation inside a cross-product intelligence workflow."""

    span_id: str = Field(default_factory=lambda: f"span-{uuid4().hex[:10]}")
    trace_id: str
    product: ProductScope
    component: str
    operation: str
    status: str = "ok"
    duration_ms: float = Field(default=0.0, ge=0.0)
    attributes: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=_utc_now)


class WorkflowTraceRecord(BaseModel):
    """Aggregated trace for a workflow execution across shared subsystems."""

    trace_id: str
    product: ProductScope
    workflow_name: str
    task_id: str
    spans: list[WorkflowTraceSpan] = Field(default_factory=list)
    started_at: datetime = Field(default_factory=_utc_now)
    completed_at: datetime | None = None
    status: str = "running"


class SpecialistWorkflowRequest(BaseModel):
    """Request to execute a product-specific specialist workflow on the shared runtime."""

    metadata: ProductTaskMetadata
    prompt: str = Field(..., min_length=1)
    context_query: str | None = None
    memory_domains: list[MemoryDomain] = Field(default_factory=list)
    persist_output_domain: MemoryDomain | None = None
    task_class: str = "general"
    extra_inputs: dict[str, Any] = Field(default_factory=dict)


class SpecialistWorkflowResult(BaseModel):
    """Result of executing a specialist workflow via the shared intelligence service."""

    task_id: str
    trace_id: str
    product: ProductScope
    workflow_name: str
    agent_execution_id: str
    model_used: str
    gateway_instance_id: str
    output_text: str
    context_items_used: int = 0
    memory_records_read: int = 0
    persisted_memory_id: str | None = None
    status: str = "completed"


class SharedIntelligenceConfig(BaseModel):
    """Configuration for the Shared Intelligence Service."""

    service_name: str = "envior-shared-intelligence"
    enforce_single_model_runtime: bool = True
    default_model_provider: str = "local_qwen"
    enable_tracing: bool = True
    max_trace_history: int = Field(default=500, ge=10)
    product_boundaries: dict[ProductScope, ProductPermissionBoundary] = Field(
        default_factory=dict
    )


class ServiceComponentHealth(BaseModel):
    """Health report for an individual shared intelligence component."""

    name: str
    status: ComponentHealthStatus
    instance_id: str
    details: dict[str, Any] = Field(default_factory=dict)


class SharedIntelligenceHealthReport(BaseModel):
    """Aggregated health and configuration report for the shared intelligence service."""

    service_name: str
    overall_status: ComponentHealthStatus
    single_model_runtime_enforced: bool
    model_gateway_instance_id: str
    connected_products: list[ProductScope] = Field(default_factory=list)
    components: list[ServiceComponentHealth] = Field(default_factory=list)
    total_traces_recorded: int = 0
    checked_at: datetime = Field(default_factory=_utc_now)
