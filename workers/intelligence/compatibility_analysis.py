"""PR 11.5: Evidence-backed Compatibility Analysis for language, runtime, framework, API, and data dependencies."""

from __future__ import annotations

from typing import Any

from workers.intelligence.compatibility_v2 import evaluate_compatibility_v2


def analyze_compatibility(
    *,
    target_stack: dict[str, Any],
    capability: dict[str, Any],
) -> dict[str, Any]:
    """Evaluate language/runtime/framework/API/data dependencies and integration fit.

    Reuses `evaluate_compatibility_v2` for core 15-dimension checks and adds
    explicit framework evaluation, integration fit classification, and
    structured unresolved risks.
    """
    base = evaluate_compatibility_v2(target_stack=target_stack, capability=capability)
    evidence: dict[str, dict[str, Any]] = dict(base.get("evidence", {}))
    incompatibilities: list[str] = list(base.get("incompatibilities", []))
    adaptations: list[str] = list(base.get("adaptations_required", []))
    unknowns: list[str] = list(base.get("unknowns", []))

    # Evaluate framework compatibility
    target_fw = str(target_stack.get("framework", "")).strip().lower()
    cap_fw = str(capability.get("framework", "")).strip().lower()
    if not target_fw or not cap_fw:
        unknowns.append("framework")
        evidence["framework"] = {"status": "unknown", "detail": "missing framework metadata"}
    elif target_fw == cap_fw:
        evidence["framework"] = {"status": "compatible", "detail": f"matched '{target_fw}'"}
    else:
        adaptations.append(f"framework-adapter:{cap_fw}-to-{target_fw}")
        evidence["framework"] = {
            "status": "adaptation",
            "detail": f"{cap_fw} -> {target_fw}",
        }

    # Build structured unresolved risks from incompatibilities, unknowns, and adaptations
    unresolved_risks: list[dict[str, str]] = []
    for item in incompatibilities:
        unresolved_risks.append({"severity": "high", "category": "incompatibility", "detail": item})
    for item in adaptations:
        unresolved_risks.append(
            {"severity": "medium", "category": "adaptation_required", "detail": item}
        )
    for item in unknowns:
        unresolved_risks.append(
            {
                "severity": "low",
                "category": "missing_evidence",
                "detail": f"Missing evidence for '{item}'",
            }
        )

    # Determine outcome and integration fit
    if incompatibilities:
        outcome = "incompatible"
        integration_fit = "poor"
    elif adaptations:
        outcome = "compatible_with_adaptation"
        integration_fit = "moderate"
    elif unknowns:
        outcome = "unknown"
        integration_fit = "unknown"
    else:
        outcome = "compatible"
        integration_fit = "strong"

    return {
        "outcome": outcome,
        "integration_fit": integration_fit,
        "evidence": evidence,
        "adaptations_required": adaptations,
        "unresolved_risks": unresolved_risks,
        "summary": (
            f"Outcome={outcome}, fit={integration_fit}; "
            f"{len(incompatibilities)} incompatibilities, "
            f"{len(adaptations)} adaptations, {len(unknowns)} unknowns."
        ),
    }
