"""Experiment result ingestion from ENVIOR execution output (PR 9.6)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from packages.envior_integration.execution_runner import (
    ArtifactReference,
    JobStatus,
    JobType,
    RunEvidence,
    RunProvenance,
)


class ExperimentIngestionError(Exception):
    """Raised when experiment result ingestion violates validity or provenance rules."""


class EngineeringStatus(str, Enum):
    """Engineering execution outcome, kept strictly separate from research validity."""

    BUILD_SUCCEEDED = "build_succeeded"
    BUILD_FAILED = "build_failed"
    TESTS_PASSED = "tests_passed"
    TESTS_FAILED = "tests_failed"
    SCAN_PASSED = "scan_passed"
    SCAN_FAILED = "scan_failed"
    BENCHMARK_COMPLETED = "benchmark_completed"
    BENCHMARK_FAILED = "benchmark_failed"
    CANCELLED = "cancelled"
    INCOMPLETE = "incomplete"


class ResearchValidity(str, Enum):
    """Research validity of the proposed solution, independent of build success."""

    UNVALIDATED = "unvalidated"
    INCONCLUSIVE = "inconclusive"
    SUPPORTED = "supported"
    REFUTED = "refuted"


@dataclass(frozen=True)
class Measurement:
    """Single quantitative or qualitative measurement extracted from an execution run."""

    measurement_id: str
    run_id: str
    name: str
    value: float | int | str | bool
    unit: str = ""
    metric_type: str = "engineering"
    recorded_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass(frozen=True)
class ExperimentRun:
    """Structured experiment run record ingested from ENVIOR RunEvidence."""

    run_id: str
    job_id: str
    workspace_id: str
    job_type: JobType
    engineering_status: EngineeringStatus
    research_validity: ResearchValidity
    validity_rationale: str
    provenance: RunProvenance
    artifacts: list[ArtifactReference] = field(default_factory=list)
    measurements: list[Measurement] = field(default_factory=list)
    ingested_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


_ENGINEERING_STATUS_MAP: dict[tuple[JobType, JobStatus], EngineeringStatus] = {
    (JobType.BUILD, JobStatus.SUCCEEDED): EngineeringStatus.BUILD_SUCCEEDED,
    (JobType.BUILD, JobStatus.FAILED): EngineeringStatus.BUILD_FAILED,
    (JobType.TEST, JobStatus.SUCCEEDED): EngineeringStatus.TESTS_PASSED,
    (JobType.TEST, JobStatus.FAILED): EngineeringStatus.TESTS_FAILED,
    (JobType.SCAN, JobStatus.SUCCEEDED): EngineeringStatus.SCAN_PASSED,
    (JobType.SCAN, JobStatus.FAILED): EngineeringStatus.SCAN_FAILED,
    (JobType.BENCHMARK, JobStatus.SUCCEEDED): EngineeringStatus.BENCHMARK_COMPLETED,
    (JobType.BENCHMARK, JobStatus.FAILED): EngineeringStatus.BENCHMARK_FAILED,
}


class ExperimentResultIngestor:
    """Converts ENVIOR RunEvidence into ExperimentRun and Measurement records."""

    def ingest(
        self,
        evidence: RunEvidence,
        *,
        research_validity: ResearchValidity | None = None,
        validity_rationale: str | None = None,
    ) -> ExperimentRun:
        """Ingest RunEvidence into an ExperimentRun with separated engineering/research status."""
        evidence.provenance.validate()

        engineering_status = self._resolve_engineering_status(
            evidence.job_type, evidence.status
        )
        resolved_validity, resolved_rationale = self._resolve_research_validity(
            job_type=evidence.job_type,
            job_status=evidence.status,
            requested_validity=research_validity,
            requested_rationale=validity_rationale,
        )

        run_id = f"run-{uuid4().hex[:12]}"
        measurements = self._extract_measurements(
            run_id=run_id,
            metrics=evidence.metrics,
            recorded_at=evidence.verified_at,
        )

        return ExperimentRun(
            run_id=run_id,
            job_id=evidence.job_id,
            workspace_id=evidence.workspace_id,
            job_type=evidence.job_type,
            engineering_status=engineering_status,
            research_validity=resolved_validity,
            validity_rationale=resolved_rationale,
            provenance=evidence.provenance,
            artifacts=list(evidence.artifacts),
            measurements=measurements,
        )

    @staticmethod
    def _resolve_engineering_status(
        job_type: JobType, job_status: JobStatus
    ) -> EngineeringStatus:
        if job_status == JobStatus.CANCELLED:
            return EngineeringStatus.CANCELLED
        if job_status in (JobStatus.PENDING, JobStatus.RUNNING):
            return EngineeringStatus.INCOMPLETE
        return _ENGINEERING_STATUS_MAP[(job_type, job_status)]

    @staticmethod
    def _resolve_research_validity(
        *,
        job_type: JobType,
        job_status: JobStatus,
        requested_validity: ResearchValidity | None,
        requested_rationale: str | None,
    ) -> tuple[ResearchValidity, str]:
        if (
            job_type == JobType.BUILD
            and requested_validity == ResearchValidity.SUPPORTED
        ):
            raise ExperimentIngestionError(
                "A successful build cannot be promoted as proof that the proposed solution works."
            )

        if requested_validity is not None:
            rationale = requested_rationale or (
                f"Explicitly marked {requested_validity.value} for {job_type.value} job."
            )
            return requested_validity, rationale

        if job_status == JobStatus.SUCCEEDED:
            return (
                ResearchValidity.UNVALIDATED,
                requested_rationale
                or (
                    f"Engineering {job_type.value} succeeded; research validity remains "
                    "unvalidated pending hypothesis evaluation."
                ),
            )

        return (
            ResearchValidity.INCONCLUSIVE,
            requested_rationale
            or f"Execution ended with status '{job_status.value}'; research validity is inconclusive.",
        )

    @staticmethod
    def _extract_measurements(
        *,
        run_id: str,
        metrics: dict[str, Any],
        recorded_at: datetime,
    ) -> list[Measurement]:
        measurements: list[Measurement] = []
        for name, raw_value in metrics.items():
            if isinstance(raw_value, dict) and "value" in raw_value:
                value = raw_value["value"]
                unit = str(raw_value.get("unit", ""))
                metric_type = str(raw_value.get("metric_type", "engineering"))
            else:
                value = raw_value
                unit = ""
                metric_type = "engineering"

            measurements.append(
                Measurement(
                    measurement_id=f"meas-{uuid4().hex[:12]}",
                    run_id=run_id,
                    name=name,
                    value=value,
                    unit=unit,
                    metric_type=metric_type,
                    recorded_at=recorded_at,
                )
            )
        return measurements
