"""Durable workflow execution engine, worker-restart recovery, and reconciliation (P9-02).

Ensures local (SQLite + local queue) and production (RDS + SQS) workflows share
identical semantics for state ownership, idempotency, retries, pause/resume/cancel,
worker-restart recovery, and cross-backend conflict resolution.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from uuid import uuid4

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from packages.common_models.lifecycle import InvalidStateTransitionError
from packages.common_models.workflow_durability import (
    TERMINAL_WORKFLOW_STATES,
    ConflictResolutionStrategy,
    ConflictType,
    DurableEventContract,
    DurableEventType,
    DurableJobContract,
    ExecutionMode,
    ReconciliationAction,
    ReconciliationReport,
    RetryPolicy,
    StateBackend,
    StateConflict,
    StateDomain,
    StateSnapshot,
    WorkflowCheckpoint,
    WorkflowRecord,
    WorkflowStatus,
    assert_backend_owns_domain,
    validate_workflow_transition,
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.astimezone(UTC).isoformat()


def _parse_iso(raw: str | None) -> datetime | None:
    if not raw:
        return None
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


class WorkflowStore:
    """SQLAlchemy-backed durable workflow store supporting SQLite (local) and RDS (prod)."""

    def __init__(
        self,
        database_url: str,
        *,
        mode: ExecutionMode = ExecutionMode.LOCAL,
        backend: StateBackend | None = None,
    ) -> None:
        self.database_url = database_url
        self.mode = mode
        self.backend = backend or (
            StateBackend.SQLITE if mode == ExecutionMode.LOCAL else StateBackend.RDS
        )
        assert_backend_owns_domain(self.backend, StateDomain.WORKFLOW_STATE, self.mode)
        self._engine: Engine = create_engine(database_url, future=True)
        self._init_schema()

    def dispose(self) -> None:
        """Dispose underlying SQLAlchemy engine connections."""
        self._engine.dispose()

    def _init_schema(self) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS wf_workflows (
                        workflow_id VARCHAR(64) PRIMARY KEY,
                        job_id VARCHAR(64) NOT NULL,
                        name VARCHAR(128) NOT NULL,
                        job_type VARCHAR(64) NOT NULL,
                        target VARCHAR(255) NOT NULL DEFAULT '',
                        mode VARCHAR(32) NOT NULL,
                        backend VARCHAR(32) NOT NULL,
                        status VARCHAR(32) NOT NULL,
                        version INTEGER NOT NULL DEFAULT 1,
                        attempt_count INTEGER NOT NULL DEFAULT 0,
                        max_attempts INTEGER NOT NULL DEFAULT 3,
                        idempotency_key VARCHAR(128) NOT NULL UNIQUE,
                        steps_json TEXT NOT NULL DEFAULT '[]',
                        payload_json TEXT NOT NULL DEFAULT '{}',
                        checkpoint_json TEXT NOT NULL DEFAULT '{}',
                        retry_policy_json TEXT NOT NULL DEFAULT '{}',
                        lease_ttl_seconds INTEGER NOT NULL DEFAULT 60,
                        lease_owner VARCHAR(128),
                        lease_expires_at VARCHAR(64),
                        last_error TEXT NOT NULL DEFAULT '',
                        pause_reason TEXT NOT NULL DEFAULT '',
                        cancel_reason TEXT NOT NULL DEFAULT '',
                        created_at VARCHAR(64) NOT NULL,
                        updated_at VARCHAR(64) NOT NULL
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS wf_events (
                        event_id VARCHAR(64) PRIMARY KEY,
                        workflow_id VARCHAR(64) NOT NULL,
                        job_id VARCHAR(64) NOT NULL DEFAULT '',
                        sequence_no INTEGER NOT NULL,
                        event_type VARCHAR(64) NOT NULL,
                        idempotency_key VARCHAR(128) NOT NULL UNIQUE,
                        payload_json TEXT NOT NULL DEFAULT '{}',
                        source_backend VARCHAR(32) NOT NULL,
                        prev_hash VARCHAR(128) NOT NULL DEFAULT '',
                        event_hash VARCHAR(128) NOT NULL,
                        emitted_at VARCHAR(64) NOT NULL
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS wf_side_effects (
                        workflow_id VARCHAR(64) NOT NULL,
                        side_effect_key VARCHAR(128) NOT NULL,
                        result_json TEXT NOT NULL DEFAULT '{}',
                        committed_at VARCHAR(64) NOT NULL,
                        PRIMARY KEY (workflow_id, side_effect_key)
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS wf_local_queue (
                        message_id VARCHAR(64) PRIMARY KEY,
                        workflow_id VARCHAR(64) NOT NULL,
                        job_id VARCHAR(64) NOT NULL,
                        body_json TEXT NOT NULL,
                        visible_at VARCHAR(64) NOT NULL,
                        created_at VARCHAR(64) NOT NULL
                    )
                    """
                )
            )

    def _row_to_record(self, row: Any) -> WorkflowRecord:
        cp_raw = json.loads(row["checkpoint_json"] or "{}")
        checkpoint = WorkflowCheckpoint.model_validate(cp_raw) if cp_raw else WorkflowCheckpoint()
        return WorkflowRecord(
            workflow_id=str(row["workflow_id"]),
            job_id=str(row["job_id"]),
            name=str(row["name"]),
            job_type=str(row["job_type"]),
            target=str(row["target"] or ""),
            mode=ExecutionMode(str(row["mode"])),
            backend=StateBackend(str(row["backend"])),
            status=WorkflowStatus(str(row["status"])),
            version=int(row["version"]),
            attempt_count=int(row["attempt_count"]),
            max_attempts=int(row["max_attempts"]),
            idempotency_key=str(row["idempotency_key"]),
            steps=list(json.loads(row["steps_json"] or "[]")),
            payload=dict(json.loads(row["payload_json"] or "{}")),
            checkpoint=checkpoint,
            lease_owner=row["lease_owner"],
            lease_expires_at=_parse_iso(row["lease_expires_at"]),
            last_error=str(row["last_error"] or ""),
            pause_reason=str(row["pause_reason"] or ""),
            cancel_reason=str(row["cancel_reason"] or ""),
            created_at=_parse_iso(row["created_at"]) or _utcnow(),
            updated_at=_parse_iso(row["updated_at"]) or _utcnow(),
        )

    def get_workflow(self, workflow_id: str) -> WorkflowRecord | None:
        with self._engine.begin() as conn:
            row = (
                conn.execute(
                    text("SELECT * FROM wf_workflows WHERE workflow_id = :wid"),
                    {"wid": workflow_id},
                )
                .mappings()
                .first()
            )
            return self._row_to_record(row) if row is not None else None

    def get_by_idempotency_key(self, idempotency_key: str) -> WorkflowRecord | None:
        with self._engine.begin() as conn:
            row = (
                conn.execute(
                    text("SELECT * FROM wf_workflows WHERE idempotency_key = :ikey"),
                    {"ikey": idempotency_key},
                )
                .mappings()
                .first()
            )
            return self._row_to_record(row) if row is not None else None

    def list_workflows(
        self,
        *,
        status: WorkflowStatus | None = None,
        mode: ExecutionMode | None = None,
        limit: int = 100,
    ) -> list[WorkflowRecord]:
        clauses: list[str] = []
        params: dict[str, Any] = {"limit": limit}
        if status is not None:
            clauses.append("status = :status")
            params["status"] = status.value
        if mode is not None:
            clauses.append("mode = :mode")
            params["mode"] = mode.value
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM wf_workflows {where_sql} ORDER BY created_at DESC LIMIT :limit"
        with self._engine.begin() as conn:
            rows = conn.execute(text(sql), params).mappings().all()
            return [self._row_to_record(r) for r in rows]

    def get_retry_policy(self, workflow_id: str) -> RetryPolicy:
        with self._engine.begin() as conn:
            raw = conn.execute(
                text("SELECT retry_policy_json FROM wf_workflows WHERE workflow_id = :wid"),
                {"wid": workflow_id},
            ).scalar()
            if not raw:
                return RetryPolicy()
            return RetryPolicy.model_validate(json.loads(str(raw)))

    def get_lease_ttl(self, workflow_id: str) -> int:
        with self._engine.begin() as conn:
            raw = conn.execute(
                text("SELECT lease_ttl_seconds FROM wf_workflows WHERE workflow_id = :wid"),
                {"wid": workflow_id},
            ).scalar()
            return int(raw) if raw is not None else 60

    def append_event(
        self,
        workflow_id: str,
        *,
        job_id: str,
        event_type: DurableEventType,
        idempotency_key: str,
        payload: dict[str, Any] | None = None,
    ) -> DurableEventContract:
        assert_backend_owns_domain(self.backend, StateDomain.EVENT_LOG, self.mode)
        with self._engine.begin() as conn:
            existing = (
                conn.execute(
                    text("SELECT * FROM wf_events WHERE idempotency_key = :ikey"),
                    {"ikey": idempotency_key},
                )
                .mappings()
                .first()
            )
            if existing is not None:
                return self._row_to_event(existing)

            last = (
                conn.execute(
                    text(
                        "SELECT sequence_no, event_hash FROM wf_events "
                        "WHERE workflow_id = :wid ORDER BY sequence_no DESC LIMIT 1"
                    ),
                    {"wid": workflow_id},
                )
                .mappings()
                .first()
            )
            next_seq = (int(last["sequence_no"]) + 1) if last is not None else 1
            prev_hash = str(last["event_hash"]) if last is not None else ""
            evt = DurableEventContract(
                workflow_id=workflow_id,
                job_id=job_id,
                sequence_no=next_seq,
                event_type=event_type,
                idempotency_key=idempotency_key,
                payload=payload or {},
                source_backend=self.backend,
                prev_hash=prev_hash,
            )
            evt.event_hash = evt.compute_hash()
            conn.execute(
                text(
                    """
                    INSERT INTO wf_events (
                        event_id, workflow_id, job_id, sequence_no, event_type,
                        idempotency_key, payload_json, source_backend, prev_hash,
                        event_hash, emitted_at
                    ) VALUES (
                        :event_id, :workflow_id, :job_id, :sequence_no, :event_type,
                        :idempotency_key, :payload_json, :source_backend, :prev_hash,
                        :event_hash, :emitted_at
                    )
                    """
                ),
                {
                    "event_id": evt.event_id,
                    "workflow_id": evt.workflow_id,
                    "job_id": evt.job_id,
                    "sequence_no": evt.sequence_no,
                    "event_type": evt.event_type.value,
                    "idempotency_key": evt.idempotency_key,
                    "payload_json": json.dumps(evt.payload),
                    "source_backend": evt.source_backend.value,
                    "prev_hash": evt.prev_hash,
                    "event_hash": evt.event_hash,
                    "emitted_at": _iso(evt.emitted_at),
                },
            )
            return evt

    def _row_to_event(self, row: Any) -> DurableEventContract:
        return DurableEventContract(
            event_id=str(row["event_id"]),
            workflow_id=str(row["workflow_id"]),
            job_id=str(row["job_id"] or ""),
            sequence_no=int(row["sequence_no"]),
            event_type=DurableEventType(str(row["event_type"])),
            idempotency_key=str(row["idempotency_key"]),
            payload=dict(json.loads(row["payload_json"] or "{}")),
            source_backend=StateBackend(str(row["source_backend"])),
            prev_hash=str(row["prev_hash"] or ""),
            event_hash=str(row["event_hash"]),
            emitted_at=_parse_iso(row["emitted_at"]) or _utcnow(),
        )

    def get_events(self, workflow_id: str) -> list[DurableEventContract]:
        with self._engine.begin() as conn:
            rows = (
                conn.execute(
                    text(
                        "SELECT * FROM wf_events WHERE workflow_id = :wid "
                        "ORDER BY sequence_no ASC"
                    ),
                    {"wid": workflow_id},
                )
                .mappings()
                .all()
            )
            return [self._row_to_event(r) for r in rows]

    def verify_event_chain(self, workflow_id: str) -> bool:
        """Verify cryptographic hash-chain integrity for a workflow's event log."""
        events = self.get_events(workflow_id)
        expected_prev = ""
        for idx, evt in enumerate(events, start=1):
            if evt.sequence_no != idx:
                return False
            if evt.prev_hash != expected_prev:
                return False
            if evt.event_hash != evt.compute_hash():
                return False
            expected_prev = evt.event_hash
        return True

    def create_workflow(self, contract: DurableJobContract) -> tuple[WorkflowRecord, bool]:
        """Idempotently persist a durable workflow contract. Returns (record, created)."""
        assert_backend_owns_domain(self.backend, StateDomain.WORKFLOW_STATE, self.mode)
        existing = self.get_by_idempotency_key(contract.idempotency_key)
        if existing is not None:
            return existing, False

        now = _utcnow()
        cp = WorkflowCheckpoint(updated_at=now)
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO wf_workflows (
                        workflow_id, job_id, name, job_type, target, mode, backend,
                        status, version, attempt_count, max_attempts, idempotency_key,
                        steps_json, payload_json, checkpoint_json, retry_policy_json,
                        lease_ttl_seconds, lease_owner, lease_expires_at, last_error,
                        pause_reason, cancel_reason, created_at, updated_at
                    ) VALUES (
                        :workflow_id, :job_id, :name, :job_type, :target, :mode, :backend,
                        :status, 1, 0, :max_attempts, :idempotency_key,
                        :steps_json, :payload_json, :checkpoint_json, :retry_policy_json,
                        :lease_ttl_seconds, NULL, NULL, '', '', '', :created_at, :updated_at
                    )
                    """
                ),
                {
                    "workflow_id": contract.workflow_id,
                    "job_id": contract.job_id,
                    "name": contract.name,
                    "job_type": contract.job_type,
                    "target": contract.target,
                    "mode": self.mode.value,
                    "backend": self.backend.value,
                    "status": WorkflowStatus.QUEUED.value,
                    "max_attempts": contract.retry_policy.max_attempts,
                    "idempotency_key": contract.idempotency_key,
                    "steps_json": json.dumps(contract.steps),
                    "payload_json": json.dumps(contract.payload),
                    "checkpoint_json": cp.model_dump_json(),
                    "retry_policy_json": contract.retry_policy.model_dump_json(),
                    "lease_ttl_seconds": contract.lease_ttl_seconds,
                    "created_at": _iso(now),
                    "updated_at": _iso(now),
                },
            )
        self.append_event(
            contract.workflow_id,
            job_id=contract.job_id,
            event_type=DurableEventType.WORKFLOW_CREATED,
            idempotency_key=f"create:{contract.idempotency_key}",
            payload={"name": contract.name, "steps": contract.steps},
        )
        rec = self.get_workflow(contract.workflow_id)
        assert rec is not None
        return rec, True

    def claim_workflow(
        self,
        workflow_id: str,
        worker_id: str,
        *,
        now: datetime | None = None,
    ) -> WorkflowRecord | None:
        """Atomically claim a QUEUED workflow with optimistic concurrency + lease."""
        assert_backend_owns_domain(self.backend, StateDomain.WORKFLOW_STATE, self.mode)
        ts = now or _utcnow()
        rec = self.get_workflow(workflow_id)
        if rec is None or rec.status != WorkflowStatus.QUEUED:
            return None
        if rec.attempt_count >= rec.max_attempts:
            return None

        ttl = self.get_lease_ttl(workflow_id)
        lease_exp = ts + timedelta(seconds=ttl)
        new_attempt = rec.attempt_count + 1
        new_version = rec.version + 1

        with self._engine.begin() as conn:
            res = conn.execute(
                text(
                    """
                    UPDATE wf_workflows
                    SET status = :running,
                        version = :new_version,
                        attempt_count = :attempt,
                        lease_owner = :worker_id,
                        lease_expires_at = :lease_exp,
                        updated_at = :now
                    WHERE workflow_id = :wid
                      AND status = :queued
                      AND version = :expected_version
                    """
                ),
                {
                    "running": WorkflowStatus.RUNNING.value,
                    "new_version": new_version,
                    "attempt": new_attempt,
                    "worker_id": worker_id,
                    "lease_exp": _iso(lease_exp),
                    "now": _iso(ts),
                    "wid": workflow_id,
                    "queued": WorkflowStatus.QUEUED.value,
                    "expected_version": rec.version,
                },
            )
            if res.rowcount != 1:
                return None

        self.append_event(
            workflow_id,
            job_id=rec.job_id,
            event_type=DurableEventType.WORKFLOW_CLAIMED,
            idempotency_key=f"claim:{workflow_id}:v{new_version}",
            payload={"worker_id": worker_id, "attempt": new_attempt},
        )
        return self.get_workflow(workflow_id)

    def get_side_effect(
        self, workflow_id: str, side_effect_key: str
    ) -> dict[str, Any] | None:
        """Check immutable side-effect ledger before executing an external action."""
        with self._engine.begin() as conn:
            row = (
                conn.execute(
                    text(
                        "SELECT result_json FROM wf_side_effects "
                        "WHERE workflow_id = :wid AND side_effect_key = :skey"
                    ),
                    {"wid": workflow_id, "skey": side_effect_key},
                )
                .mappings()
                .first()
            )
            if row is None:
                return None
            return dict(json.loads(row["result_json"] or "{}"))

    def commit_side_effect_and_checkpoint(
        self,
        workflow_id: str,
        *,
        side_effect_key: str,
        result: dict[str, Any],
        checkpoint: WorkflowCheckpoint,
    ) -> WorkflowRecord:
        """Atomically persist side-effect ledger entry and workflow checkpoint."""
        assert_backend_owns_domain(self.backend, StateDomain.SIDE_EFFECT_LEDGER, self.mode)
        assert_backend_owns_domain(self.backend, StateDomain.CHECKPOINT, self.mode)
        now = _utcnow()
        checkpoint.updated_at = now

        with self._engine.begin() as conn:
            existing = conn.execute(
                text(
                    "SELECT 1 FROM wf_side_effects "
                    "WHERE workflow_id = :wid AND side_effect_key = :skey"
                ),
                {"wid": workflow_id, "skey": side_effect_key},
            ).scalar()
            if existing is None:
                conn.execute(
                    text(
                        """
                        INSERT INTO wf_side_effects (
                            workflow_id, side_effect_key, result_json, committed_at
                        ) VALUES (:wid, :skey, :result_json, :now)
                        """
                    ),
                    {
                        "wid": workflow_id,
                        "skey": side_effect_key,
                        "result_json": json.dumps(result),
                        "now": _iso(now),
                    },
                )
            conn.execute(
                text(
                    """
                    UPDATE wf_workflows
                    SET checkpoint_json = :cp,
                        version = version + 1,
                        updated_at = :now
                    WHERE workflow_id = :wid
                    """
                ),
                {
                    "cp": checkpoint.model_dump_json(),
                    "now": _iso(now),
                    "wid": workflow_id,
                },
            )
        rec = self.get_workflow(workflow_id)
        assert rec is not None
        self.append_event(
            workflow_id,
            job_id=rec.job_id,
            event_type=DurableEventType.STEP_COMMITTED,
            idempotency_key=f"step:{workflow_id}:{side_effect_key}",
            payload={
                "side_effect_key": side_effect_key,
                "step_index": checkpoint.step_index,
            },
        )
        return rec

    def transition_status(
        self,
        workflow_id: str,
        target_status: WorkflowStatus,
        *,
        expected_status: WorkflowStatus | None = None,
        last_error: str | None = None,
        pause_reason: str | None = None,
        cancel_reason: str | None = None,
        clear_lease: bool = True,
        event_type: DurableEventType | None = None,
        event_payload: dict[str, Any] | None = None,
    ) -> WorkflowRecord:
        """Validate and atomically apply a workflow lifecycle transition."""
        assert_backend_owns_domain(self.backend, StateDomain.WORKFLOW_STATE, self.mode)
        rec = self.get_workflow(workflow_id)
        if rec is None:
            raise KeyError(f"Workflow '{workflow_id}' not found.")
        if expected_status is not None and rec.status != expected_status:
            return rec
        validate_workflow_transition(rec.status, target_status)

        now = _utcnow()
        new_version = rec.version + 1
        with self._engine.begin() as conn:
            res = conn.execute(
                text(
                    """
                    UPDATE wf_workflows
                    SET status = :target,
                        version = :new_version,
                        lease_owner = :lease_owner,
                        lease_expires_at = :lease_exp,
                        last_error = :last_error,
                        pause_reason = :pause_reason,
                        cancel_reason = :cancel_reason,
                        updated_at = :now
                    WHERE workflow_id = :wid AND version = :expected_version
                    """
                ),
                {
                    "target": target_status.value,
                    "new_version": new_version,
                    "lease_owner": None if clear_lease else rec.lease_owner,
                    "lease_exp": None if clear_lease else _iso(rec.lease_expires_at),
                    "last_error": rec.last_error if last_error is None else last_error,
                    "pause_reason": (
                        rec.pause_reason if pause_reason is None else pause_reason
                    ),
                    "cancel_reason": (
                        rec.cancel_reason if cancel_reason is None else cancel_reason
                    ),
                    "now": _iso(now),
                    "wid": workflow_id,
                    "expected_version": rec.version,
                },
            )
            if res.rowcount != 1:
                latest = self.get_workflow(workflow_id)
                assert latest is not None
                return latest

        if event_type is not None:
            self.append_event(
                workflow_id,
                job_id=rec.job_id,
                event_type=event_type,
                idempotency_key=f"tr:{workflow_id}:v{new_version}:{event_type.value}",
                payload=event_payload or {"status": target_status.value},
            )
        updated = self.get_workflow(workflow_id)
        assert updated is not None
        return updated

    def export_snapshots(self, *, now: datetime | None = None) -> list[StateSnapshot]:
        """Export current workflows as StateSnapshots for cross-backend reconciliation."""
        ts = now or _utcnow()
        snapshots: list[StateSnapshot] = []
        for wf in self.list_workflows(limit=1000):
            expired = bool(
                wf.status == WorkflowStatus.RUNNING
                and wf.lease_expires_at is not None
                and wf.lease_expires_at <= ts
            )
            snapshots.append(
                StateSnapshot(
                    backend=self.backend,
                    workflow_id=wf.workflow_id,
                    status=wf.status,
                    version=wf.version,
                    attempt_count=wf.attempt_count,
                    step_index=wf.checkpoint.step_index,
                    completed_steps=list(wf.checkpoint.completed_steps),
                    lease_expired=expired,
                    updated_at=wf.updated_at,
                )
            )
        return snapshots

    def list_side_effects(self, workflow_id: str) -> dict[str, dict[str, Any]]:
        """Return all committed side effects for a workflow (used during migration)."""
        with self._engine.begin() as conn:
            rows = (
                conn.execute(
                    text(
                        "SELECT side_effect_key, result_json FROM wf_side_effects "
                        "WHERE workflow_id = :wid"
                    ),
                    {"wid": workflow_id},
                )
                .mappings()
                .all()
            )
            return {
                str(r["side_effect_key"]): dict(json.loads(r["result_json"] or "{}"))
                for r in rows
            }

    def upsert_migrated_workflow(
        self,
        record: WorkflowRecord,
        side_effects: dict[str, dict[str, Any]],
    ) -> WorkflowRecord:
        """Write a reconciled workflow record and its side-effect ledger into this store."""
        assert_backend_owns_domain(self.backend, StateDomain.WORKFLOW_STATE, self.mode)
        now = _utcnow()
        with self._engine.begin() as conn:
            existing = conn.execute(
                text("SELECT 1 FROM wf_workflows WHERE workflow_id = :wid"),
                {"wid": record.workflow_id},
            ).scalar()
            if existing is None:
                conn.execute(
                    text(
                        """
                        INSERT INTO wf_workflows (
                            workflow_id, job_id, name, job_type, target, mode, backend,
                            status, version, attempt_count, max_attempts, idempotency_key,
                            steps_json, payload_json, checkpoint_json, retry_policy_json,
                            lease_ttl_seconds, lease_owner, lease_expires_at, last_error,
                            pause_reason, cancel_reason, created_at, updated_at
                        ) VALUES (
                            :workflow_id, :job_id, :name, :job_type, :target, :mode, :backend,
                            :status, :version, :attempt_count, :max_attempts, :idempotency_key,
                            :steps_json, :payload_json, :checkpoint_json, :retry_policy_json,
                            60, :lease_owner, :lease_expires_at, :last_error,
                            :pause_reason, :cancel_reason, :created_at, :updated_at
                        )
                        """
                    ),
                    {
                        "workflow_id": record.workflow_id,
                        "job_id": record.job_id,
                        "name": record.name,
                        "job_type": record.job_type,
                        "target": record.target,
                        "mode": self.mode.value,
                        "backend": self.backend.value,
                        "status": record.status.value,
                        "version": record.version,
                        "attempt_count": record.attempt_count,
                        "max_attempts": record.max_attempts,
                        "idempotency_key": record.idempotency_key,
                        "steps_json": json.dumps(record.steps),
                        "payload_json": json.dumps(record.payload),
                        "checkpoint_json": record.checkpoint.model_dump_json(),
                        "retry_policy_json": RetryPolicy(
                            max_attempts=record.max_attempts
                        ).model_dump_json(),
                        "lease_owner": record.lease_owner,
                        "lease_expires_at": _iso(record.lease_expires_at),
                        "last_error": record.last_error,
                        "pause_reason": record.pause_reason,
                        "cancel_reason": record.cancel_reason,
                        "created_at": _iso(record.created_at),
                        "updated_at": _iso(now),
                    },
                )
            else:
                conn.execute(
                    text(
                        """
                        UPDATE wf_workflows
                        SET status = :status,
                            version = :version,
                            attempt_count = :attempt_count,
                            checkpoint_json = :checkpoint_json,
                            last_error = :last_error,
                            updated_at = :updated_at
                        WHERE workflow_id = :workflow_id
                        """
                    ),
                    {
                        "status": record.status.value,
                        "version": record.version,
                        "attempt_count": record.attempt_count,
                        "checkpoint_json": record.checkpoint.model_dump_json(),
                        "last_error": record.last_error,
                        "updated_at": _iso(now),
                        "workflow_id": record.workflow_id,
                    },
                )

            for skey, sres in side_effects.items():
                has_se = conn.execute(
                    text(
                        "SELECT 1 FROM wf_side_effects "
                        "WHERE workflow_id = :wid AND side_effect_key = :skey"
                    ),
                    {"wid": record.workflow_id, "skey": skey},
                ).scalar()
                if has_se is None:
                    conn.execute(
                        text(
                            """
                            INSERT INTO wf_side_effects (
                                workflow_id, side_effect_key, result_json, committed_at
                            ) VALUES (:wid, :skey, :res, :now)
                            """
                        ),
                        {
                            "wid": record.workflow_id,
                            "skey": skey,
                            "res": json.dumps(sres),
                            "now": _iso(now),
                        },
                    )
        migrated = self.get_workflow(record.workflow_id)
        assert migrated is not None
        return migrated


# --- Queue Adapters (Local SQLite Queue & Production SQS) ---


@dataclass(frozen=True)
class QueueMessage:
    """Normalized queue message envelope shared by local and SQS adapters."""

    message_id: str
    receipt_handle: str
    body: dict[str, Any]


class QueueAdapter(Protocol):
    """Transport protocol for at-least-once workflow message delivery."""

    def enqueue(self, workflow_id: str, job_id: str, payload: dict[str, Any]) -> str: ...

    def receive(self, max_messages: int = 1) -> list[QueueMessage]: ...

    def delete(self, receipt_handle: str) -> None: ...

    def peek_snapshots(self) -> list[StateSnapshot]: ...


class LocalQueueAdapter:
    """SQLite-backed durable queue so local queued deliveries survive restarts."""

    def __init__(self, store: WorkflowStore) -> None:
        self._store = store

    def enqueue(self, workflow_id: str, job_id: str, payload: dict[str, Any]) -> str:
        msg_id = f"lmsg-{uuid4().hex[:12]}"
        now = _iso(_utcnow())
        body = {"workflow_id": workflow_id, "job_id": job_id, **payload}
        with self._store._engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO wf_local_queue (
                        message_id, workflow_id, job_id, body_json, visible_at, created_at
                    ) VALUES (:mid, :wid, :jid, :body, :vis, :created)
                    """
                ),
                {
                    "mid": msg_id,
                    "wid": workflow_id,
                    "jid": job_id,
                    "body": json.dumps(body),
                    "vis": now,
                    "created": now,
                },
            )
        return msg_id

    def receive(self, max_messages: int = 1) -> list[QueueMessage]:
        with self._store._engine.begin() as conn:
            rows = (
                conn.execute(
                    text(
                        "SELECT message_id, body_json FROM wf_local_queue "
                        "ORDER BY created_at ASC LIMIT :lim"
                    ),
                    {"lim": max_messages},
                )
                .mappings()
                .all()
            )
            return [
                QueueMessage(
                    message_id=str(r["message_id"]),
                    receipt_handle=str(r["message_id"]),
                    body=dict(json.loads(r["body_json"])),
                )
                for r in rows
            ]

    def delete(self, receipt_handle: str) -> None:
        with self._store._engine.begin() as conn:
            conn.execute(
                text("DELETE FROM wf_local_queue WHERE message_id = :mid"),
                {"mid": receipt_handle},
            )

    def peek_snapshots(self) -> list[StateSnapshot]:
        with self._store._engine.begin() as conn:
            rows = (
                conn.execute(
                    text("SELECT message_id, workflow_id, created_at FROM wf_local_queue")
                )
                .mappings()
                .all()
            )
            return [
                StateSnapshot(
                    backend=StateBackend.SQLITE,
                    workflow_id=str(r["workflow_id"]),
                    status=WorkflowStatus.QUEUED,
                    version=1,
                    queue_message_id=str(r["message_id"]),
                    updated_at=_parse_iso(r["created_at"]) or _utcnow(),
                )
                for r in rows
            ]


class InMemorySQSClient:
    """SQS-compatible client implementing send_message/receive_message/delete_message."""

    def __init__(self) -> None:
        self._queues: dict[str, list[dict[str, str]]] = {}

    def send_message(self, *, QueueUrl: str, MessageBody: str) -> dict[str, str]:
        msg_id = f"sqs-{uuid4().hex[:12]}"
        receipt = f"rcpt-{uuid4().hex[:12]}"
        self._queues.setdefault(QueueUrl, []).append(
            {"MessageId": msg_id, "ReceiptHandle": receipt, "Body": MessageBody}
        )
        return {"MessageId": msg_id}

    def receive_message(
        self,
        *,
        QueueUrl: str,
        MaxNumberOfMessages: int = 1,
        WaitTimeSeconds: int = 0,
    ) -> dict[str, list[dict[str, str]]]:
        _ = WaitTimeSeconds
        msgs = list(self._queues.get(QueueUrl, [])[:MaxNumberOfMessages])
        return {"Messages": msgs}

    def delete_message(self, *, QueueUrl: str, ReceiptHandle: str) -> None:
        items = self._queues.get(QueueUrl, [])
        self._queues[QueueUrl] = [m for m in items if m["ReceiptHandle"] != ReceiptHandle]

    def peek_messages(self, queue_url: str) -> list[dict[str, str]]:
        return list(self._queues.get(queue_url, []))


class SQSQueueAdapter:
    """Production SQS transport adapter sharing identical semantics with LocalQueueAdapter."""

    def __init__(self, sqs_client: Any, queue_url: str) -> None:
        self._sqs = sqs_client
        self._queue_url = queue_url

    def enqueue(self, workflow_id: str, job_id: str, payload: dict[str, Any]) -> str:
        body = {"workflow_id": workflow_id, "job_id": job_id, **payload}
        resp = self._sqs.send_message(
            QueueUrl=self._queue_url,
            MessageBody=json.dumps(body),
        )
        return str(resp.get("MessageId", ""))

    def receive(self, max_messages: int = 1) -> list[QueueMessage]:
        resp = self._sqs.receive_message(
            QueueUrl=self._queue_url,
            MaxNumberOfMessages=max_messages,
            WaitTimeSeconds=0,
        )
        return [
            QueueMessage(
                message_id=str(m["MessageId"]),
                receipt_handle=str(m["ReceiptHandle"]),
                body=dict(json.loads(m["Body"])),
            )
            for m in resp.get("Messages", [])
        ]

    def delete(self, receipt_handle: str) -> None:
        self._sqs.delete_message(
            QueueUrl=self._queue_url,
            ReceiptHandle=receipt_handle,
        )

    def peek_snapshots(self) -> list[StateSnapshot]:
        if hasattr(self._sqs, "peek_messages"):
            msgs = self._sqs.peek_messages(self._queue_url)
        else:
            msgs = self._sqs.receive_message(
                QueueUrl=self._queue_url, MaxNumberOfMessages=10, WaitTimeSeconds=0
            ).get("Messages", [])
        snapshots: list[StateSnapshot] = []
        for m in msgs:
            body = json.loads(m["Body"])
            snapshots.append(
                StateSnapshot(
                    backend=StateBackend.SQS,
                    workflow_id=str(body.get("workflow_id", "")),
                    status=WorkflowStatus.QUEUED,
                    version=1,
                    queue_message_id=str(m["MessageId"]),
                )
            )
        return snapshots


# --- Durable Workflow Engine ---

StepExecutor = Callable[[WorkflowRecord, str, WorkflowCheckpoint], dict[str, Any]]


class DurableWorkflowEngine:
    """Mode-agnostic durable workflow runner with idempotent steps & crash recovery."""

    def __init__(self, store: WorkflowStore, queue: QueueAdapter) -> None:
        self.store = store
        self.queue = queue

    def submit_workflow(self, contract: DurableJobContract) -> WorkflowRecord:
        """Idempotently create and enqueue a durable workflow."""
        rec, created = self.store.create_workflow(contract)
        if created:
            self.queue.enqueue(
                rec.workflow_id,
                rec.job_id,
                {"job_type": rec.job_type, "target": rec.target},
            )
        return rec

    def pause_workflow(self, workflow_id: str, reason: str = "") -> WorkflowRecord:
        """Pause a QUEUED or RUNNING workflow durably."""
        return self.store.transition_status(
            workflow_id,
            WorkflowStatus.PAUSED,
            pause_reason=reason,
            clear_lease=True,
            event_type=DurableEventType.WORKFLOW_PAUSED,
            event_payload={"reason": reason},
        )

    def resume_workflow(self, workflow_id: str) -> WorkflowRecord:
        """Resume a PAUSED or retryable FAILED workflow and re-enqueue delivery."""
        rec = self.store.get_workflow(workflow_id)
        if rec is None:
            raise KeyError(f"Workflow '{workflow_id}' not found.")
        if rec.status == WorkflowStatus.FAILED and rec.attempt_count >= rec.max_attempts:
            raise InvalidStateTransitionError(
                f"Cannot resume FAILED workflow '{workflow_id}': attempts exhausted "
                f"({rec.attempt_count}/{rec.max_attempts})."
            )
        updated = self.store.transition_status(
            workflow_id,
            WorkflowStatus.QUEUED,
            pause_reason="",
            clear_lease=True,
            event_type=DurableEventType.WORKFLOW_RESUMED,
            event_payload={"previous_status": rec.status.value},
        )
        self.queue.enqueue(
            updated.workflow_id,
            updated.job_id,
            {"job_type": updated.job_type, "target": updated.target, "resumed": True},
        )
        return updated

    def cancel_workflow(self, workflow_id: str, reason: str = "") -> WorkflowRecord:
        """Cancel a non-terminal workflow durably."""
        return self.store.transition_status(
            workflow_id,
            WorkflowStatus.CANCELLED,
            cancel_reason=reason,
            clear_lease=True,
            event_type=DurableEventType.WORKFLOW_CANCELLED,
            event_payload={"reason": reason},
        )

    def recover_after_worker_restart(
        self,
        worker_id: str | None = None,
        *,
        force_expired_only: bool = False,
        now: datetime | None = None,
    ) -> list[WorkflowRecord]:
        """Recover RUNNING workflows interrupted by a worker crash/restart."""
        ts = now or _utcnow()
        running = self.store.list_workflows(status=WorkflowStatus.RUNNING, limit=500)
        recovered: list[WorkflowRecord] = []

        for wf in running:
            if worker_id is not None and wf.lease_owner != worker_id:
                continue
            if force_expired_only and (
                wf.lease_expires_at is None or wf.lease_expires_at > ts
            ):
                continue

            if wf.attempt_count < wf.max_attempts:
                updated = self.store.transition_status(
                    wf.workflow_id,
                    WorkflowStatus.QUEUED,
                    expected_status=WorkflowStatus.RUNNING,
                    last_error="Recovered after worker restart",
                    clear_lease=True,
                    event_type=DurableEventType.WORKFLOW_RECOVERED,
                    event_payload={
                        "previous_lease_owner": wf.lease_owner,
                        "step_index": wf.checkpoint.step_index,
                    },
                )
                self.queue.enqueue(
                    updated.workflow_id,
                    updated.job_id,
                    {"job_type": updated.job_type, "target": updated.target, "recovered": True},
                )
                recovered.append(updated)
            else:
                updated = self.store.transition_status(
                    wf.workflow_id,
                    WorkflowStatus.FAILED,
                    expected_status=WorkflowStatus.RUNNING,
                    last_error="Recovered after worker restart; max_attempts exhausted",
                    clear_lease=True,
                    event_type=DurableEventType.WORKFLOW_FAILED,
                    event_payload={"reason": "max_attempts_exhausted_on_recovery"},
                )
                recovered.append(updated)
        return recovered

    def execute_next(
        self,
        worker_id: str,
        step_executor: StepExecutor,
        *,
        now: datetime | None = None,
    ) -> dict[str, Any] | None:
        """Poll one queue message and execute workflow steps with idempotent side effects."""
        messages = self.queue.receive(max_messages=1)
        if not messages:
            return None

        msg = messages[0]
        workflow_id = str(msg.body.get("workflow_id", ""))
        rec = self.store.get_workflow(workflow_id)
        if rec is None:
            self.queue.delete(msg.receipt_handle)
            return {"workflow_id": workflow_id, "skipped": True, "reason": "workflow_not_found"}

        # Authoritative DB state always gates queue delivery.
        if rec.status in TERMINAL_WORKFLOW_STATES:
            self.queue.delete(msg.receipt_handle)
            return {
                "workflow_id": workflow_id,
                "status": rec.status.value,
                "skipped": True,
                "reason": f"already_terminal_{rec.status.value}",
            }
        if rec.status == WorkflowStatus.PAUSED:
            self.queue.delete(msg.receipt_handle)
            return {
                "workflow_id": workflow_id,
                "status": rec.status.value,
                "skipped": True,
                "reason": "workflow_paused",
            }

        claimed = self.store.claim_workflow(workflow_id, worker_id, now=now)
        if claimed is None:
            self.queue.delete(msg.receipt_handle)
            return {
                "workflow_id": workflow_id,
                "status": rec.status.value,
                "skipped": True,
                "reason": "already_claimed_or_not_queued",
            }

        # Delete current delivery handle once durably claimed in authoritative DB.
        self.queue.delete(msg.receipt_handle)

        checkpoint = claimed.checkpoint.model_copy(deep=True)
        policy = self.store.get_retry_policy(workflow_id)
        step_results: dict[str, Any] = {}

        try:
            for idx in range(checkpoint.step_index, len(claimed.steps)):
                # Re-check authoritative DB for mid-flight pause or cancel.
                live = self.store.get_workflow(workflow_id)
                if live is None or live.status != WorkflowStatus.RUNNING:
                    return {
                        "workflow_id": workflow_id,
                        "status": live.status.value if live else "UNKNOWN",
                        "interrupted": True,
                        "checkpoint": checkpoint.model_dump(),
                    }

                step_name = claimed.steps[idx]
                side_effect_key = f"step:{idx}:{step_name}"

                # Idempotency guard: never re-execute an already-committed side effect.
                existing_result = self.store.get_side_effect(workflow_id, side_effect_key)
                if existing_result is not None:
                    step_results[step_name] = existing_result
                else:
                    result = step_executor(live, step_name, checkpoint)
                    step_results[step_name] = result
                    checkpoint.step_index = idx + 1
                    if step_name not in checkpoint.completed_steps:
                        checkpoint.completed_steps.append(step_name)
                    if side_effect_key not in checkpoint.side_effect_keys:
                        checkpoint.side_effect_keys.append(side_effect_key)
                    checkpoint.cursor[step_name] = result
                    self.store.commit_side_effect_and_checkpoint(
                        workflow_id,
                        side_effect_key=side_effect_key,
                        result=result,
                        checkpoint=checkpoint,
                    )

            # Final check before marking SUCCEEDED so CANCELLED/PAUSED is never overwritten.
            final_rec = self.store.transition_status(
                workflow_id,
                WorkflowStatus.SUCCEEDED,
                expected_status=WorkflowStatus.RUNNING,
                clear_lease=True,
                event_type=DurableEventType.WORKFLOW_SUCCEEDED,
                event_payload={"completed_steps": checkpoint.completed_steps},
            )
            return {
                "workflow_id": workflow_id,
                "status": final_rec.status.value,
                "attempt": final_rec.attempt_count,
                "results": step_results,
                "checkpoint": final_rec.checkpoint.model_dump(),
            }
        except Exception as exc:
            error_msg = str(exc)
            live = self.store.get_workflow(workflow_id)
            if live is None or live.status != WorkflowStatus.RUNNING:
                return {
                    "workflow_id": workflow_id,
                    "status": live.status.value if live else "UNKNOWN",
                    "error": error_msg,
                }
            if live.attempt_count < live.max_attempts:
                backoff = policy.compute_backoff_seconds(live.attempt_count)
                requeued = self.store.transition_status(
                    workflow_id,
                    WorkflowStatus.QUEUED,
                    expected_status=WorkflowStatus.RUNNING,
                    last_error=error_msg,
                    clear_lease=True,
                    event_type=DurableEventType.WORKFLOW_RETRY_SCHEDULED,
                    event_payload={
                        "attempt": live.attempt_count,
                        "backoff_seconds": backoff,
                        "error": error_msg,
                    },
                )
                self.queue.enqueue(
                    requeued.workflow_id,
                    requeued.job_id,
                    {
                        "job_type": requeued.job_type,
                        "target": requeued.target,
                        "retry_attempt": live.attempt_count + 1,
                    },
                )
                return {
                    "workflow_id": workflow_id,
                    "status": requeued.status.value,
                    "attempt": requeued.attempt_count,
                    "retry_scheduled": True,
                    "backoff_seconds": backoff,
                    "error": error_msg,
                }

            failed = self.store.transition_status(
                workflow_id,
                WorkflowStatus.FAILED,
                expected_status=WorkflowStatus.RUNNING,
                last_error=error_msg,
                clear_lease=True,
                event_type=DurableEventType.WORKFLOW_FAILED,
                event_payload={"attempt": live.attempt_count, "error": error_msg},
            )
            return {
                "workflow_id": workflow_id,
                "status": failed.status.value,
                "attempt": failed.attempt_count,
                "retry_scheduled": False,
                "error": error_msg,
            }


# --- Cross-Backend Conflict Detection, Reconciliation & Migration Tooling ---


class WorkflowReconciler:
    """Detects and explicitly resolves conflicts across SQLite, RDS, and SQS state."""

    def detect_conflicts(
        self,
        sqlite_snapshots: list[StateSnapshot],
        rds_snapshots: list[StateSnapshot],
        sqs_snapshots: list[StateSnapshot],
    ) -> list[StateConflict]:
        """Compare SQLite, RDS, and SQS snapshots and return all explicit conflicts."""
        conflicts: list[StateConflict] = []
        sqlite_map = {s.workflow_id: s for s in sqlite_snapshots}
        rds_map = {s.workflow_id: s for s in rds_snapshots}
        all_db_ids = sorted(set(sqlite_map) | set(rds_map))

        # 1. SQLite vs RDS state comparison
        for wid in all_db_ids:
            sq = sqlite_map.get(wid)
            rd = rds_map.get(wid)

            if sq is not None and rd is None:
                conflicts.append(
                    StateConflict(
                        workflow_id=wid,
                        conflict_type=ConflictType.MISSING_IN_TARGET,
                        source_backend=StateBackend.SQLITE,
                        target_backend=StateBackend.RDS,
                        source_status=sq.status,
                        source_version=sq.version,
                        recommended_strategy=ConflictResolutionStrategy.PREFER_HIGHER_VERSION,
                        details=f"Workflow '{wid}' exists in SQLite (v{sq.version}) but is missing in RDS.",
                    )
                )
                continue

            if rd is not None and sq is None:
                conflicts.append(
                    StateConflict(
                        workflow_id=wid,
                        conflict_type=ConflictType.MISSING_IN_TARGET,
                        source_backend=StateBackend.RDS,
                        target_backend=StateBackend.SQLITE,
                        source_status=rd.status,
                        source_version=rd.version,
                        recommended_strategy=ConflictResolutionStrategy.PREFER_AUTHORITATIVE_DB,
                        details=f"Workflow '{wid}' exists in RDS (v{rd.version}) but is missing in SQLite.",
                    )
                )
                continue

            assert sq is not None and rd is not None
            if sq.status != rd.status:
                strategy = (
                    ConflictResolutionStrategy.PREFER_TERMINAL_STATE
                    if (
                        sq.status in TERMINAL_WORKFLOW_STATES
                        or rd.status in TERMINAL_WORKFLOW_STATES
                    )
                    else ConflictResolutionStrategy.PREFER_AUTHORITATIVE_DB
                )
                conflicts.append(
                    StateConflict(
                        workflow_id=wid,
                        conflict_type=ConflictType.STATUS_DIVERGENCE,
                        source_backend=StateBackend.SQLITE,
                        target_backend=StateBackend.RDS,
                        source_status=sq.status,
                        target_status=rd.status,
                        source_version=sq.version,
                        target_version=rd.version,
                        recommended_strategy=strategy,
                        details=(
                            f"Status divergence for '{wid}': SQLite={sq.status.value} (v{sq.version}) "
                            f"vs RDS={rd.status.value} (v{rd.version})."
                        ),
                    )
                )
            elif sq.version != rd.version:
                conflicts.append(
                    StateConflict(
                        workflow_id=wid,
                        conflict_type=ConflictType.VERSION_DRIFT,
                        source_backend=StateBackend.SQLITE,
                        target_backend=StateBackend.RDS,
                        source_status=sq.status,
                        target_status=rd.status,
                        source_version=sq.version,
                        target_version=rd.version,
                        recommended_strategy=ConflictResolutionStrategy.PREFER_HIGHER_VERSION,
                        details=(
                            f"Version drift for '{wid}': SQLite v{sq.version} vs RDS v{rd.version}."
                        ),
                    )
                )

            if sq.step_index != rd.step_index or set(sq.completed_steps) != set(
                rd.completed_steps
            ):
                conflicts.append(
                    StateConflict(
                        workflow_id=wid,
                        conflict_type=ConflictType.CHECKPOINT_DIVERGENCE,
                        source_backend=StateBackend.SQLITE,
                        target_backend=StateBackend.RDS,
                        source_status=sq.status,
                        target_status=rd.status,
                        source_version=sq.version,
                        target_version=rd.version,
                        recommended_strategy=ConflictResolutionStrategy.PREFER_HIGHER_VERSION,
                        details=(
                            f"Checkpoint divergence for '{wid}': SQLite step_index={sq.step_index} "
                            f"vs RDS step_index={rd.step_index}."
                        ),
                    )
                )

        # 2. Stale in-flight leases in authoritative DB snapshots
        for snap in [*sqlite_snapshots, *rds_snapshots]:
            if snap.status == WorkflowStatus.RUNNING and snap.lease_expired:
                conflicts.append(
                    StateConflict(
                        workflow_id=snap.workflow_id,
                        conflict_type=ConflictType.STALE_INFLIGHT_LEASE,
                        source_backend=snap.backend,
                        target_backend=snap.backend,
                        source_status=snap.status,
                        source_version=snap.version,
                        recommended_strategy=ConflictResolutionStrategy.REQUEUE_FROM_DB,
                        details=(
                            f"Workflow '{snap.workflow_id}' in {snap.backend.value} has an "
                            "expired RUNNING lease and requires recovery re-queue."
                        ),
                    )
                )

        # 3. SQS messages vs authoritative DB state (RDS takes precedence over SQLite)
        for qsnap in sqs_snapshots:
            wid = qsnap.workflow_id
            auth = rds_map.get(wid) or sqlite_map.get(wid)
            if auth is None:
                conflicts.append(
                    StateConflict(
                        workflow_id=wid,
                        conflict_type=ConflictType.ORPHAN_SQS_MESSAGE,
                        source_backend=StateBackend.SQS,
                        target_backend=StateBackend.RDS,
                        source_status=qsnap.status,
                        recommended_strategy=ConflictResolutionStrategy.DROP_STALE_QUEUE_MSG,
                        details=(
                            f"SQS message '{qsnap.queue_message_id}' references unknown "
                            f"workflow '{wid}' missing from relational store."
                        ),
                    )
                )
            elif auth.status in TERMINAL_WORKFLOW_STATES or auth.status == WorkflowStatus.PAUSED:
                conflicts.append(
                    StateConflict(
                        workflow_id=wid,
                        conflict_type=ConflictType.ORPHAN_SQS_MESSAGE,
                        source_backend=StateBackend.SQS,
                        target_backend=auth.backend,
                        source_status=qsnap.status,
                        target_status=auth.status,
                        target_version=auth.version,
                        recommended_strategy=ConflictResolutionStrategy.DROP_STALE_QUEUE_MSG,
                        details=(
                            f"Stale SQS message '{qsnap.queue_message_id}' queued for workflow "
                            f"'{wid}' which is already {auth.status.value} in {auth.backend.value}."
                        ),
                    )
                )

        return conflicts

    def reconcile(
        self,
        sqlite_snapshots: list[StateSnapshot],
        rds_snapshots: list[StateSnapshot],
        sqs_snapshots: list[StateSnapshot],
        *,
        strategy: ConflictResolutionStrategy | None = None,
        dry_run: bool = False,
    ) -> ReconciliationReport:
        """Detect and explicitly resolve conflicts across SQLite, RDS, and SQS."""
        conflicts = self.detect_conflicts(sqlite_snapshots, rds_snapshots, sqs_snapshots)
        sqs_by_wf = {s.workflow_id: s for s in sqs_snapshots}
        actions: list[ReconciliationAction] = []
        unresolved = 0

        for conflict in conflicts:
            chosen = strategy or conflict.recommended_strategy
            if chosen == ConflictResolutionStrategy.MANUAL_REQUIRED:
                unresolved += 1
                actions.append(
                    ReconciliationAction(
                        conflict_id=conflict.conflict_id,
                        workflow_id=conflict.workflow_id,
                        strategy=chosen,
                        applied=False,
                        reason="Deferred to explicit operator resolution.",
                    )
                )
                continue

            if chosen == ConflictResolutionStrategy.DROP_STALE_QUEUE_MSG:
                qsnap = sqs_by_wf.get(conflict.workflow_id)
                actions.append(
                    ReconciliationAction(
                        conflict_id=conflict.conflict_id,
                        workflow_id=conflict.workflow_id,
                        strategy=chosen,
                        resolved_status=conflict.target_status,
                        resolved_version=conflict.target_version,
                        applied=not dry_run,
                        drop_queue_message_id=qsnap.queue_message_id if qsnap else None,
                        reason="Authoritative DB state takes precedence; drop stale SQS message.",
                    )
                )
            elif chosen == ConflictResolutionStrategy.REQUEUE_FROM_DB:
                actions.append(
                    ReconciliationAction(
                        conflict_id=conflict.conflict_id,
                        workflow_id=conflict.workflow_id,
                        strategy=chosen,
                        resolved_status=WorkflowStatus.QUEUED,
                        resolved_version=(conflict.source_version or 1) + 1,
                        applied=not dry_run,
                        reason="Expired RUNNING lease cleared; workflow re-queued from DB.",
                    )
                )
            elif chosen == ConflictResolutionStrategy.PREFER_TERMINAL_STATE:
                if conflict.target_status in TERMINAL_WORKFLOW_STATES:
                    win_status, win_ver = conflict.target_status, conflict.target_version
                else:
                    win_status, win_ver = conflict.source_status, conflict.source_version
                actions.append(
                    ReconciliationAction(
                        conflict_id=conflict.conflict_id,
                        workflow_id=conflict.workflow_id,
                        strategy=chosen,
                        resolved_status=win_status,
                        resolved_version=win_ver,
                        applied=not dry_run,
                        reason="Terminal workflow state is immutable and wins over non-terminal replica.",
                    )
                )
            elif chosen == ConflictResolutionStrategy.PREFER_HIGHER_VERSION:
                src_v = conflict.source_version or 0
                tgt_v = conflict.target_version or 0
                if src_v >= tgt_v:
                    win_status, win_ver = conflict.source_status, conflict.source_version
                else:
                    win_status, win_ver = conflict.target_status, conflict.target_version
                actions.append(
                    ReconciliationAction(
                        conflict_id=conflict.conflict_id,
                        workflow_id=conflict.workflow_id,
                        strategy=chosen,
                        resolved_status=win_status,
                        resolved_version=win_ver,
                        applied=not dry_run,
                        reason="Selected highest monotonic optimistic version.",
                    )
                )
            else:
                # PREFER_AUTHORITATIVE_DB (RDS is production authority)
                win_status = conflict.target_status or conflict.source_status
                win_ver = conflict.target_version or conflict.source_version
                actions.append(
                    ReconciliationAction(
                        conflict_id=conflict.conflict_id,
                        workflow_id=conflict.workflow_id,
                        strategy=ConflictResolutionStrategy.PREFER_AUTHORITATIVE_DB,
                        resolved_status=win_status,
                        resolved_version=win_ver,
                        applied=not dry_run,
                        reason="Production RDS state selected as authoritative source of truth.",
                    )
                )

        compared: list[StateBackend] = []
        if sqlite_snapshots:
            compared.append(StateBackend.SQLITE)
        if rds_snapshots:
            compared.append(StateBackend.RDS)
        if sqs_snapshots:
            compared.append(StateBackend.SQS)
        if not compared:
            compared = [StateBackend.SQLITE, StateBackend.RDS, StateBackend.SQS]

        return ReconciliationReport(
            compared_backends=compared,
            conflicts_detected=conflicts,
            actions_taken=actions,
            unresolved_count=unresolved,
            dry_run=dry_run,
        )

    def migrate_store(
        self,
        source_store: WorkflowStore,
        target_store: WorkflowStore,
        *,
        strategy: ConflictResolutionStrategy = ConflictResolutionStrategy.PREFER_HIGHER_VERSION,
    ) -> ReconciliationReport:
        """Migrate workflows and side-effect ledger from source_store to target_store safely."""
        source_snaps = source_store.export_snapshots()
        target_snaps = target_store.export_snapshots()
        sqlite_snaps = source_snaps if source_store.backend == StateBackend.SQLITE else target_snaps
        rds_snaps = target_snaps if target_store.backend == StateBackend.RDS else source_snaps

        report = self.reconcile(
            sqlite_snapshots=sqlite_snaps,
            rds_snapshots=rds_snaps,
            sqs_snapshots=[],
            strategy=strategy,
            dry_run=False,
        )

        for src_wf in source_store.list_workflows(limit=1000):
            tgt_wf = target_store.get_workflow(src_wf.workflow_id)
            side_effects = source_store.list_side_effects(src_wf.workflow_id)

            should_write = False
            if tgt_wf is None:
                should_write = True
            elif strategy == ConflictResolutionStrategy.PREFER_TERMINAL_STATE:
                should_write = (
                    src_wf.status in TERMINAL_WORKFLOW_STATES
                    and tgt_wf.status not in TERMINAL_WORKFLOW_STATES
                )
            elif strategy == ConflictResolutionStrategy.PREFER_HIGHER_VERSION:
                should_write = src_wf.version > tgt_wf.version
            elif strategy == ConflictResolutionStrategy.PREFER_AUTHORITATIVE_DB:
                should_write = source_store.backend == StateBackend.RDS

            if should_write:
                target_store.upsert_migrated_workflow(src_wf, side_effects)
                target_store.append_event(
                    src_wf.workflow_id,
                    job_id=src_wf.job_id,
                    event_type=DurableEventType.CONFLICT_RECONCILED,
                    idempotency_key=f"migrate:{src_wf.workflow_id}:v{src_wf.version}",
                    payload={
                        "source_backend": source_store.backend.value,
                        "target_backend": target_store.backend.value,
                        "strategy": strategy.value,
                        "migrated_version": src_wf.version,
                    },
                )
        return report
