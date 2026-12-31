"""Phase 2 PR N: Deterministic, explainable capability discovery & search."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> set[str]:
    return {t for t in _TOKEN_RE.findall(text.lower()) if len(t) >= 2}


def search_capabilities(
    capabilities: list[dict[str, Any]],
    *,
    query: str = "",
    language: str | None = None,
    framework: str | None = None,
    capability_type: str | None = None,
    interface: str | None = None,
    dependency: str | None = None,
    workflow: str | None = None,
    license_id: str | None = None,
    runtime: str | None = None,
    permission: str | None = None,
    maturity: str | None = None,
    completeness: str | None = None,
    adapter: str | None = None,
    exclude_conflicts_with: str | None = None,
    has_immutable_commit: bool | None = None,
    model_ranker: Callable[[str, list[dict[str, Any]]], dict[str, float]] | None = None,
) -> dict[str, Any]:
    """Deterministically filter, rank, and explain capability candidates with source evidence."""
    q_tokens = _tokens(query)
    selected: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []

    for cap in capabilities:
        name = str(cap.get("name", "unnamed"))
        reasons_reject: list[str] = []
        reasons_match: list[str] = []
        score = 0.0

        contract = cap.get("contract") if isinstance(cap.get("contract"), dict) else {}
        rc = (
            contract.get("runtime_constraints")
            if isinstance(contract.get("runtime_constraints"), dict)
            else {}
        )
        tp = (
            contract.get("trust_profile") if isinstance(contract.get("trust_profile"), dict) else {}
        )
        prov = contract.get("provenance") if isinstance(contract.get("provenance"), dict) else {}
        ver = contract.get("verification") if isinstance(contract.get("verification"), dict) else {}
        ad = contract.get("adaptation") if isinstance(contract.get("adaptation"), dict) else {}

        langs = {str(x).lower() for x in (cap.get("languages") or rc.get("languages") or [])}
        frameworks = {str(x).lower() for x in (cap.get("frameworks") or rc.get("frameworks") or [])}
        level = str(cap.get("level", "")).lower()
        raw_deps = cap.get("dependency_closure") or contract.get("dependencies") or []
        deps = {str(x.get("name") if isinstance(x, dict) else x).lower() for x in raw_deps if x}
        workflows = {str(x).lower() for x in cap.get("workflows", [])}
        cap_license = str(cap.get("license") or prov.get("license") or "unknown")
        interfaces_text = " ".join(str(i) for i in cap.get("interfaces", [])).lower()
        cap_runtime = str(cap.get("runtime") or rc.get("runtime") or "").lower()
        cap_permissions = {
            str(x).lower() for x in (cap.get("permissions") or tp.get("permissions") or [])
        }
        cap_maturity = str(cap.get("maturity") or ver.get("maturity") or "").upper()
        cap_completeness = str(
            cap.get("completeness_status") or contract.get("completeness_status") or "incomplete"
        ).lower()
        cap_adapters = {
            str(x).lower()
            for x in (cap.get("required_adapters") or ad.get("required_adapters") or [])
        }
        cap_conflicts = {
            str(x).lower() for x in (cap.get("conflicts") or contract.get("conflicts") or [])
        }
        cap_commit = str(
            prov.get("source_commit")
            or (cap.get("provenance") or {}).get("source_commit", "")
            or cap.get("source_commit", "")
        ).strip()

        if language and language.lower() not in langs:
            reasons_reject.append(f"language mismatch: requires '{language}'")
        elif language:
            score += 3.0
            reasons_match.append(f"matches language '{language}'")

        if framework and framework.lower() not in frameworks:
            reasons_reject.append(f"framework mismatch: requires '{framework}'")
        elif framework:
            score += 3.0
            reasons_match.append(f"matches framework '{framework}'")

        if capability_type and capability_type.lower() != level:
            reasons_reject.append(f"type mismatch: expected '{capability_type}', got '{level}'")
        elif capability_type:
            score += 2.0
            reasons_match.append(f"matches capability_type '{capability_type}'")

        if interface and interface.lower() not in interfaces_text:
            reasons_reject.append(f"interface mismatch: '{interface}' not found")
        elif interface:
            score += 3.0
            reasons_match.append(f"exposes interface matching '{interface}'")

        if dependency and dependency.lower() not in deps:
            reasons_reject.append(f"dependency mismatch: '{dependency}' not in closure")
        elif dependency:
            score += 2.0
            reasons_match.append(f"uses dependency '{dependency}'")

        if workflow and workflow.lower() not in workflows:
            reasons_reject.append(f"workflow mismatch: '{workflow}' not supported")
        elif workflow:
            score += 2.5
            reasons_match.append(f"supports workflow '{workflow}'")

        if license_id and license_id.lower() != cap_license.lower():
            reasons_reject.append(f"license mismatch: expected '{license_id}', got '{cap_license}'")
        elif license_id:
            score += 2.0
            reasons_match.append(f"matches license '{license_id}'")

        if runtime and runtime.lower() not in cap_runtime:
            reasons_reject.append(f"runtime mismatch: requires '{runtime}', got '{cap_runtime}'")
        elif runtime:
            score += 2.5
            reasons_match.append(f"matches runtime '{runtime}'")

        if permission and permission.lower() not in cap_permissions:
            reasons_reject.append(f"permission mismatch: '{permission}' not declared")
        elif permission:
            score += 2.0
            reasons_match.append(f"declares permission '{permission}'")

        if maturity and maturity.upper() != cap_maturity:
            reasons_reject.append(
                f"maturity mismatch: expected '{maturity.upper()}', got '{cap_maturity}'"
            )
        elif maturity:
            score += 2.5
            reasons_match.append(f"matches maturity '{maturity.upper()}'")

        if completeness and completeness.lower() != cap_completeness:
            reasons_reject.append(
                f"completeness mismatch: expected '{completeness.lower()}', got '{cap_completeness}'"
            )
        elif completeness:
            score += 2.0
            reasons_match.append(f"completeness '{cap_completeness}'")

        if adapter and adapter.lower() not in cap_adapters:
            reasons_reject.append(f"adapter mismatch: '{adapter}' not in required_adapters")
        elif adapter:
            score += 1.5
            reasons_match.append(f"uses adapter '{adapter}'")

        if exclude_conflicts_with and exclude_conflicts_with.lower() in cap_conflicts:
            reasons_reject.append(f"conflicts with '{exclude_conflicts_with}'")

        if has_immutable_commit is True and not cap_commit:
            reasons_reject.append("missing immutable source_commit provenance")
        elif has_immutable_commit is True and cap_commit:
            score += 1.5
            reasons_match.append(f"pinned to commit '{cap_commit[:12]}'")

        if q_tokens:
            corpus = _tokens(
                " ".join(
                    [
                        name,
                        str(cap.get("summary", "")),
                        " ".join(langs),
                        " ".join(frameworks),
                        interfaces_text,
                        " ".join(workflows),
                    ]
                )
            )
            overlap = sorted(q_tokens & corpus)
            if not overlap:
                reasons_reject.append("no lexical match for natural-language query")
            else:
                score += float(len(overlap)) * 1.5
                reasons_match.append(f"query terms matched: {', '.join(overlap)}")

        evidence = {
            "source_paths": cap.get("source_paths", []),
            "provenance": cap.get("provenance", {}),
        }

        if reasons_reject:
            rejected.append(
                {
                    "name": name,
                    "rejection_reasons": reasons_reject,
                    "source_evidence": evidence,
                }
            )
        else:
            selected.append(
                {
                    "name": name,
                    "score": round(score, 2),
                    "matched_reasons": reasons_match or ["matched default filter"],
                    "source_evidence": evidence,
                    "capability": cap,
                }
            )

    if model_ranker is not None and selected:
        boosts = model_ranker(query, [item["capability"] for item in selected])
        for item in selected:
            boost = float(boosts.get(item["name"], 0.0))
            if boost:
                item["score"] = round(item["score"] + boost, 2)
                item["matched_reasons"].append(f"model_ranker_boost: {boost:+.2f}")

    selected.sort(key=lambda x: (-x["score"], x["name"]))
    return {
        "query": query,
        "selected": selected,
        "rejected": rejected,
    }
