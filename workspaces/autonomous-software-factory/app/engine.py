"""PR 2.2 — Discrepancy detection, root-cause scoring & automated triage engine.

Detects workflow obstructions, data drift, and operational anomalies from
ingested or inline signals, computes deterministic root-cause risk scores,
persists discrepancies and automated triage actions to PersistentStore, and
maintains strict tenant isolation.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.models import (
    Discrepancy,
    DiscrepancyStatus,
    Severity,
    Signal,
    TriageAction,
    TriageActionStatus,
)
from app.store import PersistentStore

OBSTRUCTION_STATUSES = frozenset({"blocked", "stalled", "failed", "timeout", "halted"})


@dataclass(frozen=True)
class DetectionFinding:
    """Internal representation of a single detected discrepancy with its score."""

    category: str
    score: float
    severity: Severity
    summary: str
    root_cause: str
    recommended_action: str
    auto_action_type: str
    signal_ids: list[str]


def score_to_severity(score: float) -> Severity:
    """Map a 0-100 risk score to a canonical Severity level."""
    clamped = max(0.0, min(100.0, float(score)))
    if clamped >= 85.0:
        return Severity.CRITICAL
    if clamped >= 65.0:
        return Severity.HIGH
    if clamped >= 40.0:
        return Severity.MEDIUM
    return Severity.LOW


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _detect_workflow_obstruction(signal: Signal) -> DetectionFinding | None:
    payload = signal.payload
    status = str(payload.get("status", "")).strip().lower()
    queue_depth = _as_int(payload.get("queue_depth", 0))
    latency_ms = _as_float(payload.get("latency_ms", 0.0))
    retry_count = _as_int(payload.get("retry_count", 0))

    reasons: list[str] = []
    score = 0.0

    if status in OBSTRUCTION_STATUSES:
        reasons.append(f"stage status='{status}'")
        score = max(score, 90.0 if status in {"failed", "halted"} else 72.0)
    if queue_depth >= 50:
        reasons.append(f"queue_depth={queue_depth} (>=50)")
        score = max(score, min(95.0, 50.0 + (queue_depth - 50) * 0.4))
    if latency_ms >= 5000.0:
        reasons.append(f"latency_ms={latency_ms:.0f} (>=5000)")
        score = max(score, min(92.0, 55.0 + (latency_ms - 5000.0) / 500.0))
    if retry_count >= 5:
        reasons.append(f"retry_count={retry_count} (>=5)")
        score = max(score, min(88.0, 48.0 + retry_count * 4.0))

    if not reasons:
        return None

    severity = score_to_severity(score)
    action_type = (
        "quarantine_and_reroute"
        if severity in {Severity.CRITICAL, Severity.HIGH}
        else "throttle_and_retry"
    )
    return DetectionFinding(
        category="workflow_obstruction",
        score=round(score, 2),
        severity=severity,
        summary=f"Workflow obstruction on {signal.source} ({signal.signal_type})",
        root_cause="; ".join(reasons),
        recommended_action=(
            "Isolate blocked worker stage, drain backlog queue, and trigger fallback pipeline."
            if severity in {Severity.CRITICAL, Severity.HIGH}
            else "Apply exponential backoff and monitor stage latency."
        ),
        auto_action_type=action_type,
        signal_ids=[signal.id],
    )


def _detect_data_drift(signal: Signal) -> DetectionFinding | None:
    payload = signal.payload
    schema_mismatch = bool(payload.get("schema_mismatch", False))
    drift_score = _as_float(payload.get("drift_score", 0.0))
    expected_hash = payload.get("expected_hash")
    actual_hash = payload.get("actual_hash")
    hash_mismatch = (
        expected_hash is not None
        and actual_hash is not None
        and str(expected_hash) != str(actual_hash)
    )
    missing_fields = payload.get("missing_fields")
    has_missing = isinstance(missing_fields, list) and len(missing_fields) > 0

    reasons: list[str] = []
    score = 0.0

    if schema_mismatch:
        reasons.append("schema_mismatch=True")
        score = max(score, 85.0)
    if hash_mismatch:
        reasons.append("expected_hash!=actual_hash")
        score = max(score, 88.0)
    if drift_score >= 0.35:
        reasons.append(f"drift_score={drift_score:.2f} (>=0.35)")
        score = max(score, min(95.0, drift_score * 100.0))
    if has_missing:
        reasons.append(f"missing_fields={missing_fields}")
        score = max(score, min(82.0, 45.0 + len(missing_fields) * 10.0))

    if not reasons:
        return None

    severity = score_to_severity(score)
    action_type = (
        "freeze_schema_and_rollback"
        if severity in {Severity.CRITICAL, Severity.HIGH}
        else "flag_for_schema_review"
    )
    return DetectionFinding(
        category="data_drift",
        score=round(score, 2),
        severity=severity,
        summary=f"Data drift detected from {signal.source} ({signal.signal_type})",
        root_cause="; ".join(reasons),
        recommended_action=(
            "Pin last verified contract hash, block unvalidated writes, and reconcile schema."
            if severity in {Severity.CRITICAL, Severity.HIGH}
            else "Audit incoming payload contract against baseline schema."
        ),
        auto_action_type=action_type,
        signal_ids=[signal.id],
    )


def _detect_anomaly(signal: Signal) -> DetectionFinding | None:
    payload = signal.payload
    error_rate = _as_float(payload.get("error_rate", 0.0))
    anomaly_score = _as_float(payload.get("anomaly_score", 0.0))
    z_score = abs(_as_float(payload.get("z_score", 0.0)))
    unverified_methodology = bool(payload.get("unverified_methodology", False))

    reasons: list[str] = []
    score = 0.0

    if error_rate >= 0.15:
        reasons.append(f"error_rate={error_rate:.2f} (>=0.15)")
        score = max(score, min(98.0, 40.0 + error_rate * 100.0))
    if anomaly_score >= 0.7:
        reasons.append(f"anomaly_score={anomaly_score:.2f} (>=0.70)")
        score = max(score, min(96.0, anomaly_score * 100.0))
    if z_score >= 3.0:
        reasons.append(f"|z_score|={z_score:.2f} (>=3.0)")
        score = max(score, min(94.0, 40.0 + z_score * 12.0))
    if unverified_methodology:
        reasons.append("unverified_methodology=True")
        score = max(score, 68.0)

    if not reasons:
        return None

    severity = score_to_severity(score)
    action_type = (
        "escalate_and_snapshot_evidence"
        if severity in {Severity.CRITICAL, Severity.HIGH}
        else "log_anomaly_observation"
    )
    return DetectionFinding(
        category="anomaly",
        score=round(score, 2),
        severity=severity,
        summary=f"Operational anomaly in {signal.source} ({signal.signal_type})",
        root_cause="; ".join(reasons),
        recommended_action=(
            "Capture immutable evidence snapshot, halt automated promotion, and alert on-call."
            if severity in {Severity.CRITICAL, Severity.HIGH}
            else "Continue telemetry collection and verify against rolling baseline."
        ),
        auto_action_type=action_type,
        signal_ids=[signal.id],
    )


def evaluate_signal(signal: Signal) -> list[DetectionFinding]:
    """Run all discrepancy detectors against a single normalized Signal."""
    findings: list[DetectionFinding] = []
    for detector in (_detect_workflow_obstruction, _detect_data_drift, _detect_anomaly):
        finding = detector(signal)
        if finding is not None:
            findings.append(finding)
    return findings


class DiscrepancyEngine:
    """Discrepancy detection, root-cause scoring, and automated triage engine."""

    def __init__(self, store: PersistentStore) -> None:
        self._store = store

    def _load_signals_from_store(self, tenant_id: str) -> list[Signal]:
        records = self._store.list_records(tenant_id, "signal", limit=500, offset=0)
        signals: list[Signal] = []
        for rec in records:
            payload = dict(rec["payload"])
            payload.setdefault("id", rec["id"])
            payload.setdefault("tenant_id", tenant_id)
            payload.setdefault("source", "store")
            payload.setdefault("signal_type", "generic")
            signals.append(Signal.model_validate(payload))
        return signals

    def analyze_signals(
        self,
        tenant_id: str,
        signals: list[Signal] | None = None,
        *,
        auto_triage: bool = True,
        actor: str = "discrepancy-engine",
    ) -> dict[str, Any]:
        """Analyze signals for a tenant, persist discrepancies, and optionally auto-triage."""
        target_signals = (
            signals if signals is not None else self._load_signals_from_store(tenant_id)
        )

        discrepancies_out: list[dict[str, Any]] = []
        triage_actions_out: list[dict[str, Any]] = []

        for sig in target_signals:
            if sig.tenant_id != tenant_id:
                raise ValueError(
                    f"Signal '{sig.id}' belongs to tenant '{sig.tenant_id}', "
                    f"expected '{tenant_id}'"
                )
            for finding in evaluate_signal(sig):
                disc = Discrepancy(
                    tenant_id=tenant_id,
                    signal_ids=finding.signal_ids,
                    category=finding.category,
                    severity=finding.severity,
                    summary=finding.summary,
                    root_cause=finding.root_cause,
                    recommended_action=finding.recommended_action,
                    status=DiscrepancyStatus.OPEN,
                )
                disc_payload = disc.model_dump(mode="json")
                disc_payload["risk_score"] = finding.score

                stored_disc = self._store.create_record(
                    tenant_id=tenant_id,
                    entity_type="discrepancy",
                    payload=disc_payload,
                    record_id=disc.id,
                    actor=actor,
                )

                if auto_triage and finding.severity in {Severity.HIGH, Severity.CRITICAL}:
                    action = TriageAction(
                        tenant_id=tenant_id,
                        discrepancy_id=disc.id,
                        action_type=finding.auto_action_type,
                        actor=actor,
                        notes=(
                            f"Auto-triaged ({finding.severity.value}, score={finding.score}): "
                            f"{finding.recommended_action}"
                        ),
                        status=TriageActionStatus.EXECUTED,
                    )
                    stored_action = self._store.create_record(
                        tenant_id=tenant_id,
                        entity_type="triage_action",
                        payload=action.model_dump(mode="json"),
                        record_id=action.id,
                        actor=actor,
                    )
                    updated_disc = self._store.update_record(
                        tenant_id=tenant_id,
                        entity_type="discrepancy",
                        record_id=disc.id,
                        updates={"status": DiscrepancyStatus.TRIAGED.value},
                        actor=actor,
                    )
                    if updated_disc is not None:
                        stored_disc = updated_disc
                    triage_actions_out.append(stored_action["payload"])

                discrepancies_out.append(stored_disc["payload"])

        severity_counts: dict[str, int] = {s.value: 0 for s in Severity}
        for item in discrepancies_out:
            sev = str(item.get("severity", Severity.MEDIUM.value))
            severity_counts[sev] = severity_counts.get(sev, 0) + 1

        return {
            "tenant_id": tenant_id,
            "signals_analyzed": len(target_signals),
            "discrepancies_detected": len(discrepancies_out),
            "auto_triaged": len(triage_actions_out),
            "severity_counts": severity_counts,
            "discrepancies": discrepancies_out,
            "triage_actions": triage_actions_out,
        }

    def list_discrepancies(
        self,
        tenant_id: str,
        *,
        severity: Severity | None = None,
        category: str | None = None,
        status: DiscrepancyStatus | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """List persisted discrepancies for a tenant with optional filters."""
        records = self._store.list_records(tenant_id, "discrepancy", limit=1000, offset=0)
        items: list[dict[str, Any]] = []
        for rec in records:
            payload = rec["payload"]
            if severity is not None and payload.get("severity") != severity.value:
                continue
            if category is not None and payload.get("category") != category:
                continue
            if status is not None and payload.get("status") != status.value:
                continue
            items.append(payload)
        return items[offset : offset + limit]

    def triage_discrepancy(
        self,
        tenant_id: str,
        discrepancy_id: str,
        *,
        action_type: str,
        actor: str = "operator",
        notes: str = "",
        resolve: bool = False,
    ) -> dict[str, Any] | None:
        """Apply a manual triage action to a tenant's discrepancy."""
        existing = self._store.get_record(tenant_id, "discrepancy", discrepancy_id)
        if existing is None:
            return None

        action = TriageAction(
            tenant_id=tenant_id,
            discrepancy_id=discrepancy_id,
            action_type=action_type,
            actor=actor,
            notes=notes,
            status=TriageActionStatus.EXECUTED,
        )
        self._store.create_record(
            tenant_id=tenant_id,
            entity_type="triage_action",
            payload=action.model_dump(mode="json"),
            record_id=action.id,
            actor=actor,
        )
        new_status = (
            DiscrepancyStatus.RESOLVED.value if resolve else DiscrepancyStatus.TRIAGED.value
        )
        updated = self._store.update_record(
            tenant_id=tenant_id,
            entity_type="discrepancy",
            record_id=discrepancy_id,
            updates={"status": new_status},
            actor=actor,
        )
        return {
            "discrepancy": updated["payload"] if updated else existing["payload"],
            "triage_action": action.model_dump(mode="json"),
        }
