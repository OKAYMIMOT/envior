"""Independent 14-Gate Product Verification Stage (PR 11).

Ensures the builder is never the sole judge of its own work. Compares actual
evidence across all 14 quality dimensions against the original Discovery
acceptance criteria so a product cannot pass merely because its server starts
or a preview URL exists.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

REQUIRED_VERIFICATION_GATES: tuple[str, ...] = (
    "requirements_coverage",
    "build_and_dependency_integrity",
    "unit_integration_e2e_tests",
    "real_api_workflow_execution",
    "database_migrations_and_persistence",
    "authentication_and_authorization",
    "security_and_vulnerability_scans",
    "license_and_provenance_checks",
    "performance_and_load_tests",
    "accessibility_and_responsive_ui",
    "ui_controls_navigation_and_forms",
    "browser_console_and_network_clean",
    "deployment_and_runtime_health",
    "reproducibility",
)


class GateEvidence(BaseModel):
    model_config = ConfigDict(frozen=True)

    passed: bool
    evidence_summary: str = Field(min_length=3)


class IndependentVerificationReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    project_slug: str
    approved: bool
    passed_gates: list[str]
    failed_gates: list[str]
    missing_gates: list[str]
    unmet_acceptance_criteria: list[str]
    verdict_reason: str


class IndependentProductVerifier:
    """Evaluates all 14 verification gates and Discovery acceptance criteria."""

    def verify(
        self,
        *,
        project_slug: str,
        acceptance_criteria: list[str],
        verified_criteria: set[str],
        gate_evidence: dict[str, GateEvidence],
    ) -> IndependentVerificationReport:
        missing = [g for g in REQUIRED_VERIFICATION_GATES if g not in gate_evidence]
        failed = [
            g
            for g in REQUIRED_VERIFICATION_GATES
            if g in gate_evidence and not gate_evidence[g].passed
        ]
        passed = [
            g for g in REQUIRED_VERIFICATION_GATES if g in gate_evidence and gate_evidence[g].passed
        ]
        unmet = [c for c in acceptance_criteria if c not in verified_criteria]

        approved = not missing and not failed and not unmet
        if approved:
            reason = f"All {len(REQUIRED_VERIFICATION_GATES)} independent gates and {len(acceptance_criteria)} acceptance criteria verified."
        else:
            reason = (
                f"Rejected: missing_gates={len(missing)}, failed_gates={len(failed)}, "
                f"unmet_criteria={len(unmet)}."
            )

        return IndependentVerificationReport(
            project_slug=project_slug,
            approved=approved,
            passed_gates=passed,
            failed_gates=failed,
            missing_gates=missing,
            unmet_acceptance_criteria=unmet,
            verdict_reason=reason,
        )
