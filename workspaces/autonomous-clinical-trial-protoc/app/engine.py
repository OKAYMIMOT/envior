"""Discrepancy detection, root-cause scoring, and automated triage engine.

Implements PR 2.2 for autonomous-clinical-trial-protoc:
- Detects workflow obstructions, data drift, and clinical/operational anomalies.
- Computes deterministic, bounded [0.0, 1.0] root-cause confidence scores.
- Generates automated triage actions and persists results to the tenant-scoped store.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.models import (
    Discrepancy,
    DiscrepancyStatus,
    SeverityLevel,
    Signal,
    TriageAction,
    TriageActionStatus,
)
from app.store import TenantStore

SEVERITY_RANK: dict[SeverityLevel, int] = {
    SeverityLevel.CRITICAL: 4,
    SeverityLevel.HIGH: 3,
    SeverityLevel.MEDIUM: 2,
    SeverityLevel.LOW: 1,
}


def _clamp_score(value: float) -> float:
    return round(max(0.0, min(1.0, value)), 4)


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


@dataclass(slots=True)
class AnalysisResult:
    """Structured output of a discrepancy analysis run."""

    tenant_id: str
    signals_analyzed: int
    discrepancies: list[Discrepancy] = field(default_factory=list)
    triage_actions: list[TriageAction] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        by_severity: dict[str, int] = {level.value: 0 for level in SeverityLevel}
        by_category: dict[str, int] = {}
        for item in self.discrepancies:
            by_severity[item.severity.value] = by_severity.get(item.severity.value, 0) + 1
            by_category[item.category] = by_category.get(item.category, 0) + 1
        return {
            "signals_analyzed": self.signals_analyzed,
            "discrepancies_detected": len(self.discrepancies),
            "triage_actions_created": len(self.triage_actions),
            "by_severity": by_severity,
            "by_category": by_category,
        }


class DiscrepancyEngine:
    """Rule-based clinical trial protocol deviation detector and triage engine."""

    def __init__(self, store: TenantStore | None = None) -> None:
        self._store = store

    def detect_for_signal(self, signal: Signal) -> list[Discrepancy]:
        """Evaluate a single Signal and return all detected Discrepancies."""
        payload = signal.payload or {}
        findings: list[Discrepancy] = []

        findings.extend(self._detect_workflow_obstructions(signal, payload))
        findings.extend(self._detect_data_drift(signal, payload))
        findings.extend(self._detect_anomalies(signal, payload))

        findings.sort(
            key=lambda d: (SEVERITY_RANK[d.severity], d.root_cause_score),
            reverse=True,
        )
        return findings

    def triage_discrepancy(self, discrepancy: Discrepancy) -> TriageAction:
        """Create an automated TriageAction based on discrepancy severity and category."""
        if discrepancy.severity == SeverityLevel.CRITICAL:
            action_type = "escalate_medical_monitor_and_capa"
            status = TriageActionStatus.EXECUTED
            discrepancy.status = DiscrepancyStatus.TRIAGED
            rationale = (
                f"Critical {discrepancy.category} (score={discrepancy.root_cause_score:.2f}): "
                f"{discrepancy.recommended_remediation}"
            )
        elif discrepancy.severity == SeverityLevel.HIGH:
            action_type = "assign_cra_remediation"
            status = TriageActionStatus.EXECUTED
            discrepancy.status = DiscrepancyStatus.TRIAGED
            rationale = (
                f"High-severity {discrepancy.category} (score={discrepancy.root_cause_score:.2f}): "
                f"{discrepancy.recommended_remediation}"
            )
        elif discrepancy.severity == SeverityLevel.MEDIUM:
            action_type = "queue_site_data_query"
            status = TriageActionStatus.PENDING
            rationale = (
                f"Medium-severity {discrepancy.category} queued for site follow-up: "
                f"{discrepancy.recommended_remediation}"
            )
        else:
            action_type = "log_monitoring_note"
            status = TriageActionStatus.PENDING
            rationale = (
                f"Low-severity {discrepancy.category} logged for routine monitoring."
            )

        return TriageAction(
            tenant_id=discrepancy.tenant_id,
            discrepancy_id=discrepancy.id,
            action_type=action_type,
            actor="triage-engine",
            rationale=rationale,
            status=status,
        )

    def analyze_signals(
        self,
        tenant_id: str,
        signals: list[Signal],
        *,
        auto_triage: bool = True,
        persist: bool = True,
    ) -> AnalysisResult:
        """Analyze a batch of signals for a single tenant, optionally triaging and persisting."""
        all_discrepancies: list[Discrepancy] = []
        all_actions: list[TriageAction] = []

        scoped_signals = [s for s in signals if s.tenant_id == tenant_id]

        for signal in scoped_signals:
            detected = self.detect_for_signal(signal)
            for discrepancy in detected:
                if auto_triage:
                    action = self.triage_discrepancy(discrepancy)
                    all_actions.append(action)
                    if persist and self._store is not None:
                        self._store.save_triage_action(
                            tenant_id, action, actor="triage-engine"
                        )
                all_discrepancies.append(discrepancy)
                if persist and self._store is not None:
                    self._store.save_discrepancy(
                        tenant_id, discrepancy, actor="discrepancy-engine"
                    )

        all_discrepancies.sort(
            key=lambda d: (SEVERITY_RANK[d.severity], d.root_cause_score),
            reverse=True,
        )
        return AnalysisResult(
            tenant_id=tenant_id,
            signals_analyzed=len(scoped_signals),
            discrepancies=all_discrepancies,
            triage_actions=all_actions,
        )

    # ------------------------------------------------------------------
    # Detection Rule Families
    # ------------------------------------------------------------------

    def _detect_workflow_obstructions(
        self, signal: Signal, payload: dict[str, Any]
    ) -> list[Discrepancy]:
        findings: list[Discrepancy] = []

        # 1. Missing informed consent / regulatory signature
        consent_signed = payload.get("informed_consent_signed")
        consent_status = str(payload.get("consent_status", "")).strip().lower()
        signature_missing = bool(payload.get("signature_missing", False))
        if consent_signed is False or consent_status in {"missing", "expired", "revoked"} or signature_missing:
            findings.append(
                Discrepancy(
                    tenant_id=signal.tenant_id,
                    signal_id=signal.id,
                    category="workflow_obstruction",
                    severity=SeverityLevel.CRITICAL,
                    title="Missing or invalid informed consent / regulatory signature",
                    description=(
                        f"Trial {signal.trial_id} at {signal.site_id} recorded a procedure "
                        f"without valid informed consent or required investigator signature."
                    ),
                    root_cause_score=_clamp_score(0.94),
                    recommended_remediation=(
                        "Halt non-emergent protocol procedures, obtain IRB-approved informed "
                        "consent, and file a 21 CFR Part 11 CAPA record."
                    ),
                )
            )

        # 2. Visit window violation
        overdue_days = _as_float(
            payload.get("visit_window_days_overdue", payload.get("days_overdue"))
        )
        if overdue_days is not None and overdue_days > 0:
            severity = SeverityLevel.HIGH if overdue_days > 7 else SeverityLevel.MEDIUM
            score = _clamp_score(0.60 + min(overdue_days / 30.0, 0.35))
            findings.append(
                Discrepancy(
                    tenant_id=signal.tenant_id,
                    signal_id=signal.id,
                    category="workflow_obstruction",
                    severity=severity,
                    title=f"Protocol visit window exceeded by {int(overdue_days)} day(s)",
                    description=(
                        f"Scheduled visit for trial {signal.trial_id} at {signal.site_id} "
                        f"is overdue by {overdue_days:.1f} day(s)."
                    ),
                    root_cause_score=score,
                    recommended_remediation=(
                        "Log protocol deviation, reschedule site visit immediately, and notify CRA."
                    ),
                )
            )

        # 3. Blocked / stalled workflow or pending approvals
        workflow_status = str(payload.get("workflow_status", "")).strip().lower()
        hours_pending = _as_float(payload.get("hours_pending")) or 0.0
        if workflow_status in {"blocked", "stalled", "overdue"} or hours_pending >= 48.0:
            severity = SeverityLevel.HIGH if workflow_status == "blocked" or hours_pending >= 72.0 else SeverityLevel.MEDIUM
            score = _clamp_score(0.70 + min(hours_pending / 240.0, 0.22))
            findings.append(
                Discrepancy(
                    tenant_id=signal.tenant_id,
                    signal_id=signal.id,
                    category="workflow_obstruction",
                    severity=severity,
                    title="Clinical workflow obstruction detected",
                    description=(
                        f"Workflow status='{workflow_status or 'pending'}' with "
                        f"{hours_pending:.1f}h pending at {signal.site_id}."
                    ),
                    root_cause_score=score,
                    recommended_remediation=(
                        "Escalate to Clinical Operations Lead to clear approval or site bottleneck."
                    ),
                )
            )

        return findings

    def _detect_data_drift(
        self, signal: Signal, payload: dict[str, Any]
    ) -> list[Discrepancy]:
        findings: list[Discrepancy] = []

        # 1. Protocol version mismatch
        expected_version = payload.get("expected_protocol_version")
        version_drift_flag = bool(payload.get("protocol_version_drift", False))
        if (
            isinstance(expected_version, str)
            and expected_version.strip()
            and expected_version.strip() != signal.protocol_version
        ) or version_drift_flag:
            findings.append(
                Discrepancy(
                    tenant_id=signal.tenant_id,
                    signal_id=signal.id,
                    category="data_drift",
                    severity=SeverityLevel.HIGH,
                    title="Protocol version drift detected",
                    description=(
                        f"Signal reported protocol_version='{signal.protocol_version}' "
                        f"but expected '{expected_version or 'active amendment'}' at {signal.site_id}."
                    ),
                    root_cause_score=_clamp_score(0.86),
                    recommended_remediation=(
                        "Re-train site staff on the active protocol amendment and reconcile EDC eCRF fields."
                    ),
                )
            )

        # 2. Missing required fields / null-rate drift
        missing_fields = payload.get("missing_fields")
        missing_count = len(missing_fields) if isinstance(missing_fields, list) else 0
        null_rate = _as_float(payload.get("null_rate")) or 0.0
        if missing_count > 0 or null_rate > 0.15:
            severity = (
                SeverityLevel.HIGH
                if missing_count >= 3 or null_rate >= 0.35
                else SeverityLevel.MEDIUM
            )
            score = _clamp_score(0.55 + min(missing_count * 0.08, 0.25) + min(null_rate * 0.4, 0.18))
            findings.append(
                Discrepancy(
                    tenant_id=signal.tenant_id,
                    signal_id=signal.id,
                    category="data_drift",
                    severity=severity,
                    title="eCRF schema completeness / data drift detected",
                    description=(
                        f"Detected {missing_count} missing required field(s) and "
                        f"null_rate={null_rate:.2f} in {signal.source} feed."
                    ),
                    root_cause_score=score,
                    recommended_remediation=(
                        "Run EDC data-query reconciliation and enforce mandatory eCRF validation rules."
                    ),
                )
            )

        # 3. Laboratory unit or reference range drift
        if bool(payload.get("lab_unit_mismatch", False)) or bool(payload.get("reference_range_drift", False)):
            findings.append(
                Discrepancy(
                    tenant_id=signal.tenant_id,
                    signal_id=signal.id,
                    category="data_drift",
                    severity=SeverityLevel.HIGH,
                    title="Central lab unit or reference range drift",
                    description=(
                        f"Laboratory feed from {signal.source} at {signal.site_id} "
                        f"exhibits unit or reference-range mismatch."
                    ),
                    root_cause_score=_clamp_score(0.84),
                    recommended_remediation=(
                        "Normalize central-lab units to CDISC/SI standards and re-validate affected records."
                    ),
                )
            )

        return findings

    def _detect_anomalies(
        self, signal: Signal, payload: dict[str, Any]
    ) -> list[Discrepancy]:
        findings: list[Discrepancy] = []

        # 1. Dose / administration anomaly
        dose_variance = _as_float(payload.get("dose_variance_pct"))
        dosage_error = bool(payload.get("dosage_error", False))
        unscheduled_dose = bool(payload.get("unscheduled_dose", False))
        if (dose_variance is not None and abs(dose_variance) >= 10.0) or dosage_error or unscheduled_dose:
            variance_mag = abs(dose_variance) if dose_variance is not None else 0.0
            severity = (
                SeverityLevel.CRITICAL
                if dosage_error or variance_mag >= 25.0
                else SeverityLevel.HIGH
            )
            score = _clamp_score(0.78 + min(variance_mag / 100.0, 0.18) + (0.08 if dosage_error else 0.0))
            findings.append(
                Discrepancy(
                    tenant_id=signal.tenant_id,
                    signal_id=signal.id,
                    category="anomaly",
                    severity=severity,
                    title="Investigational product dosing anomaly",
                    description=(
                        f"Dosing anomaly detected for trial {signal.trial_id} "
                        f"(variance={variance_mag:.1f}%, dosage_error={dosage_error}, "
                        f"unscheduled_dose={unscheduled_dose})."
                    ),
                    root_cause_score=score,
                    recommended_remediation=(
                        "Trigger immediate Medical Monitor safety review and file a protocol deviation report."
                    ),
                )
            )

        # 2. Expedited SAE reporting delay
        sae_hours = _as_float(payload.get("sae_reported_hours"))
        unreported_ae = bool(payload.get("unreported_ae", False))
        if (sae_hours is not None and sae_hours > 24.0) or unreported_ae:
            findings.append(
                Discrepancy(
                    tenant_id=signal.tenant_id,
                    signal_id=signal.id,
                    category="anomaly",
                    severity=SeverityLevel.CRITICAL,
                    title="Serious Adverse Event (SAE) reporting compliance breach",
                    description=(
                        f"SAE reporting window exceeded (hours={sae_hours}, "
                        f"unreported_ae={unreported_ae}) for trial {signal.trial_id}."
                    ),
                    root_cause_score=_clamp_score(0.96),
                    recommended_remediation=(
                        "Submit expedited SAE report to sponsor, IRB, and regulatory authority immediately."
                    ),
                )
            )

        # 3. Statistical outlier / anomaly score
        z_score = _as_float(payload.get("z_score"))
        anomaly_score = _as_float(payload.get("anomaly_score"))
        if (z_score is not None and abs(z_score) >= 3.0) or (
            anomaly_score is not None and anomaly_score >= 0.75
        ):
            z_mag = abs(z_score) if z_score is not None else 0.0
            a_mag = anomaly_score if anomaly_score is not None else 0.0
            severity = (
                SeverityLevel.HIGH
                if z_mag >= 4.0 or a_mag >= 0.90
                else SeverityLevel.MEDIUM
            )
            score = _clamp_score(max(a_mag, 0.65 + min(z_mag / 15.0, 0.30)))
            findings.append(
                Discrepancy(
                    tenant_id=signal.tenant_id,
                    signal_id=signal.id,
                    category="anomaly",
                    severity=severity,
                    title="Statistical clinical data outlier detected",
                    description=(
                        f"Outlier signal in {signal.source} (z_score={z_score}, "
                        f"anomaly_score={anomaly_score})."
                    ),
                    root_cause_score=score,
                    recommended_remediation=(
                        "Audit source EDC/lab record for transcription error or clinical outlier."
                    ),
                )
            )

        return findings
