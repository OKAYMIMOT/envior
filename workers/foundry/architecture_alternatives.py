"""PR 12.2: Architecture alternatives.

Generates candidate architectures using verified software intelligence,
surfacing reuse opportunities, dependencies, risks, and trade-offs.
"""

from __future__ import annotations

from typing import Any

from workers.intelligence.compatibility_analysis import analyze_compatibility

L3_VERIFIED_CAPABILITIES: list[dict[str, Any]] = [
    {
        "name": "instructor-container-blueprint",
        "maturity": "L3",
        "verified": True,
        "kind": "container_blueprint",
        "tags": ["llm", "structured-output", "container", "deployment"],
        "dependencies": ["instructor-data-models"],
    },
    {
        "name": "instructor-data-models",
        "maturity": "L3",
        "verified": True,
        "kind": "data_models",
        "tags": ["llm", "structured-output", "validation", "pydantic", "models"],
        "dependencies": [],
    },
    {
        "name": "instructor-api-subsystem",
        "maturity": "L3",
        "verified": True,
        "kind": "api_subsystem",
        "tags": ["llm", "api", "fastapi", "structured-output"],
        "dependencies": ["instructor-data-models"],
    },
    {
        "name": "resend-python-container-blueprint",
        "maturity": "L3",
        "verified": True,
        "kind": "container_blueprint",
        "tags": ["email", "notifications", "container", "messaging"],
        "dependencies": [],
    },
    {
        "name": "openai-swarm-data-models",
        "maturity": "L3",
        "verified": True,
        "kind": "data_models",
        "tags": ["agents", "orchestration", "multi-agent", "models"],
        "dependencies": [],
    },
    {
        "name": "qdrant-client-data-models",
        "maturity": "L3",
        "verified": True,
        "kind": "data_models",
        "tags": ["vector-db", "search", "embeddings", "retrieval", "models"],
        "dependencies": [],
    },
    {
        "name": "unleash-client-python-container-blueprint",
        "maturity": "L3",
        "verified": True,
        "kind": "container_blueprint",
        "tags": ["feature-flags", "rollout", "container", "config"],
        "dependencies": [],
    },
    {
        "name": "stripe-python-api-subsystem",
        "maturity": "L3",
        "verified": True,
        "kind": "api_subsystem",
        "tags": ["billing", "payments", "subscriptions", "api"],
        "dependencies": [],
    },
]

_MATURITY_RANK = {"L0": 0, "L1": 1, "L2": 2, "L3": 3, "L4": 4, "L5": 5}


def _is_verified(cap: dict[str, Any], min_maturity: str = "L3") -> bool:
    if cap.get("verified") is False:
        return False
    maturity = str(cap.get("maturity", "L0")).upper()
    return _MATURITY_RANK.get(maturity, 0) >= _MATURITY_RANK.get(min_maturity.upper(), 3)


def _match_capabilities(
    requirements: list[str],
    capabilities: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Match normalized requirement keywords against verified capabilities."""
    req_tokens = [r.strip().lower() for r in requirements if r and r.strip()]
    matched: list[dict[str, Any]] = []
    covered_reqs: set[str] = set()

    for cap in capabilities:
        name = str(cap.get("name", "")).lower()
        tags = [str(t).lower() for t in cap.get("tags", [])]
        haystack = f"{name} {' '.join(tags)}"
        hits = [
            req
            for req in req_tokens
            if any(tok in haystack for tok in req.replace("-", " ").split())
        ]
        if hits:
            matched.append(
                {
                    "name": cap["name"],
                    "maturity": cap.get("maturity", "L3"),
                    "kind": cap.get("kind", "component"),
                    "matched_requirements": hits,
                    "dependencies": list(cap.get("dependencies", [])),
                }
            )
            covered_reqs.update(hits)

    uncovered = [req for req in req_tokens if req not in covered_reqs]
    return matched, uncovered


def _collect_dependencies(
    matched: list[dict[str, Any]],
) -> dict[str, Any]:
    """Collect transitive dependencies and run compatibility analysis."""
    deps: list[str] = []
    for item in matched:
        for dep in item.get("dependencies", []):
            if dep not in deps:
                deps.append(dep)

    compatibility_checks = [
        {
            "capability": item["name"],
            "result": analyze_compatibility(
                target_stack={"language": "python"},
                capability={
                    **item,
                    "dependencies": {d: "*" for d in item.get("dependencies", [])},
                },
            ),
        }
        for item in matched
    ]
    return {
        "component_dependencies": deps,
        "compatibility_checks": compatibility_checks,
    }


def _build_alternative(
    *,
    alt_id: str,
    name: str,
    style: str,
    summary: str,
    reused: list[dict[str, Any]],
    custom_components: list[str],
    total_requirements: int,
    risks: list[str],
    trade_offs: dict[str, Any],
    assumptions: list[str],
) -> dict[str, Any]:
    reuse_ratio = round(
        len(reused) / max(1, len(reused) + len(custom_components)),
        2,
    )
    return {
        "id": alt_id,
        "name": name,
        "style": style,
        "summary": summary,
        "reuse_opportunities": reused,
        "custom_components": custom_components,
        "dependencies": _collect_dependencies(reused),
        "risks": risks,
        "trade_offs": {
            **trade_offs,
            "reuse_ratio": reuse_ratio,
            "requirements_count": total_requirements,
        },
        "assumptions": assumptions,
    }


def generate_architecture_alternatives(
    requirements: list[str],
    verified_capabilities: list[dict[str, Any]] | None = None,
    min_maturity: str = "L3",
) -> dict[str, Any]:
    """Generate candidate architectures from verified software intelligence.

    Returns a dictionary containing:
    - ``alternatives``: list of candidate architectures with reuse opportunities,
      dependencies, risks, trade-offs, and assumptions.
    - ``verified_pool_size``: number of verified capabilities considered.
    """
    pool = verified_capabilities if verified_capabilities is not None else L3_VERIFIED_CAPABILITIES
    verified_pool = [cap for cap in pool if _is_verified(cap, min_maturity=min_maturity)]

    matched, uncovered = _match_capabilities(requirements, verified_pool)
    total_reqs = len([r for r in requirements if r and r.strip()])

    # Alternative 1: Reuse-first modular architecture
    modular_risks = [
        "Inter-service integration and contract alignment across reused modules",
    ]
    if uncovered:
        modular_risks.append(
            f"Custom build required for uncovered requirements: {', '.join(uncovered)}"
        )

    alt_modular = _build_alternative(
        alt_id="alt-modular-reuse",
        name="Modular Reuse-First Architecture",
        style="modular_reuse",
        summary="Maximizes reuse of L3-verified ENVIOR subsystems and data models with thin custom glue.",
        reused=matched,
        custom_components=uncovered,
        total_requirements=total_reqs,
        risks=modular_risks,
        trade_offs={
            "cost": "low",
            "complexity": "medium",
            "operational_overhead": "medium",
            "time_to_deliver": "fast",
        },
        assumptions=[
            f"Only capabilities at maturity >= {min_maturity} are eligible for direct reuse.",
            "Reused subsystems communicate over documented API/data-model contracts.",
        ],
    )

    # Alternative 2: Monolith-first minimal footprint (reuses data models, avoids extra containers)
    model_only_reused = [c for c in matched if c.get("kind") == "data_models"]
    monolith_custom = list(uncovered) + [
        f"in-process:{c['name']}" for c in matched if c.get("kind") != "data_models"
    ]
    alt_monolith = _build_alternative(
        alt_id="alt-monolith-minimal",
        name="Monolith-First Minimal Footprint",
        style="monolith_first",
        summary="Consolidates runtime into a single deployable unit while reusing verified data models.",
        reused=model_only_reused,
        custom_components=monolith_custom,
        total_requirements=total_reqs,
        risks=[
            "Lower initial reuse of pre-built container/API subsystems",
            "Tighter coupling may require refactoring if independent scaling is needed later",
        ],
        trade_offs={
            "cost": "low",
            "complexity": "low",
            "operational_overhead": "low",
            "time_to_deliver": "medium",
        },
        assumptions=[
            "Single-process deployment meets initial throughput and isolation needs.",
        ],
    )

    # Alternative 3: Containerized service-oriented architecture
    container_and_api = [
        c
        for c in matched
        if c.get("kind") in {"container_blueprint", "api_subsystem", "data_models"}
    ]
    alt_service = _build_alternative(
        alt_id="alt-service-oriented",
        name="Containerized Service-Oriented Architecture",
        style="service_oriented",
        summary="Deploys verified container blueprints and API subsystems as independently scalable services.",
        reused=container_and_api,
        custom_components=uncovered,
        total_requirements=total_reqs,
        risks=[
            "Higher operational overhead for container orchestration and observability",
            "Network latency and distributed failure modes between services",
        ],
        trade_offs={
            "cost": "medium",
            "complexity": "high",
            "operational_overhead": "high",
            "time_to_deliver": "medium",
        },
        assumptions=[
            "Container orchestration runtime is available in the target environment.",
        ],
    )

    return {
        "verified_pool_size": len(verified_pool),
        "alternatives": [alt_modular, alt_monolith, alt_service],
    }
