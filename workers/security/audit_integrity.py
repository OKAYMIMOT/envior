"""Tamper-evident audit logging for consequential actions (PR 21.7)."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
from typing import Any, Dict, List, Optional
import uuid


class PolicyDecision(str, Enum):
    """Policy decision recorded for a consequential action."""

    ALLOW = "allow"
    DENY = "deny"
    REQUIRE_APPROVAL = "require_approval"


class AuditIntegrityError(ValueError):
    """Raised when an audit record is invalid or tamper-evidence verification fails."""


GENESIS_HASH = "0" * 64


def _compute_record_hash(
    record_id: str,
    actor: str,
    action: str,
    inputs: Dict[str, Any],
    outputs: Dict[str, Any],
    policy_decision: PolicyDecision,
    timestamp: datetime,
    previous_hash: str,
) -> str:
    payload = {
        "record_id": record_id,
        "actor": actor,
        "action": action,
        "inputs": inputs,
        "outputs": outputs,
        "policy_decision": policy_decision.value,
        "timestamp": timestamp.isoformat(),
        "previous_hash": previous_hash,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()


@dataclass
class AuditRecord:
    """Immutable-by-convention audit record for a consequential action."""

    record_id: str
    actor: str
    action: str
    inputs: Dict[str, Any]
    outputs: Dict[str, Any]
    policy_decision: PolicyDecision
    timestamp: datetime
    previous_hash: str
    record_hash: str


class AuditLog:
    """Append-only, hash-chained audit log for consequential actions."""

    def __init__(self) -> None:
        self._records: List[AuditRecord] = []

    @property
    def records(self) -> List[AuditRecord]:
        """Return a shallow copy of recorded audit entries."""
        return list(self._records)

    def record(
        self,
        actor: str,
        action: str,
        inputs: Optional[Dict[str, Any]],
        outputs: Optional[Dict[str, Any]],
        policy_decision: PolicyDecision | str,
        timestamp: Optional[datetime] = None,
    ) -> AuditRecord:
        """Record a consequential action with tamper-evident hash chaining."""
        if not actor or not actor.strip():
            raise AuditIntegrityError("actor must be a non-empty string")
        if not action or not action.strip():
            raise AuditIntegrityError("action must be a non-empty string")

        decision = (
            policy_decision
            if isinstance(policy_decision, PolicyDecision)
            else PolicyDecision(policy_decision)
        )
        ts = timestamp or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)

        norm_inputs = deepcopy(inputs) if inputs is not None else {}
        norm_outputs = deepcopy(outputs) if outputs is not None else {}
        previous_hash = self._records[-1].record_hash if self._records else GENESIS_HASH
        record_id = str(uuid.uuid4())
        record_hash = _compute_record_hash(
            record_id=record_id,
            actor=actor,
            action=action,
            inputs=norm_inputs,
            outputs=norm_outputs,
            policy_decision=decision,
            timestamp=ts,
            previous_hash=previous_hash,
        )
        entry = AuditRecord(
            record_id=record_id,
            actor=actor,
            action=action,
            inputs=norm_inputs,
            outputs=norm_outputs,
            policy_decision=decision,
            timestamp=ts,
            previous_hash=previous_hash,
            record_hash=record_hash,
        )
        self._records.append(entry)
        return entry

    def verify_integrity(self) -> bool:
        """Verify the hash chain of all audit records; raise AuditIntegrityError on tampering."""
        expected_prev = GENESIS_HASH
        for idx, entry in enumerate(self._records):
            if entry.previous_hash != expected_prev:
                raise AuditIntegrityError(
                    f"Broken audit chain at index {idx}: expected previous_hash {expected_prev}, got {entry.previous_hash}"
                )
            recomputed = _compute_record_hash(
                record_id=entry.record_id,
                actor=entry.actor,
                action=entry.action,
                inputs=entry.inputs,
                outputs=entry.outputs,
                policy_decision=entry.policy_decision,
                timestamp=entry.timestamp,
                previous_hash=entry.previous_hash,
            )
            if entry.record_hash != recomputed:
                raise AuditIntegrityError(
                    f"Tampered audit record at index {idx} ({entry.record_id})"
                )
            expected_prev = entry.record_hash
        return True

    def query(
        self,
        actor: Optional[str] = None,
        action: Optional[str] = None,
        policy_decision: Optional[PolicyDecision] = None,
    ) -> List[AuditRecord]:
        """Filter audit records by actor, action, and/or policy decision."""
        results = self._records
        if actor is not None:
            results = [r for r in results if r.actor == actor]
        if action is not None:
            results = [r for r in results if r.action == action]
        if policy_decision is not None:
            results = [r for r in results if r.policy_decision == policy_decision]
        return list(results)
