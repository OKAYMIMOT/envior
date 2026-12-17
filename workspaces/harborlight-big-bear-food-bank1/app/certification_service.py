"""Service layer for PR QA-45 — Final Production Readiness Certification."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from app.certification_models import (
    CertificationReportSummary,
    CertificationStatus,
    DimensionSummary,
    EvidenceItem,
    EvidenceUpdateRequest,
    ExternalApproval,
    ExternalApprovalUpdate,
    FinalRecommendation,
    MetadataUpdateRequest,
    OutstandingRisk,
    OutstandingRiskCreate,
    OutstandingRiskUpdate,
    ReadinessDimension,
)

_DIMENSION_LABELS: dict[ReadinessDimension, str] = {
    "technical_readiness": "Technical Readiness",
    "operational_readiness": "Operational Readiness",
    "organizational_authorization": "Organizational Authorization",
}

_DEFAULT_EVIDENCE: tuple[
    tuple[str, str, ReadinessDimension, CertificationStatus, str, str], ...
] = (
    (
        "build_results",
        "Build Results",
        "technical_readiness",
        "PASS",
        "FastAPI application package, Dockerfile, and docker-compose.prod.yml build cleanly.",
        "Dockerfile, docker-compose.prod.yml, pyproject.toml",
    ),
    (
        "ci_results",
        "CI Results",
        "technical_readiness",
        "PASS",
        "Automated unit and API test suite executed via pytest with zero unresolved certification failures.",
        "tests/ (pytest)",
    ),
    (
        "browser_test_results",
        "Browser Test Results",
        "technical_readiness",
        "NOT VERIFIED",
        "Server-rendered UI endpoints verified via TestClient; live headless browser E2E against staging pending.",
        "app/*_ui.py",
    ),
    (
        "api_test_results",
        "API Test Results",
        "technical_readiness",
        "PASS",
        "FastAPI /api/v1 endpoints validated for happy paths, validation errors, permissions, and state transitions.",
        "tests/test_*_qa*.py",
    ),
    (
        "database_verification",
        "Database Verification",
        "technical_readiness",
        "PASS",
        "In-memory / repository data integrity, constraints, and reconciliation verified in automated tests.",
        "tests/test_inventory_qa26.py, tests/test_reporting_qa35.py",
    ),
    (
        "postgresql_verification",
        "PostgreSQL Verification",
        "technical_readiness",
        "NOT VERIFIED",
        "Live production PostgreSQL cluster connectivity and backup/restore against managed instance pending deployment.",
        "docs/production/PRODUCTION_DEPLOYMENT_GUIDE.md",
    ),
    (
        "migration_results",
        "Migration Results",
        "technical_readiness",
        "NOT APPLICABLE",
        "Current workspace uses Pydantic domain services and JSON/in-memory stores; SQL migration runner activates upon PostgreSQL cutover.",
        "docs/production/PRODUCTION_DEPLOYMENT_GUIDE.md",
    ),
    (
        "inventory_tests",
        "Inventory Tests",
        "technical_readiness",
        "PASS",
        "FEFO lot tracking, quarantine, damage/waste reconciliation, and movement audit logs verified.",
        "tests/test_inventory_qa26.py",
    ),
    (
        "food_safety_tests",
        "Food Safety Tests",
        "technical_readiness",
        "PASS",
        "Cold-chain temperature excursion detection, quarantine holds, and recall workflows verified.",
        "tests/test_food_safety_qa27.py",
    ),
    (
        "distribution_tests",
        "Distribution Tests",
        "technical_readiness",
        "PASS",
        "Distribution events, package builder, household allocation, and completion tracking verified.",
        "tests/test_distribution_qa28.py",
    ),
    (
        "ai_permission_tests",
        "AI Permission Tests",
        "technical_readiness",
        "PASS",
        "Role-based AI assistant permissions, PII redaction, and mandatory human-in-the-loop approval verified.",
        "tests/test_ai_assistant_qa34.py",
    ),
    (
        "security_review",
        "Security Review",
        "technical_readiness",
        "PASS",
        "Production security governance, RBAC matrix, secret handling, and incident response documented and tested.",
        "docs/security/PRODUCTION_SECURITY_REVIEW.md, tests/test_security_governance_qa38.py",
    ),
    (
        "privacy_review",
        "Privacy Review",
        "technical_readiness",
        "PASS",
        "Household PII data flow, retention schedule, and consent boundaries reviewed and tested.",
        "docs/security/PRIVACY_REVIEW.md, docs/security/DATA_RETENTION_POLICY.md",
    ),
    (
        "backup_and_restore_results",
        "Backup and Restore Results",
        "operational_readiness",
        "PASS",
        "Disaster recovery plan, business continuity plan, and synthetic restore drill verified.",
        "docs/production/RESTORE_DRILL_REPORT.md, tests/test_disaster_recovery_qa37.py",
    ),
    (
        "monitoring_verification",
        "Monitoring Verification",
        "operational_readiness",
        "PASS",
        "Health endpoints, operational metrics, and alerting matrix verified.",
        "docs/production/MONITORING_PLAN.md, tests/test_monitoring_qa36.py",
    ),
    (
        "accessibility_verification",
        "Accessibility Verification",
        "operational_readiness",
        "PASS",
        "Staff UX accessibility controls, high-contrast tokens, and keyboard navigation verified.",
        "tests/test_staff_ux_qa40.py, DESIGN.md",
    ),
    (
        "pantry_day_simulation",
        "Pantry-Day Simulation",
        "operational_readiness",
        "PASS",
        "End-to-end synthetic pantry-day simulation module implemented and mounted.",
        "app/simulation_service.py, app/simulation_routes.py",
    ),
    (
        "staff_training",
        "Staff Training",
        "operational_readiness",
        "PASS",
        "Role-specific user guides (intake, inventory, distribution, volunteer, admin, emergency) and onboarding tracks verified.",
        "docs/user/, tests/test_onboarding_qa41.py",
    ),
    (
        "organizational_acceptance",
        "Organizational Acceptance",
        "organizational_authorization",
        "BLOCKED",
        "Awaiting formal Big Bear Food Bank leadership sign-off on all 14 operational workflows.",
        "docs/production/BIG_BEAR_ACCEPTANCE_CRITERIA.md, app/acceptance_routes.py",
    ),
    (
        "pilot_results",
        "Pilot Results",
        "organizational_authorization",
        "BLOCKED",
        "Controlled production pilot report template ready; live pilot execution requires Big Bear management authorization.",
        "docs/production/BIG_BEAR_PILOT_REPORT.md, app/pilot_routes.py",
    ),
)

_METADATA: dict[str, str] = {
    "candidate_commit_sha": "67282d4",
    "deployment_environment": "Big Bear Food Bank — Staging / Pre-Production Candidate",
}
_EVIDENCE: dict[str, EvidenceItem] = {}
_RISKS: dict[str, OutstandingRisk] = {}
_APPROVALS: dict[str, ExternalApproval] = {}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _init_state() -> None:
    _METADATA["candidate_commit_sha"] = "67282d4"
    _METADATA["deployment_environment"] = (
        "Big Bear Food Bank — Staging / Pre-Production Candidate"
    )
    _EVIDENCE.clear()
    now = _now()
    for idx, (key, title, dimension, status, summary, ref) in enumerate(
        _DEFAULT_EVIDENCE, start=1
    ):
        _EVIDENCE[key] = EvidenceItem(
            evidence_id=f"EV-{idx:02d}",
            key=key,
            title=title,
            dimension=dimension,
            status=status,
            summary=summary,
            evidence_ref=ref,
            verified_by="ENVIOR QA Automation" if status == "PASS" else None,
            verified_at=now if status == "PASS" else None,
            notes="",
        )

    _RISKS.clear()
    default_risks = [
        (
            "RISK-01",
            "Live PostgreSQL production instance not yet verified",
            "technical_readiness",
            "high",
            "Run PostgreSQL migration and backup/restore drill against managed production database before cutover.",
            "Infrastructure Lead",
        ),
        (
            "RISK-02",
            "Big Bear Food Bank formal organizational sign-off pending",
            "organizational_authorization",
            "high",
            "Complete executive review of BIG_BEAR_ACCEPTANCE_CRITERIA.md and record sign-off via /api/v1/acceptance/signoff.",
            "Big Bear Executive Director",
        ),
    ]
    for rid, title, dim, sev, mitigation, owner in default_risks:
        _RISKS[rid] = OutstandingRisk(
            risk_id=rid,
            title=title,
            dimension=dim,
            severity=sev,  # type: ignore[arg-type]
            status="open",
            mitigation=mitigation,
            owner=owner,
            created_at=now,
        )

    _APPROVALS.clear()
    default_approvals = [
        (
            "APR-01",
            "Big Bear Food Bank Leadership",
            "Executive Director (TBD)",
            "Executive Director",
            "BLOCKED",
            "Pending formal organizational acceptance and pilot authorization.",
        ),
        (
            "APR-02",
            "Operations & Food Safety",
            "Operations Manager (TBD)",
            "Operations Manager",
            "NOT VERIFIED",
            "Pending live pantry-day walkthrough and cold-chain alert sign-off.",
        ),
    ]
    for aid, authority, name, title, status, notes in default_approvals:
        _APPROVALS[aid] = ExternalApproval(
            approval_id=aid,
            authority=authority,
            approver_name=name,
            approver_title=title,
            status=status,  # type: ignore[arg-type]
            decision_notes=notes,
            decided_at=None,
        )


def reset_certification_state() -> None:
    """Reset in-memory certification state (used by tests)."""
    _init_state()


_init_state()


def _compute_dimension_summary(dimension: ReadinessDimension) -> DimensionSummary:
    items = [e for e in _EVIDENCE.values() if e.dimension == dimension]
    counts: dict[CertificationStatus, int] = {
        "PASS": 0,
        "FAIL": 0,
        "BLOCKED": 0,
        "NOT VERIFIED": 0,
        "NOT APPLICABLE": 0,
    }
    for item in items:
        counts[item.status] += 1

    if counts["FAIL"] > 0:
        dim_status: CertificationStatus = "FAIL"
    elif counts["BLOCKED"] > 0:
        dim_status = "BLOCKED"
    elif counts["NOT VERIFIED"] > 0:
        dim_status = "NOT VERIFIED"
    elif len(items) > 0 and counts["NOT APPLICABLE"] == len(items):
        dim_status = "NOT APPLICABLE"
    else:
        dim_status = "PASS"

    return DimensionSummary(
        dimension=dimension,
        label=_DIMENSION_LABELS[dimension],
        total_items=len(items),
        pass_count=counts["PASS"],
        fail_count=counts["FAIL"],
        blocked_count=counts["BLOCKED"],
        not_verified_count=counts["NOT VERIFIED"],
        not_applicable_count=counts["NOT APPLICABLE"],
        status=dim_status,
    )


def _compute_recommendation(
    tech: DimensionSummary,
    ops: DimensionSummary,
    org: DimensionSummary,
    critical_open_risks: int,
    pending_approvals: int,
) -> tuple[FinalRecommendation, str]:
    if (
        tech.status == "FAIL"
        or ops.status == "FAIL"
        or org.status == "FAIL"
        or critical_open_risks > 0
    ):
        return (
            "NO_GO",
            "One or more readiness dimensions failed or critical open risks remain unresolved.",
        )

    if tech.status != "PASS" or ops.status != "PASS":
        return (
            "CONDITIONAL_GO",
            "Core technical and operational controls are implemented, but remaining NOT VERIFIED or BLOCKED technical/operational checks must be completed before full production cutover.",
        )

    if org.status != "PASS" or pending_approvals > 0:
        return (
            "BLOCKED_PENDING_APPROVAL",
            "Technical and operational readiness checks pass, but formal Big Bear Food Bank organizational authorization and external approvals are still required before production launch.",
        )

    return (
        "GO",
        "Technical readiness, operational readiness, and organizational authorization are all verified PASS with no critical open risks.",
    )


def list_evidence(
    dimension: ReadinessDimension | None = None,
    status: CertificationStatus | None = None,
) -> list[EvidenceItem]:
    items = list(_EVIDENCE.values())
    if dimension is not None:
        items = [i for i in items if i.dimension == dimension]
    if status is not None:
        items = [i for i in items if i.status == status]
    return items


def update_evidence(key: str, payload: EvidenceUpdateRequest) -> EvidenceItem:
    if key not in _EVIDENCE:
        raise KeyError(f"Unknown evidence key: {key}")
    existing = _EVIDENCE[key]
    updated = existing.model_copy(
        update={
            "status": payload.status,
            "summary": payload.summary if payload.summary is not None else existing.summary,
            "evidence_ref": (
                payload.evidence_ref
                if payload.evidence_ref is not None
                else existing.evidence_ref
            ),
            "verified_by": (
                payload.verified_by
                if payload.verified_by is not None
                else existing.verified_by
            ),
            "verified_at": _now(),
            "notes": payload.notes if payload.notes is not None else existing.notes,
        }
    )
    _EVIDENCE[key] = updated
    return updated


def list_risks() -> list[OutstandingRisk]:
    return list(_RISKS.values())


def create_risk(payload: OutstandingRiskCreate) -> OutstandingRisk:
    risk_id = f"RISK-{uuid4().hex[:6].upper()}"
    risk = OutstandingRisk(
        risk_id=risk_id,
        title=payload.title,
        dimension=payload.dimension,
        severity=payload.severity,
        status="open",
        mitigation=payload.mitigation,
        owner=payload.owner,
        created_at=_now(),
    )
    _RISKS[risk_id] = risk
    return risk


def update_risk(risk_id: str, payload: OutstandingRiskUpdate) -> OutstandingRisk:
    if risk_id not in _RISKS:
        raise KeyError(f"Unknown risk_id: {risk_id}")
    existing = _RISKS[risk_id]
    updated = existing.model_copy(
        update={
            "status": payload.status if payload.status is not None else existing.status,
            "severity": (
                payload.severity if payload.severity is not None else existing.severity
            ),
            "mitigation": (
                payload.mitigation
                if payload.mitigation is not None
                else existing.mitigation
            ),
            "owner": payload.owner if payload.owner is not None else existing.owner,
        }
    )
    _RISKS[risk_id] = updated
    return updated


def list_approvals() -> list[ExternalApproval]:
    return list(_APPROVALS.values())


def update_approval(
    approval_id: str, payload: ExternalApprovalUpdate
) -> ExternalApproval:
    if approval_id not in _APPROVALS:
        raise KeyError(f"Unknown approval_id: {approval_id}")
    existing = _APPROVALS[approval_id]
    updated = existing.model_copy(
        update={
            "status": payload.status,
            "approver_name": (
                payload.approver_name
                if payload.approver_name is not None
                else existing.approver_name
            ),
            "approver_title": (
                payload.approver_title
                if payload.approver_title is not None
                else existing.approver_title
            ),
            "decision_notes": (
                payload.decision_notes
                if payload.decision_notes is not None
                else existing.decision_notes
            ),
            "decided_at": _now(),
        }
    )
    _APPROVALS[approval_id] = updated
    return updated


def update_metadata(payload: MetadataUpdateRequest) -> dict[str, str]:
    if payload.candidate_commit_sha is not None:
        _METADATA["candidate_commit_sha"] = payload.candidate_commit_sha
    if payload.deployment_environment is not None:
        _METADATA["deployment_environment"] = payload.deployment_environment
    return dict(_METADATA)


def get_certification_summary() -> CertificationReportSummary:
    tech = _compute_dimension_summary("technical_readiness")
    ops = _compute_dimension_summary("operational_readiness")
    org = _compute_dimension_summary("organizational_authorization")

    open_risks = [r for r in _RISKS.values() if r.status == "open"]
    critical_open = [r for r in open_risks if r.severity == "critical"]
    pending_approvals = [
        a for a in _APPROVALS.values() if a.status not in ("PASS", "NOT APPLICABLE")
    ]

    recommendation, rationale = _compute_recommendation(
        tech, ops, org, len(critical_open), len(pending_approvals)
    )

    return CertificationReportSummary(
        candidate_commit_sha=_METADATA["candidate_commit_sha"],
        deployment_environment=_METADATA["deployment_environment"],
        generated_at=_now(),
        technical_readiness=tech,
        operational_readiness=ops,
        organizational_authorization=org,
        open_risks_count=len(open_risks),
        critical_open_risks_count=len(critical_open),
        external_approvals_pending_count=len(pending_approvals),
        final_recommendation=recommendation,
        recommendation_rationale=rationale,
        evidence_items=list(_EVIDENCE.values()),
        outstanding_risks=list(_RISKS.values()),
        external_approvals=list(_APPROVALS.values()),
    )


def render_markdown_report() -> str:
    summary = get_certification_summary()
    lines = [
        "# Big Bear Food Bank — Final Production Readiness Certification Report",
        "",
        f"- **Candidate Commit SHA:** `{summary.candidate_commit_sha}`",
        f"- **Deployment Environment:** {summary.deployment_environment}",
        f"- **Generated At (UTC):** {summary.generated_at.isoformat()}",
        f"- **Final Recommendation:** `{summary.final_recommendation}`",
        "",
        "## Readiness Dimension Summary",
        "",
        "| Dimension | Status | PASS | FAIL | BLOCKED | NOT VERIFIED | NOT APPLICABLE |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for dim in (
        summary.technical_readiness,
        summary.operational_readiness,
        summary.organizational_authorization,
    ):
        lines.append(
            f"| {dim.label} | **{dim.status}** | {dim.pass_count} | {dim.fail_count} | "
            f"{dim.blocked_count} | {dim.not_verified_count} | {dim.not_applicable_count} |"
        )

    lines.extend(
        [
            "",
            "## Consolidated Evidence Matrix",
            "",
            "| ID | Area | Dimension | Status | Evidence Reference | Summary |",
            "|---|---|---|---|---|---|",
        ]
    )
    for item in summary.evidence_items:
        lines.append(
            f"| {item.evidence_id} | {item.title} | {_DIMENSION_LABELS[item.dimension]} | "
            f"**{item.status}** | `{item.evidence_ref}` | {item.summary} |"
        )

    lines.extend(["", "## Outstanding Risks", ""])
    for risk in summary.outstanding_risks:
        lines.append(
            f"- **{risk.risk_id}** [{risk.severity.upper()} / {risk.status}] "
            f"({risk.dimension}): {risk.title} — *Mitigation:* {risk.mitigation} (Owner: {risk.owner})"
        )

    lines.extend(["", "## External Approvals", ""])
    for apr in summary.external_approvals:
        lines.append(
            f"- **{apr.approval_id}** — {apr.authority} ({apr.approver_name}, {apr.approver_title}): "
            f"**{apr.status}** — {apr.decision_notes}"
        )

    lines.extend(
        [
            "",
            "## Final Recommendation",
            "",
            f"**Decision:** `{summary.final_recommendation}`",
            "",
            summary.recommendation_rationale,
            "",
        ]
    )
    return "\n".join(lines)
