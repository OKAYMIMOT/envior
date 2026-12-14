"""Discrepancy detection, root-cause scoring, and automated triage engine.

Implements PR 2.2 for autonomous-supply-chain-disrupti:
- Detects workflow obstructions, data drift, and multi-tier vendor anomalies.
- Computes deterministic root-cause risk scores, confidence, and severity levels.
- Recommends and optionally executes automated triage actions with audit logging.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.models import (
    Discrepancy,
    DiscrepancyStatus,
    SeverityLevel,
    Signal,
    TriageAction,
    TriageActionType,
)
from app.store import TenantStore

OBSTRUCTION_STATUSES = frozenset(
    {"blocked", "stalled", "customs_hold", "port_congestion", "halted", "delayed"}
)
VENDOR_ANOMALY_STATUSES = frozenset(
    {"offline", "insolvent", "sanctioned", "degraded", "outage", "suspended"}
)
OBSTRUCTION_SIGNAL_HINTS = ("delay", "obstruction", "congestion", "hold", "halt", "blocked")
DRIFT_SIGNAL_HINTS = ("drift", "mismatch", "variance", "discrepancy", "shortage")
ANOMALY_SIGNAL_HINTS = ("anomaly", "outage", "defect", "failure", "disruption", "risk")


@dataclass(frozen=True)
class DetectionFinding:
    """Intermediate finding produced by a single detector rule."""

    category: str
    risk_score: float
    confidence: float
    reason: str
    indicators: dict[str, Any]


def _safe_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _score_to_severity(score: float) -> SeverityLevel:
    if score >= 0.85:
        return SeverityLevel.CRITICAL
    if score >= 0.65:
        return SeverityLevel.HIGH
    if score >= 0.40:
        return SeverityLevel.MEDIUM
    return SeverityLevel.LOW


def _recommend_action(category: str, severity: SeverityLevel) -> TriageActionType:
    if severity == SeverityLevel.CRITICAL:
        if category == "vendor_anomaly":
            return TriageActionType.ACTIVATE_BACKUP_VENDOR
        if category == "workflow_obstruction":
            return TriageActionType.ACTIVATE_BACKUP_VENDOR
        return TriageActionType.EXPEDITE_ORDER
    if severity == SeverityLevel.HIGH:
        if category == "workflow_obstruction":
            return TriageActionType.REROUTE_SHIPMENT
        if category == "vendor_anomaly":
            return TriageActionType.ACTIVATE_BACKUP_VENDOR
        return TriageActionType.EXPEDITE_ORDER
    if severity == SeverityLevel.MEDIUM:
        return TriageActionType.ESCALATE_PROCUREMENT
    return TriageActionType.ACKNOWLEDGE


def _detect_workflow_obstruction(signal: Signal) -> DetectionFinding | None:
    payload = signal.payload or {}
    signal_type_lower = signal.signal_type.lower()
    reasons: list[str] = []
    indicators: dict[str, Any] = {}
    score = 0.0

    delay_hours = _safe_float(
        payload.get("delay_hours", payload.get("transit_delay_hours"))
    )
    if delay_hours is not None and delay_hours >= 12.0:
        indicators["delay_hours"] = delay_hours
        if delay_hours >= 72.0:
            score = max(score, 0.90)
        elif delay_hours >= 24.0:
            score = max(score, 0.72)
        else:
            score = max(score, 0.48)
        reasons.append(f"transit/workflow delay of {delay_hours:.1f}h")

    status = str(payload.get("status", "")).strip().lower()
    if status in OBSTRUCTION_STATUSES:
        indicators["status"] = status
        if status in {"halted", "blocked"}:
            score = max(score, 0.82)
        elif status in {"customs_hold", "port_congestion"}:
            score = max(score, 0.68)
        else:
            score = max(score, 0.50)
        reasons.append(f"workflow status='{status}'")

    if (
        score == 0.0
        and any(hint in signal_type_lower for hint in OBSTRUCTION_SIGNAL_HINTS)
        and (payload.get("obstructed") is True or payload.get("severity") in {"high", "critical"})
    ):
        score = 0.65
        indicators["signal_type"] = signal.signal_type
        reasons.append(f"obstruction signal '{signal.signal_type}'")

    if score <= 0.0:
        return None

    confidence = min(0.98, 0.72 + 0.12 * len(reasons))
    return DetectionFinding(
        category="workflow_obstruction",
        risk_score=score,
        confidence=round(confidence, 3),
        reason="; ".join(reasons),
        indicators=indicators,
    )


def _detect_data_drift(signal: Signal) -> DetectionFinding | None:
    payload = signal.payload or {}
    signal_type_lower = signal.signal_type.lower()
    reasons: list[str] = []
    indicators: dict[str, Any] = {}
    score = 0.0

    for key in ("inventory_delta_pct", "quantity_variance_pct", "price_drift_pct"):
        val = _safe_float(payload.get(key))
        if val is not None and abs(val) >= 15.0:
            abs_val = abs(val)
            indicators[key] = val
            if abs_val >= 50.0:
                score = max(score, 0.88)
            elif abs_val >= 30.0:
                score = max(score, 0.70)
            else:
                score = max(score, 0.48)
            reasons.append(f"{key}={val:.1f}%")

    expected_qty = _safe_float(payload.get("expected_qty"))
    actual_qty = _safe_float(payload.get("actual_qty"))
    if expected_qty is not None and actual_qty is not None and expected_qty > 0:
        pct_diff = abs(expected_qty - actual_qty) / expected_qty * 100.0
        if pct_diff >= 15.0:
            indicators["expected_qty"] = expected_qty
            indicators["actual_qty"] = actual_qty
            indicators["computed_qty_variance_pct"] = round(pct_diff, 2)
            if pct_diff >= 50.0:
                score = max(score, 0.88)
            elif pct_diff >= 30.0:
                score = max(score, 0.70)
            else:
                score = max(score, 0.48)
            reasons.append(
                f"quantity drift {pct_diff:.1f}% (expected {expected_qty:g}, actual {actual_qty:g})"
            )

    drift_score = _safe_float(payload.get("drift_score"))
    if drift_score is not None and drift_score >= 0.35:
        indicators["drift_score"] = drift_score
        score = max(score, min(0.95, drift_score))
        reasons.append(f"drift_score={drift_score:.2f}")

    if (
        score == 0.0
        and any(hint in signal_type_lower for hint in DRIFT_SIGNAL_HINTS)
        and payload.get("drift_detected") is True
    ):
        score = 0.55
        indicators["signal_type"] = signal.signal_type
        reasons.append(f"drift flag on '{signal.signal_type}'")

    if score <= 0.0:
        return None

    confidence = min(0.97, 0.74 + 0.10 * len(reasons))
    return DetectionFinding(
        category="data_drift",
        risk_score=score,
        confidence=round(confidence, 3),
        reason="; ".join(reasons),
        indicators=indicators,
    )


def _detect_vendor_anomaly(signal: Signal) -> DetectionFinding | None:
    payload = signal.payload or {}
    signal_type_lower = signal.signal_type.lower()
    reasons: list[str] = []
    indicators: dict[str, Any] = {}
    score = 0.0

    defect_rate = _safe_float(payload.get("defect_rate"))
    if defect_rate is not None and defect_rate >= 0.05:
        indicators["defect_rate"] = defect_rate
        if defect_rate >= 0.20:
            score = max(score, 0.90)
        elif defect_rate >= 0.10:
            score = max(score, 0.72)
        else:
            score = max(score, 0.50)
        reasons.append(f"defect_rate={defect_rate:.2%}")

    fulfillment_rate = _safe_float(payload.get("fulfillment_rate"))
    if fulfillment_rate is not None and fulfillment_rate < 0.85:
        indicators["fulfillment_rate"] = fulfillment_rate
        if fulfillment_rate < 0.50:
            score = max(score, 0.90)
        elif fulfillment_rate < 0.70:
            score = max(score, 0.72)
        else:
            score = max(score, 0.50)
        reasons.append(f"fulfillment_rate={fulfillment_rate:.2%}")

    vendor_status = str(payload.get("vendor_status", "")).strip().lower()
    if vendor_status in VENDOR_ANOMALY_STATUSES:
        indicators["vendor_status"] = vendor_status
        if vendor_status in {"offline", "insolvent", "sanctioned", "outage"}:
            score = max(score, 0.92)
        else:
            score = max(score, 0.68)
        reasons.append(f"vendor_status='{vendor_status}'")

    anomaly_score = _safe_float(payload.get("anomaly_score"))
    if anomaly_score is not None and anomaly_score >= 0.50:
        indicators["anomaly_score"] = anomaly_score
        score = max(score, min(0.96, anomaly_score))
        reasons.append(f"anomaly_score={anomaly_score:.2f}")

    if (
        score == 0.0
        and any(hint in signal_type_lower for hint in ANOMALY_SIGNAL_HINTS)
        and payload.get("anomaly_detected") is True
    ):
        score = 0.62
        indicators["signal_type"] = signal.signal_type
        reasons.append(f"anomaly flag on '{signal.signal_type}'")

    if score <= 0.0:
        return None

    confidence = min(0.98, 0.75 + 0.10 * len(reasons))
    return DetectionFinding(
        category="vendor_anomaly",
        risk_score=score,
        confidence=round(confidence, 3),
        reason="; ".join(reasons),
        indicators=indicators,
    )


class DiscrepancyEngine:
    """Detects supply-chain discrepancies, scores root causes, and runs triage."""

    def __init__(self, store: TenantStore) -> None:
        self.store = store

    def analyze_signals(
        self,
        tenant_id: str,
        signals: list[Signal],
        *,
        persist: bool = True,
        auto_triage: bool = False,
        actor: str = "discrepancy-engine",
    ) -> tuple[list[Discrepancy], list[TriageAction]]:
        """Analyze signals for a tenant, returning detected discrepancies and triage actions."""
        # Group corroborating signals by vendor_id to boost confidence on multi-signal events.
        vendor_signal_counts: dict[str, int] = {}
        for sig in signals:
            if sig.tenant_id != tenant_id:
                raise ValueError(
                    f"Signal '{sig.id}' belongs to tenant '{sig.tenant_id}', expected '{tenant_id}'"
                )
            vendor_signal_counts[sig.vendor_id] = vendor_signal_counts.get(sig.vendor_id, 0) + 1

        discrepancies: list[Discrepancy] = []
        triage_actions: list[TriageAction] = []

        for sig in signals:
            findings = self._evaluate_signal(sig)
            for finding in findings:
                # Multi-tier cascade boost: upstream tier >= 2 disruptions amplify risk slightly.
                tier_boost = 0.05 * max(0, sig.tier - 1)
                corroboration_boost = 0.04 if vendor_signal_counts[sig.vendor_id] > 1 else 0.0
                final_score = min(1.0, round(finding.risk_score + tier_boost, 3))
                final_confidence = min(0.99, round(finding.confidence + corroboration_boost, 3))
                severity = _score_to_severity(final_score)
                recommended_action = _recommend_action(finding.category, severity)

                summary = (
                    f"[Tier-{sig.tier} {sig.vendor_id}] {finding.category.replace('_', ' ')} "
                    f"(risk={final_score:.2f}, severity={severity.value}): {finding.reason}."
                )

                discrepancy = Discrepancy(
                    tenant_id=tenant_id,
                    signal_ids=[sig.id],
                    vendor_id=sig.vendor_id,
                    tier=sig.tier,
                    category=finding.category,
                    severity=severity,
                    confidence=final_confidence,
                    root_cause_summary=summary,
                    recommended_action=recommended_action,
                    status=DiscrepancyStatus.OPEN,
                )

                if persist:
                    self.store.save_discrepancy(tenant_id, discrepancy, actor=actor)

                if auto_triage:
                    action = self.execute_triage(
                        tenant_id=tenant_id,
                        discrepancy=discrepancy,
                        action_type=recommended_action,
                        actor=actor,
                        rationale=f"Automated triage for {finding.category}: {finding.reason}",
                        parameters={
                            "risk_score": final_score,
                            "indicators": finding.indicators,
                            "automated": True,
                        },
                        persist=persist,
                    )
                    discrepancy = discrepancy.model_copy(
                        update={"status": DiscrepancyStatus.TRIAGED}
                    )
                    triage_actions.append(action)

                discrepancies.append(discrepancy)

        return discrepancies, triage_actions

    def execute_triage(
        self,
        tenant_id: str,
        discrepancy: Discrepancy,
        action_type: TriageActionType,
        actor: str,
        rationale: str,
        parameters: dict[str, Any] | None = None,
        *,
        persist: bool = True,
    ) -> TriageAction:
        """Create a triage action and transition the discrepancy status."""
        if discrepancy.tenant_id != tenant_id:
            raise ValueError("Tenant mismatch during triage execution")

        new_status = (
            DiscrepancyStatus.DISMISSED
            if action_type == TriageActionType.DISMISS
            else DiscrepancyStatus.TRIAGED
        )
        triage_action = TriageAction(
            tenant_id=tenant_id,
            discrepancy_id=discrepancy.id,
            action_type=action_type,
            actor=actor,
            rationale=rationale,
            parameters=parameters or {},
            status="executed",
        )
        if persist:
            self.store.save_triage_action(tenant_id, triage_action, actor=actor)
            self.store.update_record(
                tenant_id,
                "discrepancies",
                discrepancy.id,
                {"status": new_status.value},
                actor=actor,
            )
        return triage_action

    def list_discrepancies(
        self,
        tenant_id: str,
        *,
        severity: SeverityLevel | None = None,
        status: DiscrepancyStatus | None = None,
        vendor_id: str | None = None,
        category: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Discrepancy]:
        """List persisted discrepancies for a tenant with optional filtering."""
        records = self.store.list_discrepancies(tenant_id, limit=10_000, offset=0)
        results: list[Discrepancy] = []
        for rec in records:
            disc = Discrepancy.model_validate(rec["payload"])
            if severity is not None and disc.severity != severity:
                continue
            if status is not None and disc.status != status:
                continue
            if vendor_id is not None and disc.vendor_id != vendor_id:
                continue
            if category is not None and disc.category != category:
                continue
            results.append(disc)
        return results[offset : offset + limit]

    @staticmethod
    def _evaluate_signal(signal: Signal) -> list[DetectionFinding]:
        findings: list[DetectionFinding] = []
        for detector in (
            _detect_workflow_obstruction,
            _detect_data_drift,
            _detect_vendor_anomaly,
        ):
            finding = detector(signal)
            if finding is not None:
                findings.append(finding)
        return findings
