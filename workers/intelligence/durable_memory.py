"""Phase 4 PR T: Durable SQLite-backed Engineering Memory (separate from capability catalog)."""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

VALID_SCOPES = frozenset({"shared", "private_project", "private_user"})
VALID_PROMOTION_STATUSES = frozenset({"proposed", "promoted", "contradicted", "archived"})
HIGH_CONFIDENCE_THRESHOLD = 0.5


@dataclass(frozen=True)
class EngineeringLesson:
    """Durable record of engineering experience from building/integrating software."""

    lesson_id: str
    project_name: str
    requirement: str
    architecture: str
    selected_capabilities: tuple[str, ...] = field(default_factory=tuple)
    integration_decisions: tuple[str, ...] = field(default_factory=tuple)
    errors_encountered: tuple[str, ...] = field(default_factory=tuple)
    failed_approaches: tuple[str, ...] = field(default_factory=tuple)
    successful_fixes: tuple[str, ...] = field(default_factory=tuple)
    code_changes: tuple[str, ...] = field(default_factory=tuple)
    test_results: dict[str, Any] = field(default_factory=dict)
    security_results: dict[str, Any] = field(default_factory=dict)
    environment_requirements: dict[str, Any] = field(default_factory=dict)
    applicable_conditions: tuple[str, ...] = field(default_factory=tuple)
    known_failure_conditions: tuple[str, ...] = field(default_factory=tuple)
    evidence_refs: tuple[str, ...] = field(default_factory=tuple)
    verified: bool = False
    confidence: float = 0.5
    superseded_by: str | None = None
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    memory_type: str = "engineering_lesson"
    source: str = "agent"
    scope: str = "shared"
    promotion_status: str = "proposed"
    outcome_links: tuple[str, ...] = field(default_factory=tuple)
    expires_at: str | None = None
    revalidated_at: str | None = None
    contradicts: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class DurableEngineeringMemory:
    """SQLite-persisted store for engineering lessons, separate from the capability catalog."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(str(self.db_path))

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS engineering_lessons (
                    lesson_id TEXT PRIMARY KEY,
                    project_name TEXT NOT NULL,
                    requirement TEXT NOT NULL,
                    verified INTEGER NOT NULL,
                    confidence REAL NOT NULL,
                    superseded_by TEXT,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )

    def record_lesson(
        self,
        *,
        project_name: str,
        requirement: str,
        architecture: str,
        selected_capabilities: list[str] | None = None,
        integration_decisions: list[str] | None = None,
        errors_encountered: list[str] | None = None,
        failed_approaches: list[str] | None = None,
        successful_fixes: list[str] | None = None,
        code_changes: list[str] | None = None,
        test_results: dict[str, Any] | None = None,
        security_results: dict[str, Any] | None = None,
        environment_requirements: dict[str, Any] | None = None,
        applicable_conditions: list[str] | None = None,
        known_failure_conditions: list[str] | None = None,
        evidence_refs: list[str] | None = None,
        verified: bool = False,
        confidence: float = 0.5,
        memory_type: str = "engineering_lesson",
        source: str = "agent",
        scope: str = "shared",
        promotion_status: str | None = None,
        outcome_links: list[str] | None = None,
        expires_at: str | None = None,
        revalidated_at: str | None = None,
        contradicts: list[str] | None = None,
        created_at: str | None = None,
    ) -> EngineeringLesson:
        if not evidence_refs:
            raise ValueError("Every engineering lesson must reference supporting evidence_refs.")
        if scope not in VALID_SCOPES:
            raise ValueError(f"Invalid scope: {scope}. Must be one of {sorted(VALID_SCOPES)}.")

        clamped_confidence = max(0.0, min(1.0, float(confidence)))
        resolved_status = promotion_status or ("promoted" if verified else "proposed")
        if resolved_status not in VALID_PROMOTION_STATUSES:
            raise ValueError(f"Invalid promotion_status: {resolved_status}")

        links = tuple(outcome_links or ())
        if not verified and clamped_confidence > HIGH_CONFIDENCE_THRESHOLD:
            raise ValueError(
                "Unsupported or unverified claims cannot be stored as high-confidence memory (> 0.5)."
            )

        lesson = EngineeringLesson(
            lesson_id=f"mem_{uuid.uuid4().hex[:16]}",
            project_name=project_name,
            requirement=requirement,
            architecture=architecture,
            selected_capabilities=tuple(selected_capabilities or ()),
            integration_decisions=tuple(integration_decisions or ()),
            errors_encountered=tuple(errors_encountered or ()),
            failed_approaches=tuple(failed_approaches or ()),
            successful_fixes=tuple(successful_fixes or ()),
            code_changes=tuple(code_changes or ()),
            test_results=dict(test_results or {}),
            security_results=dict(security_results or {}),
            environment_requirements=dict(environment_requirements or {}),
            applicable_conditions=tuple(applicable_conditions or ()),
            known_failure_conditions=tuple(known_failure_conditions or ()),
            evidence_refs=tuple(evidence_refs),
            verified=verified,
            confidence=clamped_confidence,
            created_at=created_at or datetime.now(UTC).isoformat(),
            memory_type=memory_type,
            source=source,
            scope=scope,
            promotion_status=resolved_status,
            outcome_links=links,
            expires_at=expires_at,
            revalidated_at=revalidated_at,
            contradicts=tuple(contradicts or ()),
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO engineering_lessons
                (lesson_id, project_name, requirement, verified, confidence,
                 superseded_by, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    lesson.lesson_id,
                    lesson.project_name,
                    lesson.requirement,
                    1 if lesson.verified else 0,
                    lesson.confidence,
                    lesson.superseded_by,
                    json.dumps(lesson.to_dict()),
                    lesson.created_at,
                ),
            )
        return lesson

    def propose_lesson(
        self,
        *,
        project_name: str,
        requirement: str,
        architecture: str,
        evidence_refs: list[str],
        confidence: float = 0.4,
        scope: str = "shared",
        source: str = "agent",
        memory_type: str = "engineering_lesson",
        selected_capabilities: list[str] | None = None,
        successful_fixes: list[str] | None = None,
        failed_approaches: list[str] | None = None,
        outcome_links: list[str] | None = None,
        expires_at: str | None = None,
    ) -> EngineeringLesson:
        """Memory write policy: agents may propose memory, capped at low confidence until verified."""
        capped = min(float(confidence), HIGH_CONFIDENCE_THRESHOLD)
        return self.record_lesson(
            project_name=project_name,
            requirement=requirement,
            architecture=architecture,
            selected_capabilities=selected_capabilities,
            successful_fixes=successful_fixes,
            failed_approaches=failed_approaches,
            evidence_refs=evidence_refs,
            verified=False,
            confidence=capped,
            memory_type=memory_type,
            source=source,
            scope=scope,
            promotion_status="proposed",
            outcome_links=outcome_links,
            expires_at=expires_at,
        )

    def promote_lesson(
        self,
        lesson_id: str,
        *,
        outcome_links: list[str],
        confidence: float = 0.85,
        revalidated_at: str | None = None,
    ) -> dict[str, Any]:
        """Promote a proposed lesson only when backed by evidence_refs and verified outcome_links."""
        clean_links = [str(x).strip() for x in outcome_links if str(x).strip()]
        if not clean_links:
            raise ValueError(
                "Promotion requires at least one outcome_link (project, capability, source, test, incident, or measurable outcome)."
            )
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM engineering_lessons WHERE lesson_id = ?",
                (lesson_id,),
            ).fetchone()
            if not row:
                raise ValueError(f"Lesson not found: {lesson_id}")
            payload = json.loads(row[0])
            if not payload.get("evidence_refs"):
                raise ValueError("Unsupported claims without evidence_refs cannot be promoted.")
            clamped = max(0.0, min(1.0, float(confidence)))
            existing_links = list(payload.get("outcome_links") or [])
            merged_links = list(dict.fromkeys([*existing_links, *clean_links]))
            payload["verified"] = True
            payload["promotion_status"] = "promoted"
            payload["confidence"] = clamped
            payload["outcome_links"] = merged_links
            payload["revalidated_at"] = revalidated_at or datetime.now(UTC).isoformat()
            conn.execute(
                """
                UPDATE engineering_lessons
                SET verified = 1, confidence = ?, payload_json = ?
                WHERE lesson_id = ?
                """,
                (clamped, json.dumps(payload), lesson_id),
            )
        return payload

    def mark_contradiction(self, lesson_id: str, contradicting_lesson_id: str) -> None:
        """Retain both contradictory records and link them until resolved."""
        if lesson_id == contradicting_lesson_id:
            raise ValueError("A lesson cannot contradict itself.")
        with self._connect() as conn:
            for src_id, other_id in (
                (lesson_id, contradicting_lesson_id),
                (contradicting_lesson_id, lesson_id),
            ):
                row = conn.execute(
                    "SELECT payload_json FROM engineering_lessons WHERE lesson_id = ?",
                    (src_id,),
                ).fetchone()
                if not row:
                    raise ValueError(f"Lesson not found: {src_id}")
                payload = json.loads(row[0])
                existing = list(payload.get("contradicts") or [])
                if other_id not in existing:
                    existing.append(other_id)
                payload["contradicts"] = existing
                payload["promotion_status"] = "contradicted"
                conn.execute(
                    "UPDATE engineering_lessons SET payload_json = ? WHERE lesson_id = ?",
                    (json.dumps(payload), src_id),
                )

    def supersede_lesson(self, old_lesson_id: str, new_lesson_id: str) -> None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM engineering_lessons WHERE lesson_id = ?",
                (old_lesson_id,),
            ).fetchone()
            if not row:
                raise ValueError(f"Lesson not found: {old_lesson_id}")
            payload = json.loads(row[0])
            payload["superseded_by"] = new_lesson_id
            conn.execute(
                """
                UPDATE engineering_lessons
                SET superseded_by = ?, payload_json = ?
                WHERE lesson_id = ?
                """,
                (new_lesson_id, json.dumps(payload), old_lesson_id),
            )

    def query_lessons(
        self,
        *,
        query: str = "",
        verified_only: bool = True,
        include_superseded: bool = False,
        include_private: bool = False,
        scope: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        if verified_only:
            clauses.append("verified = 1")
        if not include_superseded:
            clauses.append("superseded_by IS NULL")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT payload_json FROM engineering_lessons {where} ORDER BY confidence DESC"
            ).fetchall()

        q = query.lower().strip()
        results: list[dict[str, Any]] = []
        for (raw,) in rows:
            item = json.loads(raw)
            item_scope = item.get("scope", "shared")
            if scope is not None:
                if item_scope != scope:
                    continue
            elif not include_private and item_scope != "shared":
                continue
            if q and q not in raw.lower():
                continue
            results.append(item)
        return results

    def export_memory(self, *, include_private: bool = False) -> dict[str, Any]:
        """Export memory entries and their linked evidence/outcomes."""
        entries = self.query_lessons(
            verified_only=False,
            include_superseded=True,
            include_private=include_private,
        )
        return {
            "exported_at": datetime.now(UTC).isoformat(),
            "include_private": include_private,
            "total_entries": len(entries),
            "entries": entries,
        }
