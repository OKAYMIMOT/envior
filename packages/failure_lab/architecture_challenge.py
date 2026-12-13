"""PR 7.4 — Architecture and implementation challenge.

Reviews engineering specifications and builds for missing requirements,
complexity, security, reliability, and failure modes. Findings link to
concrete requirements or artifacts and can block acceptance.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Iterable


class ChallengeDimension(str, Enum):
    """Dimensions evaluated during architecture & implementation challenge."""

    MISSING_REQUIREMENT = "missing_requirement"
    COMPLEXITY = "complexity"
    SECURITY = "security"
    RELIABILITY = "reliability"
    FAILURE_MODE = "failure_mode"


class FindingSeverity(str, Enum):
    """Severity levels for architecture challenge findings."""

    INFO = "info"
    WARNING = "warning"
    BLOCKER = "blocker"


@dataclass(frozen=True)
class RequirementSpec:
    """A concrete requirement from an engineering specification."""

    requirement_id: str
    description: str
    mandatory: bool = True
    acceptance_criteria: tuple[str, ...] = ()


@dataclass(frozen=True)
class BuildArtifact:
    """An engineering build artifact (module, service, config, etc.)."""

    artifact_id: str
    artifact_type: str
    implements_requirements: tuple[str, ...] = ()
    dependency_count: int = 0
    cyclomatic_complexity: int = 1
    exposes_unauthenticated_endpoint: bool = False
    has_hardcoded_secret: bool = False
    missing_input_validation: bool = False
    has_unrestricted_permissions: bool = False
    missing_timeout: bool = False
    missing_retry_or_circuit_breaker: bool = False
    single_point_of_failure: bool = False
    unhandled_failure_modes: tuple[str, ...] = ()


@dataclass(frozen=True)
class EngineeringSpec:
    """Engineering specification and its associated build artifacts."""

    spec_id: str
    title: str
    requirements: tuple[RequirementSpec, ...] = ()
    artifacts: tuple[BuildArtifact, ...] = ()
    max_dependency_count: int = 15
    max_cyclomatic_complexity: int = 15


@dataclass(frozen=True)
class ChallengeFinding:
    """A single finding from an architecture/implementation challenge."""

    finding_id: str
    dimension: ChallengeDimension
    severity: FindingSeverity
    title: str
    description: str
    requirement_ids: tuple[str, ...] = ()
    artifact_refs: tuple[str, ...] = ()
    blocks_acceptance: bool = False

    def __post_init__(self) -> None:
        if not self.requirement_ids and not self.artifact_refs:
            raise ValueError(
                "ChallengeFinding must link to at least one requirement_id or artifact_ref."
            )


@dataclass(frozen=True)
class ArchitectureChallengeReport:
    """Aggregated report for an architecture and implementation challenge."""

    spec_id: str
    title: str
    findings: tuple[ChallengeFinding, ...]
    acceptance_blocked: bool
    blocking_finding_ids: tuple[str, ...]
    counts_by_dimension: dict[str, int] = field(default_factory=dict)
    counts_by_severity: dict[str, int] = field(default_factory=dict)


class ArchitectureChallenger:
    """Challenges engineering specifications and builds across 5 risk dimensions."""

    def challenge(self, spec: EngineeringSpec) -> ArchitectureChallengeReport:
        """Run all architecture and implementation checks on the given spec."""
        findings: list[ChallengeFinding] = []
        findings.extend(self._check_missing_requirements(spec))
        for artifact in spec.artifacts:
            findings.extend(self._check_complexity(spec, artifact))
            findings.extend(self._check_security(artifact))
            findings.extend(self._check_reliability(artifact))
            findings.extend(self._check_failure_modes(artifact))

        blocking_ids = tuple(f.finding_id for f in findings if f.blocks_acceptance)
        counts_by_dimension = {
            dim.value: sum(1 for f in findings if f.dimension == dim)
            for dim in ChallengeDimension
        }
        counts_by_severity = {
            sev.value: sum(1 for f in findings if f.severity == sev)
            for sev in FindingSeverity
        }

        return ArchitectureChallengeReport(
            spec_id=spec.spec_id,
            title=spec.title,
            findings=tuple(findings),
            acceptance_blocked=bool(blocking_ids),
            blocking_finding_ids=blocking_ids,
            counts_by_dimension=counts_by_dimension,
            counts_by_severity=counts_by_severity,
        )

    def _check_missing_requirements(
        self, spec: EngineeringSpec
    ) -> Iterable[ChallengeFinding]:
        covered_ids = {
            req_id
            for artifact in spec.artifacts
            for req_id in artifact.implements_requirements
        }
        for req in spec.requirements:
            if req.requirement_id not in covered_ids:
                severity = (
                    FindingSeverity.BLOCKER if req.mandatory else FindingSeverity.WARNING
                )
                yield ChallengeFinding(
                    finding_id=f"REQ-MISSING-{req.requirement_id}",
                    dimension=ChallengeDimension.MISSING_REQUIREMENT,
                    severity=severity,
                    title=f"Uncovered requirement: {req.requirement_id}",
                    description=(
                        f"Requirement '{req.requirement_id}' ({req.description}) "
                        "is not implemented by any build artifact."
                    ),
                    requirement_ids=(req.requirement_id,),
                    blocks_acceptance=req.mandatory,
                )
            if req.mandatory and not req.acceptance_criteria:
                yield ChallengeFinding(
                    finding_id=f"REQ-NO-CRITERIA-{req.requirement_id}",
                    dimension=ChallengeDimension.MISSING_REQUIREMENT,
                    severity=FindingSeverity.WARNING,
                    title=f"Missing acceptance criteria: {req.requirement_id}",
                    description=(
                        f"Mandatory requirement '{req.requirement_id}' has no "
                        "defined acceptance criteria."
                    ),
                    requirement_ids=(req.requirement_id,),
                    blocks_acceptance=False,
                )

    def _check_complexity(
        self, spec: EngineeringSpec, artifact: BuildArtifact
    ) -> Iterable[ChallengeFinding]:
        if artifact.dependency_count > spec.max_dependency_count:
            yield ChallengeFinding(
                finding_id=f"COMPLEXITY-DEPS-{artifact.artifact_id}",
                dimension=ChallengeDimension.COMPLEXITY,
                severity=FindingSeverity.WARNING,
                title=f"Excessive dependencies in {artifact.artifact_id}",
                description=(
                    f"Artifact '{artifact.artifact_id}' has {artifact.dependency_count} "
                    f"dependencies, exceeding limit of {spec.max_dependency_count}."
                ),
                artifact_refs=(artifact.artifact_id,),
                blocks_acceptance=False,
            )
        if artifact.cyclomatic_complexity > spec.max_cyclomatic_complexity:
            yield ChallengeFinding(
                finding_id=f"COMPLEXITY-CC-{artifact.artifact_id}",
                dimension=ChallengeDimension.COMPLEXITY,
                severity=FindingSeverity.BLOCKER,
                title=f"Excessive cyclomatic complexity in {artifact.artifact_id}",
                description=(
                    f"Artifact '{artifact.artifact_id}' has cyclomatic complexity "
                    f"{artifact.cyclomatic_complexity}, exceeding limit of "
                    f"{spec.max_cyclomatic_complexity}."
                ),
                artifact_refs=(artifact.artifact_id,),
                blocks_acceptance=True,
            )

    def _check_security(self, artifact: BuildArtifact) -> Iterable[ChallengeFinding]:
        if artifact.has_hardcoded_secret:
            yield ChallengeFinding(
                finding_id=f"SEC-SECRET-{artifact.artifact_id}",
                dimension=ChallengeDimension.SECURITY,
                severity=FindingSeverity.BLOCKER,
                title=f"Hardcoded secret in {artifact.artifact_id}",
                description=(
                    f"Artifact '{artifact.artifact_id}' contains hardcoded secret "
                    "or credential material."
                ),
                artifact_refs=(artifact.artifact_id,),
                blocks_acceptance=True,
            )
        if artifact.exposes_unauthenticated_endpoint:
            yield ChallengeFinding(
                finding_id=f"SEC-AUTH-{artifact.artifact_id}",
                dimension=ChallengeDimension.SECURITY,
                severity=FindingSeverity.BLOCKER,
                title=f"Unauthenticated endpoint in {artifact.artifact_id}",
                description=(
                    f"Artifact '{artifact.artifact_id}' exposes an unauthenticated "
                    "endpoint without explicit public-access justification."
                ),
                artifact_refs=(artifact.artifact_id,),
                blocks_acceptance=True,
            )
        if artifact.missing_input_validation:
            yield ChallengeFinding(
                finding_id=f"SEC-INPUT-{artifact.artifact_id}",
                dimension=ChallengeDimension.SECURITY,
                severity=FindingSeverity.BLOCKER,
                title=f"Missing input validation in {artifact.artifact_id}",
                description=(
                    f"Artifact '{artifact.artifact_id}' accepts external input "
                    "without schema or boundary validation."
                ),
                artifact_refs=(artifact.artifact_id,),
                blocks_acceptance=True,
            )
        if artifact.has_unrestricted_permissions:
            yield ChallengeFinding(
                finding_id=f"SEC-PERM-{artifact.artifact_id}",
                dimension=ChallengeDimension.SECURITY,
                severity=FindingSeverity.BLOCKER,
                title=f"Unrestricted permissions in {artifact.artifact_id}",
                description=(
                    f"Artifact '{artifact.artifact_id}' grants unrestricted host, "
                    "shell, or admin permissions."
                ),
                artifact_refs=(artifact.artifact_id,),
                blocks_acceptance=True,
            )

    def _check_reliability(self, artifact: BuildArtifact) -> Iterable[ChallengeFinding]:
        if artifact.missing_timeout:
            yield ChallengeFinding(
                finding_id=f"REL-TIMEOUT-{artifact.artifact_id}",
                dimension=ChallengeDimension.RELIABILITY,
                severity=FindingSeverity.BLOCKER,
                title=f"Missing timeout in {artifact.artifact_id}",
                description=(
                    f"Artifact '{artifact.artifact_id}' performs I/O or external calls "
                    "without a bounded timeout."
                ),
                artifact_refs=(artifact.artifact_id,),
                blocks_acceptance=True,
            )
        if artifact.missing_retry_or_circuit_breaker:
            yield ChallengeFinding(
                finding_id=f"REL-RETRY-{artifact.artifact_id}",
                dimension=ChallengeDimension.RELIABILITY,
                severity=FindingSeverity.WARNING,
                title=f"Missing retry/circuit breaker in {artifact.artifact_id}",
                description=(
                    f"Artifact '{artifact.artifact_id}' lacks retry or circuit-breaker "
                    "protection for transient dependency failures."
                ),
                artifact_refs=(artifact.artifact_id,),
                blocks_acceptance=False,
            )
        if artifact.single_point_of_failure:
            yield ChallengeFinding(
                finding_id=f"REL-SPOF-{artifact.artifact_id}",
                dimension=ChallengeDimension.RELIABILITY,
                severity=FindingSeverity.WARNING,
                title=f"Single point of failure in {artifact.artifact_id}",
                description=(
                    f"Artifact '{artifact.artifact_id}' introduces a single point of "
                    "failure without redundancy or failover."
                ),
                artifact_refs=(artifact.artifact_id,),
                blocks_acceptance=False,
            )

    def _check_failure_modes(
        self, artifact: BuildArtifact
    ) -> Iterable[ChallengeFinding]:
        for idx, mode in enumerate(artifact.unhandled_failure_modes, start=1):
            yield ChallengeFinding(
                finding_id=f"FM-UNHANDLED-{artifact.artifact_id}-{idx}",
                dimension=ChallengeDimension.FAILURE_MODE,
                severity=FindingSeverity.BLOCKER,
                title=f"Unhandled failure mode in {artifact.artifact_id}: {mode}",
                description=(
                    f"Artifact '{artifact.artifact_id}' does not handle failure mode "
                    f"'{mode}'."
                ),
                artifact_refs=(artifact.artifact_id,),
                blocks_acceptance=True,
            )
