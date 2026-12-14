"""PR 11: Independent 14-Gate Product Verifier tests."""

from __future__ import annotations

from workers.testing.independent_product_verifier import (
    REQUIRED_VERIFICATION_GATES,
    GateEvidence,
    IndependentProductVerifier,
)


def test_verifier_rejects_partial_preview_only_product() -> None:
    verifier = IndependentProductVerifier()
    report = verifier.verify(
        project_slug="half-baked-app",
        acceptance_criteria=["Alerts fire under 60s", "Auth blocks cross-tenant"],
        verified_criteria={"Alerts fire under 60s"},
        gate_evidence={
            "deployment_and_runtime_health": GateEvidence(passed=True, evidence_summary="HTTP 200")
        },
    )
    assert report.approved is False
    assert len(report.missing_gates) == 13
    assert report.unmet_acceptance_criteria == ["Auth blocks cross-tenant"]


def test_verifier_approves_only_when_all_14_gates_and_criteria_pass() -> None:
    verifier = IndependentProductVerifier()
    evidence = {
        g: GateEvidence(passed=True, evidence_summary=f"{g} verified")
        for g in REQUIRED_VERIFICATION_GATES
    }
    criteria = ["Alerts fire under 60s", "Auth blocks cross-tenant"]
    report = verifier.verify(
        project_slug="verified-app",
        acceptance_criteria=criteria,
        verified_criteria=set(criteria),
        gate_evidence=evidence,
    )
    assert report.approved is True
    assert len(report.passed_gates) == 14
    assert not report.failed_gates
    assert not report.missing_gates
