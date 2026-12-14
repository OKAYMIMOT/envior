"""Continuous Discovery & Portfolio Evolution Engine (PR 14).

Manages multiple independent Discovery/ENVIOR cycles, deduplicates already
investigated questions, revisits older opportunities when new evidence emerges,
tracks dependency/security updates, generates improvement PRs for existing
projects, and measures portfolio-level health and outcome attainment.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class PortfolioProject(BaseModel):
    model_config = ConfigDict(frozen=True)

    project_slug: str
    research_question: str
    target_metric: str
    measured_metric: float | None = None
    target_achieved: bool = False
    health_status: str = "healthy"
    pending_updates: list[str] = Field(default_factory=list)
    improvement_prs: list[str] = Field(default_factory=list)
    updated_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class PortfolioEvolutionEngine:
    """SQLite-backed portfolio tracker and continuous evolution scheduler."""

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
                CREATE TABLE IF NOT EXISTS investigated_questions (
                    fingerprint TEXT PRIMARY KEY,
                    question TEXT NOT NULL,
                    evidence_version INTEGER NOT NULL DEFAULT 1,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS portfolio_projects (
                    project_slug TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def _fingerprint(self, question: str) -> str:
        return " ".join(question.lower().split())

    def should_investigate(self, question: str, *, new_evidence_available: bool = False) -> bool:
        fp = self._fingerprint(question)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT evidence_version FROM investigated_questions WHERE fingerprint = ?", (fp,)
            ).fetchone()
        if row is None:
            return True
        return new_evidence_available

    def record_investigation(self, question: str) -> int:
        fp = self._fingerprint(question)
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT evidence_version FROM investigated_questions WHERE fingerprint = ?", (fp,)
            ).fetchone()
            next_ver = (row[0] + 1) if row is not None else 1
            conn.execute(
                """
                INSERT INTO investigated_questions (fingerprint, question, evidence_version, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(fingerprint) DO UPDATE SET
                    evidence_version = excluded.evidence_version,
                    updated_at = excluded.updated_at
                """,
                (fp, question, next_ver, now),
            )
            conn.commit()
        return next_ver

    def register_project(self, project: PortfolioProject) -> PortfolioProject:
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO portfolio_projects (project_slug, payload_json) VALUES (?, ?)",
                (project.project_slug, project.model_dump_json()),
            )
            conn.commit()
        return project

    def record_dependency_or_security_update(
        self, project_slug: str, update_summary: str
    ) -> PortfolioProject:
        proj = self.get_project(project_slug)
        updates = list(proj.pending_updates)
        prs = list(proj.improvement_prs)
        if update_summary not in updates:
            updates.append(update_summary)
            prs.append(f"PR-IMPROVE-{len(prs) + 1}: {update_summary}")
        updated = proj.model_copy(
            update={
                "pending_updates": updates,
                "improvement_prs": prs,
                "health_status": "needs_update",
                "updated_at": datetime.now(UTC).isoformat(),
            }
        )
        return self.register_project(updated)

    def record_outcome_measurement(
        self, project_slug: str, *, measured_metric: float, target_achieved: bool
    ) -> PortfolioProject:
        proj = self.get_project(project_slug)
        updated = proj.model_copy(
            update={
                "measured_metric": measured_metric,
                "target_achieved": target_achieved,
                "health_status": "healthy" if target_achieved else "underperforming",
                "updated_at": datetime.now(UTC).isoformat(),
            }
        )
        return self.register_project(updated)

    def get_project(self, project_slug: str) -> PortfolioProject:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM portfolio_projects WHERE project_slug = ?",
                (project_slug,),
            ).fetchone()
        if row is None:
            raise KeyError(f"Portfolio project '{project_slug}' not found")
        return PortfolioProject.model_validate_json(row[0])

    def portfolio_summary(self) -> dict[str, Any]:
        with self._connect() as conn:
            rows = conn.execute("SELECT payload_json FROM portfolio_projects").fetchall()
        projects = [PortfolioProject.model_validate_json(r[0]) for r in rows]
        return {
            "total_projects": len(projects),
            "targets_achieved": sum(1 for p in projects if p.target_achieved),
            "pending_improvement_prs": sum(len(p.improvement_prs) for p in projects),
            "projects": [json.loads(p.model_dump_json()) for p in projects],
        }
