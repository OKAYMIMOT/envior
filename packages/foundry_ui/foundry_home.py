"""PR 18.1 — Foundry Home: real overview of projects, jobs, builds, blockers, and verified results."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional


class ProjectStatus(str, Enum):
    ACTIVE = "active"
    PAUSED = "paused"
    BLOCKED = "blocked"
    COMPLETED = "completed"


class JobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class BuildStatus(str, Enum):
    PENDING = "pending"
    BUILDING = "building"
    PASSED = "passed"
    FAILED = "failed"


class BlockerSeverity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass(frozen=True)
class ProjectSummary:
    project_id: str
    name: str
    status: ProjectStatus = ProjectStatus.ACTIVE
    description: str = ""


@dataclass(frozen=True)
class JobSummary:
    job_id: str
    project_id: str
    title: str
    status: JobStatus = JobStatus.QUEUED
    progress_pct: int = 0


@dataclass(frozen=True)
class BuildSummary:
    build_id: str
    project_id: str
    commit_sha: str
    status: BuildStatus = BuildStatus.PENDING
    verified: bool = False


@dataclass(frozen=True)
class BlockerItem:
    blocker_id: str
    project_id: str
    title: str
    severity: BlockerSeverity = BlockerSeverity.MEDIUM
    resolved: bool = False


@dataclass(frozen=True)
class VerifiedResult:
    result_id: str
    project_id: str
    build_id: str
    summary: str
    passed_checks: int
    total_checks: int

    @property
    def all_passed(self) -> bool:
        return self.total_checks > 0 and self.passed_checks == self.total_checks


@dataclass(frozen=True)
class FoundryHomeSnapshot:
    projects: List[ProjectSummary] = field(default_factory=list)
    jobs: List[JobSummary] = field(default_factory=list)
    builds: List[BuildSummary] = field(default_factory=list)
    blockers: List[BlockerItem] = field(default_factory=list)
    verified_results: List[VerifiedResult] = field(default_factory=list)
    total_projects: int = 0
    active_jobs_count: int = 0
    verified_builds_count: int = 0
    open_blockers_count: int = 0
    verified_results_count: int = 0


class FoundryHomeService:
    """Aggregates real-time state for Foundry Home."""

    def __init__(self) -> None:
        self._projects: Dict[str, ProjectSummary] = {}
        self._jobs: Dict[str, JobSummary] = {}
        self._builds: Dict[str, BuildSummary] = {}
        self._blockers: Dict[str, BlockerItem] = {}
        self._verified_results: Dict[str, VerifiedResult] = {}

    def upsert_project(self, project: ProjectSummary) -> None:
        self._projects[project.project_id] = project

    def upsert_job(self, job: JobSummary) -> None:
        self._jobs[job.job_id] = job

    def upsert_build(self, build: BuildSummary) -> None:
        self._builds[build.build_id] = build

    def upsert_blocker(self, blocker: BlockerItem) -> None:
        self._blockers[blocker.blocker_id] = blocker

    def record_verified_result(self, result: VerifiedResult) -> None:
        self._verified_results[result.result_id] = result

    def get_overview(self, project_id: Optional[str] = None) -> FoundryHomeSnapshot:
        """Return a snapshot of projects, jobs, builds, blockers, and verified results."""
        projects = [
            p for p in self._projects.values()
            if project_id is None or p.project_id == project_id
        ]
        jobs = [
            j for j in self._jobs.values()
            if project_id is None or j.project_id == project_id
        ]
        builds = [
            b for b in self._builds.values()
            if project_id is None or b.project_id == project_id
        ]
        blockers = [
            bl for bl in self._blockers.values()
            if project_id is None or bl.project_id == project_id
        ]
        results = [
            r for r in self._verified_results.values()
            if project_id is None or r.project_id == project_id
        ]

        active_jobs_count = sum(
            1 for j in jobs if j.status in (JobStatus.QUEUED, JobStatus.RUNNING)
        )
        verified_builds_count = sum(
            1 for b in builds if b.status == BuildStatus.PASSED and b.verified
        )
        open_blockers_count = sum(1 for bl in blockers if not bl.resolved)
        verified_results_count = sum(1 for r in results if r.all_passed)

        return FoundryHomeSnapshot(
            projects=projects,
            jobs=jobs,
            builds=builds,
            blockers=blockers,
            verified_results=results,
            total_projects=len(projects),
            active_jobs_count=active_jobs_count,
            verified_builds_count=verified_builds_count,
            open_blockers_count=open_blockers_count,
            verified_results_count=verified_results_count,
        )
