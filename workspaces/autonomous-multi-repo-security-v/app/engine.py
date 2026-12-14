"""Discrepancy detection, root-cause scoring & automated triage engine (PR 2.2).

Detects CI/CD workflow obstructions, compliance/configuration data drift,
security vulnerability anomalies, and cross-repository fleet correlations
with deterministic severity/confidence scoring and automated triage actions.
"""

from __future__ import annotations

from collections import defaultdict

from pydantic import BaseModel, ConfigDict, Field

from app.models import Discrepancy, SeverityLevel, Signal, TriageAction, TriageStatus
from app.store import TenantStore

_SEVERITY_RANK: dict[SeverityLevel, int] = {
    SeverityLevel.INFO: 0,
    SeverityLevel.LOW: 1,
    SeverityLevel.MEDIUM: 2,
    SeverityLevel.HIGH: 3,
    SeverityLevel.CRITICAL: 4,
}

_OBSTRUCTION_KEYWORDS = (
    "blocked",
    "stalled",
    "timeout",
    "timed out",
    "gate failed",
    "bypassed",
    "pipeline failure",
    "ci failure",
    "stuck",
)

_DRIFT_KEYWORDS = (
    "drift",
    "misconfig",
    "out of sync",
    "unpinned",
    "policy mismatch",
    "compliance violation",
    "sbom mismatch",
    "baseline mismatch",
)

_ANOMALY_KEYWORDS = (
    "cve-",
    "vulnerability",
    "secret",
    "credential",
    "token leak",
    "exploit",
    "rce",
    "sql injection",
    "privilege escalation",
    "anomaly",
    "supply chain",
)


class AnalyzeRequest(BaseModel):
    """Request payload for running discrepancy detection and optional auto-triage."""

    model_config = ConfigDict(extra="forbid")

    tenant_id: str = Field(default="default", min_length=1, max_length=128)
    signals: list[Signal] | None = Field(default=None)
    auto_triage: bool = Field(default=True)
    actor: str = Field(default="triage-engine", min_length=1, max_length=128)


class AnalyzeResponse(BaseModel):
    """Result of discrepancy analysis and automated triage."""

    tenant_id: str
    analyzed_signals: int
    discrepancies_detected: int
    auto_triaged: int
    discrepancies: list[Discrepancy]
    triage_actions: list[TriageAction]


class DiscrepancyListResponse(BaseModel):
    """Tenant-scoped discrepancy listing response."""

    tenant_id: str
    count: int
    discrepancies: list[Discrepancy]


def _elevate_severity(base: SeverityLevel, minimum: SeverityLevel) -> SeverityLevel:
    return base if _SEVERITY_RANK[base] >= _SEVERITY_RANK[minimum] else minimum


def _signal_text(signal: Signal) -> str:
    return f"{signal.title} {signal.description}".lower()


def _detect_workflow_obstruction(signal: Signal) -> Discrepancy | None:
    payload = signal.payload or {}
    text = _signal_text(signal)
    gate_status = str(payload.get("gate_status", "")).lower()
    blocked = bool(payload.get("blocked", False))
    keyword_hit = any(kw in text for kw in _OBSTRUCTION_KEYWORDS)

    if not (blocked or gate_status in {"failed", "blocked", "timeout", "bypassed"} or keyword_hit):
        return None

    severity = _elevate_severity(signal.severity, SeverityLevel.HIGH)
    confidence = 0.92 if (blocked or gate_status in {"failed", "blocked", "timeout", "bypassed"}) else 0.80
    if gate_status == "bypassed":
        severity = SeverityLevel.CRITICAL
        confidence = 0.96

    cause_parts = [f"Pipeline '{signal.pipeline_id}' in repo '{signal.repo}' encountered a CI/CD gate obstruction"]
    if gate_status:
        cause_parts.append(f"(gate_status={gate_status})")
    if blocked:
        cause_parts.append("(blocked=true)")

    return Discrepancy(
        tenant_id=signal.tenant_id,
        signal_id=signal.id,
        category="workflow_obstruction",
        severity=severity,
        confidence=round(confidence, 3),
        summary=f"Workflow obstruction in {signal.repo}: {signal.title}",
        root_cause=" ".join(cause_parts) + ".",
        recommended_action=(
            f"Inspect pipeline '{signal.pipeline_id}', restore required security gate execution, "
            "and enforce branch protection before merging."
        ),
        status=TriageStatus.OPEN,
    )


def _detect_data_drift(signal: Signal) -> Discrepancy | None:
    payload = signal.payload or {}
    text = _signal_text(signal)
    drift_flag = bool(payload.get("drift_detected", False) or payload.get("policy_drift", False))
    baseline = payload.get("baseline_version")
    observed = payload.get("observed_version")
    version_mismatch = baseline is not None and observed is not None and str(baseline) != str(observed)
    keyword_hit = any(kw in text for kw in _DRIFT_KEYWORDS)

    if not (drift_flag or version_mismatch or keyword_hit):
        return None

    severity = _elevate_severity(signal.severity, SeverityLevel.MEDIUM)
    if version_mismatch and severity == SeverityLevel.MEDIUM:
        severity = SeverityLevel.HIGH
    confidence = 0.94 if (drift_flag or version_mismatch) else 0.82

    if version_mismatch:
        root_cause = (
            f"Configuration/dependency drift in '{signal.repo}': observed version '{observed}' "
            f"diverges from approved baseline '{baseline}'."
        )
    else:
        root_cause = (
            f"Compliance or policy baseline drift detected in '{signal.repo}' "
            f"from source '{signal.source}'."
        )

    return Discrepancy(
        tenant_id=signal.tenant_id,
        signal_id=signal.id,
        category="data_drift",
        severity=severity,
        confidence=round(confidence, 3),
        summary=f"Compliance/data drift in {signal.repo}: {signal.title}",
        root_cause=root_cause,
        recommended_action=(
            f"Reconcile '{signal.repo}' with the approved compliance baseline, pin versions/digests, "
            "and re-run CI policy verification."
        ),
        status=TriageStatus.OPEN,
    )


def _detect_anomaly(signal: Signal) -> Discrepancy | None:
    payload = signal.payload or {}
    text = _signal_text(signal)
    cvss = float(payload.get("cvss", 0.0) or 0.0)
    anomaly_score = float(payload.get("anomaly_score", 0.0) or 0.0)
    secret_exposed = bool(payload.get("secret_exposed", False))
    exploit_available = bool(payload.get("exploit_available", False))
    keyword_hit = any(kw in text for kw in _ANOMALY_KEYWORDS)
    high_sev = signal.severity in {SeverityLevel.CRITICAL, SeverityLevel.HIGH}

    if not (cvss >= 7.0 or anomaly_score >= 0.7 or secret_exposed or exploit_available or keyword_hit or high_sev):
        return None

    severity = signal.severity
    if secret_exposed or cvss >= 9.0 or (exploit_available and cvss >= 7.0):
        severity = SeverityLevel.CRITICAL
    elif cvss >= 7.0 or anomaly_score >= 0.85:
        severity = _elevate_severity(severity, SeverityLevel.HIGH)
    else:
        severity = _elevate_severity(severity, SeverityLevel.MEDIUM)

    confidence = 0.78
    if secret_exposed:
        confidence = 0.97
    elif cvss >= 7.0:
        confidence = min(0.98, 0.80 + (cvss / 100.0) * 1.5)
    elif anomaly_score >= 0.7:
        confidence = min(0.96, max(0.80, anomaly_score))

    factors: list[str] = []
    if secret_exposed:
        factors.append("exposed credential/secret")
    if cvss > 0:
        factors.append(f"CVSS={cvss:.1f}")
    if exploit_available:
        factors.append("known exploit available")
    if anomaly_score > 0:
        factors.append(f"anomaly_score={anomaly_score:.2f}")
    factor_str = f" ({', '.join(factors)})" if factors else ""

    action = (
        "Revoke and rotate exposed credentials immediately, scrub git history, and block deployment."
        if secret_exposed
        else f"Patch vulnerable dependency/code in '{signal.repo}', verify with security scan, and merge remediation PR."
    )

    return Discrepancy(
        tenant_id=signal.tenant_id,
        signal_id=signal.id,
        category="anomaly",
        severity=severity,
        confidence=round(confidence, 3),
        summary=f"Security anomaly in {signal.repo}: {signal.title}",
        root_cause=f"Security vulnerability or anomalous behavior detected by '{signal.source}' in '{signal.repo}'{factor_str}.",
        recommended_action=action,
        status=TriageStatus.OPEN,
    )


def _detect_multi_repo_correlations(signals: list[Signal]) -> list[Discrepancy]:
    """Detect shared vulnerabilities or packages impacting multiple repositories."""
    key_to_signals: dict[str, list[Signal]] = defaultdict(list)
    for sig in signals:
        payload = sig.payload or {}
        corr_key = payload.get("cve_id") or payload.get("package")
        if corr_key:
            key_to_signals[str(corr_key).strip().lower()].append(sig)

    correlated: list[Discrepancy] = []
    for corr_key, group in key_to_signals.items():
        repos = sorted({s.repo for s in group})
        if len(repos) < 2:
            continue
        primary = max(group, key=lambda s: _SEVERITY_RANK[s.severity])
        severity = _elevate_severity(primary.severity, SeverityLevel.HIGH)
        if len(repos) >= 3:
            severity = SeverityLevel.CRITICAL
        correlated.append(
            Discrepancy(
                tenant_id=primary.tenant_id,
                signal_id=primary.id,
                category="multi_repo_anomaly",
                severity=severity,
                confidence=round(min(0.98, 0.85 + 0.03 * len(repos)), 3),
                summary=f"Cross-repo issue '{corr_key}' affecting {len(repos)} repositories",
                root_cause=(
                    f"Shared vulnerability/package '{corr_key}' detected across "
                    f"{len(repos)} repositories: {', '.join(repos)}."
                ),
                recommended_action=(
                    f"Coordinate fleet-wide remediation PRs for '{corr_key}' across "
                    f"{', '.join(repos)} and enforce org-level CI policy."
                ),
                status=TriageStatus.OPEN,
            )
        )
    return correlated


def build_auto_triage_action(discrepancy: Discrepancy, actor: str = "triage-engine") -> TriageAction:
    """Create a deterministic automated triage action for a discrepancy."""
    if discrepancy.severity == SeverityLevel.CRITICAL:
        action_type = "quarantine_and_patch"
        new_status = TriageStatus.IN_PROGRESS
    elif discrepancy.severity == SeverityLevel.HIGH:
        action_type = "open_remediation_pr"
        new_status = TriageStatus.TRIAGED
    else:
        action_type = "schedule_remediation"
        new_status = TriageStatus.TRIAGED

    return TriageAction(
        tenant_id=discrepancy.tenant_id,
        discrepancy_id=discrepancy.id,
        action_type=action_type,
        actor=actor,
        rationale=(
            f"Auto-triaged {discrepancy.category} ({discrepancy.severity.value}, "
            f"confidence={discrepancy.confidence:.2f}): {discrepancy.recommended_action}"
        ),
        status=new_status,
    )


class DiscrepancyEngine:
    """Orchestrates signal analysis, root-cause scoring, auto-triage, and persistence."""

    def __init__(self, store: TenantStore) -> None:
        self.store = store

    def analyze(
        self,
        tenant_id: str,
        signals: list[Signal] | None = None,
        *,
        auto_triage: bool = True,
        actor: str = "triage-engine",
    ) -> AnalyzeResponse:
        """Analyze provided or stored signals for tenant_id and persist results."""
        if signals is None:
            stored = self.store.list_signals(tenant_id, limit=1000)
            target_signals = [Signal.model_validate(rec["payload"]) for rec in stored]
        else:
            target_signals = []
            for sig in signals:
                if sig.tenant_id != tenant_id:
                    sig = sig.model_copy(update={"tenant_id": tenant_id})
                target_signals.append(sig)

        detected: list[Discrepancy] = []
        for sig in target_signals:
            for detector in (_detect_workflow_obstruction, _detect_data_drift, _detect_anomaly):
                disc = detector(sig)
                if disc is not None:
                    detected.append(disc)

        detected.extend(_detect_multi_repo_correlations(target_signals))

        triage_actions: list[TriageAction] = []
        persisted_discrepancies: list[Discrepancy] = []

        for disc in detected:
            if auto_triage:
                action = build_auto_triage_action(disc, actor=actor)
                disc = disc.model_copy(update={"status": action.status})
                self.store.save_discrepancy(tenant_id, disc, actor=actor)
                self.store.save_triage_action(tenant_id, action, actor=actor)
                triage_actions.append(action)
            else:
                self.store.save_discrepancy(tenant_id, disc, actor=actor)
            persisted_discrepancies.append(disc)

        return AnalyzeResponse(
            tenant_id=tenant_id,
            analyzed_signals=len(target_signals),
            discrepancies_detected=len(persisted_discrepancies),
            auto_triaged=len(triage_actions),
            discrepancies=persisted_discrepancies,
            triage_actions=triage_actions,
        )

    def list_discrepancies(
        self,
        tenant_id: str,
        *,
        severity: SeverityLevel | None = None,
        category: str | None = None,
        status: TriageStatus | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Discrepancy]:
        """List tenant-scoped discrepancies with optional filtering."""
        records = self.store.list_discrepancies(tenant_id, limit=1000, offset=0)
        items = [Discrepancy.model_validate(rec["payload"]) for rec in records]

        if severity is not None:
            items = [d for d in items if d.severity == severity]
        if category is not None:
            cat_norm = category.strip().lower()
            items = [d for d in items if d.category.lower() == cat_norm]
        if status is not None:
            items = [d for d in items if d.status == status]

        return items[offset : offset + limit]
