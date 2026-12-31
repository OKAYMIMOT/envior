"""PR 1.15 — Integration Design Engine.

Implements authenticated, versioned, HMAC-SHA256 signed event processing with:
- Replay protection (timestamp tolerance window + nonce/idempotency tracking)
- Idempotent processing (duplicate suppression without side-effect re-execution)
- Out-of-order / reordered delivery detection
- Retry with exponential backoff & Dead-Letter Queue (DLQ)
- Manual reconciliation with immutable audit trail
- Cross-system credential & data-store isolation verification (MovingOn <-> Harborlight)
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

SUPPORTED_SCHEMA_VERSIONS: frozenset[str] = frozenset({"1.0", "1.1", "2.0"})
DEFAULT_REPLAY_WINDOW_SECONDS = 300
DEFAULT_MAX_RETRIES = 3


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _iso(dt: datetime) -> str:
    return dt.isoformat()


def compute_event_signature(
    *,
    secret: str,
    event_id: str,
    event_type: str,
    schema_version: str,
    source_system: str,
    target_system: str,
    organization_id: str,
    occurred_at: str,
    idempotency_key: str,
    payload: dict[str, Any],
) -> str:
    """Compute canonical HMAC-SHA256 hex signature for an integration event."""
    canonical = json.dumps(
        {
            "event_id": event_id,
            "event_type": event_type,
            "schema_version": schema_version,
            "source_system": source_system,
            "target_system": target_system,
            "organization_id": organization_id,
            "occurred_at": occurred_at,
            "idempotency_key": idempotency_key,
            "payload": payload,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hmac.new(secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).hexdigest()


@dataclass
class IntegrationEventRecord:
    """Stored state for an ingested integration event."""

    event_id: str
    event_type: str
    schema_version: str
    source_system: str
    target_system: str
    organization_id: str
    sequence_number: int
    occurred_at: str
    idempotency_key: str
    payload: dict[str, Any]
    status: str  # processed | duplicate_ignored | retrying | dead_letter | reconciled
    attempts: int = 1
    max_retries: int = DEFAULT_MAX_RETRIES
    reordered: bool = False
    last_error: str | None = None
    next_retry_at: str | None = None
    reconciled_by: str | None = None
    reconciliation_action: str | None = None
    reconciliation_notes: str | None = None
    received_at: str = field(default_factory=lambda: _iso(_utc_now()))

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "event_type": self.event_type,
            "schema_version": self.schema_version,
            "source_system": self.source_system,
            "target_system": self.target_system,
            "organization_id": self.organization_id,
            "sequence_number": self.sequence_number,
            "occurred_at": self.occurred_at,
            "idempotency_key": self.idempotency_key,
            "payload": self.payload,
            "status": self.status,
            "attempts": self.attempts,
            "max_retries": self.max_retries,
            "reordered": self.reordered,
            "last_error": self.last_error,
            "next_retry_at": self.next_retry_at,
            "reconciled_by": self.reconciled_by,
            "reconciliation_action": self.reconciliation_action,
            "reconciliation_notes": self.reconciliation_notes,
            "received_at": self.received_at,
        }


@dataclass
class BoundaryCheckResult:
    """Result of verifying credential & data-store isolation between two systems."""

    check_id: str
    source_system: str
    target_system: str
    isolated: bool
    violations: list[str]
    checked_at: str = field(default_factory=lambda: _iso(_utc_now()))

    def to_dict(self) -> dict[str, Any]:
        return {
            "check_id": self.check_id,
            "source_system": self.source_system,
            "target_system": self.target_system,
            "isolated": self.isolated,
            "violations": self.violations,
            "checked_at": self.checked_at,
        }


class IntegrationDesignEngine:
    """Authoritative engine for PR 1.15 Integration Design guarantees."""

    def __init__(
        self,
        *,
        replay_window_seconds: int = DEFAULT_REPLAY_WINDOW_SECONDS,
        max_retries: int = DEFAULT_MAX_RETRIES,
    ) -> None:
        self.replay_window_seconds = replay_window_seconds
        self.max_retries = max_retries
        self._secrets: dict[str, str] = {
            "movingon": "envior-movingon-hmac-v1-secret",
            "harborlight": "envior-harborlight-hmac-v1-secret",
        }
        self._events_by_id: dict[str, IntegrationEventRecord] = {}
        self._idempotency_index: dict[str, str] = {}
        self._last_sequence: dict[tuple[str, str], int] = {}
        self._boundary_checks: list[BoundaryCheckResult] = []
        self._audit_log: list[dict[str, Any]] = []
        self._duplicates_ignored = 0

    def register_integration_secret(self, source_system: str, secret: str) -> None:
        if not source_system.strip() or not secret.strip():
            raise ValueError("source_system and secret must be non-empty.")
        self._secrets[source_system.strip().lower()] = secret.strip()

    def sign_event(
        self,
        *,
        source_system: str,
        target_system: str,
        organization_id: str,
        event_type: str,
        schema_version: str = "1.0",
        sequence_number: int = 1,
        payload: dict[str, Any] | None = None,
        event_id: str | None = None,
        idempotency_key: str | None = None,
        occurred_at: str | None = None,
    ) -> dict[str, Any]:
        src = source_system.strip().lower()
        secret = self._secrets.get(src)
        if not secret:
            raise ValueError(f"Unregistered integration source_system: {source_system}")
        eid = event_id or f"evt-{uuid.uuid4().hex[:12]}"
        ikey = idempotency_key or f"idem-{eid}"
        ts = occurred_at or _iso(_utc_now())
        body = payload or {}
        sig = compute_event_signature(
            secret=secret,
            event_id=eid,
            event_type=event_type,
            schema_version=schema_version,
            source_system=src,
            target_system=target_system.strip().lower(),
            organization_id=organization_id,
            occurred_at=ts,
            idempotency_key=ikey,
            payload=body,
        )
        return {
            "event_id": eid,
            "event_type": event_type,
            "schema_version": schema_version,
            "source_system": src,
            "target_system": target_system.strip().lower(),
            "organization_id": organization_id,
            "sequence_number": sequence_number,
            "occurred_at": ts,
            "idempotency_key": ikey,
            "payload": body,
            "signature": sig,
        }

    def ingest_event(
        self,
        *,
        event_id: str,
        event_type: str,
        schema_version: str,
        source_system: str,
        target_system: str,
        organization_id: str,
        sequence_number: int,
        occurred_at: str,
        idempotency_key: str,
        payload: dict[str, Any],
        signature: str,
        simulate_failure: bool = False,
        failure_reason: str | None = None,
    ) -> dict[str, Any]:
        src = source_system.strip().lower()
        tgt = target_system.strip().lower()

        if schema_version not in SUPPORTED_SCHEMA_VERSIONS:
            self._record_audit(
                "event.rejected.unsupported_schema", event_id, {"schema_version": schema_version}
            )
            raise ValueError(
                f"Unsupported schema_version '{schema_version}'. Supported: {sorted(SUPPORTED_SCHEMA_VERSIONS)}"
            )

        secret = self._secrets.get(src)
        if not secret:
            self._record_audit("event.rejected.unknown_source", event_id, {"source_system": src})
            raise PermissionError(f"Unknown or unauthenticated source_system '{src}'.")

        expected_sig = compute_event_signature(
            secret=secret,
            event_id=event_id,
            event_type=event_type,
            schema_version=schema_version,
            source_system=src,
            target_system=tgt,
            organization_id=organization_id,
            occurred_at=occurred_at,
            idempotency_key=idempotency_key,
            payload=payload,
        )
        if not hmac.compare_digest(expected_sig, signature):
            self._record_audit("event.rejected.invalid_signature", event_id, {"source_system": src})
            raise PermissionError("Invalid HMAC-SHA256 event signature.")

        try:
            event_dt = datetime.fromisoformat(occurred_at.replace("Z", "+00:00"))
            if event_dt.tzinfo is None:
                event_dt = event_dt.replace(tzinfo=UTC)
        except ValueError as exc:
            raise ValueError(f"Invalid occurred_at ISO-8601 timestamp: {occurred_at}") from exc

        skew = abs((_utc_now() - event_dt).total_seconds())
        if skew > self.replay_window_seconds:
            self._record_audit(
                "event.rejected.replay_window",
                event_id,
                {"skew_seconds": round(skew, 2), "window_seconds": self.replay_window_seconds},
            )
            raise PermissionError(
                f"Event timestamp outside replay protection window ({round(skew, 1)}s > {self.replay_window_seconds}s)."
            )

        # Idempotent duplicate check (returns existing record without re-executing)
        existing_id = self._idempotency_index.get(idempotency_key)
        if existing_id and existing_id in self._events_by_id:
            existing = self._events_by_id[existing_id]
            if existing.status in {"processed", "reconciled"}:
                self._duplicates_ignored += 1
                self._record_audit(
                    "event.duplicate_ignored", event_id, {"idempotency_key": idempotency_key}
                )
                return {
                    "accepted": True,
                    "duplicate": True,
                    "status": "duplicate_ignored",
                    "event": existing.to_dict(),
                }
            # If previously retrying, advance retry attempt
            if existing.status == "retrying":
                return self._handle_retry_attempt(existing, simulate_failure, failure_reason)

        # Check stream sequence ordering
        stream_key = (src, organization_id)
        last_seq = self._last_sequence.get(stream_key, 0)
        reordered = sequence_number <= last_seq
        if sequence_number > last_seq:
            self._last_sequence[stream_key] = sequence_number

        if simulate_failure:
            status_val = "dead_letter" if self.max_retries <= 1 else "retrying"
            next_retry = (
                None if status_val == "dead_letter" else _iso(_utc_now() + timedelta(seconds=30))
            )
            record = IntegrationEventRecord(
                event_id=event_id,
                event_type=event_type,
                schema_version=schema_version,
                source_system=src,
                target_system=tgt,
                organization_id=organization_id,
                sequence_number=sequence_number,
                occurred_at=occurred_at,
                idempotency_key=idempotency_key,
                payload=payload,
                status=status_val,
                attempts=1,
                max_retries=self.max_retries,
                reordered=reordered,
                last_error=failure_reason or "Downstream delivery failure",
                next_retry_at=next_retry,
            )
            self._events_by_id[event_id] = record
            self._idempotency_index[idempotency_key] = event_id
            self._record_audit(
                f"event.{status_val}", event_id, {"attempts": 1, "error": record.last_error}
            )
            return {
                "accepted": True,
                "duplicate": False,
                "status": status_val,
                "event": record.to_dict(),
            }

        record = IntegrationEventRecord(
            event_id=event_id,
            event_type=event_type,
            schema_version=schema_version,
            source_system=src,
            target_system=tgt,
            organization_id=organization_id,
            sequence_number=sequence_number,
            occurred_at=occurred_at,
            idempotency_key=idempotency_key,
            payload=payload,
            status="processed",
            attempts=1,
            max_retries=self.max_retries,
            reordered=reordered,
        )
        self._events_by_id[event_id] = record
        self._idempotency_index[idempotency_key] = event_id
        self._record_audit(
            "event.processed",
            event_id,
            {"reordered": reordered, "sequence_number": sequence_number},
        )
        return {
            "accepted": True,
            "duplicate": False,
            "status": "processed",
            "event": record.to_dict(),
        }

    def _handle_retry_attempt(
        self,
        record: IntegrationEventRecord,
        simulate_failure: bool,
        failure_reason: str | None,
    ) -> dict[str, Any]:
        record.attempts += 1
        if simulate_failure:
            record.last_error = failure_reason or "Downstream delivery failure"
            if record.attempts >= record.max_retries:
                record.status = "dead_letter"
                record.next_retry_at = None
                self._record_audit(
                    "event.dead_letter", record.event_id, {"attempts": record.attempts}
                )
            else:
                backoff_secs = 30 * (2 ** (record.attempts - 1))
                record.next_retry_at = _iso(_utc_now() + timedelta(seconds=backoff_secs))
                self._record_audit("event.retrying", record.event_id, {"attempts": record.attempts})
        else:
            record.status = "processed"
            record.last_error = None
            record.next_retry_at = None
            self._record_audit(
                "event.processed_after_retry", record.event_id, {"attempts": record.attempts}
            )
        return {
            "accepted": True,
            "duplicate": False,
            "status": record.status,
            "event": record.to_dict(),
        }

    def reconcile_dead_letter(
        self,
        *,
        event_id: str,
        operator: str,
        action: str,
        notes: str = "",
    ) -> dict[str, Any]:
        if action not in {"replay", "mark_resolved", "discard"}:
            raise ValueError("action must be one of: replay, mark_resolved, discard")
        record = self._events_by_id.get(event_id)
        if record is None:
            raise KeyError(f"Event '{event_id}' not found.")
        if record.status != "dead_letter":
            raise ValueError(
                f"Event '{event_id}' is in state '{record.status}', not 'dead_letter'."
            )

        record.reconciled_by = operator
        record.reconciliation_action = action
        record.reconciliation_notes = notes
        record.status = "processed" if action == "replay" else "reconciled"
        record.last_error = None
        self._record_audit(
            f"dlq.reconciled.{action}",
            event_id,
            {"operator": operator, "notes": notes},
        )
        return record.to_dict()

    def verify_boundary_isolation(
        self,
        *,
        source_system: str,
        target_system: str,
        source_db_credential_id: str,
        target_db_credential_id: str,
        direct_db_mutation_attempted: bool = False,
        transport_mode: str = "signed_http_event",
    ) -> dict[str, Any]:
        violations: list[str] = []
        if source_db_credential_id.strip() == target_db_credential_id.strip():
            violations.append(
                f"Shared database credential detected between {source_system} and {target_system}."
            )
        if direct_db_mutation_attempted:
            violations.append(
                f"Direct cross-system data-store mutation from {source_system} to {target_system} is forbidden."
            )
        if transport_mode != "signed_http_event":
            violations.append(
                f"Unsupported transport_mode '{transport_mode}'; must use 'signed_http_event'."
            )
        result = BoundaryCheckResult(
            check_id=f"bnd-{uuid.uuid4().hex[:10]}",
            source_system=source_system,
            target_system=target_system,
            isolated=len(violations) == 0,
            violations=violations,
        )
        self._boundary_checks.append(result)
        self._record_audit(
            "boundary.check.passed" if result.isolated else "boundary.check.failed",
            result.check_id,
            {
                "source_system": source_system,
                "target_system": target_system,
                "violations": violations,
            },
        )
        return result.to_dict()

    def list_events(
        self, *, status: str | None = None, organization_id: str | None = None
    ) -> list[dict[str, Any]]:
        records = list(self._events_by_id.values())
        if status:
            records = [r for r in records if r.status == status]
        if organization_id:
            records = [r for r in records if r.organization_id == organization_id]
        return [r.to_dict() for r in reversed(records)]

    def list_dlq(self) -> list[dict[str, Any]]:
        return self.list_events(status="dead_letter")

    def get_summary(self) -> dict[str, Any]:
        records = list(self._events_by_id.values())
        return {
            "total_received": len(records),
            "processed": sum(1 for r in records if r.status == "processed"),
            "duplicates_ignored": self._duplicates_ignored,
            "reordered_events": sum(1 for r in records if r.reordered),
            "retrying": sum(1 for r in records if r.status == "retrying"),
            "dead_letter_count": sum(1 for r in records if r.status == "dead_letter"),
            "reconciled_count": sum(1 for r in records if r.status == "reconciled"),
            "boundary_checks_passed": sum(1 for b in self._boundary_checks if b.isolated),
            "boundary_violations": sum(1 for b in self._boundary_checks if not b.isolated),
            "supported_schema_versions": sorted(SUPPORTED_SCHEMA_VERSIONS),
            "replay_window_seconds": self.replay_window_seconds,
            "recent_events": [r.to_dict() for r in list(reversed(records))[:15]],
            "dead_letter_queue": self.list_dlq(),
            "recent_boundary_checks": [
                b.to_dict() for b in list(reversed(self._boundary_checks))[:10]
            ],
            "audit_log": list(reversed(self._audit_log))[:20],
        }

    def _record_audit(self, action: str, resource_id: str, details: dict[str, Any]) -> None:
        self._audit_log.append(
            {
                "timestamp": _iso(_utc_now()),
                "action": action,
                "resource_id": resource_id,
                "details": details,
            }
        )


_GLOBAL_ENGINE = IntegrationDesignEngine()


def get_integration_design_engine() -> IntegrationDesignEngine:
    return _GLOBAL_ENGINE
