"""PR 12.6: Planning verification.

Checks completeness, sequencing (including cycle detection), scope,
testability, and feasibility of an engineering plan before code generation.
Infeasible or circular plans are rejected.
"""

from __future__ import annotations

from typing import Any

from workers.foundry.architecture_alternatives import L3_VERIFIED_CAPABILITIES


def _detect_cycle(steps_by_id: dict[str, dict[str, Any]]) -> list[str] | None:
    """Return a cycle path if the dependency graph has a cycle, else None."""
    state: dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=visited
    path: list[str] = []

    def dfs(node_id: str) -> list[str] | None:
        state[node_id] = 1
        path.append(node_id)
        for dep in steps_by_id[node_id].get("depends_on", []):
            if dep not in steps_by_id:
                continue
            dep_state = state.get(dep, 0)
            if dep_state == 1:
                idx = path.index(dep)
                return path[idx:] + [dep]
            if dep_state == 0:
                cycle = dfs(dep)
                if cycle:
                    return cycle
        path.pop()
        state[node_id] = 2
        return None

    for step_id in steps_by_id:
        if state.get(step_id, 0) == 0:
            cycle = dfs(step_id)
            if cycle:
                return cycle
    return None


def _topological_order(steps_by_id: dict[str, dict[str, Any]]) -> list[str]:
    """Return a valid execution order for an acyclic step graph."""
    visited: set[str] = set()
    order: list[str] = []

    def visit(node_id: str) -> None:
        if node_id in visited:
            return
        visited.add(node_id)
        for dep in steps_by_id[node_id].get("depends_on", []):
            if dep in steps_by_id:
                visit(dep)
        order.append(node_id)

    for step_id in steps_by_id:
        visit(step_id)
    return order


def verify_plan(
    plan: dict[str, Any],
    capabilities: list[dict[str, Any]] | None = None,
    max_steps: int = 50,
) -> dict[str, Any]:
    """Verify a plan for completeness, sequencing, scope, testability, and feasibility.

    Returns a verification report with ``approved`` (bool), ``status``
    (``"approved"`` or ``"rejected"``), ``checks`` (per-dimension booleans),
    ``issues`` (list of structured findings), and ``execution_order``.
    """
    cap_pool = capabilities if capabilities is not None else L3_VERIFIED_CAPABILITIES
    known_caps = {str(c["name"]) for c in cap_pool if "name" in c}

    issues: list[dict[str, str]] = []

    def add_issue(dimension: str, message: str, step_id: str | None = None) -> None:
        issue: dict[str, str] = {"dimension": dimension, "message": message}
        if step_id is not None:
            issue["step_id"] = step_id
        issues.append(issue)

    # 1. Completeness
    steps = plan.get("steps")
    if not isinstance(steps, list) or len(steps) == 0:
        add_issue("completeness", "Plan must contain at least one step.")
        steps = []

    if not plan.get("goal") and not plan.get("title"):
        add_issue("completeness", "Plan must define a 'goal' or 'title'.")

    steps_by_id: dict[str, dict[str, Any]] = {}
    for idx, step in enumerate(steps):
        if not isinstance(step, dict):
            add_issue("completeness", f"Step at index {idx} must be a dict.")
            continue
        sid = step.get("id")
        if not sid or not isinstance(sid, str):
            add_issue("completeness", f"Step at index {idx} is missing a string 'id'.")
            continue
        if sid in steps_by_id:
            add_issue("completeness", f"Duplicate step id '{sid}'.", step_id=sid)
            continue
        if not step.get("title") and not step.get("description"):
            add_issue("completeness", "Step must have a 'title' or 'description'.", step_id=sid)
        steps_by_id[sid] = step

    # 2. Sequencing (missing deps & cycle detection)
    for sid, step in steps_by_id.items():
        deps = step.get("depends_on", [])
        if not isinstance(deps, list):
            add_issue("sequencing", "'depends_on' must be a list.", step_id=sid)
            continue
        for dep in deps:
            if dep == sid:
                add_issue("sequencing", f"Step '{sid}' depends on itself.", step_id=sid)
            elif dep not in steps_by_id:
                add_issue(
                    "sequencing", f"Step '{sid}' depends on unknown step '{dep}'.", step_id=sid
                )

    cycle = _detect_cycle(steps_by_id)
    if cycle:
        add_issue("sequencing", f"Circular dependency detected: {' -> '.join(cycle)}.")

    # 3. Scope
    if not plan.get("scope"):
        add_issue("scope", "Plan must define an explicit 'scope'.")
    if len(steps) > max_steps:
        add_issue("scope", f"Plan has {len(steps)} steps, exceeding max_steps={max_steps}.")

    out_of_scope = {str(x).lower() for x in plan.get("out_of_scope", [])}
    if out_of_scope:
        for sid, step in steps_by_id.items():
            text = f"{step.get('title', '')} {step.get('description', '')}".lower()
            for forbidden in out_of_scope:
                if forbidden and forbidden in text:
                    add_issue(
                        "scope",
                        f"Step '{sid}' references out-of-scope item '{forbidden}'.",
                        step_id=sid,
                    )

    # 4. Testability
    for sid, step in steps_by_id.items():
        if not step.get("acceptance_criteria") and not step.get("tests"):
            add_issue(
                "testability",
                f"Step '{sid}' must define 'acceptance_criteria' or 'tests'.",
                step_id=sid,
            )

    # 5. Feasibility
    for sid, step in steps_by_id.items():
        for cap in step.get("capabilities", []):
            if cap not in known_caps and not step.get("allow_new_capability", False):
                add_issue(
                    "feasibility",
                    f"Step '{sid}' references unknown capability '{cap}' without 'allow_new_capability'.",
                    step_id=sid,
                )
        hours = step.get("estimated_hours")
        if hours is not None and (not isinstance(hours, (int, float)) or hours <= 0):
            add_issue(
                "feasibility", f"Step '{sid}' has invalid estimated_hours={hours}.", step_id=sid
            )

    failed_dims = {issue["dimension"] for issue in issues}
    checks = {
        "completeness": "completeness" not in failed_dims,
        "sequencing": "sequencing" not in failed_dims,
        "scope": "scope" not in failed_dims,
        "testability": "testability" not in failed_dims,
        "feasibility": "feasibility" not in failed_dims,
    }
    approved = len(issues) == 0
    execution_order = _topological_order(steps_by_id) if checks["sequencing"] else []

    return {
        "approved": approved,
        "status": "approved" if approved else "rejected",
        "checks": checks,
        "issues": issues,
        "execution_order": execution_order,
    }
