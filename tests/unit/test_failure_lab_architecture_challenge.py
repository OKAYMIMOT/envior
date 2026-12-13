"""Unit tests for PR 7.4 — Architecture and implementation challenge."""

import pytest

from packages.failure_lab import (
    ArchitectureChallenger,
    BuildArtifact,
    ChallengeDimension,
    ChallengeFinding,
    EngineeringSpec,
    FindingSeverity,
    RequirementSpec,
)


def test_clean_spec_passes_without_blocking_findings() -> None:
    spec = EngineeringSpec(
        spec_id="SPEC-001",
        title="Clean Service",
        requirements=(
            RequirementSpec(
                requirement_id="REQ-1",
                description="Authenticate all API requests",
                mandatory=True,
                acceptance_criteria=("401 returned for missing token",),
            ),
        ),
        artifacts=(
            BuildArtifact(
                artifact_id="auth_middleware.py",
                artifact_type="module",
                implements_requirements=("REQ-1",),
                dependency_count=3,
                cyclomatic_complexity=4,
            ),
        ),
    )

    report = ArchitectureChallenger().challenge(spec)

    assert report.acceptance_blocked is False
    assert report.blocking_finding_ids == ()
    assert report.findings == ()


def test_missing_mandatory_requirement_blocks_acceptance() -> None:
    spec = EngineeringSpec(
        spec_id="SPEC-002",
        title="Incomplete Spec",
        requirements=(
            RequirementSpec(
                requirement_id="REQ-SEC-1",
                description="Enforce RBAC",
                mandatory=True,
                acceptance_criteria=("403 on unauthorized role",),
            ),
            RequirementSpec(
                requirement_id="REQ-OPT-1",
                description="Optional telemetry",
                mandatory=False,
            ),
        ),
        artifacts=(),
    )

    report = ArchitectureChallenger().challenge(spec)

    assert report.acceptance_blocked is True
    assert "REQ-MISSING-REQ-SEC-1" in report.blocking_finding_ids
    assert "REQ-MISSING-REQ-OPT-1" not in report.blocking_finding_ids
    assert report.counts_by_dimension[ChallengeDimension.MISSING_REQUIREMENT.value] == 2


def test_complexity_security_reliability_and_failure_mode_findings() -> None:
    spec = EngineeringSpec(
        spec_id="SPEC-003",
        title="Risky Build",
        requirements=(),
        artifacts=(
            BuildArtifact(
                artifact_id="worker.py",
                artifact_type="service",
                dependency_count=20,
                cyclomatic_complexity=25,
                has_hardcoded_secret=True,
                exposes_unauthenticated_endpoint=True,
                missing_input_validation=True,
                has_unrestricted_permissions=True,
                missing_timeout=True,
                missing_retry_or_circuit_breaker=True,
                single_point_of_failure=True,
                unhandled_failure_modes=("queue_disconnect",),
            ),
        ),
    )

    report = ArchitectureChallenger().challenge(spec)

    assert report.acceptance_blocked is True
    assert report.counts_by_dimension[ChallengeDimension.COMPLEXITY.value] == 2
    assert report.counts_by_dimension[ChallengeDimension.SECURITY.value] == 4
    assert report.counts_by_dimension[ChallengeDimension.RELIABILITY.value] == 3
    assert report.counts_by_dimension[ChallengeDimension.FAILURE_MODE.value] == 1
    assert report.counts_by_severity[FindingSeverity.BLOCKER.value] == 7
    assert report.counts_by_severity[FindingSeverity.WARNING.value] == 3
    for finding in report.findings:
        assert finding.artifact_refs == ("worker.py",)


def test_finding_requires_requirement_or_artifact_link() -> None:
    with pytest.raises(ValueError, match="requirement_id or artifact_ref"):
        ChallengeFinding(
            finding_id="ORPHAN-1",
            dimension=ChallengeDimension.SECURITY,
            severity=FindingSeverity.BLOCKER,
            title="Orphan finding",
            description="No link",
        )
