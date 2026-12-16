"""Low-connectivity behavior, safe drafts, and idempotent retry engine (PR 1.17 — 8.2).

Enforces Harborlight Big Bear low-connectivity rules:
- Clear pending / saved / failed submission states (saved ONLY after server commit).
- Safe local draft preservation with sensitive-field stripping.
- Idempotent retries with payload fingerprinting (no duplicate operations on timeout/reload).
- No offline mutation queue without separately designed conflict resolution and encryption.
- Inventory-changing operations remain strictly server-authoritative.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


SENSITIVE_FIELD_NAMES = frozenset(
    {
        "ssn",
        "social_security_number",
        "password",
        "passcode",
        "token",
        "api_key",
        "secret",
        "credit_card",
        "dob",
        "date_of_birth",
        "full_address",
        "street_address",
        "home_address",
        "phone_number",
        "email",
    }
)

INVENTORY_OPERATIONS = frozenset(
    {
        "inventory_receive",
        "inventory_adjust",
        "inventory_reserve",
        "inventory_release",
        "inventory_transfer",
        "inventory_distribute",
        "inventory_write_off",
        "fulfillment_commit",
        "donation_post",
    }
)


class SubmissionState(str, Enum):
    PENDING = "pending"
    SAVED = "saved"
    FAILED = "failed"


class IdempotencyConflictError(Exception):
    """Raised when an idempotency key is reused with a different payload."""


class OfflineQueueRejectedError(Exception):
    """Raised when an unapproved offline mutation queue write is attempted."""


class ConnectivityPolicy(BaseModel):
    pantry_site: str = "big-bear"
    inventory_server_authoritative: bool = True
    offline_mutation_queue_allowed: bool = False
    max_retry_attempts: int = 5
    request_timeout_seconds: int = 15
    safe_draft_ttl_minutes: int = 120
    sensitive_fields_blocked: list[str] = Field(
        default_factory=lambda: sorted(SENSITIVE_FIELD_NAMES)
    )


class SubmissionRecord(BaseModel):
    submission_id: str
    idempotency_key: str
    operation_type: str
    actor_id: str
    tenant_id: str = "big-bear"
    state: SubmissionState
    server_committed: bool = False
    inventory_authoritative: bool = False
    attempt_count: int = 1
    payload_hash: str
    result: dict[str, Any] | None = None
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime
    committed_at: datetime | None = None


class SubmissionOutcome(BaseModel):
    record: SubmissionRecord
    replayed: bool = False


class SafeDraftRecord(BaseModel):
    draft_id: str
    form_type: str
    actor_id: str
    tenant_id: str = "big-bear"
    safe_fields: dict[str, Any]
    stripped_sensitive_fields: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    expires_at: datetime


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _compute_payload_hash(operation_type: str, payload: dict[str, Any]) -> str:
    canonical = json.dumps(
        {"operation_type": operation_type, "payload": payload},
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class LowConnectivityService:
    """In-memory server-authoritative store for safe drafts and idempotent submissions."""

    def __init__(self) -> None:
        self._policy = ConnectivityPolicy()
        self._submissions: dict[str, SubmissionRecord] = {}
        self._drafts: dict[str, SafeDraftRecord] = {}
        self._commit_counter: int = 0

    def reset(self) -> None:
        self._policy = ConnectivityPolicy()
        self._submissions.clear()
        self._drafts.clear()
        self._commit_counter = 0

    def get_policy(self) -> ConnectivityPolicy:
        return self._policy.model_copy(deep=True)

    @property
    def commit_counter(self) -> int:
        return self._commit_counter

    def save_draft(
        self,
        *,
        form_type: str,
        actor_id: str,
        fields: dict[str, Any],
        tenant_id: str = "big-bear",
        draft_id: str | None = None,
    ) -> SafeDraftRecord:
        now = _utc_now()
        safe_fields: dict[str, Any] = {}
        stripped: list[str] = []
        for key, value in fields.items():
            if key.strip().lower() in SENSITIVE_FIELD_NAMES:
                stripped.append(key)
            else:
                safe_fields[key] = value

        resolved_id = draft_id or f"draft-{uuid.uuid4().hex[:10]}"
        existing = self._drafts.get(resolved_id)
        created_at = existing.created_at if existing else now
        record = SafeDraftRecord(
            draft_id=resolved_id,
            form_type=form_type.strip(),
            actor_id=actor_id.strip(),
            tenant_id=tenant_id.strip() or "big-bear",
            safe_fields=safe_fields,
            stripped_sensitive_fields=sorted(stripped),
            created_at=created_at,
            updated_at=now,
            expires_at=now + timedelta(minutes=self._policy.safe_draft_ttl_minutes),
        )
        self._drafts[resolved_id] = record
        return record

    def get_draft(self, draft_id: str) -> SafeDraftRecord | None:
        record = self._drafts.get(draft_id)
        if record is None:
            return None
        if record.expires_at <= _utc_now():
            del self._drafts[draft_id]
            return None
        return record

    def list_drafts(
        self,
        *,
        actor_id: str | None = None,
        form_type: str | None = None,
    ) -> list[SafeDraftRecord]:
        now = _utc_now()
        active: list[SafeDraftRecord] = []
        expired_ids: list[str] = []
        for did, record in self._drafts.items():
            if record.expires_at <= now:
                expired_ids.append(did)
                continue
            if actor_id and record.actor_id != actor_id:
                continue
            if form_type and record.form_type != form_type:
                continue
            active.append(record)
        for did in expired_ids:
            self._drafts.pop(did, None)
        return sorted(active, key=lambda r: r.updated_at, reverse=True)

    def delete_draft(self, draft_id: str) -> bool:
        return self._drafts.pop(draft_id, None) is not None

    def submit_idempotent(
        self,
        *,
        idempotency_key: str,
        operation_type: str,
        payload: dict[str, Any],
        actor_id: str,
        tenant_id: str = "big-bear",
        simulate_failure: str | None = None,
        offline_queued: bool = False,
    ) -> SubmissionOutcome:
        key = idempotency_key.strip()
        op = operation_type.strip()
        if not key:
            raise ValueError("idempotency_key is required for safe retries.")
        if not op:
            raise ValueError("operation_type is required.")

        is_inventory_op = op in INVENTORY_OPERATIONS
        if offline_queued:
            if is_inventory_op:
                raise OfflineQueueRejectedError(
                    "Inventory-changing operations remain strictly server-authoritative "
                    "and cannot be queued offline."
                )
            raise OfflineQueueRejectedError(
                "Offline mutation queues are disabled until conflict resolution, "
                "encryption, and sync safety are explicitly designed and approved."
            )

        payload_hash = _compute_payload_hash(op, payload)
        now = _utc_now()
        existing = self._submissions.get(key)

        if existing is not None:
            if existing.payload_hash != payload_hash:
                raise IdempotencyConflictError(
                    f"Idempotency key '{key}' was already used with a different payload."
                )
            if existing.state == SubmissionState.SAVED and existing.server_committed:
                return SubmissionOutcome(record=existing, replayed=True)
            # Retry of a previously failed or pending submission
            existing.attempt_count += 1
            existing.state = SubmissionState.PENDING
            existing.error_message = None
            existing.updated_at = now
            record = existing
        else:
            record = SubmissionRecord(
                submission_id=f"sub-{uuid.uuid4().hex[:10]}",
                idempotency_key=key,
                operation_type=op,
                actor_id=actor_id.strip() or "staff-unknown",
                tenant_id=tenant_id.strip() or "big-bear",
                state=SubmissionState.PENDING,
                server_committed=False,
                inventory_authoritative=is_inventory_op,
                attempt_count=1,
                payload_hash=payload_hash,
                created_at=now,
                updated_at=now,
            )
            self._submissions[key] = record

        if simulate_failure in {"timeout", "network_error"}:
            record.state = SubmissionState.FAILED
            record.server_committed = False
            record.error_message = (
                "Request timed out before server commit. Safe to retry with the same idempotency key."
                if simulate_failure == "timeout"
                else "Network interruption before server commit. Safe to retry with the same idempotency key."
            )
            record.updated_at = _utc_now()
            return SubmissionOutcome(record=record, replayed=False)

        # Server-authoritative commit
        self._commit_counter += 1
        committed_at = _utc_now()
        record.state = SubmissionState.SAVED
        record.server_committed = True
        record.committed_at = committed_at
        record.updated_at = committed_at
        record.error_message = None
        record.result = {
            "commit_seq": self._commit_counter,
            "operation_type": op,
            "server_authoritative": True,
            "inventory_authoritative": is_inventory_op,
            "status": "committed",
        }
        return SubmissionOutcome(record=record, replayed=False)

    def get_submission(self, idempotency_key: str) -> SubmissionRecord | None:
        return self._submissions.get(idempotency_key.strip())

    def list_submissions(
        self,
        *,
        state: SubmissionState | None = None,
        operation_type: str | None = None,
    ) -> list[SubmissionRecord]:
        items = list(self._submissions.values())
        if state is not None:
            items = [r for r in items if r.state == state]
        if operation_type:
            items = [r for r in items if r.operation_type == operation_type]
        return sorted(items, key=lambda r: r.updated_at, reverse=True)

    def connectivity_probe(self) -> dict[str, Any]:
        submissions = list(self._submissions.values())
        return {
            "status": "online",
            "server_authoritative": True,
            "offline_mutation_queue_allowed": self._policy.offline_mutation_queue_allowed,
            "inventory_server_authoritative": self._policy.inventory_server_authoritative,
            "checked_at": _utc_now().isoformat(),
            "counts": {
                "saved_submissions": sum(
                    1 for s in submissions if s.state == SubmissionState.SAVED
                ),
                "pending_submissions": sum(
                    1 for s in submissions if s.state == SubmissionState.PENDING
                ),
                "failed_submissions": sum(
                    1 for s in submissions if s.state == SubmissionState.FAILED
                ),
                "active_safe_drafts": len(self.list_drafts()),
            },
        }


low_connectivity_service = LowConnectivityService()
