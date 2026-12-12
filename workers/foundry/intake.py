"""Structured Requirements Intake: convert natural-language requests into versioned specs."""

from __future__ import annotations

import re
from typing import Any

_DOMAIN_ENTITIES = {
    "inventory": ("Item", "StockMovement", "Warehouse"),
    "order": ("Order", "OrderLine"),
    "donation": ("Donor", "Donation"),
    "user": ("User", "Role"),
    "report": ("Report",),
    "notification": ("Notification",),
    "forecast": ("Forecast",),
    "workspace": ("Workspace",),
    "research": ("ResearchItem", "Brief"),
    "agent": ("AgentRun",),
    "billing": ("Subscription",),
    "stripe": ("Subscription",),
    "search": ("SearchQuery",),
    "email": ("EmailAlert",),
}


def parse_requirements(project_name: str, prompt: str) -> dict[str, Any]:
    """Deterministically extract actors, entities, endpoints, and acceptance criteria."""
    lower = prompt.lower()
    entities: list[str] = []
    for keyword, names in _DOMAIN_ENTITIES.items():
        if keyword in lower:
            entities.extend(names)
    if not entities:
        entities = ["Record"]

    actors = ["admin", "operator"]
    if "tenant" in lower or "multi-tenant" in lower:
        actors.append("tenant_member")

    endpoints = [{"method": "GET", "path": "/health", "purpose": "Liveness probe"}]
    for ent in entities:
        slug = re.sub(r"(?<!^)(?=[A-Z])", "-", ent).lower() + "s"
        endpoints.append({"method": "GET", "path": f"/api/v1/{slug}", "purpose": f"List {ent}s"})
        endpoints.append({"method": "POST", "path": f"/api/v1/{slug}", "purpose": f"Create {ent}"})

    constraints = ["https_only", "non_root_container", "automated_tests_required"]
    if "permission" in lower or "rbac" in lower or "auth" in lower:
        constraints.append("rbac_enforced")

    return {
        "schema_version": "1.0",
        "project_name": project_name,
        "raw_prompt": prompt,
        "actors": actors,
        "entities": list(dict.fromkeys(entities)),
        "endpoints": endpoints,
        "constraints": constraints,
        "acceptance_criteria": [
            "GET /health returns 200 OK",
            "All entity CRUD endpoints pass automated pytest suite",
            "SecurityGate reports 0 CRITICAL/HIGH findings",
        ],
    }
