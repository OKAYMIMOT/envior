"""PR 11.4 — Component quality verification.

Assesses tests, security, maintainability, documentation, runtime evidence,
and maturity for extracted components. Enforces that unverified components
cannot be labelled production-ready.
"""

from __future__ import annotations

from typing import Any

MATURITY_LEVELS: tuple[str, ...] = ("L0", "L1", "L2", "L3", "L4", "L5")
PRODUCTION_READY_MIN_MATURITY: str = "L3"


def _maturity_rank(level: str) -> int:
    normalized = str(level or "L0").upper().strip()
    if normalized in MATURITY_LEVELS:
        return MATURITY_LEVELS.index(normalized)
    return 0


def _assess_tests(ev: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
    has_tests = bool(ev.get("has_tests", False))
    tests_passed = bool(ev.get("tests_passed", False))
    test_count = int(ev.get("test_count", 0) or 0)
    passed = has_tests and tests_passed and test_count > 0
    return passed, {
        "passed": passed,
        "has_tests": has_tests,
        "tests_passed": tests_passed,
        "test_count": test_count,
    }


def _assess_security(ev: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
    scan_passed = bool(ev.get("security_scan_passed", False))
    critical_vulns = int(ev.get("critical_vulnerabilities", 0) or 0)
    high_vulns = int(ev.get("high_vulnerabilities", 0) or 0)
    passed = scan_passed and critical_vulns == 0 and high_vulns == 0
    return passed, {
        "passed": passed,
        "security_scan_passed": scan_passed,
        "critical_vulnerabilities": critical_vulns,
        "high_vulnerabilities": high_vulns,
    }


def _assess_maintainability(ev: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
    lint_clean = bool(ev.get("lint_clean", False))
    complexity_ok = bool(ev.get("complexity_ok", True))
    passed = lint_clean and complexity_ok
    return passed, {
        "passed": passed,
        "lint_clean": lint_clean,
        "complexity_ok": complexity_ok,
    }


def _assess_documentation(ev: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
    has_docs = bool(ev.get("has_docs", False) or ev.get("has_readme", False))
    has_contract = bool(ev.get("has_contract", False))
    passed = has_docs
    return passed, {
        "passed": passed,
        "has_docs": has_docs,
        "has_contract": has_contract,
    }


def _assess_runtime_evidence(ev: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
    has_runtime = bool(ev.get("has_runtime_evidence", False))
    sandbox_verified = bool(ev.get("sandbox_verified", False))
    passed = has_runtime and sandbox_verified
    return passed, {
        "passed": passed,
        "has_runtime_evidence": has_runtime,
        "sandbox_verified": sandbox_verified,
    }


def verify_component_quality(
    component: dict[str, Any],
    evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assess component quality across all PR 11.4 dimensions.

    Unverified components are strictly blocked from being labelled
    ``production-ready``.
    """
    ev = evidence if evidence is not None else dict(component.get("evidence") or {})
    name = str(component.get("name", "unknown"))

    tests_ok, tests_detail = _assess_tests(ev)
    security_ok, security_detail = _assess_security(ev)
    maint_ok, maint_detail = _assess_maintainability(ev)
    docs_ok, docs_detail = _assess_documentation(ev)
    runtime_ok, runtime_detail = _assess_runtime_evidence(ev)

    maturity = str(ev.get("maturity") or component.get("maturity") or "L0").upper().strip()
    if maturity not in MATURITY_LEVELS:
        maturity = "L0"
    maturity_ok = _maturity_rank(maturity) >= _maturity_rank(PRODUCTION_READY_MIN_MATURITY)

    blocking_reasons: list[str] = []
    if not tests_ok:
        blocking_reasons.append("tests_unverified")
    if not security_ok:
        blocking_reasons.append("security_unverified")
    if not maint_ok:
        blocking_reasons.append("maintainability_unverified")
    if not docs_ok:
        blocking_reasons.append("documentation_unverified")
    if not runtime_ok:
        blocking_reasons.append("runtime_evidence_unverified")
    if not maturity_ok:
        blocking_reasons.append(f"maturity_below_{PRODUCTION_READY_MIN_MATURITY}")

    verified = len(blocking_reasons) == 0
    production_ready = verified
    label = "production-ready" if production_ready else "unverified"

    return {
        "name": name,
        "verified": verified,
        "production_ready": production_ready,
        "label": label,
        "maturity": maturity,
        "blocking_reasons": blocking_reasons,
        "assessments": {
            "tests": tests_detail,
            "security": security_detail,
            "maintainability": maint_detail,
            "documentation": docs_detail,
            "runtime_evidence": runtime_detail,
            "maturity": {
                "level": maturity,
                "passed": maturity_ok,
                "min_required": PRODUCTION_READY_MIN_MATURITY,
            },
        },
    }


def is_production_ready(verification_result: dict[str, Any]) -> bool:
    """Return True only when the component is verified and production-ready."""
    return bool(
        verification_result.get("verified", False)
        and verification_result.get("production_ready", False)
        and verification_result.get("label") == "production-ready"
    )


def verify_components(
    components: list[dict[str, Any]],
    evidence_by_name: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Verify quality for a list of extracted components."""
    ev_map = evidence_by_name or {}
    results: list[dict[str, Any]] = []
    for comp in components:
        name = str(comp.get("name", "unknown"))
        results.append(verify_component_quality(comp, evidence=ev_map.get(name)))
    return results
