"""Persistent Engineering & Discovery Learning Flywheel (PR 13).

Connects Discovery research memory with ENVIOR engineering memory in durable
SQLite storage while keeping their schemas and responsibilities strictly
separated. Enforces evidence + security gates before promoting any new reusable
capability.
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class DiscoveryLesson(BaseModel):
    model_config = ConfigDict(frozen=True)

    lesson_id: str
    domain: str
    research_question: str
    rejected_hypotheses: list[str] = Field(default_factory=list)
    source_reliability_avg: float = Field(ge=0.0, le=1.0)
    opportunity_decision: str
    evidence_refs: list[str] = Field(min_length=1)
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class EngineeringLesson(BaseModel):
    model_config = ConfigDict(frozen=True)

    lesson_id: str
    project_slug: str
    domain: str
    rejected_architectures: list[str] = Field(default_factory=list)
    reused_components: list[str] = Field(default_factory=list)
    failed_builds_and_fixes: list[str] = Field(default_factory=list)
    security_findings: list[str] = Field(default_factory=list)
    measured_outcome: str
    user_feedback: str = ""
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class CapabilityPromotionCandidate(BaseModel):
    model_config = ConfigDict(frozen=True)

    capability_name: str
    source_project: str
    license_id: str
    provenance_sha256: str
    evidence_gate_passed: bool
    security_gate_passed: bool


class PersistentLearningFlywheel:
    """SQLite-backed flywheel separating Discovery memory, Engineering memory, and Promotions."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_db(self) -> None:
        with contextlib.closing(self._connect()) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS discovery_research_lessons (
                    lesson_id TEXT PRIMARY KEY,
                    domain TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS engineering_execution_lessons (
                    lesson_id TEXT PRIMARY KEY,
                    domain TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS promoted_capabilities (
                    capability_name TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def record_discovery_lesson(self, lesson: DiscoveryLesson) -> None:
        with contextlib.closing(self._connect()) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO discovery_research_lessons (lesson_id, domain, payload_json)
                VALUES (?, ?, ?)
                """,
                (lesson.lesson_id, lesson.domain.lower(), lesson.model_dump_json()),
            )
            conn.commit()

    def record_engineering_lesson(self, lesson: EngineeringLesson) -> None:
        with contextlib.closing(self._connect()) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO engineering_execution_lessons (lesson_id, domain, payload_json)
                VALUES (?, ?, ?)
                """,
                (lesson.lesson_id, lesson.domain.lower(), lesson.model_dump_json()),
            )
            conn.commit()

    def promote_capability(self, candidate: CapabilityPromotionCandidate) -> dict[str, Any]:
        if not (candidate.evidence_gate_passed and candidate.security_gate_passed):
            raise ValueError(
                f"Cannot promote unverified capability '{candidate.capability_name}': "
                "both evidence_gate_passed and security_gate_passed must be True."
            )
        with contextlib.closing(self._connect()) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO promoted_capabilities (capability_name, payload_json)
                VALUES (?, ?)
                """,
                (candidate.capability_name, candidate.model_dump_json()),
            )
            conn.commit()
        return candidate.model_dump(mode="json")

    def retrieve_lessons(self, *, domain: str) -> dict[str, list[dict[str, Any]]]:
        dom = domain.lower()
        with contextlib.closing(self._connect()) as conn:
            disc_rows = conn.execute(
                "SELECT payload_json FROM discovery_research_lessons WHERE domain = ?", (dom,)
            ).fetchall()
            eng_rows = conn.execute(
                "SELECT payload_json FROM engineering_execution_lessons WHERE domain = ?", (dom,)
            ).fetchall()
            cap_rows = conn.execute("SELECT payload_json FROM promoted_capabilities").fetchall()
        return {
            "discovery_lessons": [json.loads(r[0]) for r in disc_rows],
            "engineering_lessons": [json.loads(r[0]) for r in eng_rows],
            "promoted_capabilities": [json.loads(r[0]) for r in cap_rows],
        }
