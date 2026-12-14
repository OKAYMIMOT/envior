"""Thin CLI subcommands for DscvrySrch operations (PR 1.15)."""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable
from typing import Any

from packages.dscvrysrch.workspace import WorkspaceService


def add_discovery_subparser(subparsers: Any) -> None:
    """Register `envior discovery ...` subcommands on the root CLI parser."""
    disc_p = subparsers.add_parser("discovery", help="DscvrySrch operations")
    disc_p.add_argument("--local", action="store_true", help="Use in-process DscvrySrch services")
    disc_sub = disc_p.add_subparsers(dest="discovery_resource", required=True)

    for resource in ("source", "evidence", "problem", "hypothesis", "experiment"):
        res_p = disc_sub.add_parser(resource, help=f"Manage {resource} records")
        res_sub = res_p.add_subparsers(dest="discovery_action", required=True)
        list_p = res_sub.add_parser("list", help=f"List {resource} records")
        list_p.add_argument("--tenant-id", default=None, help="Filter by tenant ID")

    ws_p = disc_sub.add_parser("workspace", help="Workspace investigation and review views")
    ws_sub = ws_p.add_subparsers(dest="discovery_action", required=True)
    for view in ("investigations", "review"):
        view_p = ws_sub.add_parser(view, help=f"Show workspace {view} view")
        view_p.add_argument("--tenant-id", default=None, help="Filter by tenant ID")


def execute_discovery_command(
    args: argparse.Namespace,
    api_request_fn: Callable[[str, str, dict[str, Any] | None], Any],
    workspace_service: WorkspaceService | None = None,
) -> Any:
    """Execute a discovery CLI command using either shared local service logic or the API."""
    resource = args.discovery_resource
    action = args.discovery_action
    tenant_id = getattr(args, "tenant_id", None)

    if workspace_service is not None or getattr(args, "local", False):
        if workspace_service is None:
            from packages.dscvrysrch.app import app

            workspace_service = app.state.workspace_service

        if resource == "source" and action == "list":
            return [
                s.model_dump(mode="json") for s in workspace_service.source_registry.list_sources()
            ]
        if resource == "evidence" and action == "list":
            return [
                c.model_dump(mode="json")
                for c in workspace_service.evidence_ledger_store.list_claims()
            ]
        if resource == "problem" and action == "list":
            return [
                p.model_dump(mode="json")
                for p in workspace_service.registries_store.list_problems(tenant_id=tenant_id)
            ]
        if resource == "hypothesis" and action == "list":
            return [
                h.model_dump(mode="json")
                for h in workspace_service.registries_store.list_hypotheses(tenant_id=tenant_id)
            ]
        if resource == "experiment" and action == "list":
            return [
                e.model_dump(mode="json")
                for e in workspace_service.experiment_store.list_experiments(tenant_id=tenant_id)
            ]
        if resource == "workspace" and action == "investigations":
            return workspace_service.get_investigation_view(tenant_id=tenant_id)
        if resource == "workspace" and action == "review":
            return workspace_service.get_review_view(tenant_id=tenant_id)

    query = f"?tenant_id={tenant_id}" if tenant_id else ""
    path_map = {
        ("source", "list"): "/api/v1/sources",
        ("evidence", "list"): f"/api/v1/evidence/claims{query}",
        ("problem", "list"): f"/api/v1/registries/problems{query}",
        ("hypothesis", "list"): f"/api/v1/registries/hypotheses{query}",
        ("experiment", "list"): f"/api/v1/experiments{query}",
        ("workspace", "investigations"): f"/api/v1/workspace/investigations{query}",
        ("workspace", "review"): f"/api/v1/workspace/review{query}",
    }
    path = path_map[(resource, action)]
    return api_request_fn("GET", path, None)


def handle_discovery_command(
    args: argparse.Namespace,
    api_request_fn: Callable[[str, str, dict[str, Any] | None], Any],
    workspace_service: WorkspaceService | None = None,
) -> int:
    """Run discovery command and print JSON output."""
    result = execute_discovery_command(args, api_request_fn, workspace_service=workspace_service)
    print(json.dumps(result, indent=2, default=str))
    return 0
