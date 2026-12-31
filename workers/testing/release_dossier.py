"""P4-06 — Release Decision and Evidence Dossier Engine.

Compiles transparent, independently reproducible release decision dossiers from
verification gates, requirements, risks, scoped time-bound waivers, build
provenance, deployment/rollback proof, known limitations, and human approvals.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from packages.common_models.evidence_compiler import VerificationPlan
from packages.common_models.release_dossier import (
    ApprovalDecision,
    DossierRegenerationCheck,
    HumanApprovalRecord,
    HumanApprovalUpdateRequest,
    ReleaseDecisionDossier,
    ReleaseDecisionStatus,
    ReleaseDossierInput,
    ReleaseGateRecord,
    ReleaseWaiver,
    RequirementEvidenceRow,
    RequirementEvidenceStatus,
    RequirementInput,
    RiskSeverity,
    RiskStatus,
    UserFacingReleaseSummary,
    WaiverEvaluation,
    WaiverScopeType,
)
from workers.testing.evidence_contract_verifier import (
    EVIDENCE_CONTRACT_GATES,
    EvidenceContractReport,
    GateStatus,
)

# L3-verified ENVIOR capabilities reused by P4-06 (reuse-first; never rebuilt).
L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Isolated container blueprint for reproducible dossier generation",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Structured Pydantic v2 data-model validation patterns",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI control-plane API subsystem for dossier endpoints",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Notification/approval dispatch container blueprint",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Multi-agent verification handoff and provenance data models",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Evidence artifact indexing and vector metadata models",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Release gating and progressive rollout container blueprint",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Idempotent API audit and webhook-ready subsystem conventions",
    },
}


def _sha256_canonical(payload: Any) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()


def gate_records_from_contract_report(
    report: EvidenceContractReport,
    *,
    mandatory_gates: list[str] | None = None,
    waivable_gates: set[str] | None = None,
) -> list[ReleaseGateRecord]:
    """Convert a P4-01 EvidenceContractReport into P4-06 ReleaseGateRecord entries."""
    mandatory_set = (
        set(mandatory_gates) if mandatory_gates is not None else set(EVIDENCE_CONTRACT_GATES)
    )
    waivable_set = waivable_gates or set()
    records: list[ReleaseGateRecord] = []
    for gate_id in sorted(report.gate_results.keys()):
        result = report.gate_results[gate_id]
        records.append(
            ReleaseGateRecord(
                gate_id=gate_id,
                status=result.status,
                mandatory=gate_id in mandatory_set,
                waivable=gate_id in waivable_set,
                evidence_summary=result.evidence_summary,
                artifacts=list(result.artifacts),
                artifact_hash=result.artifact_hash,
                tool_name=result.tool_name,
                tool_version=result.tool_version,
                timestamp=result.timestamp,
            )
        )
    return records


def requirements_from_verification_plan(plan: VerificationPlan) -> list[RequirementInput]:
    """Convert a P1-04 VerificationPlan into P4-06 RequirementInput rows."""
    payload = plan.to_verifier_payload()
    requirements_map: dict[str, dict[str, Any]] = payload.get("requirements", {})
    criteria_by_req: dict[str, list[str]] = {}
    for criterion in plan.criteria:
        criteria_by_req.setdefault(criterion.requirement_id, []).append(
            criterion.observable_statement
        )

    items: list[RequirementInput] = []
    for req_id in sorted(requirements_map.keys()):
        entry = requirements_map[req_id]
        items.append(
            RequirementInput(
                requirement_id=req_id,
                title=f"Requirement {req_id}",
                priority="must",
                mandatory=True,
                acceptance_criteria=criteria_by_req.get(req_id, []),
                required_gates=list(entry.get("quality_gates", [])),
                test_ids=list(entry.get("test_ids", [])),
            )
        )
    return items


def _evaluate_waivers(
    waivers: list[ReleaseWaiver],
    evaluated_at: datetime,
) -> tuple[list[WaiverEvaluation], dict[tuple[WaiverScopeType, str], ReleaseWaiver]]:
    evaluations: list[WaiverEvaluation] = []
    active_index: dict[tuple[WaiverScopeType, str], ReleaseWaiver] = {}

    ref = evaluated_at if evaluated_at.tzinfo else evaluated_at.replace(tzinfo=UTC)
    for waiver in waivers:
        issued = (
            waiver.issued_at if waiver.issued_at.tzinfo else waiver.issued_at.replace(tzinfo=UTC)
        )
        expires = (
            waiver.expires_at if waiver.expires_at.tzinfo else waiver.expires_at.replace(tzinfo=UTC)
        )
        if ref < issued:
            evaluations.append(
                WaiverEvaluation(
                    waiver_id=waiver.waiver_id,
                    scope_type=waiver.scope_type,
                    target_id=waiver.target_id,
                    active=False,
                    reason="Waiver is not yet effective at evaluation timestamp.",
                    expires_at=expires.isoformat(),
                )
            )
        elif ref >= expires:
            evaluations.append(
                WaiverEvaluation(
                    waiver_id=waiver.waiver_id,
                    scope_type=waiver.scope_type,
                    target_id=waiver.target_id,
                    active=False,
                    reason=f"Waiver expired at {expires.isoformat()}.",
                    expires_at=expires.isoformat(),
                )
            )
        else:
            evaluations.append(
                WaiverEvaluation(
                    waiver_id=waiver.waiver_id,
                    scope_type=waiver.scope_type,
                    target_id=waiver.target_id,
                    active=True,
                    reason=f"Active scoped waiver approved by {waiver.approved_by} until {expires.isoformat()}.",
                    expires_at=expires.isoformat(),
                )
            )
            active_index[(waiver.scope_type, waiver.target_id)] = waiver
    return evaluations, active_index


def _render_markdown_summary(
    *,
    project_slug: str,
    release_version: str,
    decision: ReleaseDecisionStatus,
    evaluated_at: str,
    headline: str,
    what_works: list[str],
    what_does_not_work: list[str],
    what_remains_uncertain: list[str],
    requirement_matrix: list[RequirementEvidenceRow],
    gate_records: dict[str, ReleaseGateRecord],
    dossier_input: ReleaseDossierInput,
    waiver_evaluations: list[WaiverEvaluation],
    human_approvals: list[HumanApprovalRecord],
) -> str:
    lines: list[str] = [
        f"# Release Decision & Evidence Dossier — {project_slug} ({release_version})",
        "",
        f"- **Decision:** `{decision.value}`",
        f"- **Evaluated At:** `{evaluated_at}`",
        f"- **Build Commit:** `{dossier_input.provenance.commit_sha}` (`{dossier_input.provenance.branch}`)",
        f"- **Verdict:** {headline}",
        "",
        "## What Works",
    ]
    if what_works:
        lines.extend(f"- {item}" for item in what_works)
    else:
        lines.append("- No verified passing capabilities recorded yet.")

    lines.extend(["", "## What Does Not Work"])
    if what_does_not_work:
        lines.extend(f"- {item}" for item in what_does_not_work)
    else:
        lines.append("- No failing gates or blocking defects detected.")

    lines.extend(["", "## What Remains Uncertain"])
    if what_remains_uncertain:
        lines.extend(f"- {item}" for item in what_remains_uncertain)
    else:
        lines.append("- No unrun gates, active waivers, open risks, or pending approvals.")

    lines.extend(
        [
            "",
            "## Requirement-to-Evidence Matrix",
            "| Requirement | Priority | Status | Gates | Artifacts |",
            "| --- | --- | --- | --- | --- |",
        ]
    )
    if requirement_matrix:
        for row in requirement_matrix:
            gates_str = ", ".join(row.required_gates) if row.required_gates else "none"
            art_count = len(row.artifact_hashes)
            lines.append(
                f"| {row.requirement_id}: {row.title} | {row.priority} | `{row.status.value}` | {gates_str} | {art_count} |"
            )
    else:
        lines.append("| (none) | - | - | - | 0 |")

    lines.extend(
        [
            "",
            "## Gate Status & Artifacts",
            "| Gate | Mandatory | Status | Artifacts | Summary |",
            "| --- | --- | --- | --- | --- |",
        ]
    )
    for gate_id in sorted(gate_records.keys()):
        gate = gate_records[gate_id]
        lines.append(
            f"| `{gate.gate_id}` | {'yes' if gate.mandatory else 'no'} | `{gate.status.value}` | "
            f"{len(gate.artifacts)} | {gate.evidence_summary} |"
        )

    lines.extend(["", "## Risk & Waiver Register"])
    if dossier_input.risks:
        for risk in dossier_input.risks:
            lines.append(
                f"- Risk `{risk.risk_id}` [{risk.severity.value}/{risk.status.value}]: "
                f"{risk.title} (owner: {risk.owner}) — {risk.mitigation}"
            )
    else:
        lines.append("- No registered risks.")
    if waiver_evaluations:
        for ev in waiver_evaluations:
            state = "ACTIVE" if ev.active else "INACTIVE"
            lines.append(
                f"- Waiver `{ev.waiver_id}` ({ev.scope_type.value}:{ev.target_id}) [{state}]: {ev.reason}"
            )

    lines.extend(["", "## Known Limitations"])
    if dossier_input.known_limitations:
        for lim in dossier_input.known_limitations:
            workaround = f" Workaround: {lim.workaround}" if lim.workaround else ""
            lines.append(
                f"- `{lim.limitation_id}`: {lim.summary} (Impact: {lim.impact}).{workaround}"
            )
    else:
        lines.append("- None documented.")

    lines.extend(["", "## Human Approvals"])
    if human_approvals:
        for app in human_approvals:
            approver = app.approver or "unassigned"
            lines.append(
                f"- `{app.approval_id}` ({app.role}): `{app.decision.value}` by {approver} — {app.required_reason}"
            )
    else:
        lines.append("- No human approval records attached.")

    return "\n".join(lines)


def build_release_dossier(dossier_input: ReleaseDossierInput) -> ReleaseDecisionDossier:
    """Compile a deterministic P4-06 release decision and evidence dossier."""
    eval_dt = (
        dossier_input.evaluated_at
        if dossier_input.evaluated_at.tzinfo
        else dossier_input.evaluated_at.replace(tzinfo=UTC)
    )
    evaluated_at_iso = eval_dt.isoformat()

    canonical_input = dossier_input.model_dump(mode="json")
    input_snapshot_sha256 = _sha256_canonical(canonical_input)
    dossier_id = (
        f"rel-{dossier_input.project_slug}-{dossier_input.release_version}-"
        f"{input_snapshot_sha256[:12]}"
    )

    gate_records: dict[str, ReleaseGateRecord] = {
        gate.gate_id: gate for gate in dossier_input.gates
    }

    if dossier_input.policy.mandatory_gates:
        mandatory_gates = sorted(set(dossier_input.policy.mandatory_gates))
    else:
        inferred = sorted(g.gate_id for g in dossier_input.gates if g.mandatory)
        mandatory_gates = inferred if inferred else list(EVIDENCE_CONTRACT_GATES)

    waiver_evaluations, active_waivers = _evaluate_waivers(dossier_input.waivers, eval_dt)

    blocking_reasons: list[str] = []
    missing_mandatory_gates: list[str] = []
    failed_mandatory_gates: list[str] = []
    waived_gates: list[str] = []
    used_active_waivers: set[str] = set()

    # 1. Evaluate mandatory gates (missing mandatory gates ALWAYS block release).
    for gate_id in mandatory_gates:
        gate = gate_records.get(gate_id)
        if gate is None or gate.status == GateStatus.NOT_RUN:
            missing_mandatory_gates.append(gate_id)
            blocking_reasons.append(
                f"Mandatory gate '{gate_id}' is missing or not_run; release cannot be marked ready."
            )
        elif gate.status == GateStatus.FAILED:
            waiver = active_waivers.get((WaiverScopeType.GATE, gate_id))
            if gate.waivable and waiver is not None:
                waived_gates.append(gate_id)
                used_active_waivers.add(waiver.waiver_id)
            else:
                failed_mandatory_gates.append(gate_id)
                blocking_reasons.append(
                    f"Mandatory gate '{gate_id}' failed without an active permitted waiver."
                )

    # 2. Build requirement-to-evidence matrix.
    requirement_matrix: list[RequirementEvidenceRow] = []
    for req in dossier_input.requirements:
        passed_g: list[str] = []
        failed_g: list[str] = []
        missing_g: list[str] = []
        artifact_hashes: list[str] = []

        for gid in req.required_gates:
            g = gate_records.get(gid)
            if g is None or g.status == GateStatus.NOT_RUN:
                missing_g.append(gid)
            elif g.status == GateStatus.PASSED:
                passed_g.append(gid)
            else:
                failed_g.append(gid)
            if g is not None:
                if g.artifact_hash:
                    artifact_hashes.append(g.artifact_hash)
                artifact_hashes.extend(art.sha256 for art in g.artifacts)

        unique_hashes = sorted(set(artifact_hashes))
        req_waiver = active_waivers.get((WaiverScopeType.REQUIREMENT, req.requirement_id))

        if not req.required_gates:
            if req_waiver is not None:
                status_val = RequirementEvidenceStatus.WAIVED
                used_active_waivers.add(req_waiver.waiver_id)
                rationale = f"Waived under {req_waiver.waiver_id}: {req_waiver.justification}"
                waiver_id = req_waiver.waiver_id
            else:
                status_val = RequirementEvidenceStatus.MISSING_EVIDENCE
                waiver_id = None
                rationale = "Requirement has no linked verification gates."
                if req.mandatory:
                    blocking_reasons.append(
                        f"Mandatory requirement '{req.requirement_id}' has no linked verification gates."
                    )
        elif not failed_g and not missing_g:
            status_val = RequirementEvidenceStatus.VERIFIED
            waiver_id = None
            rationale = f"All {len(passed_g)} required gate(s) passed with {len(unique_hashes)} artifact hash(es)."
        elif req_waiver is not None and not missing_mandatory_gates:
            status_val = RequirementEvidenceStatus.WAIVED
            used_active_waivers.add(req_waiver.waiver_id)
            waiver_id = req_waiver.waiver_id
            rationale = (
                f"Waived under {req_waiver.waiver_id} until {req_waiver.expires_at.isoformat()}."
            )
        elif failed_g:
            status_val = RequirementEvidenceStatus.FAILED
            waiver_id = None
            rationale = f"Failed linked gate(s): {', '.join(failed_g)}."
            if req.mandatory:
                blocking_reasons.append(
                    f"Mandatory requirement '{req.requirement_id}' failed gates: {', '.join(failed_g)}."
                )
        else:
            status_val = RequirementEvidenceStatus.MISSING_EVIDENCE
            waiver_id = None
            rationale = f"Missing evidence for linked gate(s): {', '.join(missing_g)}."
            if req.mandatory:
                blocking_reasons.append(
                    f"Mandatory requirement '{req.requirement_id}' is missing evidence for gates: {', '.join(missing_g)}."
                )

        requirement_matrix.append(
            RequirementEvidenceRow(
                requirement_id=req.requirement_id,
                title=req.title,
                priority=req.priority,
                mandatory=req.mandatory,
                acceptance_criteria=list(req.acceptance_criteria),
                required_gates=list(req.required_gates),
                passed_gates=passed_g,
                failed_gates=failed_g,
                missing_gates=missing_g,
                test_ids=list(req.test_ids),
                artifact_hashes=unique_hashes,
                waiver_id=waiver_id,
                status=status_val,
                rationale=rationale,
            )
        )

    # 3. Validate deployment and rollback proof.
    proof = dossier_input.deployment_rollback_proof
    if dossier_input.policy.require_deployment_rollback_proof:
        if proof is None:
            blocking_reasons.append(
                "Deployment and rollback proof is required by release policy but missing."
            )
        elif not proof.is_complete:
            missing_parts = [
                label
                for label, ok in (
                    ("health_verified", proof.health_verified),
                    ("smoke_test_passed", proof.smoke_test_passed),
                    ("rollback_tested", proof.rollback_tested),
                    ("rollback_verified", proof.rollback_verified),
                )
                if not ok
            ]
            blocking_reasons.append(
                f"Deployment/rollback proof is incomplete; missing: {', '.join(missing_parts)}."
            )

    # 4. Evaluate risk register.
    open_high_or_critical_risks = []
    for risk in dossier_input.risks:
        if risk.status == RiskStatus.OPEN and risk.severity == RiskSeverity.CRITICAL:
            risk_waiver = active_waivers.get((WaiverScopeType.RISK, risk.risk_id))
            if risk_waiver is not None:
                used_active_waivers.add(risk_waiver.waiver_id)
                open_high_or_critical_risks.append(risk)
            else:
                blocking_reasons.append(
                    f"Open critical risk '{risk.risk_id}' ({risk.title}) has no active scoped waiver."
                )
        elif risk.status == RiskStatus.OPEN and risk.severity == RiskSeverity.HIGH:
            open_high_or_critical_risks.append(risk)

    # 5. Evaluate human approval requirements.
    human_approval_required = (
        dossier_input.policy.require_explicit_human_approval
        or bool(dossier_input.human_approvals)
        or (bool(used_active_waivers) and dossier_input.policy.require_human_approval_for_waivers)
        or (
            bool(open_high_or_critical_risks)
            and dossier_input.policy.require_human_approval_for_high_risk
        )
    )

    pending_approvals: list[str] = []
    rejected_approvals: list[str] = []
    if dossier_input.human_approvals:
        for approval in dossier_input.human_approvals:
            if approval.decision == ApprovalDecision.REJECTED:
                rejected_approvals.append(approval.approval_id)
                blocking_reasons.append(
                    f"Human approval '{approval.approval_id}' ({approval.role}) was rejected by {approval.approver}."
                )
            elif approval.decision == ApprovalDecision.PENDING:
                pending_approvals.append(approval.approval_id)
    elif human_approval_required:
        pending_approvals.append("release-signoff-required")

    # 6. Compute final transparent release decision.
    if blocking_reasons:
        decision = ReleaseDecisionStatus.BLOCKED
        is_ready = False
    elif pending_approvals:
        decision = ReleaseDecisionStatus.PENDING_APPROVAL
        is_ready = False
    elif used_active_waivers:
        decision = ReleaseDecisionStatus.READY_WITH_WAIVERS
        is_ready = True
    else:
        decision = ReleaseDecisionStatus.READY
        is_ready = True

    # 7. Build user-facing summary (what works, what does not, what remains uncertain).
    what_works: list[str] = []
    what_does_not_work: list[str] = []
    what_remains_uncertain: list[str] = []

    for gate_id in sorted(gate_records.keys()):
        gate = gate_records[gate_id]
        if gate.status == GateStatus.PASSED:
            what_works.append(f"Gate '{gate_id}' passed: {gate.evidence_summary}")
        elif gate.status == GateStatus.FAILED:
            if gate_id in waived_gates:
                what_remains_uncertain.append(
                    f"Gate '{gate_id}' failed but is temporarily waived (monitoring required)."
                )
            else:
                what_does_not_work.append(f"Gate '{gate_id}' failed: {gate.evidence_summary}")
        else:
            what_remains_uncertain.append(f"Gate '{gate_id}' was not run.")

    for gate_id in missing_mandatory_gates:
        if gate_id not in gate_records:
            what_does_not_work.append(f"Mandatory gate '{gate_id}' has no verification record.")
            what_remains_uncertain.append(f"Mandatory gate '{gate_id}' was never executed.")

    for row in requirement_matrix:
        if row.status == RequirementEvidenceStatus.VERIFIED:
            what_works.append(f"Requirement {row.requirement_id} ({row.title}) is verified.")
        elif row.status == RequirementEvidenceStatus.FAILED:
            what_does_not_work.append(
                f"Requirement {row.requirement_id} ({row.title}) failed verification: {row.rationale}"
            )
        elif row.status == RequirementEvidenceStatus.WAIVED:
            what_remains_uncertain.append(
                f"Requirement {row.requirement_id} ({row.title}) is waived ({row.waiver_id})."
            )
        else:
            what_remains_uncertain.append(
                f"Requirement {row.requirement_id} ({row.title}) lacks complete evidence: {row.rationale}"
            )

    if proof is not None and proof.is_complete:
        what_works.append(
            f"Deployment '{proof.deployment_id}' in {proof.environment} verified with rollback to {proof.rollback_target_version}."
        )
    elif dossier_input.policy.require_deployment_rollback_proof:
        what_does_not_work.append("Deployment and rollback proof is missing or incomplete.")

    for risk in dossier_input.risks:
        if risk.status == RiskStatus.OPEN:
            what_remains_uncertain.append(
                f"Open {risk.severity.value} risk '{risk.risk_id}': {risk.title}."
            )

    for ev in waiver_evaluations:
        if ev.active:
            what_remains_uncertain.append(
                f"Active waiver '{ev.waiver_id}' on {ev.scope_type.value}:{ev.target_id} expires {ev.expires_at}."
            )
        else:
            what_remains_uncertain.append(
                f"Inactive/expired waiver '{ev.waiver_id}' on {ev.scope_type.value}:{ev.target_id}: {ev.reason}"
            )

    for lim in dossier_input.known_limitations:
        what_remains_uncertain.append(
            f"Known limitation '{lim.limitation_id}': {lim.summary} (impact: {lim.impact})."
        )

    for approval_id in pending_approvals:
        what_remains_uncertain.append(f"Awaiting human approval '{approval_id}'.")

    for approval_id in rejected_approvals:
        what_does_not_work.append(f"Human approval '{approval_id}' was rejected.")

    if decision == ReleaseDecisionStatus.READY:
        headline = (
            f"Release {dossier_input.release_version} of {dossier_input.project_slug} is READY: "
            f"all {len(mandatory_gates)} mandatory gates passed with complete evidence."
        )
    elif decision == ReleaseDecisionStatus.READY_WITH_WAIVERS:
        headline = (
            f"Release {dossier_input.release_version} of {dossier_input.project_slug} is READY WITH WAIVERS: "
            f"{len(used_active_waivers)} scoped, time-bound waiver(s) approved."
        )
    elif decision == ReleaseDecisionStatus.PENDING_APPROVAL:
        headline = (
            f"Release {dossier_input.release_version} of {dossier_input.project_slug} is PENDING APPROVAL: "
            f"{len(pending_approvals)} required human sign-off(s) outstanding."
        )
    else:
        headline = (
            f"Release {dossier_input.release_version} of {dossier_input.project_slug} is BLOCKED: "
            f"{len(blocking_reasons)} blocking issue(s) must be resolved."
        )

    markdown_report = _render_markdown_summary(
        project_slug=dossier_input.project_slug,
        release_version=dossier_input.release_version,
        decision=decision,
        evaluated_at=evaluated_at_iso,
        headline=headline,
        what_works=what_works,
        what_does_not_work=what_does_not_work,
        what_remains_uncertain=what_remains_uncertain,
        requirement_matrix=requirement_matrix,
        gate_records=gate_records,
        dossier_input=dossier_input,
        waiver_evaluations=waiver_evaluations,
        human_approvals=list(dossier_input.human_approvals),
    )

    user_summary = UserFacingReleaseSummary(
        headline=headline,
        what_works=what_works,
        what_does_not_work=what_does_not_work,
        what_remains_uncertain=what_remains_uncertain,
        markdown_report=markdown_report,
    )

    content_payload = {
        "dossier_id": dossier_id,
        "project_slug": dossier_input.project_slug,
        "release_version": dossier_input.release_version,
        "evaluated_at": evaluated_at_iso,
        "decision": decision.value,
        "is_ready": is_ready,
        "blocking_reasons": blocking_reasons,
        "requirement_matrix": [r.model_dump(mode="json") for r in requirement_matrix],
        "gate_records": {k: v.model_dump(mode="json") for k, v in sorted(gate_records.items())},
        "mandatory_gates": mandatory_gates,
        "missing_mandatory_gates": missing_mandatory_gates,
        "failed_mandatory_gates": failed_mandatory_gates,
        "waived_gates": waived_gates,
        "risk_register": [r.model_dump(mode="json") for r in dossier_input.risks],
        "waiver_evaluations": [w.model_dump(mode="json") for w in waiver_evaluations],
        "provenance": dossier_input.provenance.model_dump(mode="json"),
        "deployment_rollback_proof": (proof.model_dump(mode="json") if proof is not None else None),
        "known_limitations": [k.model_dump(mode="json") for k in dossier_input.known_limitations],
        "human_approvals": [h.model_dump(mode="json") for h in dossier_input.human_approvals],
        "pending_approvals": pending_approvals,
        "rejected_approvals": rejected_approvals,
        "user_summary": user_summary.model_dump(mode="json"),
    }
    content_sha256 = _sha256_canonical(content_payload)

    return ReleaseDecisionDossier(
        dossier_id=dossier_id,
        project_slug=dossier_input.project_slug,
        release_version=dossier_input.release_version,
        evaluated_at=evaluated_at_iso,
        decision=decision,
        is_ready=is_ready,
        blocking_reasons=blocking_reasons,
        requirement_matrix=requirement_matrix,
        gate_records=gate_records,
        mandatory_gates=mandatory_gates,
        missing_mandatory_gates=missing_mandatory_gates,
        failed_mandatory_gates=failed_mandatory_gates,
        waived_gates=waived_gates,
        risk_register=list(dossier_input.risks),
        waivers=list(dossier_input.waivers),
        waiver_evaluations=waiver_evaluations,
        provenance=dossier_input.provenance,
        deployment_rollback_proof=proof,
        known_limitations=list(dossier_input.known_limitations),
        human_approvals=list(dossier_input.human_approvals),
        human_approval_required=human_approval_required,
        pending_approvals=pending_approvals,
        rejected_approvals=rejected_approvals,
        user_summary=user_summary,
        reused_l3_capabilities=L3_VERIFIED_CAPABILITIES,
        input_snapshot_sha256=input_snapshot_sha256,
        content_sha256=content_sha256,
        canonical_input=canonical_input,
    )


def regenerate_dossier(canonical_input: dict[str, Any]) -> ReleaseDecisionDossier:
    """Independently regenerate a ReleaseDecisionDossier from a canonical input snapshot."""
    parsed = ReleaseDossierInput.model_validate(canonical_input)
    return build_release_dossier(parsed)


def verify_dossier_regeneration(dossier: ReleaseDecisionDossier) -> DossierRegenerationCheck:
    """Verify that a dossier can be independently regenerated with identical output."""
    regenerated = regenerate_dossier(dossier.canonical_input)
    differences: list[str] = []
    if regenerated.decision != dossier.decision:
        differences.append(
            f"decision mismatch: original={dossier.decision.value}, regenerated={regenerated.decision.value}"
        )
    if regenerated.content_sha256 != dossier.content_sha256:
        differences.append(
            f"content_sha256 mismatch: original={dossier.content_sha256}, regenerated={regenerated.content_sha256}"
        )
    if regenerated.blocking_reasons != dossier.blocking_reasons:
        differences.append("blocking_reasons mismatch")
    return DossierRegenerationCheck(
        dossier_id=dossier.dossier_id,
        reproducible=len(differences) == 0,
        original_content_sha256=dossier.content_sha256,
        regenerated_content_sha256=regenerated.content_sha256,
        decision_matches=regenerated.decision == dossier.decision,
        differences=differences,
    )


class ReleaseDossierRegistry:
    """In-process registry storing P4-06 release decision dossiers."""

    def __init__(self) -> None:
        self._dossiers: dict[str, ReleaseDecisionDossier] = {}

    def generate_and_record(self, dossier_input: ReleaseDossierInput) -> ReleaseDecisionDossier:
        dossier = build_release_dossier(dossier_input)
        self._dossiers[dossier.dossier_id] = dossier
        return dossier

    def get(self, dossier_id: str) -> ReleaseDecisionDossier | None:
        return self._dossiers.get(dossier_id)

    def list_all(self) -> list[ReleaseDecisionDossier]:
        return list(self._dossiers.values())

    def regenerate_and_verify(self, dossier_id: str) -> DossierRegenerationCheck | None:
        dossier = self._dossiers.get(dossier_id)
        if dossier is None:
            return None
        return verify_dossier_regeneration(dossier)

    def record_human_approval(
        self,
        dossier_id: str,
        update: HumanApprovalUpdateRequest,
    ) -> ReleaseDecisionDossier | None:
        existing = self._dossiers.get(dossier_id)
        if existing is None:
            return None

        parsed_input = ReleaseDossierInput.model_validate(existing.canonical_input)
        updated_approvals: list[HumanApprovalRecord] = []
        matched = False
        now = datetime.now(UTC)

        for record in parsed_input.human_approvals:
            if record.approval_id == update.approval_id:
                matched = True
                updated_approvals.append(
                    HumanApprovalRecord(
                        approval_id=record.approval_id,
                        role=record.role,
                        required_reason=record.required_reason,
                        decision=update.decision,
                        approver=update.approver,
                        decided_at=now,
                        comment=update.comment,
                    )
                )
            else:
                updated_approvals.append(record)

        if not matched:
            raise KeyError(
                f"Human approval '{update.approval_id}' not found on dossier '{dossier_id}'."
            )

        new_input = parsed_input.model_copy(update={"human_approvals": updated_approvals})
        new_dossier = build_release_dossier(new_input)
        self._dossiers[dossier_id] = new_dossier
        return new_dossier
