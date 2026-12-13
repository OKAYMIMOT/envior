"""Unit tests for PR 9.5 asynchronous build, test, scan, and benchmark execution."""

from __future__ import annotations

import pytest

from packages.envior_integration import (
    ArtifactReference,
    ExecutionError,
    ExecutionJobManager,
    JobStatus,
    JobType,
    RunProvenance,
)


def _sample_provenance() -> RunProvenance:
    return RunProvenance(
        source_commit="abc123def456",
        image_digest="sha256:1111222233334444",
        dependency_lock="sha256:lock55556666",
        sbom_ref="s3://envior-artifacts/sbom/abc123.spdx.json",
        environment_metadata={"python": "3.13", "os": "linux-x86_64"},
    )


def test_submit_run_and_collect_verifiable_evidence() -> None:
    manager = ExecutionJobManager()
    provenance = _sample_provenance()

    job = manager.submit_job(
        workspace_id="ws-001",
        job_type=JobType.TEST,
        command="pytest tests/unit",
        provenance=provenance,
        job_id="job-test-1",
    )
    assert job.status == JobStatus.PENDING

    manager.start_job("job-test-1")
    assert job.status == JobStatus.RUNNING

    manager.append_log("job-test-1", "5 passed in 0.42s")
    artifact = ArtifactReference(
        artifact_id="art-1",
        name="junit.xml",
        uri="s3://envior-artifacts/ws-001/junit.xml",
        content_hash="sha256:aaaa",
        media_type="application/xml",
        size_bytes=1024,
    )
    manager.record_artifact("job-test-1", artifact)
    manager.complete_job("job-test-1", succeeded=True, metrics={"passed": 5, "failed": 0})

    evidence = manager.get_run_evidence("job-test-1")
    assert evidence.job_id == "job-test-1"
    assert evidence.workspace_id == "ws-001"
    assert evidence.job_type == JobType.TEST
    assert evidence.status == JobStatus.SUCCEEDED
    assert evidence.provenance.source_commit == "abc123def456"
    assert evidence.provenance.image_digest == "sha256:1111222233334444"
    assert evidence.provenance.dependency_lock == "sha256:lock55556666"
    assert evidence.provenance.sbom_ref == "s3://envior-artifacts/sbom/abc123.spdx.json"
    assert evidence.provenance.environment_metadata["python"] == "3.13"
    assert len(evidence.artifacts) == 1
    assert evidence.artifacts[0].uri == "s3://envior-artifacts/ws-001/junit.xml"
    assert evidence.metrics["passed"] == 5
    assert any("5 passed" in line for line in evidence.logs)


def test_missing_provenance_metadata_raises_execution_error() -> None:
    manager = ExecutionJobManager()
    bad_provenance = RunProvenance(
        source_commit="abc123",
        image_digest="",
        dependency_lock="sha256:lock",
        sbom_ref="",
    )

    with pytest.raises(ExecutionError, match="Missing required provenance metadata"):
        manager.submit_job(
            workspace_id="ws-001",
            job_type=JobType.BUILD,
            command="docker build .",
            provenance=bad_provenance,
        )


def test_evidence_unavailable_before_completion() -> None:
    manager = ExecutionJobManager()
    job = manager.submit_job(
        workspace_id="ws-002",
        job_type=JobType.SCAN,
        command="trivy fs .",
        provenance=_sample_provenance(),
    )
    manager.start_job(job.job_id)

    with pytest.raises(ExecutionError, match="evidence requires completion"):
        manager.get_run_evidence(job.job_id)


def test_cancel_job_and_filter_listing() -> None:
    manager = ExecutionJobManager()
    prov = _sample_provenance()

    j1 = manager.submit_job("ws-a", JobType.BUILD, "make build", prov, job_id="j1")
    j2 = manager.submit_job("ws-a", JobType.BENCHMARK, "pytest --benchmark", prov, job_id="j2")
    j3 = manager.submit_job("ws-b", JobType.SCAN, "bandit -r .", prov, job_id="j3")

    manager.cancel_job(j1.job_id, reason="superseded")
    assert j1.status == JobStatus.CANCELLED
    assert j1.error_message == "superseded"

    ws_a_jobs = manager.list_jobs(workspace_id="ws-a")
    assert {j.job_id for j in ws_a_jobs} == {j1.job_id, j2.job_id}

    scan_jobs = manager.list_jobs(job_type=JobType.SCAN)
    assert [j.job_id for j in scan_jobs] == [j3.job_id]


def test_invalid_state_transitions_raise_error() -> None:
    manager = ExecutionJobManager()
    job = manager.submit_job(
        workspace_id="ws-003",
        job_type=JobType.BENCHMARK,
        command="python bench.py",
        provenance=_sample_provenance(),
    )

    with pytest.raises(ExecutionError, match="Cannot complete job"):
        manager.complete_job(job.job_id, succeeded=True)

    manager.start_job(job.job_id)
    manager.complete_job(job.job_id, succeeded=False, error_message="timeout")

    with pytest.raises(ExecutionError, match="Cannot append logs"):
        manager.append_log(job.job_id, "late log")
