"""Tests for PR 11.4 — Component quality verification."""

from __future__ import annotations

from workers.intelligence.component_quality_verification import (
    is_production_ready,
    verify_component_quality,
    verify_components,
)


def _full_evidence() -> dict:
    return {
        "has_tests": True,
        "tests_passed": True,
        "test_count": 12,
        "security_scan_passed": True,
        "critical_vulnerabilities": 0,
        "high_vulnerabilities": 0,
        "lint_clean": True,
        "complexity_ok": True,
        "has_docs": True,
        "has_contract": True,
        "has_runtime_evidence": True,
        "sandbox_verified": True,
        "maturity": "L3",
    }


def test_verified_component_is_production_ready() -> None:
    comp = {"name": "instructor-data-models", "category": "schema"}
    result = verify_component_quality(comp, evidence=_full_evidence())

    assert result["name"] == "instructor-data-models"
    assert result["verified"] is True
    assert result["production_ready"] is True
    assert result["label"] == "production-ready"
    assert result["blocking_reasons"] == []
    assert is_production_ready(result) is True
    assert set(result["assessments"].keys()) == {
        "tests",
        "security",
        "maintainability",
        "documentation",
        "runtime_evidence",
        "maturity",
    }


def test_unverified_component_cannot_be_production_ready() -> None:
    comp = {
        "name": "unverified-widget",
        "production_ready": True,
        "label": "production-ready",
    }
    result = verify_component_quality(comp, evidence={})

    assert result["verified"] is False
    assert result["production_ready"] is False
    assert result["label"] == "unverified"
    assert is_production_ready(result) is False
    assert "tests_unverified" in result["blocking_reasons"]
    assert "security_unverified" in result["blocking_reasons"]
    assert "maintainability_unverified" in result["blocking_reasons"]
    assert "documentation_unverified" in result["blocking_reasons"]
    assert "runtime_evidence_unverified" in result["blocking_reasons"]
    assert "maturity_below_L3" in result["blocking_reasons"]


def test_security_or_maturity_failure_blocks_production_ready() -> None:
    ev_vuln = _full_evidence()
    ev_vuln["critical_vulnerabilities"] = 1
    res_vuln = verify_component_quality({"name": "svc-a"}, evidence=ev_vuln)
    assert res_vuln["production_ready"] is False
    assert "security_unverified" in res_vuln["blocking_reasons"]

    ev_low_mat = _full_evidence()
    ev_low_mat["maturity"] = "L2"
    res_mat = verify_component_quality({"name": "svc-b"}, evidence=ev_low_mat)
    assert res_mat["production_ready"] is False
    assert "maturity_below_L3" in res_mat["blocking_reasons"]


def test_verify_components_batch() -> None:
    components = [
        {"name": "comp-ok"},
        {"name": "comp-missing-docs"},
    ]
    ev_missing_docs = _full_evidence()
    ev_missing_docs["has_docs"] = False

    results = verify_components(
        components,
        evidence_by_name={
            "comp-ok": _full_evidence(),
            "comp-missing-docs": ev_missing_docs,
        },
    )

    assert len(results) == 2
    assert results[0]["production_ready"] is True
    assert results[1]["production_ready"] is False
    assert "documentation_unverified" in results[1]["blocking_reasons"]
