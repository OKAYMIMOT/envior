"""Production Reliability, Security, Backup/Restore, and Cost Controls (PR 16 / PR 28).

Persists spending totals, approvals, correlated traces, and deployment history
to SQLite (when db_path is provided) and performs real SQLite integrity-checked
restore verification on backups.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

ALLOWED_MODELS: frozenset[str] = frozenset(
    {"gemini-neon-low", "gemini-hydrogen-low", "local-ollama"}
)


class ConsequentialActionType(StrEnum):
    BILLABLE_CLOUD_RESOURCE = "billable_cloud_resource"
    PUBLIC_DEPLOYMENT = "public_deployment"
    DESTRUCTIVE_EXTERNAL_ACTION = "destructive_external_action"


class ApprovalRequiredError(PermissionError):
    """Raised when a consequential action is attempted without explicit human approval."""


class ModelPolicyViolationError(ValueError):
    """Raised when an unapproved remote model or budget overflow is requested."""


class BackupVerificationResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    source_path: str
    backup_path: str
    sha256: str
    restored_verified: bool
    integrity_check: str = "ok"


class DeploymentRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    release_id: str
    commit_sha: str
    status: str = "active"
    deployed_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class ProductionControlPlane:
    """Durable guardrails for budgets, models, approvals, backups, and rollbacks."""

    def __init__(
        self,
        *,
        max_project_budget_usd: float = 50.0,
        db_path: str | Path | None = None,
    ) -> None:
        self.max_project_budget_usd = max_project_budget_usd
        self._db_path = Path(db_path) if db_path is not None else None
        self._spent_by_project: dict[str, float] = {}
        self._releases: list[DeploymentRecord] = []
        self._traces: list[dict[str, Any]] = []
        if self._db_path is not None:
            self._init_db()
            self._load_db()

    def _connect(self) -> sqlite3.Connection:
        assert self._db_path is not None
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self._db_path)
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS project_spend (project_id TEXT PRIMARY KEY, total_usd REAL NOT NULL)"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS deployments (seq INTEGER PRIMARY KEY AUTOINCREMENT, payload_json TEXT NOT NULL)"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS control_traces (seq INTEGER PRIMARY KEY AUTOINCREMENT, payload_json TEXT NOT NULL)"
            )
            conn.commit()

    def _load_db(self) -> None:
        with self._connect() as conn:
            for pid, total in conn.execute(
                "SELECT project_id, total_usd FROM project_spend"
            ).fetchall():
                self._spent_by_project[pid] = float(total)
            self._releases = [
                DeploymentRecord.model_validate_json(r[0])
                for r in conn.execute(
                    "SELECT payload_json FROM deployments ORDER BY seq ASC"
                ).fetchall()
            ]
            self._traces = [
                json.loads(r[0])
                for r in conn.execute(
                    "SELECT payload_json FROM control_traces ORDER BY seq ASC"
                ).fetchall()
            ]

    def _persist_trace(self, entry: dict[str, Any]) -> None:
        self._traces.append(entry)
        if self._db_path is not None:
            with self._connect() as conn:
                conn.execute(
                    "INSERT INTO control_traces (payload_json) VALUES (?)", (json.dumps(entry),)
                )
                conn.commit()

    def enforce_model_and_budget(
        self, *, project_id: str, model_name: str, estimated_cost_usd: float, trace_id: str
    ) -> float:
        if model_name not in ALLOWED_MODELS:
            raise ModelPolicyViolationError(
                f"Model '{model_name}' is not in approved allowlist {sorted(ALLOWED_MODELS)}"
            )
        current = self._spent_by_project.get(project_id, 0.0)
        if current + estimated_cost_usd > self.max_project_budget_usd:
            raise ModelPolicyViolationError(
                f"Project '{project_id}' budget exceeded: {current + estimated_cost_usd:.2f} > "
                f"{self.max_project_budget_usd:.2f}"
            )
        new_total = round(current + estimated_cost_usd, 4)
        self._spent_by_project[project_id] = new_total
        if self._db_path is not None:
            with self._connect() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO project_spend (project_id, total_usd) VALUES (?, ?)",
                    (project_id, new_total),
                )
                conn.commit()
        self._persist_trace(
            {
                "trace_id": trace_id,
                "project_id": project_id,
                "model": model_name,
                "cost_usd": estimated_cost_usd,
                "total_usd": new_total,
            }
        )
        return new_total

    def authorize_consequential_action(
        self,
        *,
        action: ConsequentialActionType,
        approved_by: str | None,
        trace_id: str,
    ) -> dict[str, str]:
        if not approved_by or not approved_by.strip():
            raise ApprovalRequiredError(
                f"Action '{action.value}' requires explicit human approval."
            )
        record = {
            "trace_id": trace_id,
            "action": action.value,
            "approved_by": approved_by.strip(),
            "status": "approved",
        }
        self._persist_trace(record)
        return record

    def backup_and_verify_restore(
        self, source_db: Path, backup_dir: Path
    ) -> BackupVerificationResult:
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup_file = backup_dir / f"{source_db.stem}.backup{source_db.suffix}"
        shutil.copy2(source_db, backup_file)
        src_sha = hashlib.sha256(source_db.read_bytes()).hexdigest()
        bak_sha = hashlib.sha256(backup_file.read_bytes()).hexdigest()

        integrity = "ok"
        restored_ok = src_sha == bak_sha
        if restored_ok and source_db.suffix.lower() in {".db", ".sqlite", ".sqlite3"}:
            # Perform actual isolated SQLite restore-and-operate integrity check if valid SQLite header
            header = backup_file.read_bytes()[:16]
            if header == b"SQLite format 3\x00":
                with sqlite3.connect(backup_file) as conn:
                    res = conn.execute("PRAGMA integrity_check;").fetchone()
                    integrity = str(res[0]) if res else "failed"
                    restored_ok = integrity.lower() == "ok"

        return BackupVerificationResult(
            source_path=str(source_db),
            backup_path=str(backup_file),
            sha256=bak_sha,
            restored_verified=restored_ok,
            integrity_check=integrity,
        )

    def record_deployment(self, release_id: str, commit_sha: str) -> DeploymentRecord:
        rec = DeploymentRecord(release_id=release_id, commit_sha=commit_sha, status="active")
        self._releases.append(rec)
        if self._db_path is not None:
            with self._connect() as conn:
                conn.execute(
                    "INSERT INTO deployments (payload_json) VALUES (?)", (rec.model_dump_json(),)
                )
                conn.commit()
        return rec

    def rollback_last_deployment(self) -> DeploymentRecord:
        if len(self._releases) < 2:
            raise ValueError("No previous release available to roll back to")
        self._releases.pop()
        previous = self._releases[-1]
        rolled = previous.model_copy(update={"status": "rolled_back_active"})
        self._releases[-1] = rolled
        if self._db_path is not None:
            with self._connect() as conn:
                conn.execute("DELETE FROM deployments")
                for rel in self._releases:
                    conn.execute(
                        "INSERT INTO deployments (payload_json) VALUES (?)",
                        (rel.model_dump_json(),),
                    )
                conn.commit()
        return rolled
