"""SQLite-backed store for Incident & On-Call Ops Portal."""

from __future__ import annotations

import os
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path

from app.models import SLA_MINUTES, EscalationPolicy, IncidentCreate, IncidentRead

DEFAULT_POLICIES: list[EscalationPolicy] = [
    EscalationPolicy(
        id="pol-core-sre",
        name="Core SRE 24x7",
        primary_oncall="oncall-primary",
        secondary_oncall="sre-lead-backup",
        escalate_after_minutes=15,
    ),
    EscalationPolicy(
        id="pol-data-platform",
        name="Data & Storage Ops",
        primary_oncall="data-oncall",
        secondary_oncall="vp-infra",
        escalate_after_minutes=30,
    ),
]


def _utcnow() -> datetime:
    return datetime.now(UTC)


class IncidentStore:
    def __init__(self, db_path: str | None = None) -> None:
        raw = db_path or os.getenv(
            "INCIDENT_PULSE_DB",
            str(Path(__file__).resolve().parent.parent / "incident_pulse.db"),
        )
        self.db_path = raw
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS incidents (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    service TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    status TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    runbook_url TEXT NOT NULL,
                    assignee TEXT NOT NULL,
                    escalation_level INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    resolved_at TEXT
                )
                """
            )
            conn.commit()

    def _to_read(self, row: sqlite3.Row) -> IncidentRead:
        sla_minutes = SLA_MINUTES.get(row["severity"], 60)
        created_dt = datetime.fromisoformat(row["created_at"])
        elapsed_min = int((_utcnow() - created_dt).total_seconds() // 60)
        remaining = max(0, sla_minutes - elapsed_min)
        breached = row["status"] != "resolved" and elapsed_min > sla_minutes
        return IncidentRead(
            id=row["id"],
            title=row["title"],
            service=row["service"],
            severity=row["severity"],
            status=row["status"],
            summary=row["summary"],
            runbook_url=row["runbook_url"],
            assignee=row["assignee"],
            escalation_level=row["escalation_level"],
            sla_minutes=sla_minutes,
            sla_remaining_minutes=remaining,
            sla_breached=breached,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            resolved_at=row["resolved_at"],
        )

    def create(self, payload: IncidentCreate) -> IncidentRead:
        now = _utcnow().isoformat()
        inc_id = f"INC-{uuid.uuid4().hex[:8].upper()}"
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO incidents
                (id, title, service, severity, status, summary, runbook_url, assignee, escalation_level, created_at, updated_at, resolved_at)
                VALUES (?, ?, ?, ?, 'triggered', ?, ?, ?, 1, ?, ?, NULL)
                """,
                (
                    inc_id,
                    payload.title,
                    payload.service,
                    payload.severity,
                    payload.summary,
                    payload.runbook_url,
                    payload.assignee,
                    now,
                    now,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM incidents WHERE id = ?", (inc_id,)).fetchone()
        assert row is not None
        return self._to_read(row)

    def list_all(self) -> list[IncidentRead]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM incidents ORDER BY created_at DESC").fetchall()
        return [self._to_read(r) for r in rows]

    def get(self, inc_id: str) -> IncidentRead | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM incidents WHERE id = ?", (inc_id,)).fetchone()
        return self._to_read(row) if row else None

    def acknowledge(self, inc_id: str) -> IncidentRead | None:
        now = _utcnow().isoformat()
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE incidents SET status = 'acknowledged', updated_at = ? WHERE id = ?",
                (now, inc_id),
            )
            conn.commit()
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM incidents WHERE id = ?", (inc_id,)).fetchone()
        return self._to_read(row) if row else None

    def escalate(self, inc_id: str) -> IncidentRead | None:
        now = _utcnow().isoformat()
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM incidents WHERE id = ?", (inc_id,)).fetchone()
            if row is None:
                return None
            next_level = int(row["escalation_level"]) + 1
            next_assignee = "sre-lead-backup" if next_level == 2 else "vp-engineering"
            conn.execute(
                """
                UPDATE incidents
                SET status = 'escalated', escalation_level = ?, assignee = ?, updated_at = ?
                WHERE id = ?
                """,
                (next_level, next_assignee, now, inc_id),
            )
            conn.commit()
            updated = conn.execute("SELECT * FROM incidents WHERE id = ?", (inc_id,)).fetchone()
        return self._to_read(updated) if updated else None

    def resolve(self, inc_id: str) -> IncidentRead | None:
        now = _utcnow().isoformat()
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE incidents SET status = 'resolved', resolved_at = ?, updated_at = ? WHERE id = ?",
                (now, now, inc_id),
            )
            conn.commit()
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM incidents WHERE id = ?", (inc_id,)).fetchone()
        return self._to_read(row) if row else None

    def export_postmortem(self, inc_id: str) -> str | None:
        inc = self.get(inc_id)
        if inc is None:
            return None
        return (
            f"# Post-Mortem Report: {inc.id} — {inc.title}\n\n"
            f"- **Service:** {inc.service}\n"
            f"- **Severity:** {inc.severity} (SLA: {inc.sla_minutes}m)\n"
            f"- **Final Status:** {inc.status}\n"
            f"- **Assignee / Escalation Level:** {inc.assignee} (L{inc.escalation_level})\n"
            f"- **Runbook:** {inc.runbook_url}\n"
            f"- **Created:** {inc.created_at}\n"
            f"- **Resolved:** {inc.resolved_at or 'In progress'}\n\n"
            f"## Summary\n{inc.summary or 'No summary recorded.'}\n\n"
            f"## Action Items\n- [ ] Verify automated alert threshold\n- [ ] Update runbook `{inc.runbook_url}`\n"
        )
