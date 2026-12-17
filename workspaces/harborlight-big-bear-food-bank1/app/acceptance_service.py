"""Service layer for PR QA-42 — Big Bear Operational Acceptance Testing."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable
from uuid import uuid4

from app.acceptance_models import (
    AcceptanceBlocker,
    AcceptanceBlockerCreate,
    AcceptanceBlockerResolve,
    AcceptanceStatus,
    AcceptanceSummary,
    LiveRouteProbeResult,
    OrganizationalSignoff,
    OrganizationalSignoffRequest,
    StaffFeedbackCreate,
    StaffFeedbackRecord,
    WorkflowDomain,
    WorkflowVerificationItem,
    WorkflowVerificationUpdate,
)

_DEFAULT_WORKFLOWS: tuple[tuple[WorkflowDomain, str, str, str], ...] = (
    (
        "operational_requirements",
        "Approved Operational Requirements",
        "QA-23",
        "/api/v1/discovery",
    ),
    (
        "organization_configuration",
        "Organization Configuration",
        "QA-24",
        "/api/v1/organization",
    ),
    (
        "household_intake",
        "Household Intake",
        "QA-25",
        "/api/v1/households",
    ),
    (
        "assistance_management",
        "Assistance Management",
        "QA-25",
        "/api/v1/intake",
    ),
    (
        "inventory",
        "Inventory & FEFO Traceability",
        "QA-26",
        "/api/v1/inventory",
    ),
    (
        "food_safety",
        "Food Safety & Temperature Logs",
        "QA-27",
        "/api/v1/food-safety",
    ),
    (
        "distribution",
        "Distribution Package Builder",
        "QA-28",
        "/api/v1/distributions",
    ),
    (
        "volunteer_operations",
        "Volunteer & Staff Training Operations",
        "QA-30",
        "/api/v1/training",
    ),
    (
        "donor_operations",
        "Donor & Donation Operations",
        "QA-31",
        "/api/v1/donations",
    ),
    (
        "referrals",
        "Partner Referrals & Consent",
        "QA-32",
        "/api/v1/referrals",
    ),
    (
        "communications",
        "Communications & Notifications",
        "QA-33",
        "/api/v1/communications",
    ),
    (
        "reporting",
        "Management Reporting & Exports",
        "QA-35",
        "/api/v1/reports",
    ),
    (
        "ai_assistant_permissions",
        "AI Assistant Permissions & Human Approval",
        "QA-34",
        "/api/v1/ai",
    ),
    (
        "administrative_controls",
        "Administrative, Security & Deployment Controls",
        "QA-38/39",
        "/api/v1/security",
    ),
)

_WORKFLOWS: dict[WorkflowDomain, WorkflowVerificationItem] = {}
_FEEDBACK: list[StaffFeedbackRecord] = []
_BLOCKERS: dict[str, AcceptanceBlocker] = {}
_SIGNOFF: OrganizationalSignoff | None = None


def _init_workflows() -> None:
    _WORKFLOWS.clear()
    for domain, title, req_ref, route_prefix in _DEFAULT_WORKFLOWS:
        _WORKFLOWS[domain] = WorkflowVerificationItem(
            domain=domain,
            title=title,
            requirement_ref=req_ref,
            expected_route_prefix=route_prefix,
        )


def reset_acceptance_store() -> None:
    """Reset in-memory operational acceptance state (for tests)."""
    global _SIGNOFF
    _init_workflows()
    _FEEDBACK.clear()
    _BLOCKERS.clear()
    _SIGNOFF = None


_init_workflows()


def list_workflow_verifications() -> list[WorkflowVerificationItem]:
    """Return all 14 Big Bear operational workflow verification items."""
    return list(_WORKFLOWS.values())


def update_workflow_verification(
    domain: WorkflowDomain,
    payload: WorkflowVerificationUpdate,
) -> WorkflowVerificationItem:
    """Update the verification status and evidence for a workflow domain."""
    if domain not in _WORKFLOWS:
        raise KeyError(f"Unknown workflow domain: {domain}")
    item = _WORKFLOWS[domain]
    updated = item.model_copy(
        update={
            "status": payload.status,
            "verified_by": payload.verified_by,
            "verified_at": datetime.now(timezone.utc),
            "evidence_notes": payload.evidence_notes,
        }
    )
    _WORKFLOWS[domain] = updated
    return updated


def probe_mounted_workflow_routes(
    route_paths: Iterable[str],
    *,
    mark_verified_by: str | None = None,
) -> list[LiveRouteProbeResult]:
    """Check whether each operational domain's API prefix is mounted on the live app."""
    all_paths = list(route_paths)
    results: list[LiveRouteProbeResult] = []
    for item in _WORKFLOWS.values():
        matched = sorted({p for p in all_paths if p.startswith(item.expected_route_prefix)})
        mounted = len(matched) > 0
        results.append(
            LiveRouteProbeResult(
                domain=item.domain,
                expected_route_prefix=item.expected_route_prefix,
                matched_routes=matched,
                mounted=mounted,
            )
        )
        if mark_verified_by is not None:
            status = "passed" if mounted else "failed"
            evidence = (
                f"Verified {len(matched)} mounted route(s) under {item.expected_route_prefix}"
                if mounted
                else f"No mounted routes found under {item.expected_route_prefix}"
            )
            update_workflow_verification(
                item.domain,
                WorkflowVerificationUpdate(
                    status=status,
                    verified_by=mark_verified_by,
                    evidence_notes=evidence,
                ),
            )
    return results


def record_staff_feedback(payload: StaffFeedbackCreate) -> StaffFeedbackRecord:
    """Record staff feedback collected during operational acceptance testing."""
    record = StaffFeedbackRecord(
        feedback_id=f"fb-{uuid4().hex[:8]}",
        **payload.model_dump(),
    )
    _FEEDBACK.append(record)
    return record


def list_staff_feedback() -> list[StaffFeedbackRecord]:
    """Return all recorded staff feedback in reverse-chronological order."""
    return list(reversed(_FEEDBACK))


def create_acceptance_blocker(payload: AcceptanceBlockerCreate) -> AcceptanceBlocker:
    """Log an acceptance blocker that must be resolved before organizational sign-off."""
    blocker = AcceptanceBlocker(
        blocker_id=f"blk-{uuid4().hex[:8]}",
        domain=payload.domain,
        title=payload.title,
        description=payload.description,
        severity=payload.severity,
        reported_by=payload.reported_by,
    )
    _BLOCKERS[blocker.blocker_id] = blocker
    return blocker


def list_acceptance_blockers() -> list[AcceptanceBlocker]:
    """Return all tracked acceptance blockers."""
    return list(_BLOCKERS.values())


def resolve_acceptance_blocker(
    blocker_id: str,
    payload: AcceptanceBlockerResolve,
) -> AcceptanceBlocker:
    """Mark an acceptance blocker as resolved with documented evidence."""
    if blocker_id not in _BLOCKERS:
        raise KeyError(f"Acceptance blocker not found: {blocker_id}")
    blocker = _BLOCKERS[blocker_id]
    resolved = blocker.model_copy(
        update={
            "status": "resolved",
            "resolution_notes": payload.resolution_notes,
            "resolved_by": payload.resolved_by,
            "resolved_at": datetime.now(timezone.utc),
        }
    )
    _BLOCKERS[blocker_id] = resolved
    return resolved


def get_organizational_signoff() -> OrganizationalSignoff | None:
    """Return the documented organizational acceptance sign-off, if recorded."""
    return _SIGNOFF


def submit_organizational_signoff(
    payload: OrganizationalSignoffRequest,
) -> OrganizationalSignoff:
    """Record Big Bear Food Bank's formal operational acceptance sign-off.

    Refuses approval if any acceptance blockers remain open or any operational
    workflow has not passed verification.
    """
    global _SIGNOFF
    summary = get_acceptance_summary()
    if payload.approved and not summary.ready_for_signoff:
        reasons = "; ".join(summary.blocking_reasons)
        raise ValueError(f"Cannot record organizational acceptance yet: {reasons}")

    signoff = OrganizationalSignoff(
        **payload.model_dump(),
        verified_domains_count=summary.passed_domains,
        total_domains_count=summary.total_domains,
    )
    _SIGNOFF = signoff
    return signoff


def get_acceptance_summary() -> AcceptanceSummary:
    """Compute overall operational acceptance readiness and blocking reasons."""
    workflows = list(_WORKFLOWS.values())
    total = len(workflows)
    passed = sum(1 for w in workflows if w.status == "passed")
    failed = sum(1 for w in workflows if w.status in ("failed", "blocked"))
    pending = sum(1 for w in workflows if w.status == "pending")
    open_blockers = [b for b in _BLOCKERS.values() if b.status == "open"]

    blocking_reasons: list[str] = []
    if open_blockers:
        blocking_reasons.append(f"{len(open_blockers)} open acceptance blocker(s) must be resolved")
    if failed:
        blocking_reasons.append(f"{failed} workflow(s) failed or blocked verification")
    if pending:
        blocking_reasons.append(f"{pending} workflow(s) still pending verification")

    ready_for_signoff = len(blocking_reasons) == 0

    overall_status: AcceptanceStatus
    if _SIGNOFF is not None and _SIGNOFF.approved and ready_for_signoff:
        overall_status = "accepted"
    elif open_blockers or failed:
        overall_status = "blocked"
    elif ready_for_signoff:
        overall_status = "ready_for_signoff"
    else:
        overall_status = "in_progress"

    return AcceptanceSummary(
        overall_status=overall_status,
        total_domains=total,
        passed_domains=passed,
        failed_domains=failed,
        pending_domains=pending,
        open_blockers_count=len(open_blockers),
        feedback_count=len(_FEEDBACK),
        ready_for_signoff=ready_for_signoff,
        blocking_reasons=blocking_reasons,
        signoff=_SIGNOFF,
        workflows=workflows,
    )
