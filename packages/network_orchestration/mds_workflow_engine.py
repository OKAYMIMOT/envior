"""Unified 7-Stage Durable MDS Workflow Engine & Job State Machine (PR 8).

Stages:
  BOOTSTRAP -> DISCOVERY -> INTAKE -> BUILD_REPAIR -> VERIFY -> PREVIEW -> LEARN

Supports SQLite durability, explicit stage transitions, idempotency, retries,
pause/resume/cancel, project budgets, concurrent project isolation, dead-letter
handling, human approval gates, and crash/restart recovery.
"""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Callable
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class WorkflowStage(StrEnum):
    BOOTSTRAP = "BOOTSTRAP"
    DISCOVERY = "DISCOVERY"
    INTAKE = "INTAKE"
    BUILD_REPAIR = "BUILD_REPAIR"
    VERIFY = "VERIFY"
    PREVIEW = "PREVIEW"
    LEARN = "LEARN"


STAGE_ORDER: tuple[WorkflowStage, ...] = (
    WorkflowStage.BOOTSTRAP,
    WorkflowStage.DISCOVERY,
    WorkflowStage.INTAKE,
    WorkflowStage.BUILD_REPAIR,
    WorkflowStage.VERIFY,
    WorkflowStage.PREVIEW,
    WorkflowStage.LEARN,
)


class WorkflowJobStatus(StrEnum):
    RUNNING = "running"
    PAUSED = "paused"
    AWAITING_APPROVAL = "awaiting_approval"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    DEAD_LETTER = "dead_letter"


class DurableWorkflowJob(BaseModel):
    model_config = ConfigDict(frozen=True)

    project_id: str
    stage: WorkflowStage
    status: WorkflowJobStatus
    attempt: int = 1
    max_attempts: int = 3
    budget_usd: float = 25.0
    spent_usd: float = 0.0
    idempotency_key: str
    approved: bool = False
    completed_stages: list[WorkflowStage] = Field(default_factory=list)
    stage_timings_s: dict[str, float] = Field(default_factory=dict)
    last_error: str | None = None
    updated_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class UnifiedMDSWorkflowEngine:
    """SQLite-backed durable state machine for the 7-stage MDS autonomous loop."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS workflow_jobs (
                    project_id TEXT PRIMARY KEY,
                    idempotency_key TEXT UNIQUE NOT NULL,
                    payload_json TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS workflow_events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS workflow_stage_outputs (
                    project_id TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    output_json TEXT NOT NULL,
                    duration_s REAL NOT NULL DEFAULT 0.0,
                    completed_at TEXT NOT NULL,
                    PRIMARY KEY (project_id, stage)
                )
                """
            )
            conn.commit()

    def _save(self, job: DurableWorkflowJob, event_type: str, detail: str) -> DurableWorkflowJob:
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO workflow_jobs (project_id, idempotency_key, payload_json)
                VALUES (?, ?, ?)
                ON CONFLICT(project_id) DO UPDATE SET payload_json = excluded.payload_json
                """,
                (job.project_id, job.idempotency_key, job.model_dump_json()),
            )
            conn.execute(
                "INSERT INTO workflow_events (project_id, event_type, detail, created_at) VALUES (?, ?, ?, ?)",
                (job.project_id, event_type, detail, now),
            )
            conn.commit()
        return job

    def start_project(
        self,
        project_id: str,
        *,
        idempotency_key: str,
        budget_usd: float = 25.0,
        max_attempts: int = 3,
    ) -> DurableWorkflowJob:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM workflow_jobs WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
        if row is not None:
            return DurableWorkflowJob.model_validate_json(row[0])

        job = DurableWorkflowJob(
            project_id=project_id,
            stage=WorkflowStage.BOOTSTRAP,
            status=WorkflowJobStatus.RUNNING,
            budget_usd=budget_usd,
            max_attempts=max_attempts,
            idempotency_key=idempotency_key,
        )
        return self._save(job, "job.started", f"stage={job.stage.value}")

    def get_job(self, project_id: str) -> DurableWorkflowJob:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM workflow_jobs WHERE project_id = ?",
                (project_id,),
            ).fetchone()
        if row is None:
            raise KeyError(f"Workflow job '{project_id}' not found")
        return DurableWorkflowJob.model_validate_json(row[0])

    def advance(
        self,
        project_id: str,
        *,
        cost_usd: float = 0.0,
        require_approval: bool = False,
    ) -> DurableWorkflowJob:
        job = self.get_job(project_id)
        if job.status in {WorkflowJobStatus.CANCELLED, WorkflowJobStatus.DEAD_LETTER}:
            raise ValueError(f"Cannot advance job in terminal state '{job.status.value}'")
        if job.status == WorkflowJobStatus.PAUSED:
            raise ValueError("Cannot advance paused job; resume first")
        if job.spent_usd + cost_usd > job.budget_usd:
            raise ValueError("Project budget exceeded")

        if require_approval and not job.approved:
            held = job.model_copy(
                update={
                    "status": WorkflowJobStatus.AWAITING_APPROVAL,
                    "updated_at": datetime.now(UTC).isoformat(),
                }
            )
            return self._save(held, "job.awaiting_approval", f"stage={job.stage.value}")

        completed = list(job.completed_stages)
        if job.stage not in completed:
            completed.append(job.stage)

        idx = STAGE_ORDER.index(job.stage)
        if idx + 1 >= len(STAGE_ORDER):
            done = job.model_copy(
                update={
                    "status": WorkflowJobStatus.COMPLETED,
                    "spent_usd": round(job.spent_usd + cost_usd, 4),
                    "completed_stages": completed,
                    "updated_at": datetime.now(UTC).isoformat(),
                }
            )
            return self._save(done, "job.completed", "all_7_stages_completed")

        next_stage = STAGE_ORDER[idx + 1]
        updated = job.model_copy(
            update={
                "stage": next_stage,
                "status": WorkflowJobStatus.RUNNING,
                "spent_usd": round(job.spent_usd + cost_usd, 4),
                "completed_stages": completed,
                "updated_at": datetime.now(UTC).isoformat(),
            }
        )
        return self._save(updated, "job.stage_advanced", f"{job.stage.value}->{next_stage.value}")

    def approve(self, project_id: str, actor: str) -> DurableWorkflowJob:
        job = self.get_job(project_id)
        updated = job.model_copy(
            update={
                "approved": True,
                "status": WorkflowJobStatus.RUNNING,
                "updated_at": datetime.now(UTC).isoformat(),
            }
        )
        return self._save(updated, "job.approved", f"actor={actor}")

    def record_failure(self, project_id: str, error: str) -> DurableWorkflowJob:
        job = self.get_job(project_id)
        next_attempt = job.attempt + 1
        status = (
            WorkflowJobStatus.DEAD_LETTER
            if next_attempt > job.max_attempts
            else WorkflowJobStatus.RUNNING
        )
        updated = job.model_copy(
            update={
                "attempt": next_attempt,
                "status": status,
                "last_error": error,
                "updated_at": datetime.now(UTC).isoformat(),
            }
        )
        return self._save(updated, f"job.{status.value}", error)

    def pause(self, project_id: str) -> DurableWorkflowJob:
        job = self.get_job(project_id)
        updated = job.model_copy(
            update={"status": WorkflowJobStatus.PAUSED, "updated_at": datetime.now(UTC).isoformat()}
        )
        return self._save(updated, "job.paused", f"stage={job.stage.value}")

    def resume(self, project_id: str) -> DurableWorkflowJob:
        job = self.get_job(project_id)
        updated = job.model_copy(
            update={
                "status": WorkflowJobStatus.RUNNING,
                "updated_at": datetime.now(UTC).isoformat(),
            }
        )
        return self._save(updated, "job.resumed", f"stage={job.stage.value}")

    def cancel(self, project_id: str) -> DurableWorkflowJob:
        job = self.get_job(project_id)
        updated = job.model_copy(
            update={
                "status": WorkflowJobStatus.CANCELLED,
                "updated_at": datetime.now(UTC).isoformat(),
            }
        )
        return self._save(updated, "job.cancelled", f"stage={job.stage.value}")

    def get_events(self, project_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT event_type, detail, created_at FROM workflow_events WHERE project_id = ? ORDER BY seq ASC",
                (project_id,),
            ).fetchall()
        return [{"event_type": r[0], "detail": r[1], "created_at": r[2]} for r in rows]

    def list_jobs(self, limit: int = 50) -> list[DurableWorkflowJob]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT payload_json FROM workflow_jobs ORDER BY rowid DESC LIMIT ?",
                (max(1, min(limit, 200)),),
            ).fetchall()
        return [DurableWorkflowJob.model_validate_json(r[0]) for r in rows]

    def get_stage_output(
        self, project_id: str, stage: WorkflowStage
    ) -> tuple[dict[str, Any], float] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT output_json, duration_s FROM workflow_stage_outputs WHERE project_id = ? AND stage = ?",
                (project_id, stage.value),
            ).fetchone()
        if row is None:
            return None
        parsed = json.loads(str(row[0]))
        return (parsed if isinstance(parsed, dict) else {"value": parsed}), float(row[1])

    def get_all_stage_outputs(self, project_id: str) -> dict[str, dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT stage, output_json FROM workflow_stage_outputs WHERE project_id = ?",
                (project_id,),
            ).fetchall()
        out: dict[str, dict[str, Any]] = {}
        for stage_name, raw_json in rows:
            parsed = json.loads(str(raw_json))
            out[str(stage_name)] = parsed if isinstance(parsed, dict) else {"value": parsed}
        return out

    def _save_stage_output(
        self,
        project_id: str,
        stage: WorkflowStage,
        output: dict[str, Any],
        duration_s: float,
    ) -> None:
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO workflow_stage_outputs (project_id, stage, output_json, duration_s, completed_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(project_id, stage) DO NOTHING
                """,
                (project_id, stage.value, json.dumps(output, default=str), duration_s, now),
            )
            conn.commit()

    def execute_stage(
        self,
        project_id: str,
        *,
        executors: dict[WorkflowStage, Callable[[DurableWorkflowJob], dict[str, Any]]],
        cost_usd: float = 0.0,
    ) -> tuple[DurableWorkflowJob, dict[str, Any]]:
        """Dispatch the real executor for the job's current stage once, then advance on success.

        Idempotent across crash/restart: if a persisted output already exists for the current
        stage (e.g., process died after stage output committed but before stage pointer advanced),
        the executor is NOT re-run; the cached output is reused and the pointer advances cleanly.
        """
        job = self.get_job(project_id)
        cached = self.get_stage_output(project_id, job.stage)
        if cached is not None:
            cached_output, cached_dur = cached
            timings = dict(job.stage_timings_s)
            timings[job.stage.value] = round(cached_dur, 4)
            repaired = job.model_copy(update={"stage_timings_s": timings})
            self._save(repaired, f"stage.replayed_checkpoint.{job.stage.value}", "skipped_duplicate")
            advanced = self.advance(project_id, cost_usd=0.0)
            return advanced, cached_output

        if job.stage not in executors:
            raise KeyError(f"No executor registered for stage '{job.stage.value}'")

        t0 = time.monotonic()
        try:
            output = executors[job.stage](job)
        except Exception as exc:
            self.record_failure(project_id, f"{job.stage.value}: {exc}")
            raise
        duration_s = round(time.monotonic() - t0, 4)

        self._save_stage_output(project_id, job.stage, output, duration_s)
        timings = dict(job.stage_timings_s)
        timings[job.stage.value] = duration_s
        timed_job = job.model_copy(update={"stage_timings_s": timings})
        self._save(timed_job, f"stage.executed.{job.stage.value}", str(output)[:500])
        advanced = self.advance(project_id, cost_usd=cost_usd)
        return advanced, output

    def run_all_stages(
        self,
        project_id: str,
        *,
        executors: dict[WorkflowStage, Callable[[DurableWorkflowJob], dict[str, Any]]],
    ) -> tuple[DurableWorkflowJob, dict[str, dict[str, Any]]]:
        """Execute every remaining stage in order through real stage executors without duplicating completed work."""
        outputs: dict[str, dict[str, Any]] = self.get_all_stage_outputs(project_id)
        job = self.get_job(project_id)
        while job.status == WorkflowJobStatus.RUNNING:
            stage_name = job.stage.value
            job, out = self.execute_stage(project_id, executors=executors)
            outputs[stage_name] = out
        return job, outputs

    def resume_from_checkpoint(
        self,
        project_id: str,
        *,
        executors: dict[WorkflowStage, Callable[[DurableWorkflowJob], dict[str, Any]]],
    ) -> tuple[DurableWorkflowJob, dict[str, dict[str, Any]]]:
        """Resume a paused or interrupted job from its exact checkpoint without re-running completed stages."""
        job = self.get_job(project_id)
        if job.status in {WorkflowJobStatus.CANCELLED, WorkflowJobStatus.DEAD_LETTER}:
            raise ValueError(f"Cannot resume job in terminal state '{job.status.value}'")
        if job.status == WorkflowJobStatus.COMPLETED:
            return job, self.get_all_stage_outputs(project_id)
        if job.status == WorkflowJobStatus.PAUSED:
            job = self.resume(project_id)
        else:
            self._save(
                job,
                "job.checkpoint_resumed",
                f"stage={job.stage.value} completed={len(job.completed_stages)}",
            )
        return self.run_all_stages(project_id, executors=executors)
