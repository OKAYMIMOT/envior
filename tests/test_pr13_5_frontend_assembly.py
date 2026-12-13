"""Unit tests for PR 13.5 — Frontend assembly."""

import pytest

from workers.foundry.backend_assembly import (
    ApiContract,
    ApiEndpointSpec,
    AuthPolicy,
    BackendAssemblyResult,
)
from workers.foundry.frontend_assembly import (
    AccessibilitySpec,
    E2EWorkflowSpec,
    UIControlSpec,
    UIMetricSpec,
    UIViewSpec,
    assemble_frontend,
)
from workers.foundry.reuse_first_assembly import assemble_reuse_first


def _make_backend_plan() -> BackendAssemblyResult:
    endpoints = (
        ApiEndpointSpec(
            name="list_items",
            method="GET",
            path="/api/v1/items",
            contract=ApiContract(request_schema="Empty", response_schema="ItemList"),
            auth=AuthPolicy(require_auth=True, required_roles=("user",)),
            reused_capability="instructor-api-subsystem",
        ),
        ApiEndpointSpec(
            name="create_item",
            method="POST",
            path="/api/v1/items/create",
            contract=ApiContract(request_schema="CreateItem", response_schema="Item"),
            auth=AuthPolicy(require_auth=True, required_roles=("user",)),
            reused_capability="instructor-api-subsystem",
        ),
    )
    reuse_result = assemble_reuse_first(project_name="demo-app")
    return BackendAssemblyResult(
        project_name="demo-app",
        reuse_result=reuse_result,
        apis=endpoints,
        services=(),
        domain_logic=(),
        background_jobs=(),
        contracts_present=True,
        authorization_present=True,
        error_handling_present=True,
    )


def test_assemble_frontend_success_with_reuse_and_backend_binding():
    backend = _make_backend_plan()
    view = UIViewSpec(
        name="items_dashboard",
        route="/items",
        title="Items Dashboard",
        controls=(
            UIControlSpec(
                name="create_item_btn",
                control_type="button",
                label="Create Item",
                action_handler="handleCreateItem",
                backend_endpoint="/api/v1/items/create",
                accessibility=AccessibilitySpec(
                    aria_label="Create new item",
                    role="button",
                    keyboard_accessible=True,
                ),
                reused_capability="instructor-api-subsystem",
            ),
        ),
        metrics=(
            UIMetricSpec(
                name="total_items",
                label="Total Items",
                data_source_endpoint="/api/v1/items",
                format_type="integer",
                is_fabricated=False,
            ),
        ),
    )
    workflow = E2EWorkflowSpec(
        name="create_item_flow",
        view_name="items_dashboard",
        steps=("Open /items", "Click Create Item", "Verify item appears"),
        expected_endpoints=("/api/v1/items/create", "/api/v1/items"),
        expected_status_codes=(200,),
    )

    plan = assemble_frontend(
        project_name="demo-app",
        views=[view],
        workflows=[workflow],
        backend_plan=backend,
    )

    assert plan.pr_code == "PR 13.5"
    assert plan.project_name == "demo-app"
    assert len(plan.views) == 1
    assert len(plan.workflows) == 1
    assert plan.metadata["backend_connected"] is True
    selected_names = {d.capability_name for d in plan.reuse_result.selected_components}
    assert "instructor-api-subsystem" in selected_names
    assert plan.to_dict()["pr_code"] == "PR 13.5"


def test_rejects_inert_control_and_unknown_endpoint():
    backend = _make_backend_plan()
    inert_view = UIViewSpec(
        name="bad_view",
        route="/bad",
        title="Bad View",
        controls=(
            UIControlSpec(
                name="dead_btn",
                control_type="button",
                label="Dead",
                action_handler="",
                backend_endpoint="/api/v1/items",
                accessibility=AccessibilitySpec(aria_label="Dead", role="button"),
            ),
        ),
    )
    with pytest.raises(ValueError, match="Inert control"):
        assemble_frontend("demo-app", [inert_view], backend_plan=backend)

    unknown_ep_view = UIViewSpec(
        name="unknown_ep_view",
        route="/unknown",
        title="Unknown",
        controls=(
            UIControlSpec(
                name="ghost_btn",
                control_type="button",
                label="Ghost",
                action_handler="onGhost",
                backend_endpoint="/api/v1/nonexistent",
                accessibility=AccessibilitySpec(aria_label="Ghost", role="button"),
            ),
        ),
    )
    with pytest.raises(ValueError, match="unknown backend endpoint"):
        assemble_frontend("demo-app", [unknown_ep_view], backend_plan=backend)


def test_rejects_inaccessible_control():
    view = UIViewSpec(
        name="inaccessible_view",
        route="/inaccessible",
        title="Inaccessible",
        controls=(
            UIControlSpec(
                name="no_kbd_btn",
                control_type="button",
                label="No Keyboard",
                action_handler="onClick",
                backend_endpoint="/api/v1/items",
                accessibility=AccessibilitySpec(
                    aria_label="No Keyboard",
                    role="button",
                    keyboard_accessible=False,
                ),
            ),
        ),
    )
    with pytest.raises(ValueError, match="keyboard_accessible"):
        assemble_frontend("demo-app", [view])


def test_rejects_fabricated_metric():
    view = UIViewSpec(
        name="fake_metrics_view",
        route="/metrics",
        title="Metrics",
        metrics=(
            UIMetricSpec(
                name="fake_kpi",
                label="Fake KPI",
                data_source_endpoint="/api/v1/items",
                is_fabricated=True,
            ),
        ),
    )
    with pytest.raises(ValueError, match="Fabricated metric"):
        assemble_frontend("demo-app", [view])


def test_rejects_workflow_with_unknown_view():
    view = UIViewSpec(name="home", route="/", title="Home")
    wf = E2EWorkflowSpec(
        name="broken_wf",
        view_name="missing_view",
        steps=("Step 1",),
        expected_endpoints=("/api/v1/items",),
    )
    with pytest.raises(ValueError, match="unknown view"):
        assemble_frontend("demo-app", [view], workflows=[wf])
