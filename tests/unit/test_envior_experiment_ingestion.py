"""Unit tests for PR 9.6 — Experiment result ingestion."""

from __future__ import annotations

import pytest

from packages.envior_integration import (
    ArtifactReference,
    EngineeringStatus,
    ExecutionError,
    ExperimentIngestionError,
    ExperimentResultIngestor,
    JobStatus,
    JobType,
    ResearchValidity,
    RunEvidence,
    RunProvenance,
)


def _sample_provenance() -> RunProvenance:
    return RunProvenance(
        source_commit="abc123def",
        image_digest="sha256:deadbeef",
        dependency_lock="uv.lock@1",
        sbom_ref="sbom://run-1",
    )


def test_successful_build_is_not_promoted_to_supported() -> None:
    evidence = RunEvidence(
        job_id="job-build-1",
        workspace_id="ws-1",
        job_type=JobType.BUILD,
        status=JobStatus.SUCCEEDED,
        provenance=_sample_provenance(),
        metrics={"build_duration_s": 12.4},
    )

    run = ExperimentResultIngestor().ingest(evidence)

    assert run.engineering_status == EngineeringStatus.BUILD_SUCCEEDED
    assert run.research_validity == ResearchValidity.UNVALIDATED
    assert len(run.measurements) == 1
    assert run.measurements[0].run_id == run.run_id
    assert run.measurements[0].name == "build_duration_s"
    assert run.measurements[0].value == 12.4


def test_build_cannot_be_forced_to_supported() -> None:
    evidence = RunEvidence(
        job_id="job-build-2",
        workspace_id="ws-1",
        job_type=JobType.BUILD,
        status=JobStatus.SUCCEEDED,
        provenance=_sample_provenance(),
    )

    with pytest.raises(ExperimentIngestionError):
        ExperimentResultIngestor().ingest(
            evidence, research_validity=ResearchValidity.SUPPORTED
        )


def test_benchmark_ingestion_extracts_structured_measurements() -> None:
    artifact = ArtifactReference(
        artifact_id="art-1",
        name="bench.json",
        uri="s3://artifacts/bench.json",
        content_hash="sha256:1234",
    )
    evidence = RunEvidence(
        job_id="job-bench-1",
        workspace_id="ws-2",
        job_type=JobType.BENCHMARK,
        status=JobStatus.SUCCEEDED,
        provenance=_sample_provenance(),
        artifacts=[artifact],
        metrics={
            "latency_p95": {"value": 42.5, "unit": "ms", "metric_type": "research"},
            "passed_cases": 18,
        },
    )

    run = ExperimentResultIngestor().ingest(
        evidence,
        research_validity=ResearchValidity.SUPPORTED,
        validity_rationale="Hypothesis confirmed on benchmark suite.",
    )

    assert run.engineering_status == EngineeringStatus.BENCHMARK_COMPLETED
    assert run.research_validity == ResearchValidity.SUPPORTED
    assert run.validity_rationale == "Hypothesis confirmed on benchmark suite."
    assert len(run.artifacts) == 1
    assert len(run.measurements) == 2
    by_name = {m.name: m for m in run.measurements}
    assert by_name["latency_p95"].unit == "ms"
    assert by_name["latency_p95"].metric_type == "research"
    assert by_name["passed_cases"].value == 18


def test_failed_and_cancelled_jobs_map_to_inconclusive() -> None:
    failed_test = RunEvidence(
        job_id="job-test-1",
        workspace_id="ws-3",
        job_type=JobType.TEST,
        status=JobStatus.FAILED,
        provenance=_sample_provenance(),
    )
    cancelled_scan = RunEvidence(
        job_id="job-scan-1",
        workspace_id="ws-3",
        job_type=JobType.SCAN,
        status=JobStatus.CANCELLED,
        provenance=_sample_provenance(),
    )

    ingestor = ExperimentResultIngestor()
    test_run = ingestor.ingest(failed_test)
    scan_run = ingestor.ingest(cancelled_scan)

    assert test_run.engineering_status == EngineeringStatus.TESTS_FAILED
    assert test_run.research_validity == ResearchValidity.INCONCLUSIVE
    assert scan_run.engineering_status == EngineeringStatus.CANCELLED
    assert scan_run.research_validity == ResearchValidity.INCONCLUSIVE


def test_missing_provenance_raises_execution_error() -> None:
    bad_provenance = RunProvenance(
        source_commit="",
        image_digest="sha256:deadbeef",
        dependency_lock="uv.lock@1",
        sbom_ref="sbom://run-1",
    )
    evidence = RunEvidence(
        job_id="job-bad-1",
        workspace_id="ws-4",
        job_type=JobType.TEST,
        status=JobStatus.SUCCEEDED,
        provenance=bad_provenance,
    )

    with pytest.raises(ExecutionError):
        ExperimentResultIngestor().ingest(evidence)
