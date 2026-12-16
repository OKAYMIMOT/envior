"""PR 1.24 — Go-live gates & production release certification."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


VALID_GATE_STATUSES = {"pending", "passed", "failed"}
LEADERSHIP_ROLES = {"director", "pantry_leadership", "board_chair"}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class GateDefinition:
    gate_id: str
    title: str
    category: str
    description: str


CANONICAL_GO_LIVE_GATES: tuple[GateDefinition, ...] = (
    GateDefinition(
        gate_id="workflow_discovery_signoff",
        title="Workflow discovery & operating policies sign-off",
        category="governance",
        description="Pantry leadership signs off on workflow discovery and operating policies.",
    ),
    GateDefinition(
        gate_id="e2e_critical_workflows",
        title="Critical workflows E2E tests",
        category="quality",
        description="All critical agreed workflows pass end-to-end tests.",
    ),
    GateDefinition(
        gate_id="ci_green",
        title="Default branch & release-candidate CI green",
        category="quality",
        description="Current default branch and release-candidate CI are green.",
    ),
    GateDefinition(
        gate_id="security_findings_clear",
        title="No unresolved critical/high security findings",
        category="security",
        description="No unresolved critical/high security finding remains.",
    ),
    GateDefinition(
        gate_id="privacy_security_review",
        title="Independent privacy/security review",
        category="security",
        description="Independent privacy/security review is complete.",
    ),
    GateDefinition(
        gate_id="roles_tenant_audit",
        title="Roles, tenant boundaries & audit verification",
        category="security",
        description="Roles, tenant boundaries, and audit behavior pass.",
    ),
    GateDefinition(
        gate_id="backup_restore_drill",
        title="Backup/restore drill & recovery owners",
        category="resilience",
        description="Backup/restore succeeds and recovery owners are assigned.",
    ),
    GateDefinition(
        gate_id="monitoring_runbooks",
        title="Monitoring, incident & operator runbooks",
        category="operations",
        description="Monitoring, incident response, support, and operator runbooks are ready.",
    ),
    GateDefinition(
        gate_id="training_data_migration",
        title="Staff training & data migration accepted",
        category="operations",
        description="Staff training and data migration are accepted.",
    ),
    GateDefinition(
        gate_id="release_record_rollback",
        title="Release commit, limitations & rollback plan recorded",
        category="release",
        description="Exact release commit, environment, known limitations, and rollback plan are recorded.",
    ),
    GateDefinition(
        gate_id="leadership_go_live_approval",
        title="Explicit pantry leadership go-live approval",
        category="governance",
        description="Pantry leadership explicitly approves go-live.",
    ),
)

_GATE_MAP: dict[str, GateDefinition] = {g.gate_id: g for g in CANONICAL_GO_LIVE_GATES}


@dataclass
class GateState:
    gate_id: str
    title: str
    category: str
    description: str
    status: str = "pending"
    evidence_summary: str = ""
    evidence_ref: str = ""
    verified_by: str = ""
    verified_at: str | None = None
    critical_high_findings_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "gate_id": self.gate_id,
            "title": self.title,
            "category": self.category,
            "description": self.description,
            "status": self.status,
            "evidence_summary": self.evidence_summary,
            "evidence_ref": self.evidence_ref,
            "verified_by": self.verified_by,
            "verified_at": self.verified_at,
            "critical_high_findings_count": self.critical_high_findings_count,
        }


@dataclass
class ReleaseCertificationRecord:
    release_commit_sha: str = ""
    environment: str = ""
    known_limitations: list[str] = field(default_factory=list)
    rollback_plan: str = ""
    rollback_owner: str = ""
    incident_owner: str = ""
    recovery_owner: str = ""
    leadership_approver: str = ""
    leadership_approver_role: str = ""
    leadership_approved_at: str | None = None
    leadership_signoff_note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "release_commit_sha": self.release_commit_sha,
            "environment": self.environment,
            "known_limitations": list(self.known_limitations),
            "rollback_plan": self.rollback_plan,
            "rollback_owner": self.rollback_owner,
            "incident_owner": self.incident_owner,
            "recovery_owner": self.recovery_owner,
            "leadership_approver": self.leadership_approver,
            "leadership_approver_role": self.leadership_approver_role,
            "leadership_approved_at": self.leadership_approved_at,
            "leadership_signoff_note": self.leadership_signoff_note,
        }


@dataclass
class GoLiveAuditEntry:
    timestamp: str
    action: str
    actor: str
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "action": self.action,
            "actor": self.actor,
            "detail": self.detail,
        }


class GoLiveGateService:
    """Tracks production release certification and enforces mandatory go-live gates."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._gates: dict[str, GateState] = {
            g.gate_id: GateState(
                gate_id=g.gate_id,
                title=g.title,
                category=g.category,
                description=g.description,
            )
            for g in CANONICAL_GO_LIVE_GATES
        }
        self._release = ReleaseCertificationRecord()
        self._authorized: bool = False
        self._authorized_by: str = ""
        self._authorized_at: str | None = None
        self._audit_log: list[GoLiveAuditEntry] = []

    def _log(self, action: str, actor: str, detail: str) -> None:
        self._audit_log.append(
            GoLiveAuditEntry(
                timestamp=_utc_now_iso(),
                action=action,
                actor=actor,
                detail=detail,
            )
        )

    def record_gate_evidence(
        self,
        *,
        gate_id: str,
        status: str,
        evidence_summary: str,
        evidence_ref: str = "",
        verified_by: str,
        critical_high_findings_count: int = 0,
    ) -> dict[str, Any]:
        if gate_id not in self._gates:
            raise KeyError(f"Unknown go-live gate: {gate_id}")
        normalized_status = status.strip().lower()
        if normalized_status not in VALID_GATE_STATUSES:
            raise ValueError(
                f"Invalid gate status '{status}'. Must be one of {sorted(VALID_GATE_STATUSES)}."
            )
        if not verified_by.strip():
            raise ValueError("verified_by is required to record gate evidence.")
        if normalized_status == "passed" and not evidence_summary.strip():
            raise ValueError("evidence_summary is required when marking a gate as passed.")
        if critical_high_findings_count < 0:
            raise ValueError("critical_high_findings_count cannot be negative.")

        # Enforce hard security invariant: cannot pass security_findings_clear with open critical/high findings.
        effective_status = normalized_status
        if gate_id == "security_findings_clear" and critical_high_findings_count > 0:
            effective_status = "failed"

        gate = self._gates[gate_id]
        gate.status = effective_status
        gate.evidence_summary = evidence_summary.strip()
        gate.evidence_ref = evidence_ref.strip()
        gate.verified_by = verified_by.strip()
        gate.verified_at = _utc_now_iso()
        gate.critical_high_findings_count = critical_high_findings_count

        # Any regression in a gate revokes prior go-live authorization.
        if effective_status != "passed" and self._authorized:
            self._authorized = False
            self._authorized_by = ""
            self._authorized_at = None

        self._log(
            action="gate_updated",
            actor=gate.verified_by,
            detail=f"{gate_id} -> {effective_status} ({gate.evidence_summary})",
        )
        return gate.to_dict()

    def record_release_metadata(
        self,
        *,
        release_commit_sha: str,
        environment: str,
        rollback_plan: str,
        rollback_owner: str,
        incident_owner: str,
        recovery_owner: str,
        known_limitations: list[str] | None = None,
        recorded_by: str = "release-engineer",
    ) -> dict[str, Any]:
        if not release_commit_sha.strip():
            raise ValueError("release_commit_sha is required.")
        if not environment.strip():
            raise ValueError("environment is required.")
        if not rollback_plan.strip():
            raise ValueError("rollback_plan is required.")
        if not rollback_owner.strip() or not incident_owner.strip() or not recovery_owner.strip():
            raise ValueError("rollback_owner, incident_owner, and recovery_owner are all required.")

        self._release.release_commit_sha = release_commit_sha.strip()
        self._release.environment = environment.strip()
        self._release.rollback_plan = rollback_plan.strip()
        self._release.rollback_owner = rollback_owner.strip()
        self._release.incident_owner = incident_owner.strip()
        self._release.recovery_owner = recovery_owner.strip()
        self._release.known_limitations = [
            item.strip() for item in (known_limitations or []) if item.strip()
        ]

        # Automatically record evidence for release_record_rollback gate.
        self.record_gate_evidence(
            gate_id="release_record_rollback",
            status="passed",
            evidence_summary=(
                f"Commit {self._release.release_commit_sha} for {self._release.environment}; "
                f"owners: rollback={self._release.rollback_owner}, "
                f"incident={self._release.incident_owner}, recovery={self._release.recovery_owner}."
            ),
            evidence_ref="docs/PRODUCTION_GO_LIVE_REPORT.md",
            verified_by=recorded_by,
        )
        self._log(
            action="release_metadata_recorded",
            actor=recorded_by,
            detail=f"commit={self._release.release_commit_sha} env={self._release.environment}",
        )
        return self._release.to_dict()

    def record_leadership_approval(
        self,
        *,
        approver_name: str,
        approver_role: str,
        signoff_note: str,
    ) -> dict[str, Any]:
        normalized_role = approver_role.strip().lower()
        if normalized_role not in LEADERSHIP_ROLES:
            raise PermissionError(
                f"Role '{approver_role}' cannot grant pantry leadership go-live approval. "
                f"Allowed roles: {sorted(LEADERSHIP_ROLES)}."
            )
        if not approver_name.strip():
            raise ValueError("approver_name is required.")
        if not signoff_note.strip():
            raise ValueError("signoff_note is required for written leadership sign-off.")

        self._release.leadership_approver = approver_name.strip()
        self._release.leadership_approver_role = normalized_role
        self._release.leadership_approved_at = _utc_now_iso()
        self._release.leadership_signoff_note = signoff_note.strip()

        self.record_gate_evidence(
            gate_id="leadership_go_live_approval",
            status="passed",
            evidence_summary=f"Written sign-off by {self._release.leadership_approver} ({normalized_role}): {self._release.leadership_signoff_note}",
            evidence_ref="docs/PRODUCTION_GO_LIVE_REPORT.md",
            verified_by=self._release.leadership_approver,
        )
        self._log(
            action="leadership_approval_recorded",
            actor=self._release.leadership_approver,
            detail=f"role={normalized_role}",
        )
        return self._release.to_dict()

    def evaluate_readiness(self) -> dict[str, Any]:
        blockers: list[str] = []
        passed_count = 0

        for gate_def in CANONICAL_GO_LIVE_GATES:
            gate = self._gates[gate_def.gate_id]
            if gate.status == "passed":
                passed_count += 1
            else:
                blockers.append(f"Gate '{gate.gate_id}' is {gate.status}: {gate.title}")

        sec_gate = self._gates["security_findings_clear"]
        if sec_gate.critical_high_findings_count > 0:
            blockers.append(
                f"Unresolved critical/high security findings: {sec_gate.critical_high_findings_count}"
            )

        if not self._release.release_commit_sha:
            blockers.append("Missing release_commit_sha in release certification record.")
        if not self._release.environment:
            blockers.append("Missing target environment in release certification record.")
        if not self._release.rollback_plan:
            blockers.append("Missing rollback_plan in release certification record.")
        if not self._release.rollback_owner:
            blockers.append("Missing rollback_owner assignment.")
        if not self._release.incident_owner:
            blockers.append("Missing incident_owner assignment.")
        if not self._release.recovery_owner:
            blockers.append("Missing recovery_owner assignment.")
        if not self._release.leadership_approver or not self._release.leadership_approved_at:
            blockers.append("Missing written pantry leadership go-live approval.")

        ready_for_authorization = len(blockers) == 0

        return {
            "authorized": self._authorized and ready_for_authorization,
            "authorized_by": self._authorized_by,
            "authorized_at": self._authorized_at,
            "ready_for_authorization": ready_for_authorization,
            "passed_count": passed_count,
            "total_gates": len(CANONICAL_GO_LIVE_GATES),
            "blockers": blockers,
            "gates": [self._gates[g.gate_id].to_dict() for g in CANONICAL_GO_LIVE_GATES],
            "release_record": self._release.to_dict(),
            "audit_log_count": len(self._audit_log),
        }

    def authorize_go_live(self, *, actor_id: str, actor_role: str) -> dict[str, Any]:
        normalized_role = actor_role.strip().lower()
        if normalized_role not in LEADERSHIP_ROLES:
            raise PermissionError(
                f"Role '{actor_role}' is not permitted to authorize production go-live."
            )
        if not actor_id.strip():
            raise ValueError("actor_id is required.")

        readiness = self.evaluate_readiness()
        if not readiness["ready_for_authorization"]:
            raise ValueError(
                "Cannot authorize go-live while release blockers remain: "
                + "; ".join(readiness["blockers"])
            )

        self._authorized = True
        self._authorized_by = actor_id.strip()
        self._authorized_at = _utc_now_iso()
        self._log(
            action="go_live_authorized",
            actor=self._authorized_by,
            detail=f"commit={self._release.release_commit_sha} env={self._release.environment}",
        )
        return self.evaluate_readiness()

    def get_audit_log(self) -> list[dict[str, Any]]:
        return [entry.to_dict() for entry in self._audit_log]

    def generate_report_markdown(self) -> str:
        readiness = self.evaluate_readiness()
        rel = readiness["release_record"]
        status_label = "AUTHORIZED" if readiness["authorized"] else "BLOCKED (NOT AUTHORIZED)"

        lines = [
            "# Harborlight Big Bear — Production Go-Live Report",
            "",
            f"- **Go-Live Status:** {status_label}",
            f"- **Gates Passed:** {readiness['passed_count']} / {readiness['total_gates']}",
            f"- **Release Commit SHA:** `{rel['release_commit_sha'] or 'UNSET'}`",
            f"- **Target Environment:** `{rel['environment'] or 'UNSET'}`",
            f"- **Rollback Owner:** {rel['rollback_owner'] or 'UNASSIGNED'}",
            f"- **Incident Owner:** {rel['incident_owner'] or 'UNASSIGNED'}",
            f"- **Recovery Owner:** {rel['recovery_owner'] or 'UNASSIGNED'}",
            f"- **Leadership Approver:** {rel['leadership_approver'] or 'PENDING'}",
            f"- **Leadership Approved At:** {rel['leadership_approved_at'] or 'PENDING'}",
            "",
            "## Go-Live Gate Evidence",
            "",
            "| Gate ID | Requirement | Status | Verified By | Evidence |",
            "| --- | --- | --- | --- | --- |",
        ]
        for gate in readiness["gates"]:
            evidence = gate["evidence_summary"] or "Pending evidence"
            verified_by = gate["verified_by"] or "—"
            lines.append(
                f"| `{gate['gate_id']}` | {gate['title']} | **{gate['status'].upper()}** | {verified_by} | {evidence} |"
            )

        lines.extend(["", "## Rollback Plan", "", rel["rollback_plan"] or "_Not yet recorded._", ""])

        lines.append("## Known Limitations")
        lines.append("")
        if rel["known_limitations"]:
            for lim in rel["known_limitations"]:
                lines.append(f"- {lim}")
        else:
            lines.append("- None recorded.")

        if readiness["blockers"]:
            lines.extend(["", "## Open Release Blockers", ""])
            for blocker in readiness["blockers"]:
                lines.append(f"- {blocker}")

        lines.append("")
        return "\n".join(lines)


go_live_gate_service = GoLiveGateService()
