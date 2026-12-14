"""PR 11.7: Gap-driven repository discovery.

Recommends repositories or components that fill identified capability gaps,
including licence, maintenance, security, compatibility, and provenance checks.
"""

from __future__ import annotations

from typing import Any

from workers.intelligence.compatibility_analysis import analyze_compatibility

DEFAULT_ALLOWED_LICENSES = frozenset(
    {"mit", "apache-2.0", "bsd-2-clause", "bsd-3-clause", "isc", "mpl-2.0"}
)


def _check_licence(candidate: dict[str, Any], allowed_licenses: frozenset[str]) -> dict[str, Any]:
    raw_licence = str(candidate.get("licence") or candidate.get("license") or "").strip().lower()
    if not raw_licence:
        return {"passed": False, "status": "unknown", "detail": "missing licence metadata"}
    if raw_licence in allowed_licenses:
        return {"passed": True, "status": "approved", "detail": f"approved licence '{raw_licence}'"}
    return {"passed": False, "status": "rejected", "detail": f"disallowed licence '{raw_licence}'"}


def _check_maintenance(candidate: dict[str, Any]) -> dict[str, Any]:
    if candidate.get("archived") is True:
        return {"passed": False, "status": "archived", "detail": "repository is archived"}
    status = str(candidate.get("maintenance_status", "")).strip().lower()
    last_commit_days = candidate.get("last_commit_days")
    if last_commit_days is not None:
        if int(last_commit_days) <= 365:
            return {
                "passed": True,
                "status": "active",
                "detail": f"last commit {last_commit_days}d ago",
            }
        return {
            "passed": False,
            "status": "stale",
            "detail": f"last commit {last_commit_days}d ago (>365d)",
        }
    if status in {"active", "maintained"}:
        return {"passed": True, "status": status, "detail": f"maintenance status '{status}'"}
    if status:
        return {"passed": False, "status": status, "detail": f"maintenance status '{status}'"}
    return {"passed": False, "status": "unknown", "detail": "missing maintenance metadata"}


def _check_security(candidate: dict[str, Any]) -> dict[str, Any]:
    vulns = candidate.get("known_vulnerabilities")
    sec_status = str(candidate.get("security_status", "")).strip().lower()
    if sec_status in {"vulnerable", "critical", "failed"}:
        return {"passed": False, "status": sec_status, "detail": f"security status '{sec_status}'"}
    if vulns is not None:
        if int(vulns) == 0:
            return {"passed": True, "status": "clean", "detail": "0 known vulnerabilities"}
        return {"passed": False, "status": "vulnerable", "detail": f"{vulns} known vulnerabilities"}
    if sec_status in {"clean", "passed", "verified"}:
        return {"passed": True, "status": sec_status, "detail": f"security status '{sec_status}'"}
    return {"passed": False, "status": "unknown", "detail": "missing security metadata"}


def _check_provenance(candidate: dict[str, Any]) -> dict[str, Any]:
    source_url = str(candidate.get("source_url") or candidate.get("repo_url") or "").strip()
    commit_or_ver = str(candidate.get("commit_sha") or candidate.get("version") or "").strip()
    if source_url and commit_or_ver:
        return {
            "passed": True,
            "status": "verified",
            "detail": f"source={source_url} ref={commit_or_ver}",
        }
    missing = []
    if not source_url:
        missing.append("source_url")
    if not commit_or_ver:
        missing.append("commit_sha/version")
    return {
        "passed": False,
        "status": "incomplete",
        "detail": f"missing provenance: {', '.join(missing)}",
    }


def evaluate_candidate_checks(
    candidate: dict[str, Any],
    *,
    target_stack: dict[str, Any] | None = None,
    allowed_licenses: frozenset[str] | set[str] | None = None,
) -> dict[str, Any]:
    """Run licence, maintenance, security, compatibility, and provenance checks."""
    licenses = (
        frozenset(allowed_licenses) if allowed_licenses is not None else DEFAULT_ALLOWED_LICENSES
    )
    compat = analyze_compatibility(target_stack=target_stack or {}, capability=candidate)
    compat_passed = compat.get("outcome") in {"compatible", "compatible_with_adaptation"}

    checks = {
        "licence": _check_licence(candidate, licenses),
        "maintenance": _check_maintenance(candidate),
        "security": _check_security(candidate),
        "compatibility": {
            "passed": compat_passed,
            "status": compat.get("outcome", "unknown"),
            "integration_fit": compat.get("integration_fit", "unknown"),
            "detail": f"outcome={compat.get('outcome')}",
        },
        "provenance": _check_provenance(candidate),
    }
    passed_count = sum(1 for c in checks.values() if c["passed"])
    return {
        "checks": checks,
        "passed_count": passed_count,
        "all_checks_passed": passed_count == len(checks),
    }


def _matches_gap(gap: dict[str, Any], candidate: dict[str, Any]) -> bool:
    gap_cap = str(gap.get("capability", "")).strip().lower()
    cand_caps = {str(c).strip().lower() for c in candidate.get("capabilities", [])}
    if gap_cap and gap_cap in cand_caps:
        return True
    gap_tags = {str(t).strip().lower() for t in gap.get("tags", [])}
    cand_tags = {str(t).strip().lower() for t in candidate.get("tags", [])}
    return bool(gap_tags & cand_tags)


def discover_for_gaps(
    *,
    gaps: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
    target_stack: dict[str, Any] | None = None,
    allowed_licenses: frozenset[str] | set[str] | None = None,
) -> dict[str, Any]:
    """Recommend repositories or components that fill identified capability gaps."""
    gap_recommendations: list[dict[str, Any]] = []
    unfilled_gaps: list[str] = []

    for gap in gaps:
        gap_id = str(gap.get("id") or gap.get("capability") or "unknown-gap")
        matched: list[dict[str, Any]] = []
        for cand in candidates:
            if not _matches_gap(gap, cand):
                continue
            eval_result = evaluate_candidate_checks(
                cand,
                target_stack=target_stack,
                allowed_licenses=allowed_licenses,
            )
            matched.append(
                {
                    "name": cand.get("name", "unknown"),
                    "repo_url": cand.get("repo_url") or cand.get("source_url"),
                    "all_checks_passed": eval_result["all_checks_passed"],
                    "passed_count": eval_result["passed_count"],
                    "checks": eval_result["checks"],
                }
            )
        matched.sort(
            key=lambda item: (item["all_checks_passed"], item["passed_count"]), reverse=True
        )
        if not matched:
            unfilled_gaps.append(gap_id)
        gap_recommendations.append(
            {
                "gap_id": gap_id,
                "capability": gap.get("capability"),
                "recommendations": matched,
            }
        )

    return {
        "gaps_evaluated": len(gaps),
        "unfilled_gaps": unfilled_gaps,
        "results": gap_recommendations,
    }
