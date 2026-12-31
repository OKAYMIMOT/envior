"""PR-V3-03: Unified Autonomous Brain connecting Control Plane, Local AI Bridge & Runner.

Unifies all ENVIOR autonomous execution surfaces behind one durable 5-phase contract:
  CONTEXT -> BUILD_REPAIR -> VERIFY -> DECISION -> LEARN_PROMOTE

Persists run telemetry in SQLite WAL and connects directly to PersistentLearningFlywheel
so every approved run compounds Engineering Memory and promotes verified L3 capabilities.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import sqlite3
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from packages.discovery_memory.learning_flywheel import (
    CapabilityPromotionCandidate,
    EngineeringLesson,
    PersistentLearningFlywheel,
)


class BrainStage(StrEnum):
    CONTEXT = "CONTEXT"
    BUILD_REPAIR = "BUILD_REPAIR"
    VERIFY = "VERIFY"
    DECISION = "DECISION"
    LEARN_PROMOTE = "LEARN_PROMOTE"


class UnifiedBrainRun(BaseModel):
    model_config = ConfigDict(frozen=True)

    run_id: str
    engine_source: str  # local_bridge | control_plane | autonomous_runner | mds
    repo_slug: str
    prompt: str
    stage: BrainStage = BrainStage.CONTEXT
    status: str = "running"
    identity_sha256: str = ""
    retrieved_files: list[str] = Field(default_factory=list)
    matched_capabilities: list[str] = Field(default_factory=list)
    repair_attempts: int = 0
    escalation_used: bool = False
    escalation_model: str = ""
    tests_passed: bool = False
    rule001_passed: bool = True
    promoted_capability: str | None = None
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    updated_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


def default_brain_db_path() -> Path:
    raw = os.environ.get("ENVIOR_UNIFIED_BRAIN_DB", "").strip()
    if raw:
        return Path(raw)
    return Path(__file__).resolve().parents[2] / "data" / "unified_brain.db"


class UnifiedAutonomousBrain:
    """Durable SQLite WAL coordinator shared across all ENVIOR autonomous engines."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = (db_path or default_brain_db_path()).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._flywheel = PersistentLearningFlywheel(self.db_path)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_db(self) -> None:
        with contextlib.closing(self._connect()) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS unified_brain_runs (
                    run_id TEXT PRIMARY KEY,
                    engine_source TEXT NOT NULL,
                    repo_slug TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def upsert_run(self, run: UnifiedBrainRun) -> UnifiedBrainRun:
        updated = run.model_copy(update={"updated_at": datetime.now(UTC).isoformat()})
        with contextlib.closing(self._connect()) as conn:
            conn.execute(
                """
                INSERT INTO unified_brain_runs
                    (run_id, engine_source, repo_slug, stage, status, created_at, updated_at, payload_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    stage = excluded.stage,
                    status = excluded.status,
                    updated_at = excluded.updated_at,
                    payload_json = excluded.payload_json
                """,
                (
                    updated.run_id,
                    updated.engine_source,
                    updated.repo_slug,
                    updated.stage.value,
                    updated.status,
                    updated.created_at,
                    updated.updated_at,
                    updated.model_dump_json(),
                ),
            )
            conn.commit()
        return updated

    def get_run(self, run_id: str) -> UnifiedBrainRun | None:
        with contextlib.closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT payload_json FROM unified_brain_runs WHERE run_id = ?", (run_id,)
            ).fetchone()
        if row is None:
            return None
        return UnifiedBrainRun.model_validate_json(str(row[0]))

    def list_runs(self, limit: int = 50) -> list[UnifiedBrainRun]:
        with contextlib.closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT payload_json FROM unified_brain_runs ORDER BY updated_at DESC LIMIT ?",
                (max(1, min(limit, 200)),),
            ).fetchall()
        return [UnifiedBrainRun.model_validate_json(str(r[0])) for r in rows]

    def record_approved_outcome(
        self,
        *,
        run_id: str,
        repo_slug: str,
        domain: str,
        reused_components: list[str],
        fixes_summary: list[str],
        capability_name: str,
        tests_passed: bool,
        rule001_passed: bool,
        security_passed: bool = True,
        license_id: str = "MIT",
    ) -> dict[str, Any]:
        """Execute LEARN_PROMOTE phase: persist EngineeringLesson and gate L3 capability promotion."""
        lesson_id = f"eng-{run_id}"
        lesson = EngineeringLesson(
            lesson_id=lesson_id,
            project_slug=repo_slug,
            domain=domain,
            reused_components=reused_components,
            failed_builds_and_fixes=fixes_summary,
            measured_outcome=(
                f"tests_passed={tests_passed}; rule001_passed={rule001_passed}; "
                f"security_passed={security_passed}"
            ),
        )
        self._flywheel.record_engineering_lesson(lesson)

        promoted: dict[str, Any] | None = None
        if tests_passed and rule001_passed and security_passed:
            prov_sha = hashlib.sha256(
                f"{repo_slug}:{run_id}:{capability_name}".encode()
            ).hexdigest()
            candidate = CapabilityPromotionCandidate(
                capability_name=capability_name,
                source_project=repo_slug,
                license_id=license_id,
                provenance_sha256=prov_sha,
                evidence_gate_passed=True,
                security_gate_passed=True,
            )
            promoted = self._flywheel.promote_capability(candidate)

        existing = self.get_run(run_id)
        if existing is not None:
            self.upsert_run(
                existing.model_copy(
                    update={
                        "stage": BrainStage.LEARN_PROMOTE,
                        "status": "approved_learned",
                        "promoted_capability": capability_name if promoted else None,
                    }
                )
            )
        return {
            "lesson_id": lesson_id,
            "promoted": promoted is not None,
            "promoted_capability": promoted,
        }

    def get_status(self) -> dict[str, Any]:
        """Return raw SQLite-backed unified telemetry across all connected engines."""
        runs = self.list_runs(limit=100)
        engines = sorted({r.engine_source for r in runs})
        with contextlib.closing(self._connect()) as conn:
            eng_lessons_count = int(
                conn.execute("SELECT COUNT(*) FROM engineering_execution_lessons").fetchone()[0]
            )
            promoted_count = int(
                conn.execute("SELECT COUNT(*) FROM promoted_capabilities").fetchone()[0]
            )
            total_runs = int(conn.execute("SELECT COUNT(*) FROM unified_brain_runs").fetchone()[0])
        return {
            "db_path": str(self.db_path),
            "total_runs": total_runs,
            "approved_runs": sum(1 for r in runs if "approved" in r.status or r.status == "pushed"),
            "rejected_runs": sum(1 for r in runs if "rejected" in r.status),
            "escalated_runs": sum(1 for r in runs if r.escalation_used),
            "engineering_lessons_count": eng_lessons_count,
            "promoted_capabilities_count": promoted_count,
            "engines_connected": engines,
            "recent_runs": [json.loads(r.model_dump_json()) for r in runs[:10]],
        }
