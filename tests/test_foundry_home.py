"""Unit tests for PR 18.1 — Foundry Home."""

from packages.foundry_ui import (
    BlockerItem,
    BlockerSeverity,
    BuildStatus,
    BuildSummary,
    FoundryHomeService,
    JobStatus,
    JobSummary,
    ProjectStatus,
    ProjectSummary,
    VerifiedResult,
)


def test_foundry_home_empty_overview():
    service = FoundryHomeService()
    snapshot = service.get_overview()

    assert snapshot.total_projects == 0
    assert snapshot.active_jobs_count == 0
    assert snapshot.verified_builds_count == 0
    assert snapshot.open_blockers_count == 0
    assert snapshot.verified_results_count == 0


def test_foundry_home_aggregates_projects_jobs_builds_blockers_and_results():
    service = FoundryHomeService()

    service.upsert_project(
        ProjectSummary(
            project_id="proj-1",
            name="ENVIOR Core",
            status=ProjectStatus.ACTIVE,
        )
    )
    service.upsert_project(
        ProjectSummary(
            project_id="proj-2",
            name="Foundry UI",
            status=ProjectStatus.BLOCKED,
        )
    )

    service.upsert_job(
        JobSummary(
            job_id="job-1",
            project_id="proj-1",
            title="Index repository",
            status=JobStatus.RUNNING,
            progress_pct=50,
        )
    )
    service.upsert_job(
        JobSummary(
            job_id="job-2",
            project_id="proj-1",
            title="Run unit tests",
            status=JobStatus.COMPLETED,
            progress_pct=100,
        )
    )

    service.upsert_build(
        BuildSummary(
            build_id="build-1",
            project_id="proj-1",
            commit_sha="abc1234",
            status=BuildStatus.PASSED,
            verified=True,
        )
    )
    service.upsert_build(
        BuildSummary(
            build_id="build-2",
            project_id="proj-2",
            commit_sha="def5678",
            status=BuildStatus.FAILED,
            verified=False,
        )
    )

    service.upsert_blocker(
        BlockerItem(
            blocker_id="blk-1",
            project_id="proj-2",
            title="Missing API key",
            severity=BlockerSeverity.CRITICAL,
            resolved=False,
        )
    )
    service.upsert_blocker(
        BlockerItem(
            blocker_id="blk-2",
            project_id="proj-1",
            title="Flaky test",
            severity=BlockerSeverity.LOW,
            resolved=True,
        )
    )

    service.record_verified_result(
        VerifiedResult(
            result_id="res-1",
            project_id="proj-1",
            build_id="build-1",
            summary="All 12 checks passed",
            passed_checks=12,
            total_checks=12,
        )
    )

    snapshot = service.get_overview()
    assert snapshot.total_projects == 2
    assert snapshot.active_jobs_count == 1
    assert snapshot.verified_builds_count == 1
    assert snapshot.open_blockers_count == 1
    assert snapshot.verified_results_count == 1


def test_foundry_home_filters_by_project_id():
    service = FoundryHomeService()
    service.upsert_project(ProjectSummary(project_id="p1", name="Alpha"))
    service.upsert_project(ProjectSummary(project_id="p2", name="Beta"))
    service.upsert_job(
        JobSummary(job_id="j1", project_id="p1", title="J1", status=JobStatus.QUEUED)
    )
    service.upsert_job(
        JobSummary(job_id="j2", project_id="p2", title="J2", status=JobStatus.RUNNING)
    )

    p1_snapshot = service.get_overview(project_id="p1")
    assert p1_snapshot.total_projects == 1
    assert p1_snapshot.projects[0].project_id == "p1"
    assert p1_snapshot.active_jobs_count == 1
    assert len(p1_snapshot.jobs) == 1
    assert p1_snapshot.jobs[0].job_id == "j1"
