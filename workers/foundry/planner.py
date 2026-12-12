"""Phase 7-8: Reuse-first Project Planner and machine-readable Composition Manifest."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from workers.foundry.assembler import validate_project_name
from workers.intelligence.compatibility import evaluate_compatibility

_OUTCOME_TO_MODE = {
    "verified": "reuse_unchanged",
    "adapter_required": "adapter",
    "unverified": "fork",
    "incompatible": "reject",
    "blocked": "reject",
    "insufficient_evidence": "reject",
}


def build_composition_manifest(
    *,
    project_name: str,
    requirements: str,
    target_stack: dict[str, str],
    candidates: list[dict[str, Any]],
) -> dict[str, Any]:
    """Evaluate candidates and emit an auditable, reuse-first Composition Manifest v1.0."""
    project_name = validate_project_name(project_name)
    decisions: list[dict[str, Any]] = []
    selected: list[dict[str, Any]] = []
    adapters: list[str] = []
    limitations: list[str] = []

    for cap in candidates:
        source = cap.get("source") if isinstance(cap.get("source"), dict) else {}
        compat = evaluate_compatibility(target_stack=target_stack, capability=cap)
        mode = _OUTCOME_TO_MODE[compat["outcome"]]
        entry = {
            "capability_name": cap.get("name", "unnamed"),
            "source_commit": cap.get("source_commit") or source.get("commit") or "",
            "license": cap.get("license") or source.get("license") or "unknown",
            "maturity": cap.get("maturity", "L0"),
            "compatibility_outcome": compat["outcome"],
            "reuse_mode": mode,
            "reasons": compat["reasons"],
            "adapters_required": compat["adapters_required"],
        }
        decisions.append(entry)
        if mode != "reject":
            selected.append(entry)
            adapters.extend(compat["adapters_required"])
            if mode == "fork":
                limitations.append(
                    f"Capability '{entry['capability_name']}' is unverified; requires L3 tests."
                )

    return {
        "schema_version": "1.0",
        "generated_at": datetime.now(UTC).isoformat(),
        "project_name": project_name,
        "requirements": requirements,
        "target_stack": target_stack,
        "selected_capabilities": selected,
        "reuse_decisions": decisions,
        "required_adapters": sorted(set(adapters)),
        "evidence_gate": {
            "human_approval_required": True,
            "all_selected_verified": all(d["reuse_mode"] == "reuse_unchanged" for d in selected),
        },
        "limitations": limitations,
    }
