"""Phase 5: Deterministic Compatibility Engine (explicit outcomes, never a raw boolean)."""

from __future__ import annotations

from typing import Any

from workers.intelligence.capability_catalog import RESTRICTED_LICENSES


def evaluate_compatibility(
    *,
    target_stack: dict[str, str],
    capability: dict[str, Any],
) -> dict[str, Any]:
    """Evaluate compatibility between a target application stack and a candidate capability."""
    reasons: list[str] = []
    adapters: list[str] = []

    if capability.get("quarantined"):
        return {
            "outcome": "blocked",
            "reasons": ["Candidate capability is quarantined."],
            "adapters_required": [],
        }

    raw_source = capability.get("source")
    source: dict[str, Any] = raw_source if isinstance(raw_source, dict) else {}
    raw_contract = capability.get("contract")
    contract: dict[str, Any] = raw_contract if isinstance(raw_contract, dict) else {}

    license_name = (
        str(capability.get("license") or source.get("license") or "unknown").strip().lower()
    )
    if license_name in RESTRICTED_LICENSES:
        return {
            "outcome": "blocked",
            "reasons": [f"License '{license_name}' is blocked or requires legal review."],
            "adapters_required": [],
        }

    if int(capability.get("critical_findings", 0)) > 0:
        return {
            "outcome": "blocked",
            "reasons": ["Unresolved critical security findings."],
            "adapters_required": [],
        }

    target_lang = (target_stack.get("language") or target_stack.get("backend") or "").lower()
    raw_langs = capability.get("languages") or contract.get("supported_stacks") or []
    cap_langs = [str(x).lower() for x in raw_langs]
    if not target_lang or not cap_langs:
        return {
            "outcome": "insufficient_evidence",
            "reasons": ["Missing language metadata on target stack or capability."],
            "adapters_required": [],
        }

    if target_lang not in cap_langs:
        return {
            "outcome": "incompatible",
            "reasons": [f"Target '{target_lang}' not in capability languages {cap_langs}."],
            "adapters_required": [],
        }

    target_db = target_stack.get("database", "").lower()
    cap_db = str(capability.get("database", "")).lower()
    if target_db and cap_db and target_db != cap_db:
        reasons.append(f"Database mismatch: target={target_db}, capability={cap_db}.")
        adapters.append(f"db-adapter:{cap_db}-to-{target_db}")

    target_auth = target_stack.get("auth", "").lower()
    cap_auth = str(capability.get("auth", "")).lower()
    if target_auth and cap_auth and target_auth != cap_auth:
        reasons.append(f"Auth mismatch: target={target_auth}, capability={cap_auth}.")
        adapters.append(f"auth-adapter:{cap_auth}-to-{target_auth}")

    if adapters:
        return {"outcome": "adapter_required", "reasons": reasons, "adapters_required": adapters}

    maturity = str(capability.get("maturity", "L0"))
    if maturity not in {"L3", "L4", "L5"}:
        return {
            "outcome": "unverified",
            "reasons": [f"Capability maturity is {maturity}; L3+ evidence required for verified."],
            "adapters_required": [],
        }

    return {
        "outcome": "verified",
        "reasons": ["Runtime, license, security, and L3+ maturity checks passed."],
        "adapters_required": [],
    }
