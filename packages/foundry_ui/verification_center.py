"""P6-07 — Verification Center Service, Registry & UI Renderer.

Projects independent verifier evidence (P4-01) and release decision dossiers (P4-06)
into a transparent, at-a-glance Verification Center:
- Requirement-to-gate matrix (passed / failed / not_run / waived)
- Evidence viewer (screenshots, traces, logs, reports)
- Defect severity register with remediation links
- Release readiness explanation where no aggregate score hides critical failures
"""

from __future__ import annotations

import hashlib
import html
import json
from datetime import UTC, datetime
from typing import Any

from packages.common_models.release_dossier import (
    ReleaseDecisionStatus,
    ReleaseGateRecord,
    ReleaseWaiver,
    RequirementEvidenceStatus,
    RiskEntry,
    RiskSeverity,
    RiskStatus,
    WaiverScopeType,
)
from packages.common_models.verification_center import (
    BuildEnvironmentIdentity,
    DefectSeverity,
    EvidenceArtifactKind,
    EvidenceContractSpec,
    EvidenceViewerDetail,
    EvidenceViewerItem,
    GateStateCounts,
    GateSummaryRow,
    InvalidateEvidenceRequest,
    QualityHeadlineState,
    ReleaseReadinessExplanation,
    ReproducibilityInfo,
    RequirementGateCell,
    RequirementMatrixRow,
    VerificationCenterInput,
    VerificationCenterSnapshot,
    VerificationDefect,
    VerificationGateState,
    VerificationWaiverRecord,
    WaiverCreateRequest,
)
from workers.testing.evidence_contract_verifier import (
    EvidenceContractReport,
    GateArtifact,
    GateStatus,
)
from workers.testing.release_dossier import L3_VERIFIED_CAPABILITIES

# Gates whose unwaived failure is automatically treated as a critical defect.
CRITICAL_SECURITY_AND_CORE_GATES: frozenset[str] = frozenset(
    {
        "security_vulnerability",
        "privacy_secret_handling",
        "auth_authorization",
        "persistence_migrations",
        "build_dependency_integrity",
        "unit_tests",
        "integration_tests",
        "requirement_coverage",
    }
)

# Canonical per-gate evidence contracts (UI-12 Master Spec Section 7.6).
# A passing basic_health_check NEVER implies auth, persistence, accessibility,
# security, performance, or browser behavior passed.
DEFAULT_GATE_EVIDENCE_CONTRACTS: dict[str, EvidenceContractSpec] = {
    "basic_health_check": EvidenceContractSpec(
        gate_id="basic_health_check",
        scope_description="Process boots and responds 200 OK on /health; proves liveness only.",
        required_artifact_kinds=[EvidenceArtifactKind.LOG],
        independent_of_gates=[
            "auth_authorization",
            "persistence_migrations",
            "accessibility_wcag",
            "security_vulnerability",
            "performance_slo",
            "browser_e2e",
        ],
    ),
    "unit_tests": EvidenceContractSpec(
        gate_id="unit_tests",
        scope_description="Isolated unit test suite passes with zero unhandled failures.",
        required_artifact_kinds=[EvidenceArtifactKind.REPORT, EvidenceArtifactKind.LOG],
        independent_of_gates=["integration_tests", "browser_e2e", "security_vulnerability"],
    ),
    "integration_tests": EvidenceContractSpec(
        gate_id="integration_tests",
        scope_description="API contract and service integration suite verified against real endpoints.",
        required_artifact_kinds=[EvidenceArtifactKind.REPORT, EvidenceArtifactKind.TRACE],
        independent_of_gates=["unit_tests", "browser_e2e", "performance_slo"],
    ),
    "auth_authorization": EvidenceContractSpec(
        gate_id="auth_authorization",
        scope_description="Server-enforced authentication and role/permission denials verified.",
        required_artifact_kinds=[EvidenceArtifactKind.REPORT, EvidenceArtifactKind.LOG],
        independent_of_gates=["basic_health_check", "unit_tests"],
    ),
    "persistence_migrations": EvidenceContractSpec(
        gate_id="persistence_migrations",
        scope_description="Database schema migrations and round-trip persistence verified.",
        required_artifact_kinds=[EvidenceArtifactKind.LOG, EvidenceArtifactKind.REPORT],
        independent_of_gates=["basic_health_check", "unit_tests"],
    ),
    "security_vulnerability": EvidenceContractSpec(
        gate_id="security_vulnerability",
        scope_description="Static/dependency/secret security scans pass with zero critical findings.",
        required_artifact_kinds=[EvidenceArtifactKind.REPORT],
        independent_of_gates=["basic_health_check", "unit_tests", "integration_tests"],
    ),
    "accessibility_wcag": EvidenceContractSpec(
        gate_id="accessibility_wcag",
        scope_description="WCAG 2.2 AA semantic landmarks, keyboard navigation, and contrast checks pass.",
        required_artifact_kinds=[EvidenceArtifactKind.REPORT, EvidenceArtifactKind.SCREENSHOT],
        independent_of_gates=["basic_health_check", "unit_tests"],
    ),
    "performance_slo": EvidenceContractSpec(
        gate_id="performance_slo",
        scope_description="Latency and throughput budgets verified under load profile.",
        required_artifact_kinds=[EvidenceArtifactKind.REPORT, EvidenceArtifactKind.TRACE],
        independent_of_gates=["basic_health_check", "unit_tests"],
    ),
    "browser_e2e": EvidenceContractSpec(
        gate_id="browser_e2e",
        scope_description="End-to-end browser workflow verified with screenshots and traces.",
        required_artifact_kinds=[EvidenceArtifactKind.SCREENSHOT, EvidenceArtifactKind.TRACE],
        independent_of_gates=["basic_health_check", "unit_tests"],
    ),
}

BASELINE_INDEPENDENT_GATES: tuple[str, ...] = (
    "unit_tests",
    "integration_tests",
    "auth_authorization",
    "persistence_migrations",
    "security_vulnerability",
    "accessibility_wcag",
    "performance_slo",
    "browser_e2e",
)

_SEVERITY_ORDER: dict[DefectSeverity, int] = {
    DefectSeverity.CRITICAL: 0,
    DefectSeverity.HIGH: 1,
    DefectSeverity.MEDIUM: 2,
    DefectSeverity.LOW: 3,
}


def classify_evidence_kind(artifact: GateArtifact) -> EvidenceArtifactKind:
    """Classify a GateArtifact into screenshot, trace, log, report, or other."""
    media = (artifact.media_type or "").lower()
    name = (artifact.name or "").lower()
    path = (artifact.path or "").lower()
    combined = f"{name} {path}"

    if media.startswith("image/") or any(
        ext in combined for ext in (".png", ".jpg", ".jpeg", ".webp", ".gif", "screenshot")
    ):
        return EvidenceArtifactKind.SCREENSHOT

    if (
        "trace" in media
        or "trace" in combined
        or "opentelemetry" in combined
        or "har" in combined
        or path.endswith(".zip")
    ):
        return EvidenceArtifactKind.TRACE

    if media in ("text/plain", "text/x-log") or any(
        tok in combined for tok in (".log", "stdout", "stderr", "console_log", "run.log")
    ):
        return EvidenceArtifactKind.LOG

    if media in (
        "application/json",
        "text/html",
        "text/markdown",
        "application/xml",
        "text/xml",
    ) or any(
        tok in combined
        for tok in (
            "report",
            "junit",
            "sarif",
            "summary",
            "dossier",
            "coverage",
            ".json",
            ".html",
            ".md",
        )
    ):
        return EvidenceArtifactKind.REPORT

    return EvidenceArtifactKind.OTHER


def _make_session_id(project_slug: str, release_version: str, evaluated_at: datetime) -> str:
    seed = f"{project_slug}|{release_version}|{evaluated_at.isoformat()}"
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]
    safe_slug = "".join(
        ch if ch.isalnum() or ch in ("-", "_") else "-" for ch in project_slug.lower()
    )
    return f"vc-{safe_slug[:24]}-{digest}"


def _make_artifact_id(gate_id: str, artifact: GateArtifact, index: int) -> str:
    short_hash = artifact.sha256[:10]
    return f"ev-{gate_id}-{index:02d}-{short_hash}"


def _normalize_gate_records(payload: VerificationCenterInput) -> dict[str, ReleaseGateRecord]:
    """Build normalized independent gate records from dossier, gate_records, and gate_results."""
    records: dict[str, ReleaseGateRecord] = {}

    if payload.dossier is not None:
        for gate_id, rec in payload.dossier.gate_records.items():
            records[gate_id] = rec

    for rec in payload.gate_records:
        records[rec.gate_id] = rec

    for result in payload.gate_results:
        records[result.gate_id] = ReleaseGateRecord(
            gate_id=result.gate_id,
            status=result.status,
            mandatory=True,
            waivable=False,
            evidence_summary=result.evidence_summary,
            artifacts=list(result.artifacts),
            artifact_hash=result.artifact_hash,
            tool_name=result.tool_name,
            tool_version=result.tool_version,
            timestamp=result.timestamp,
        )

    return records


def _active_waivers(
    waivers: list[ReleaseWaiver],
    reference_time: datetime,
) -> tuple[dict[str, ReleaseWaiver], dict[str, ReleaseWaiver], dict[str, ReleaseWaiver]]:
    """Index active, non-expired waivers by scope type (gate, requirement, risk)."""
    gate_waivers: dict[str, ReleaseWaiver] = {}
    req_waivers: dict[str, ReleaseWaiver] = {}
    risk_waivers: dict[str, ReleaseWaiver] = {}

    for w in waivers:
        if not w.is_active_at(reference_time):
            continue
        if w.scope_type == WaiverScopeType.GATE:
            gate_waivers[w.target_id] = w
        elif w.scope_type == WaiverScopeType.REQUIREMENT:
            req_waivers[w.target_id] = w
        elif w.scope_type == WaiverScopeType.RISK:
            risk_waivers[w.target_id] = w

    return gate_waivers, req_waivers, risk_waivers


def _resolve_gate_state(
    record: ReleaseGateRecord | None,
    gate_waiver: ReleaseWaiver | None,
    *,
    blocked_reason: str = "",
    stale_reason: str = "",
) -> tuple[VerificationGateState, str | None]:
    """Derive explicit 6-state VerificationGateState strictly from independent verifier record.

    Never collapses NOT_RUN, BLOCKED, WAIVED, or STALE into PASS.
    """
    if blocked_reason:
        if gate_waiver is not None and (record is None or record.waivable or not record.mandatory):
            return VerificationGateState.WAIVED, gate_waiver.waiver_id
        return VerificationGateState.BLOCKED, None

    if record is None:
        if gate_waiver is not None:
            return VerificationGateState.WAIVED, gate_waiver.waiver_id
        return VerificationGateState.NOT_RUN, None

    if stale_reason:
        return VerificationGateState.STALE, None

    if record.status == GateStatus.PASSED:
        return VerificationGateState.PASSED, None

    if gate_waiver is not None and (record.waivable or not record.mandatory):
        return VerificationGateState.WAIVED, gate_waiver.waiver_id

    if record.status == GateStatus.FAILED:
        return VerificationGateState.FAILED, None

    return VerificationGateState.NOT_RUN, None


def _count_states(states: list[VerificationGateState]) -> GateStateCounts:
    return GateStateCounts(
        passed=sum(1 for s in states if s == VerificationGateState.PASSED),
        failed=sum(1 for s in states if s == VerificationGateState.FAILED),
        not_run=sum(1 for s in states if s == VerificationGateState.NOT_RUN),
        blocked=sum(1 for s in states if s == VerificationGateState.BLOCKED),
        waived=sum(1 for s in states if s == VerificationGateState.WAIVED),
        stale=sum(1 for s in states if s == VerificationGateState.STALE),
        total=len(states),
    )


def _severity_from_risk(severity: RiskSeverity) -> DefectSeverity:
    mapping = {
        RiskSeverity.CRITICAL: DefectSeverity.CRITICAL,
        RiskSeverity.HIGH: DefectSeverity.HIGH,
        RiskSeverity.MEDIUM: DefectSeverity.MEDIUM,
        RiskSeverity.LOW: DefectSeverity.LOW,
    }
    return mapping[severity]


def build_verification_center_snapshot(
    payload: VerificationCenterInput,
    *,
    session_id: str | None = None,
) -> VerificationCenterSnapshot:
    """Compile a P6-07 VerificationCenterSnapshot from independent verifier records."""
    evaluated_at = payload.evaluated_at
    if evaluated_at.tzinfo is None:
        evaluated_at = evaluated_at.replace(tzinfo=UTC)

    sid = session_id or _make_session_id(
        payload.project_slug, payload.release_version, evaluated_at
    )

    # Combine waivers & risks from dossier (if provided) and direct input
    all_waivers: list[ReleaseWaiver] = []
    if payload.dossier is not None:
        all_waivers.extend(payload.dossier.waivers)
    all_waivers.extend(payload.waivers)

    all_risks: list[RiskEntry] = []
    if payload.dossier is not None:
        all_risks.extend(payload.dossier.risk_register)
    all_risks.extend(payload.risks)

    gate_waivers, req_waivers, risk_waivers = _active_waivers(all_waivers, evaluated_at)
    gate_records = _normalize_gate_records(payload)

    # Collect all gate IDs referenced in gate_records, blocked_gates, or requirements
    all_gate_ids: set[str] = set(gate_records.keys())
    all_gate_ids.update(payload.blocked_gates.keys())
    all_gate_ids.update(payload.gate_contracts.keys())
    if payload.dossier is not None:
        all_gate_ids.update(payload.dossier.mandatory_gates)
        for row in payload.dossier.requirement_matrix:
            all_gate_ids.update(row.required_gates)
    for req in payload.requirements:
        all_gate_ids.update(req.required_gates)

    sorted_gate_ids = sorted(all_gate_ids)

    # Map gate_id -> requirement_ids that depend on it
    gate_to_reqs: dict[str, list[str]] = {gid: [] for gid in sorted_gate_ids}
    if payload.requirements:
        for req in payload.requirements:
            for gid in req.required_gates:
                gate_to_reqs.setdefault(gid, [])
                if req.requirement_id not in gate_to_reqs[gid]:
                    gate_to_reqs[gid].append(req.requirement_id)
    elif payload.dossier is not None:
        for row in payload.dossier.requirement_matrix:
            for gid in row.required_gates:
                gate_to_reqs.setdefault(gid, [])
                if row.requirement_id not in gate_to_reqs[gid]:
                    gate_to_reqs[gid].append(row.requirement_id)

    # 1. Index all evidence artifacts with stable IDs and kind classification
    evidence_items: list[EvidenceViewerItem] = []
    gate_artifact_ids: dict[str, list[str]] = {gid: [] for gid in sorted_gate_ids}
    evidence_by_kind: dict[str, int] = {kind.value: 0 for kind in EvidenceArtifactKind}

    for gid in sorted_gate_ids:
        rec = gate_records.get(gid)
        if rec is None:
            continue
        for idx, artifact in enumerate(rec.artifacts, start=1):
            aid = _make_artifact_id(gid, artifact, idx)
            kind = classify_evidence_kind(artifact)
            preview = (
                payload.artifact_previews.get(aid)
                or payload.artifact_previews.get(artifact.name)
                or payload.artifact_previews.get(artifact.sha256)
                or f"{rec.evidence_summary} (sha256={artifact.sha256[:16]}...)"
            )
            item = EvidenceViewerItem(
                artifact_id=aid,
                gate_id=gid,
                requirement_ids=list(gate_to_reqs.get(gid, [])),
                kind=kind,
                name=artifact.name,
                path=artifact.path,
                media_type=artifact.media_type,
                sha256=artifact.sha256,
                size_bytes=artifact.size_bytes,
                preview_text=preview,
                content_url=f"/api/v1/verification-center/sessions/{sid}/evidence/{aid}",
                verifier_tool=rec.tool_name,
                verifier_version=rec.tool_version,
                recorded_at=rec.timestamp or evaluated_at.isoformat(),
            )
            evidence_items.append(item)
            gate_artifact_ids[gid].append(aid)
            evidence_by_kind[kind.value] = evidence_by_kind.get(kind.value, 0) + 1

    # 2. Build normalized gate summary rows with 6-state status, staleness, contracts & reproducibility
    active_commit_sha = (
        payload.environment_identity.commit_sha if payload.environment_identity is not None else ""
    )
    active_build_id = (
        payload.environment_identity.build_id if payload.environment_identity is not None else ""
    )

    gate_summaries: list[GateSummaryRow] = []
    gate_summary_map: dict[str, GateSummaryRow] = {}
    for gid in sorted_gate_ids:
        rec = gate_records.get(gid)
        waiver = gate_waivers.get(gid)
        blocked_reason = payload.blocked_gates.get(gid, "")
        evidence_commit_sha = payload.gate_commit_shas.get(
            gid, active_commit_sha if rec is not None else ""
        )
        stale_reason = ""
        if (
            rec is not None
            and active_commit_sha
            and active_commit_sha != "unknown"
            and evidence_commit_sha
            and evidence_commit_sha != "unknown"
            and evidence_commit_sha != active_commit_sha
        ):
            stale_reason = (
                f"Evidence was produced for commit {evidence_commit_sha[:12]} "
                f"but active build is {active_commit_sha[:12]}."
            )

        state, waiver_id = _resolve_gate_state(
            rec,
            waiver,
            blocked_reason=blocked_reason,
            stale_reason=stale_reason,
        )
        contract = payload.gate_contracts.get(gid) or DEFAULT_GATE_EVIDENCE_CONTRACTS.get(
            gid,
            EvidenceContractSpec(
                gate_id=gid,
                scope_description=f"Independent verification contract for gate '{gid}'.",
                required_artifact_kinds=[EvidenceArtifactKind.REPORT],
                independent_of_gates=["basic_health_check"],
            ),
        )
        repro = payload.gate_reproducibility.get(gid)
        if repro is None and rec is not None:
            repro = ReproducibilityInfo(
                command=f"envior verify --gate {gid} --project {payload.project_slug}",
                tool_name=rec.tool_name,
                tool_version=rec.tool_version,
                agent_actor=rec.tool_name or "independent-verifier",
                artifact_sha256=rec.artifact_hash,
            )

        if rec is None:
            summary_text = (
                f"Blocked: {blocked_reason}"
                if blocked_reason
                else "No independent verifier record submitted for this gate."
            )
            summary = GateSummaryRow(
                gate_id=gid,
                state=state,
                canonical_status=state.to_canonical(),
                raw_verifier_status=GateStatus.NOT_RUN,
                mandatory=True,
                waivable=gid not in CRITICAL_SECURITY_AND_CORE_GATES,
                waiver_id=waiver_id,
                blocked_reason=blocked_reason,
                stale_reason=stale_reason,
                evidence_commit_sha=evidence_commit_sha,
                evidence_build_id="",
                agent_actor=repro.agent_actor if repro else "independent-verifier",
                evidence_summary=summary_text,
                artifact_ids=[],
                artifact_hash="",
                tool_name="",
                tool_version="",
                timestamp="",
                reproducibility=repro,
                evidence_contract=contract,
                from_independent_verifier=True,
            )
        else:
            summary_text = (
                f"STALE: {stale_reason} ({rec.evidence_summary})"
                if stale_reason
                else (f"BLOCKED: {blocked_reason}" if blocked_reason else rec.evidence_summary)
            )
            summary = GateSummaryRow(
                gate_id=gid,
                state=state,
                canonical_status=state.to_canonical(),
                raw_verifier_status=rec.status,
                mandatory=rec.mandatory,
                waivable=rec.waivable,
                waiver_id=waiver_id,
                blocked_reason=blocked_reason,
                stale_reason=stale_reason,
                evidence_commit_sha=evidence_commit_sha,
                evidence_build_id=active_build_id,
                agent_actor=(repro.agent_actor if repro else rec.tool_name)
                or "independent-verifier",
                evidence_summary=summary_text,
                artifact_ids=list(gate_artifact_ids.get(gid, [])),
                artifact_hash=rec.artifact_hash,
                tool_name=rec.tool_name,
                tool_version=rec.tool_version,
                timestamp=rec.timestamp,
                reproducibility=repro,
                evidence_contract=contract,
                from_independent_verifier=True,
            )
        gate_summaries.append(summary)
        gate_summary_map[gid] = summary

    # 3. Build defects list (explicit + auto-derived from failed gates & critical/high open risks)
    defects: list[VerificationDefect] = []
    seen_defect_gates: set[str] = set()
    remediation_base = payload.remediation_base_url.rstrip("/")

    for d in payload.defects:
        g_summary = gate_summary_map.get(d.gate_id)
        waived = g_summary.state == VerificationGateState.WAIVED if g_summary else False
        waiver_id = g_summary.waiver_id if waived and g_summary else None
        merged_artifacts = list(
            dict.fromkeys([*d.artifact_ids, *gate_artifact_ids.get(d.gate_id, [])])
        )
        defects.append(
            VerificationDefect(
                defect_id=d.defect_id,
                title=d.title,
                severity=d.severity,
                gate_id=d.gate_id,
                requirement_ids=list(d.requirement_ids or gate_to_reqs.get(d.gate_id, [])),
                description=d.description,
                remediation_summary=d.remediation_summary,
                remediation_link=d.remediation_link,
                artifact_ids=merged_artifacts,
                blocking=d.blocking and not waived,
                waived=waived,
                waiver_id=waiver_id,
                source="independent_verifier",
            )
        )
        seen_defect_gates.add(d.gate_id)

    for gs in gate_summaries:
        if gs.state == VerificationGateState.FAILED and gs.gate_id not in seen_defect_gates:
            is_critical = gs.mandatory or gs.gate_id in CRITICAL_SECURITY_AND_CORE_GATES
            severity = DefectSeverity.CRITICAL if is_critical else DefectSeverity.HIGH
            defects.append(
                VerificationDefect(
                    defect_id=f"def-gate-{gs.gate_id}",
                    title=f"Independent gate '{gs.gate_id}' failed verification",
                    severity=severity,
                    gate_id=gs.gate_id,
                    requirement_ids=list(gate_to_reqs.get(gs.gate_id, [])),
                    description=gs.evidence_summary,
                    remediation_summary=(
                        f"Inspect evidence artifacts for '{gs.gate_id}', fix the root cause, "
                        "and re-run the independent verifier."
                    ),
                    remediation_link=f"{remediation_base}/{sid}/gates/{gs.gate_id}",
                    artifact_ids=list(gs.artifact_ids),
                    blocking=gs.mandatory,
                    waived=False,
                    waiver_id=None,
                    source="independent_verifier_gate",
                )
            )

    for risk in all_risks:
        if risk.status != RiskStatus.OPEN:
            continue
        r_waiver = risk_waivers.get(risk.risk_id)
        if risk.severity in (RiskSeverity.CRITICAL, RiskSeverity.HIGH):
            primary_gate = (
                risk.affected_gates[0] if risk.affected_gates else "release_risk_register"
            )
            defects.append(
                VerificationDefect(
                    defect_id=f"def-risk-{risk.risk_id}",
                    title=risk.title,
                    severity=_severity_from_risk(risk.severity),
                    gate_id=primary_gate,
                    requirement_ids=list(risk.affected_requirements),
                    description=risk.description,
                    remediation_summary=risk.mitigation,
                    remediation_link=f"{remediation_base}/{sid}/risks/{risk.risk_id}",
                    artifact_ids=list(gate_artifact_ids.get(primary_gate, [])),
                    blocking=r_waiver is None,
                    waived=r_waiver is not None,
                    waiver_id=r_waiver.waiver_id if r_waiver else None,
                    source="risk_register",
                )
            )

    defects.sort(key=lambda d: (_SEVERITY_ORDER[d.severity], d.defect_id))

    # Map requirement_id -> defect_ids
    req_defects: dict[str, list[str]] = {}
    for defect in defects:
        for rid in defect.requirement_ids:
            req_defects.setdefault(rid, [])
            if defect.defect_id not in req_defects[rid]:
                req_defects[rid].append(defect.defect_id)

    # 4. Build Requirement-to-Gate Matrix
    matrix_rows: list[RequirementMatrixRow] = []

    if payload.requirements:
        for req in payload.requirements:
            cells: list[RequirementGateCell] = []
            row_artifacts: list[str] = []
            for gid in req.required_gates:
                gs = gate_summary_map[gid]
                cells.append(
                    RequirementGateCell(
                        requirement_id=req.requirement_id,
                        gate_id=gid,
                        state=gs.state,
                        mandatory=gs.mandatory,
                        evidence_summary=gs.evidence_summary,
                        artifact_ids=list(gs.artifact_ids),
                        artifact_hash=gs.artifact_hash,
                        waiver_id=gs.waiver_id,
                        tool_name=gs.tool_name,
                        tool_version=gs.tool_version,
                        timestamp=gs.timestamp,
                        from_independent_verifier=True,
                    )
                )
                for aid in gs.artifact_ids:
                    if aid not in row_artifacts:
                        row_artifacts.append(aid)

            req_waiver = req_waivers.get(req.requirement_id)
            cell_states = [c.state for c in cells]
            if not cells:
                overall = (
                    VerificationGateState.WAIVED
                    if req_waiver is not None
                    else VerificationGateState.NOT_RUN
                )
                rationale = (
                    f"Waived by {req_waiver.waiver_id}: {req_waiver.justification}"
                    if req_waiver is not None
                    else "No required verification gates mapped or executed."
                )
            elif VerificationGateState.FAILED in cell_states:
                if req_waiver is not None and not req.mandatory:
                    overall = VerificationGateState.WAIVED
                    rationale = f"Non-mandatory requirement waived by {req_waiver.waiver_id}."
                else:
                    overall = VerificationGateState.FAILED
                    failed_g = [c.gate_id for c in cells if c.state == VerificationGateState.FAILED]
                    rationale = f"Failed independent verifier gates: {', '.join(failed_g)}."
            elif VerificationGateState.BLOCKED in cell_states:
                if req_waiver is not None and not req.mandatory:
                    overall = VerificationGateState.WAIVED
                    rationale = f"Non-mandatory requirement waived by {req_waiver.waiver_id}."
                else:
                    overall = VerificationGateState.BLOCKED
                    blocked_g = [
                        c.gate_id for c in cells if c.state == VerificationGateState.BLOCKED
                    ]
                    rationale = f"Blocked independent verifier gates: {', '.join(blocked_g)}."
            elif VerificationGateState.STALE in cell_states:
                overall = VerificationGateState.STALE
                stale_g = [c.gate_id for c in cells if c.state == VerificationGateState.STALE]
                rationale = f"Stale verification evidence for gates: {', '.join(stale_g)}."
            elif VerificationGateState.NOT_RUN in cell_states:
                if req_waiver is not None and not req.mandatory:
                    overall = VerificationGateState.WAIVED
                    rationale = f"Non-mandatory requirement waived by {req_waiver.waiver_id}."
                else:
                    overall = VerificationGateState.NOT_RUN
                    missing_g = [
                        c.gate_id for c in cells if c.state == VerificationGateState.NOT_RUN
                    ]
                    rationale = f"Independent verifier has not run gates: {', '.join(missing_g)}."
            elif VerificationGateState.WAIVED in cell_states:
                overall = VerificationGateState.WAIVED
                waived_g = [c.gate_id for c in cells if c.state == VerificationGateState.WAIVED]
                rationale = f"Satisfied with scoped waiver on gates: {', '.join(waived_g)}."
            else:
                overall = VerificationGateState.PASSED
                rationale = f"All {len(cells)} required independent verifier gate(s) passed."

            matrix_rows.append(
                RequirementMatrixRow(
                    requirement_id=req.requirement_id,
                    title=req.title,
                    priority=req.priority,
                    mandatory=req.mandatory,
                    acceptance_criteria=list(req.acceptance_criteria),
                    overall_state=overall,
                    gate_cells=cells,
                    artifact_ids=row_artifacts,
                    defect_ids=list(req_defects.get(req.requirement_id, [])),
                    waiver_id=req_waiver.waiver_id
                    if req_waiver and overall == VerificationGateState.WAIVED
                    else None,
                    rationale=rationale,
                )
            )
    elif payload.dossier is not None:
        status_map = {
            RequirementEvidenceStatus.VERIFIED: VerificationGateState.PASSED,
            RequirementEvidenceStatus.FAILED: VerificationGateState.FAILED,
            RequirementEvidenceStatus.MISSING_EVIDENCE: VerificationGateState.NOT_RUN,
            RequirementEvidenceStatus.WAIVED: VerificationGateState.WAIVED,
        }
        for drow in payload.dossier.requirement_matrix:
            cells = []
            row_artifacts = []
            for gid in drow.required_gates:
                gs = gate_summary_map[gid]
                cells.append(
                    RequirementGateCell(
                        requirement_id=drow.requirement_id,
                        gate_id=gid,
                        state=gs.state,
                        mandatory=gs.mandatory,
                        evidence_summary=gs.evidence_summary,
                        artifact_ids=list(gs.artifact_ids),
                        artifact_hash=gs.artifact_hash,
                        waiver_id=gs.waiver_id,
                        tool_name=gs.tool_name,
                        tool_version=gs.tool_version,
                        timestamp=gs.timestamp,
                        from_independent_verifier=True,
                    )
                )
                for aid in gs.artifact_ids:
                    if aid not in row_artifacts:
                        row_artifacts.append(aid)

            matrix_rows.append(
                RequirementMatrixRow(
                    requirement_id=drow.requirement_id,
                    title=drow.title,
                    priority=drow.priority,
                    mandatory=drow.mandatory,
                    acceptance_criteria=list(drow.acceptance_criteria),
                    overall_state=status_map[drow.status],
                    gate_cells=cells,
                    artifact_ids=row_artifacts,
                    defect_ids=list(req_defects.get(drow.requirement_id, [])),
                    waiver_id=drow.waiver_id,
                    rationale=drow.rationale,
                )
            )

    gate_counts = _count_states([g.state for g in gate_summaries])
    req_counts = _count_states([r.overall_state for r in matrix_rows])

    # 5. Release Readiness Explanation (no aggregate score may hide critical failures!)
    critical_defects = [
        d for d in defects if d.severity == DefectSeverity.CRITICAL and not d.waived
    ]
    blocking_defects = [d for d in defects if d.blocking and not d.waived]
    failed_mandatory_gates = [
        g.gate_id for g in gate_summaries if g.mandatory and g.state == VerificationGateState.FAILED
    ]
    not_run_mandatory_gates = [
        g.gate_id
        for g in gate_summaries
        if g.mandatory and g.state == VerificationGateState.NOT_RUN
    ]
    blocked_mandatory_gates = [
        g.gate_id
        for g in gate_summaries
        if g.mandatory and g.state == VerificationGateState.BLOCKED
    ]
    stale_mandatory_gates = [
        g.gate_id for g in gate_summaries if g.mandatory and g.state == VerificationGateState.STALE
    ]
    waived_items = [
        f"Gate '{g.gate_id}' waived ({g.waiver_id})"
        for g in gate_summaries
        if g.state == VerificationGateState.WAIVED
    ]

    critical_failures_present = bool(critical_defects or failed_mandatory_gates)
    critical_failure_count = max(len(critical_defects), len(failed_mandatory_gates))

    blocking_reasons: list[str] = []
    if payload.dossier is not None:
        blocking_reasons.extend(payload.dossier.blocking_reasons)
    for gid in failed_mandatory_gates:
        msg = f"Mandatory independent gate '{gid}' failed."
        if msg not in blocking_reasons:
            blocking_reasons.append(msg)
    for gid in blocked_mandatory_gates:
        reason = gate_summary_map[gid].blocked_reason or "execution prerequisite unresolved"
        msg = f"Mandatory independent gate '{gid}' is BLOCKED ({reason})."
        if msg not in blocking_reasons:
            blocking_reasons.append(msg)
    for gid in stale_mandatory_gates:
        reason = gate_summary_map[gid].stale_reason or "source/build changed"
        msg = f"Mandatory independent gate '{gid}' evidence is STALE ({reason})."
        if msg not in blocking_reasons:
            blocking_reasons.append(msg)
    for gid in not_run_mandatory_gates:
        msg = f"Mandatory independent gate '{gid}' has not been run."
        if msg not in blocking_reasons:
            blocking_reasons.append(msg)
    for defect in critical_defects:
        msg = f"Critical defect [{defect.defect_id}]: {defect.title} (remediation: {defect.remediation_link})"
        if msg not in blocking_reasons:
            blocking_reasons.append(msg)

    pending_approvals = (
        list(payload.dossier.pending_approvals) if payload.dossier is not None else []
    )

    if critical_failures_present:
        decision = ReleaseDecisionStatus.BLOCKED
        headline_state = QualityHeadlineState.CRITICAL_FAILURE
        is_ready = False
        headline = (
            f"RELEASE BLOCKED — {critical_failure_count} critical verification failure(s) detected. "
            "Aggregate pass score is suppressed until critical failures are resolved."
        )
        aggregate_score_suppressed = True
        suppression_reason = (
            "Aggregate percentage score is hidden because critical or mandatory gate failures "
            "block release regardless of how many other checks passed."
        )
        pass_rate_pct = None
    elif blocking_reasons or blocking_defects:
        decision = ReleaseDecisionStatus.BLOCKED
        headline_state = QualityHeadlineState.BLOCKED
        is_ready = False
        headline = f"RELEASE BLOCKED — {len(blocking_reasons)} blocking issue(s) remain."
        aggregate_score_suppressed = False
        suppression_reason = ""
        pass_rate_pct = (
            round((gate_counts.passed / gate_counts.total) * 100.0, 1)
            if gate_counts.total > 0
            else 0.0
        )
    elif pending_approvals or (
        payload.dossier is not None
        and payload.dossier.decision == ReleaseDecisionStatus.PENDING_APPROVAL
    ):
        decision = ReleaseDecisionStatus.PENDING_APPROVAL
        headline_state = QualityHeadlineState.PENDING_APPROVAL
        is_ready = False
        headline = (
            f"PENDING APPROVAL — Verification passed with {len(pending_approvals)} "
            "required human approval(s) awaiting sign-off."
        )
        aggregate_score_suppressed = False
        suppression_reason = ""
        pass_rate_pct = (
            round(((gate_counts.passed + gate_counts.waived) / gate_counts.total) * 100.0, 1)
            if gate_counts.total > 0
            else 100.0
        )
    elif waived_items or (
        payload.dossier is not None
        and payload.dossier.decision == ReleaseDecisionStatus.READY_WITH_WAIVERS
    ):
        decision = ReleaseDecisionStatus.READY_WITH_WAIVERS
        headline_state = QualityHeadlineState.READY_WITH_WAIVERS
        is_ready = True
        headline = f"READY WITH WAIVERS — All mandatory gates satisfied ({len(waived_items)} scoped waiver(s) active)."
        aggregate_score_suppressed = False
        suppression_reason = ""
        pass_rate_pct = (
            round(((gate_counts.passed + gate_counts.waived) / gate_counts.total) * 100.0, 1)
            if gate_counts.total > 0
            else 100.0
        )
    else:
        decision = ReleaseDecisionStatus.READY
        headline_state = QualityHeadlineState.VERIFIED_READY
        is_ready = True
        headline = (
            f"VERIFIED READY — {gate_counts.passed}/{gate_counts.total} independent verifier gate(s) passed "
            "with zero critical or blocking failures."
        )
        aggregate_score_suppressed = False
        suppression_reason = ""
        pass_rate_pct = (
            round((gate_counts.passed / gate_counts.total) * 100.0, 1)
            if gate_counts.total > 0
            else 100.0
        )

    what_works = (
        list(payload.dossier.user_summary.what_works)
        if payload.dossier is not None
        else [
            f"Gate '{g.gate_id}' passed ({g.evidence_summary})"
            for g in gate_summaries
            if g.state == VerificationGateState.PASSED
        ]
    )
    what_does_not_work = (
        list(payload.dossier.user_summary.what_does_not_work)
        if payload.dossier is not None
        else [
            f"Gate '{g.gate_id}' failed ({g.evidence_summary})"
            for g in gate_summaries
            if g.state == VerificationGateState.FAILED
        ]
    )
    what_remains_uncertain = (
        list(payload.dossier.user_summary.what_remains_uncertain)
        if payload.dossier is not None
        else [
            f"Gate '{g.gate_id}' is {g.canonical_status.value}: {g.stale_reason or g.blocked_reason or 'has not been run yet.'}"
            for g in gate_summaries
            if g.state
            in (
                VerificationGateState.NOT_RUN,
                VerificationGateState.BLOCKED,
                VerificationGateState.STALE,
            )
        ]
    )

    next_actions: list[str] = []
    for defect in critical_defects[:5]:
        next_actions.append(
            f"Fix critical defect {defect.defect_id}: {defect.remediation_summary} ({defect.remediation_link})"
        )
    for gid in blocked_mandatory_gates[:5]:
        next_actions.append(
            f"Resolve blocker for gate '{gid}': {gate_summary_map[gid].blocked_reason}"
        )
    for gid in stale_mandatory_gates[:5]:
        next_actions.append(f"Re-run stale gate '{gid}' against current commit/build.")
    for gid in not_run_mandatory_gates[:5]:
        next_actions.append(
            f"Execute independent verifier gate '{gid}' to collect required evidence."
        )
    for approval in pending_approvals[:5]:
        next_actions.append(f"Collect human approval '{approval}' before release.")
    if not next_actions:
        next_actions.append(
            "Proceed with release promotion; all required independent verification gates are satisfied."
        )

    readiness = ReleaseReadinessExplanation(
        decision=decision,
        headline_state=headline_state,
        is_ready=is_ready,
        headline=headline,
        critical_failures_present=critical_failures_present,
        critical_failure_count=critical_failure_count,
        blocking_failure_count=(
            len(blocking_defects)
            + len(not_run_mandatory_gates)
            + len(blocked_mandatory_gates)
            + len(stale_mandatory_gates)
        ),
        aggregate_score_suppressed=aggregate_score_suppressed,
        suppression_reason=suppression_reason,
        pass_rate_pct=pass_rate_pct,
        what_works=what_works,
        what_does_not_work=what_does_not_work,
        what_remains_uncertain=what_remains_uncertain,
        blocking_reasons=blocking_reasons,
        waived_items=waived_items,
        pending_approvals=pending_approvals,
        next_actions=next_actions,
    )

    waiver_records: list[VerificationWaiverRecord] = [
        VerificationWaiverRecord(
            waiver_id=w.waiver_id,
            scope_type=w.scope_type.value,
            target_id=w.target_id,
            approved_by=w.approved_by,
            reason=w.justification,
            approved_at=(
                ts.isoformat()
                if (ts := getattr(w, "issued_at", None) or getattr(w, "approved_at", None))
                is not None
                and hasattr(ts, "isoformat")
                else evaluated_at.isoformat()
            ),
            expires_at=w.expires_at.isoformat()
            if hasattr(w.expires_at, "isoformat")
            else str(w.expires_at),
            review_condition=getattr(w, "mitigation_plan", "") or "",
            is_active=w.is_active_at(evaluated_at),
        )
        for w in all_waivers
    ]
    unresolved_risks = [
        f"[{r.severity.value.upper()}] {r.title}: {r.description}"
        for r in all_risks
        if r.status == RiskStatus.OPEN and r.risk_id not in risk_waivers
    ]
    not_run_checks = [g.gate_id for g in gate_summaries if g.state == VerificationGateState.NOT_RUN]
    blocked_checks = [g.gate_id for g in gate_summaries if g.state == VerificationGateState.BLOCKED]
    stale_checks = [g.gate_id for g in gate_summaries if g.state == VerificationGateState.STALE]

    return VerificationCenterSnapshot(
        session_id=sid,
        project_slug=payload.project_slug,
        release_version=payload.release_version,
        evaluated_at=evaluated_at.isoformat(),
        source_dossier_id=payload.dossier.dossier_id if payload.dossier is not None else None,
        backed_by_independent_verifier=True,
        untrusted_builder_claims_ignored=len(payload.builder_claims),
        is_simulated=payload.is_simulated,
        environment_identity=payload.environment_identity,
        gate_counts=gate_counts,
        requirement_counts=req_counts,
        matrix_gate_ids=sorted_gate_ids,
        requirement_matrix=matrix_rows,
        gates=gate_summaries,
        evidence_items=evidence_items,
        evidence_by_kind=evidence_by_kind,
        defects=defects,
        waiver_records=waiver_records,
        unresolved_risks=unresolved_risks,
        not_run_checks=not_run_checks,
        blocked_checks=blocked_checks,
        stale_checks=stale_checks,
        readiness=readiness,
        reused_l3_capabilities=dict(L3_VERIFIED_CAPABILITIES),
    )


def build_snapshot_from_contract_report(
    *,
    project_slug: str,
    release_version: str,
    report: EvidenceContractReport,
    requirements: list[Any] | None = None,
    waivers: list[ReleaseWaiver] | None = None,
) -> VerificationCenterSnapshot:
    """Convenience helper to project a P4-01 EvidenceContractReport directly into P6-07."""
    payload = VerificationCenterInput(
        project_slug=project_slug,
        release_version=release_version,
        requirements=list(requirements or []),
        gate_results=list(report.gate_results.values()),
        waivers=list(waivers or []),
        builder_claims=list(report.untrusted_builder_claims),
    )
    return build_verification_center_snapshot(payload)


def build_project_baseline_snapshot(
    project_slug: str,
    *,
    release_version: str = "unreleased",
    environment_identity: BuildEnvironmentIdentity | None = None,
) -> VerificationCenterSnapshot:
    """Build an honest NOT_RUN baseline snapshot when no verification run exists yet.

    Never collapses NOT_RUN into PASS; explicitly registers independent gate contracts.
    """
    contracts = {gid: DEFAULT_GATE_EVIDENCE_CONTRACTS[gid] for gid in BASELINE_INDEPENDENT_GATES}
    payload = VerificationCenterInput(
        project_slug=project_slug,
        release_version=release_version,
        environment_identity=environment_identity
        or BuildEnvironmentIdentity(
            commit_sha="unknown",
            build_id="not-built",
            environment_name="sandbox",
            environment_kind="isolated-poc-lab",
            branch="main",
        ),
        gate_contracts=contracts,
        is_simulated=False,
    )
    return build_verification_center_snapshot(payload, session_id=f"vc-baseline-{project_slug}")


class VerificationCenterRegistry:
    """In-memory registry for Verification Center sessions, waivers, staleness, and evidence lookup."""

    def __init__(self) -> None:
        self._sessions: dict[str, VerificationCenterSnapshot] = {}
        self._inputs: dict[str, VerificationCenterInput] = {}

    def create_session(
        self,
        payload: VerificationCenterInput,
        *,
        session_id: str | None = None,
    ) -> VerificationCenterSnapshot:
        snapshot = build_verification_center_snapshot(payload, session_id=session_id)
        self._sessions[snapshot.session_id] = snapshot
        self._inputs[snapshot.session_id] = payload
        return snapshot

    def get_session(self, session_id: str) -> VerificationCenterSnapshot | None:
        return self._sessions.get(session_id)

    def get_latest_for_project(self, project_slug: str) -> VerificationCenterSnapshot | None:
        matches = [s for s in self._sessions.values() if s.project_slug == project_slug]
        return matches[-1] if matches else None

    def list_sessions(self) -> list[VerificationCenterSnapshot]:
        return list(self._sessions.values())

    def record_waiver(
        self,
        session_id: str,
        request: WaiverCreateRequest,
    ) -> VerificationCenterSnapshot:
        """Record an explicit waiver on a session, enforcing non-waivable critical gate policy."""
        snapshot = self._sessions.get(session_id)
        original_input = self._inputs.get(session_id)
        if snapshot is None or original_input is None:
            raise KeyError(f"Verification Center session '{session_id}' not found.")

        if request.scope_type == "gate":
            gate = next((g for g in snapshot.gates if g.gate_id == request.target_id), None)
            if gate is not None and (not gate.waivable and gate.mandatory):
                raise ValueError(
                    f"Gate '{request.target_id}' is mandatory and non-waivable under server policy."
                )
            if request.target_id in CRITICAL_SECURITY_AND_CORE_GATES and (
                gate is None or not gate.waivable
            ):
                raise ValueError(
                    f"Critical gate '{request.target_id}' cannot be waived without explicit waivable policy."
                )

        from datetime import timedelta

        now = datetime.now(UTC)
        expires = request.expires_at or (now + timedelta(days=14))
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=UTC)

        waiver_id = f"wav-{len(snapshot.waiver_records) + 1:03d}-{request.target_id[:16]}"
        scope_enum = WaiverScopeType(request.scope_type)
        new_waiver = ReleaseWaiver(
            waiver_id=waiver_id,
            scope_type=scope_enum,
            target_id=request.target_id,
            scope_description=f"Scoped waiver for {request.scope_type} '{request.target_id}'",
            approved_by=request.approved_by,
            justification=request.reason,
            mitigation_plan=request.review_condition or "Review at next release checkpoint.",
            issued_at=now,
            expires_at=expires,
        )
        updated_input = original_input.model_copy(
            update={
                "waivers": [*original_input.waivers, new_waiver],
                "evaluated_at": now,
            }
        )
        updated_snapshot = build_verification_center_snapshot(updated_input, session_id=session_id)
        self._inputs[session_id] = updated_input
        self._sessions[session_id] = updated_snapshot
        return updated_snapshot

    def invalidate_session(
        self,
        session_id: str,
        request: InvalidateEvidenceRequest,
    ) -> VerificationCenterSnapshot:
        """Update active commit/build identity so prior evidence becomes STALE."""
        snapshot = self._sessions.get(session_id)
        original_input = self._inputs.get(session_id)
        if snapshot is None or original_input is None:
            raise KeyError(f"Verification Center session '{session_id}' not found.")

        old_identity = original_input.environment_identity or BuildEnvironmentIdentity()
        old_commit = (
            old_identity.commit_sha if old_identity.commit_sha != "unknown" else "prior-commit"
        )

        updated_gate_commits = dict(original_input.gate_commit_shas)
        for gate in snapshot.gates:
            if gate.gate_id not in updated_gate_commits:
                updated_gate_commits[gate.gate_id] = gate.evidence_commit_sha or old_commit

        new_identity = old_identity.model_copy(
            update={
                "commit_sha": request.new_commit_sha,
                "build_id": request.new_build_id or old_identity.build_id,
            }
        )
        updated_input = original_input.model_copy(
            update={
                "environment_identity": new_identity,
                "gate_commit_shas": updated_gate_commits,
            }
        )
        updated_snapshot = build_verification_center_snapshot(updated_input, session_id=session_id)
        self._inputs[session_id] = updated_input
        self._sessions[session_id] = updated_snapshot
        return updated_snapshot

    def list_evidence(
        self,
        session_id: str,
        *,
        kind: EvidenceArtifactKind | None = None,
        gate_id: str | None = None,
    ) -> list[EvidenceViewerItem]:
        snapshot = self._sessions.get(session_id)
        if snapshot is None:
            raise KeyError(f"Verification Center session '{session_id}' not found.")
        items = list(snapshot.evidence_items)
        if kind is not None:
            items = [i for i in items if i.kind == kind]
        if gate_id is not None:
            items = [i for i in items if i.gate_id == gate_id]
        return items

    def open_evidence(self, session_id: str, artifact_id: str) -> EvidenceViewerDetail:
        snapshot = self._sessions.get(session_id)
        if snapshot is None:
            raise KeyError(f"Verification Center session '{session_id}' not found.")
        target = next((e for e in snapshot.evidence_items if e.artifact_id == artifact_id), None)
        if target is None:
            raise KeyError(
                f"Evidence artifact '{artifact_id}' not found in session '{session_id}'."
            )
        gate = next((g for g in snapshot.gates if g.gate_id == target.gate_id), None)
        linked_defects = [
            d.defect_id
            for d in snapshot.defects
            if artifact_id in d.artifact_ids or d.gate_id == target.gate_id
        ]
        return EvidenceViewerDetail(
            session_id=session_id,
            artifact=target,
            gate=gate,
            linked_requirements=list(target.requirement_ids),
            linked_defects=linked_defects,
            raw_metadata={
                "sha256": target.sha256,
                "media_type": target.media_type,
                "size_bytes": target.size_bytes,
                "path": target.path,
                "verifier_tool": target.verifier_tool,
                "verifier_version": target.verifier_version,
                "recorded_at": target.recorded_at,
            },
        )


def render_verification_center_html(snapshot: VerificationCenterSnapshot | None = None) -> str:
    """Render the P6-07 Verification Center HTML view using ENVIOR dark-first tokens."""
    initial_json = (
        json.dumps(snapshot.model_dump(mode="json"), separators=(",", ":"))
        if snapshot is not None
        else "null"
    )
    title = (
        f"Verification Center — {html.escape(snapshot.project_slug)} ({html.escape(snapshot.release_version)})"
        if snapshot is not None
        else "ENVIOR Verification Center"
    )
    return f"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{title}</title>
  <style>
    :root {{
      --bg-canvas: #0b0c0e;
      --bg-surface: #14161a;
      --bg-elevated: #22262e;
      --border-subtle: #262a32;
      --border-strong: #363c48;
      --text-primary: #f1f3f5;
      --text-secondary: #a1a8b3;
      --text-muted: #6b7280;
      --accent: #315c4b;
      --accent-hover: #3d725d;
      --emerald: #10b981;
      --amber: #d97706;
      --rose: #f43f5e;
      --sky: #06b6d4;
      --font-sans: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      --font-mono: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: var(--bg-canvas);
      color: var(--text-primary);
      font-family: var(--font-sans);
      line-height: 1.5;
    }}
    .vc-shell {{ max-width: 1320px; margin: 0 auto; padding: 24px; display: flex; flex-direction: column; gap: 18px; }}
    .vc-header {{
      display: flex; align-items: center; justify-content: space-between; gap: 16px;
      padding: 18px; background: var(--bg-surface); border: 1px solid var(--border-subtle); border-radius: 12px;
    }}
    .vc-title {{ margin: 0; font-size: 18px; font-weight: 700; letter-spacing: 0.02em; }}
    .vc-sub {{ margin: 4px 0 0; font-size: 12px; color: var(--text-secondary); font-family: var(--font-mono); }}
    .vc-banner {{
      padding: 18px; border-radius: 12px; border: 1px solid var(--border-strong);
      background: var(--bg-surface); display: flex; flex-direction: column; gap: 10px;
    }}
    .vc-banner[data-state="critical_failure"], .vc-banner[data-state="blocked"] {{
      border-color: var(--rose); box-shadow: inset 4px 0 0 var(--rose);
    }}
    .vc-banner[data-state="pending_approval"], .vc-banner[data-state="ready_with_waivers"] {{
      border-color: var(--amber); box-shadow: inset 4px 0 0 var(--amber);
    }}
    .vc-banner[data-state="verified_ready"] {{
      border-color: var(--emerald); box-shadow: inset 4px 0 0 var(--emerald);
    }}
    .vc-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 16px; }}
    .vc-card {{
      background: var(--bg-surface); border: 1px solid var(--border-subtle);
      border-radius: 12px; padding: 18px;
    }}
    .vc-card h2 {{ margin: 0 0 12px; font-size: 14px; font-weight: 600; color: var(--text-primary); }}
    .vc-pill {{
      display: inline-flex; align-items: center; padding: 3px 10px; border-radius: 999px;
      font-size: 11px; font-weight: 600; font-family: var(--font-mono); text-transform: uppercase;
    }}
    .state-passed {{ background: rgba(16, 185, 129, 0.16); color: var(--emerald); }}
    .state-failed, .state-blocked, .sev-critical {{ background: rgba(244, 63, 94, 0.16); color: var(--rose); }}
    .state-not_run {{ background: rgba(107, 114, 128, 0.2); color: var(--text-secondary); }}
    .state-waived, .state-stale, .sev-high {{ background: rgba(217, 119, 6, 0.18); color: var(--amber); }}
    .sev-medium, .sev-low {{ background: rgba(6, 182, 212, 0.16); color: var(--sky); }}
    table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
    th, td {{ text-align: left; padding: 10px 12px; border-bottom: 1px solid var(--border-subtle); }}
    th {{ color: var(--text-secondary); font-size: 11px; text-transform: uppercase; letter-spacing: 0.04em; }}
    .vc-btn {{
      background: var(--accent); color: #ffffff; border: 1px solid var(--border-strong);
      border-radius: 8px; padding: 6px 12px; font-size: 12px; font-weight: 600; cursor: pointer;
    }}
    .vc-btn:hover {{ background: var(--accent-hover); }}
    .vc-btn-ghost {{
      background: var(--bg-elevated); color: var(--text-primary); border: 1px solid var(--border-subtle);
      border-radius: 8px; padding: 5px 10px; font-size: 12px; cursor: pointer;
    }}
    .vc-mono {{ font-family: var(--font-mono); font-size: 12px; }}
    .vc-tabs {{ display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 12px; }}
    .vc-evidence-drawer {{
      background: var(--bg-elevated); border: 1px solid var(--border-strong);
      border-radius: 10px; padding: 14px; margin-top: 12px;
    }}
    a {{ color: var(--sky); text-decoration: none; }}
    a:hover {{ text-decoration: underline; }}
  </style>
</head>
<body>
  <main class="vc-shell">
    <header class="vc-header">
      <div>
        <h1 class="vc-title">ENVIOR Verification Center</h1>
        <p class="vc-sub" id="vc-meta">Independent Verifier Evidence &amp; Release Readiness</p>
      </div>
      <div style="display:flex; gap:8px; align-items:center;">
        <button class="vc-btn" id="vc-refresh-btn" type="button">Refresh Sessions</button>
      </div>
    </header>

    <section class="vc-banner" id="vc-readiness" data-state="blocked">
      <strong>Loading verification readiness...</strong>
    </section>

    <section class="vc-card">
      <h2>Requirement-to-Gate Matrix</h2>
      <div id="vc-matrix">No verification session loaded yet.</div>
    </section>

    <div class="vc-grid">
      <section class="vc-card">
        <h2>Evidence Viewer (Screenshots, Traces, Logs, Reports)</h2>
        <div class="vc-tabs">
          <button class="vc-btn-ghost" type="button" data-kind="all">All</button>
          <button class="vc-btn-ghost" type="button" data-kind="screenshot">Screenshots</button>
          <button class="vc-btn-ghost" type="button" data-kind="trace">Traces</button>
          <button class="vc-btn-ghost" type="button" data-kind="log">Logs</button>
          <button class="vc-btn-ghost" type="button" data-kind="report">Reports</button>
        </div>
        <div id="vc-evidence-list"></div>
        <div class="vc-evidence-drawer" id="vc-evidence-detail" hidden></div>
      </section>

      <section class="vc-card">
        <h2>Defects &amp; Remediation Links</h2>
        <div id="vc-defects"></div>
      </section>
    </div>
  </main>

  <script>
    const INITIAL_SNAPSHOT = {initial_json};
    let activeSnapshot = INITIAL_SNAPSHOT;
    let activeKind = "all";

    function esc(v) {{
      return String(v ?? "").replace(/[&<>"']/g, c => ({{"&":"&amp;","<":"&lt;",">":"&gt;","\\"":"&quot;","'":"&#39;"}}[c]));
    }}

    async function loadLatestSession() {{
      const res = await fetch("/api/v1/verification-center/sessions");
      if (!res.ok) return;
      const list = await res.json();
      if (Array.isArray(list) && list.length > 0) {{
        const detail = await fetch("/api/v1/verification-center/sessions/" + encodeURIComponent(list[0].session_id));
        if (detail.ok) {{
          activeSnapshot = await detail.json();
          renderSnapshot(activeSnapshot);
        }}
      }}
    }}

    async function openEvidence(sessionId, artifactId) {{
      const res = await fetch("/api/v1/verification-center/sessions/" + encodeURIComponent(sessionId) + "/evidence/" + encodeURIComponent(artifactId));
      const drawer = document.getElementById("vc-evidence-detail");
      if (!res.ok) return;
      const data = await res.json();
      drawer.hidden = false;
      drawer.innerHTML = `
        <div class="vc-mono"><strong>${{esc(data.artifact.name)}}</strong> (${{esc(data.artifact.kind)}})</div>
        <div class="vc-mono" style="color:var(--text-secondary);margin:4px 0;">SHA-256: ${{esc(data.artifact.sha256)}}</div>
        <pre class="vc-mono" style="white-space:pre-wrap;margin:8px 0 0;">${{esc(data.artifact.preview_text)}}</pre>
      `;
    }}

    function renderSnapshot(snap) {{
      if (!snap) return;
      document.getElementById("vc-meta").textContent =
        `${{snap.project_slug}} @ ${{snap.release_version}} · session ${{snap.session_id}} · PASS ${{snap.gate_counts.passed}} / FAIL ${{snap.gate_counts.failed}} / NOT_RUN ${{snap.gate_counts.not_run}} / BLOCKED ${{snap.gate_counts.blocked || 0}} / WAIVED ${{snap.gate_counts.waived}} / STALE ${{snap.gate_counts.stale || 0}}`;

      const banner = document.getElementById("vc-readiness");
      banner.dataset.state = snap.readiness.headline_state;
      const scoreBadge = snap.readiness.aggregate_score_suppressed
        ? `<span class="vc-pill state-failed">SCORE SUPPRESSED: CRITICAL FAILURE</span>`
        : `<span class="vc-pill state-passed">PASS RATE: ${{esc(snap.readiness.pass_rate_pct)}}%</span>`;
      banner.innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
          <strong>${{esc(snap.readiness.headline)}}</strong>
          ${{scoreBadge}}
        </div>
        <div style="font-size:12px;color:var(--text-secondary);">${{esc(snap.readiness.suppression_reason || snap.readiness.next_actions.join(" · "))}}</div>
      `;

      const matrixRows = (snap.requirement_matrix || []).map(row => `
        <tr>
          <td class="vc-mono">${{esc(row.requirement_id)}}</td>
          <td>${{esc(row.title)}}</td>
          <td><span class="vc-pill state-${{esc(row.overall_state)}}">${{esc(row.overall_state)}}</span></td>
          <td>${{(row.gate_cells || []).map(c => `<span class="vc-pill state-${{esc(c.state)}}" style="margin-right:4px;">${{esc(c.gate_id)}}: ${{esc(c.state)}}</span>`).join("")}}</td>
          <td>${{esc(row.rationale)}}</td>
        </tr>
      `).join("");
      document.getElementById("vc-matrix").innerHTML = matrixRows
        ? `<table><thead><tr><th>Req ID</th><th>Requirement</th><th>State</th><th>Gates</th><th>Rationale</th></tr></thead><tbody>${{matrixRows}}</tbody></table>`
        : `<p class="vc-sub">No requirements registered.</p>`;

      const evItems = (snap.evidence_items || []).filter(e => activeKind === "all" || e.kind === activeKind);
      document.getElementById("vc-evidence-list").innerHTML = evItems.length
        ? evItems.map(e => `
            <div style="display:flex;justify-content:space-between;align-items:center;padding:8px 0;border-bottom:1px solid var(--border-subtle);">
              <div>
                <span class="vc-pill sev-low">${{esc(e.kind)}}</span>
                <strong style="margin-left:6px;">${{esc(e.name)}}</strong>
                <span class="vc-mono" style="color:var(--text-muted);margin-left:6px;">${{esc(e.gate_id)}}</span>
              </div>
              <button class="vc-btn-ghost" type="button" onclick="openEvidence('${{esc(snap.session_id)}}','${{esc(e.artifact_id)}}')">Open Evidence</button>
            </div>
          `).join("")
        : `<p class="vc-sub">No evidence artifacts for this filter.</p>`;

      document.getElementById("vc-defects").innerHTML = (snap.defects || []).length
        ? snap.defects.map(d => `
            <div style="padding:10px 0;border-bottom:1px solid var(--border-subtle);">
              <span class="vc-pill sev-${{esc(d.severity)}}">${{esc(d.severity)}}</span>
              <strong style="margin-left:6px;">${{esc(d.title)}}</strong>
              <p style="margin:4px 0;font-size:12px;color:var(--text-secondary);">${{esc(d.remediation_summary)}}</p>
              <a class="vc-mono" href="${{esc(d.remediation_link)}}">Remediation: ${{esc(d.remediation_link)}}</a>
            </div>
          `).join("")
        : `<p class="vc-sub">Zero defects recorded.</p>`;
    }}

    document.getElementById("vc-refresh-btn").addEventListener("click", loadLatestSession);
    document.querySelectorAll("[data-kind]").forEach(btn => {{
      btn.addEventListener("click", () => {{
        activeKind = btn.dataset.kind;
        renderSnapshot(activeSnapshot);
      }});
    }});

    if (activeSnapshot) {{
      renderSnapshot(activeSnapshot);
    }} else {{
      loadLatestSession();
    }}
  </script>
</body>
</html>
"""


__all__ = [
    "BASELINE_INDEPENDENT_GATES",
    "CRITICAL_SECURITY_AND_CORE_GATES",
    "DEFAULT_GATE_EVIDENCE_CONTRACTS",
    "L3_VERIFIED_CAPABILITIES",
    "VerificationCenterRegistry",
    "build_project_baseline_snapshot",
    "build_snapshot_from_contract_report",
    "build_verification_center_snapshot",
    "classify_evidence_kind",
    "render_verification_center_html",
]
