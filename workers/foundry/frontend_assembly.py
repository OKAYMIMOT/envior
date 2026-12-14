"""PR 13.5 — Frontend assembly: generate accessible UI connected to actual backend behavior."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from workers.foundry.assembler import validate_identifier, validate_project_name
from workers.foundry.backend_assembly import BackendAssemblyResult
from workers.foundry.reuse_first_assembly import (
    DEFAULT_L3_VERIFIED_CAPABILITIES,
    ReuseAssemblyResult,
    assemble_reuse_first,
)


@dataclass(frozen=True)
class AccessibilitySpec:
    """Accessibility metadata for a UI component or control."""

    aria_label: str
    role: str
    keyboard_accessible: bool = True
    focus_visible: bool = True


@dataclass(frozen=True)
class UIControlSpec:
    """Interactive UI control bound to a real backend endpoint (no inert controls)."""

    name: str
    control_type: str
    label: str
    action_handler: str
    backend_endpoint: str
    accessibility: AccessibilitySpec
    reused_capability: str | None = None


@dataclass(frozen=True)
class UIMetricSpec:
    """UI metric bound to a real backend data source (no fabricated metrics)."""

    name: str
    label: str
    data_source_endpoint: str
    format_type: str = "number"
    is_fabricated: bool = False


@dataclass(frozen=True)
class UIViewSpec:
    """Assembled accessible UI view."""

    name: str
    route: str
    title: str
    controls: tuple[UIControlSpec, ...] = ()
    metrics: tuple[UIMetricSpec, ...] = ()
    reused_capability: str | None = None


@dataclass(frozen=True)
class E2EWorkflowSpec:
    """End-to-end workflow connecting UI actions to backend behavior."""

    name: str
    view_name: str
    steps: tuple[str, ...]
    expected_endpoints: tuple[str, ...]
    expected_status_codes: tuple[int, ...] = (200,)


@dataclass(frozen=True)
class FrontendAssemblyPlan:
    """Complete frontend assembly plan with reuse traceability."""

    project_name: str
    views: tuple[UIViewSpec, ...]
    workflows: tuple[E2EWorkflowSpec, ...]
    reuse_result: ReuseAssemblyResult
    pr_code: str = "PR 13.5"
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _validate_control(control: UIControlSpec, known_endpoints: set[str]) -> None:
    validate_identifier(control.name)
    if not control.action_handler.strip():
        raise ValueError(f"Inert control '{control.name}': action_handler must be non-empty")
    if not control.backend_endpoint.strip():
        raise ValueError(f"Inert control '{control.name}': backend_endpoint must be non-empty")
    if known_endpoints and control.backend_endpoint not in known_endpoints:
        raise ValueError(
            f"Control '{control.name}' references unknown backend endpoint '{control.backend_endpoint}'"
        )
    if not control.accessibility.aria_label.strip():
        raise ValueError(f"Control '{control.name}' must define a non-empty aria_label")
    if not control.accessibility.keyboard_accessible:
        raise ValueError(f"Control '{control.name}' must be keyboard_accessible")


def _validate_metric(metric: UIMetricSpec, known_endpoints: set[str]) -> None:
    validate_identifier(metric.name)
    if metric.is_fabricated:
        raise ValueError(f"Fabricated metric '{metric.name}' is not permitted")
    if not metric.data_source_endpoint.strip():
        raise ValueError(f"Metric '{metric.name}' must bind to a real data_source_endpoint")
    if known_endpoints and metric.data_source_endpoint not in known_endpoints:
        raise ValueError(
            f"Metric '{metric.name}' references unknown backend endpoint '{metric.data_source_endpoint}'"
        )


def assemble_frontend(
    project_name: str,
    views: Sequence[UIViewSpec],
    workflows: Sequence[E2EWorkflowSpec] = (),
    backend_plan: BackendAssemblyResult | None = None,
    required_capabilities: Sequence[str] = (),
    available_capabilities: Sequence[str] = DEFAULT_L3_VERIFIED_CAPABILITIES,
) -> FrontendAssemblyPlan:
    """Assemble accessible frontend views and E2E workflows connected to backend behavior."""
    validate_project_name(project_name)
    if not views:
        raise ValueError("At least one UIViewSpec is required")

    known_endpoints: set[str] = set()
    if backend_plan is not None:
        known_endpoints = {ep.path for ep in backend_plan.apis}

    view_names: set[str] = set()
    for view in views:
        validate_identifier(view.name)
        if not view.route.startswith("/"):
            raise ValueError(f"View '{view.name}' route must start with '/'")
        if not view.title.strip():
            raise ValueError(f"View '{view.name}' must have a non-empty title")
        view_names.add(view.name)
        for control in view.controls:
            _validate_control(control, known_endpoints)
        for metric in view.metrics:
            _validate_metric(metric, known_endpoints)

    for wf in workflows:
        validate_identifier(wf.name)
        if wf.view_name not in view_names:
            raise ValueError(f"Workflow '{wf.name}' references unknown view '{wf.view_name}'")
        if not wf.steps:
            raise ValueError(f"Workflow '{wf.name}' must define at least one step")
        if not wf.expected_endpoints:
            raise ValueError(f"Workflow '{wf.name}' must define expected_endpoints")
        if known_endpoints:
            for ep in wf.expected_endpoints:
                if ep not in known_endpoints:
                    raise ValueError(
                        f"Workflow '{wf.name}' references unknown backend endpoint '{ep}'"
                    )

    reuse_result = assemble_reuse_first(
        project_name=project_name,
        candidates=list(available_capabilities),
    )

    return FrontendAssemblyPlan(
        project_name=project_name,
        views=tuple(views),
        workflows=tuple(workflows),
        reuse_result=reuse_result,
        metadata={
            "view_count": len(views),
            "workflow_count": len(workflows),
            "backend_connected": backend_plan is not None,
        },
    )
