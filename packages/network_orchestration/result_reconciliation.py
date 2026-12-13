"""Result reconciliation for multi-agent / specialist outputs (PR 17.4).

Resolves duplicates, detects schema errors, and identifies conflicting outputs
and disagreement. Conflicts are explicitly retained and escalated rather than
hidden by arbitrary merging.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable


class ReconciliationStatus(str, Enum):
    """Overall status of a reconciliation run."""

    CLEAN = "clean"
    ESCALATED = "escalated"


@dataclass(frozen=True)
class WorkerResult:
    """A single output produced by a worker or specialist."""

    result_id: str
    worker_id: str
    task_id: str
    payload: dict[str, Any]
    schema_name: str = "default"
    confidence: float = 1.0
    evidence_refs: tuple[str, ...] = ()
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass(frozen=True)
class SchemaErrorRecord:
    """Record of a worker result that failed schema validation."""

    result_id: str
    worker_id: str
    task_id: str
    schema_name: str
    errors: tuple[str, ...]


@dataclass(frozen=True)
class ReconciledResult:
    """A deduplicated, schema-valid, non-conflicting result."""

    task_id: str
    schema_name: str
    payload: dict[str, Any]
    content_hash: str
    contributing_result_ids: tuple[str, ...]
    contributing_worker_ids: tuple[str, ...]
    evidence_refs: tuple[str, ...]
    max_confidence: float


@dataclass(frozen=True)
class ConflictRecord:
    """A retained conflict between two or more schema-valid outputs for the same task."""

    task_id: str
    schema_name: str
    variants: tuple[WorkerResult, ...]
    disagreement_keys: tuple[str, ...]
    escalated: bool = True
    escalation_reason: str = "Conflicting outputs retained for escalation; arbitrary merge prohibited."


@dataclass(frozen=True)
class ReconciliationReport:
    """Complete output of a result reconciliation pass."""

    status: ReconciliationStatus
    reconciled_results: tuple[ReconciledResult, ...]
    conflicts: tuple[ConflictRecord, ...]
    schema_errors: tuple[SchemaErrorRecord, ...]
    duplicate_count: int
    requires_escalation: bool


SchemaValidator = Callable[[dict[str, Any]], list[str]]


def _canonical_hash(payload: dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 hash of a JSON-serializable payload."""
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _find_disagreement_keys(variants: list[WorkerResult]) -> tuple[str, ...]:
    """Return sorted top-level keys whose values differ across variants."""
    all_keys: set[str] = set()
    for v in variants:
        all_keys.update(v.payload.keys())
    diff_keys: list[str] = []
    for key in sorted(all_keys):
        values = [
            json.dumps(v.payload.get(key), sort_keys=True, default=str)
            for v in variants
        ]
        if len(set(values)) > 1:
            diff_keys.append(key)
    return tuple(diff_keys)


class ResultReconciler:
    """Reconciles worker outputs while retaining and escalating conflicts."""

    def __init__(
        self,
        validators: dict[str, SchemaValidator] | None = None,
    ) -> None:
        self._validators: dict[str, SchemaValidator] = dict(validators or {})

    def register_validator(self, schema_name: str, validator: SchemaValidator) -> None:
        """Register a schema validator returning a list of error strings (empty = valid)."""
        self._validators[schema_name] = validator

    def _validate(self, result: WorkerResult) -> list[str]:
        if not isinstance(result.payload, dict):
            return ["payload must be a dict"]
        validator = self._validators.get(result.schema_name)
        if validator is None:
            return []
        return list(validator(result.payload))

    def reconcile(self, results: list[WorkerResult]) -> ReconciliationReport:
        """Reconcile a batch of worker results.

        - Schema-invalid results are quarantined in ``schema_errors``.
        - Exact duplicates (same ``task_id`` and canonical payload hash) are
          deduplicated while preserving all contributing worker/result IDs.
        - Conflicting outputs for the same ``task_id`` are retained in
          ``conflicts`` with ``escalated=True`` rather than arbitrarily merged.
        """
        schema_errors: list[SchemaErrorRecord] = []
        valid_by_task: dict[str, list[WorkerResult]] = {}

        for res in results:
            errors = self._validate(res)
            if errors:
                schema_errors.append(
                    SchemaErrorRecord(
                        result_id=res.result_id,
                        worker_id=res.worker_id,
                        task_id=res.task_id,
                        schema_name=res.schema_name,
                        errors=tuple(errors),
                    )
                )
            else:
                valid_by_task.setdefault(res.task_id, []).append(res)

        reconciled: list[ReconciledResult] = []
        conflicts: list[ConflictRecord] = []
        duplicate_count = 0

        for task_id, task_results in valid_by_task.items():
            by_hash: dict[str, list[WorkerResult]] = {}
            for res in task_results:
                h = _canonical_hash(res.payload)
                by_hash.setdefault(h, []).append(res)

            if len(by_hash) == 1:
                content_hash, group = next(iter(by_hash.items()))
                duplicate_count += len(group) - 1
                evidence: list[str] = []
                for g in group:
                    for ref in g.evidence_refs:
                        if ref not in evidence:
                            evidence.append(ref)
                reconciled.append(
                    ReconciledResult(
                        task_id=task_id,
                        schema_name=group[0].schema_name,
                        payload=dict(group[0].payload),
                        content_hash=content_hash,
                        contributing_result_ids=tuple(g.result_id for g in group),
                        contributing_worker_ids=tuple(dict.fromkeys(g.worker_id for g in group)),
                        evidence_refs=tuple(evidence),
                        max_confidence=max(g.confidence for g in group),
                    )
                )
            else:
                # Retain one representative per distinct variant, preserving all
                # conflicting outputs for escalation instead of arbitrary merging.
                distinct_variants: list[WorkerResult] = []
                for group in by_hash.values():
                    duplicate_count += len(group) - 1
                    distinct_variants.append(group[0])
                disagreement_keys = _find_disagreement_keys(distinct_variants)
                conflicts.append(
                    ConflictRecord(
                        task_id=task_id,
                        schema_name=distinct_variants[0].schema_name,
                        variants=tuple(distinct_variants),
                        disagreement_keys=disagreement_keys,
                        escalated=True,
                    )
                )

        requires_escalation = bool(conflicts or schema_errors)
        status = (
            ReconciliationStatus.ESCALATED
            if requires_escalation
            else ReconciliationStatus.CLEAN
        )
        return ReconciliationReport(
            status=status,
            reconciled_results=tuple(reconciled),
            conflicts=tuple(conflicts),
            schema_errors=tuple(schema_errors),
            duplicate_count=duplicate_count,
            requires_escalation=requires_escalation,
        )
