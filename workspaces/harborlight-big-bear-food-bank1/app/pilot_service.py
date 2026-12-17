"""Business logic for PR QA-44 — Controlled Production Pilot."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from app.pilot_models import (
    PilotAdminAccount,
    PilotAdminAccountCreate,
    PilotAuditEntry,
    PilotAuthorization,
    PilotAuthorizationRequest,
    PilotDecisionType,
    PilotIssue,
    PilotIssueCreate,
    PilotIssueResolveRequest,
    PilotIssueSeverity,
    PilotIssueStatus,
    PilotManagementDecision,
    PilotManagementDecisionRequest,
    PilotPerformanceMetric,
    PilotPerformanceMetricCreate,
    PilotPrerequisite,
    PilotReadinessSummary,
    PilotRecordComparison,
    PilotRecordComparisonCreate,
    PilotStage,
    PrerequisiteStatus,
    PrerequisiteVerifyRequest,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _default_prerequisites() -> list[PilotPrerequisite]:
    items = [
        ("prereq-qa22", "QA-22", "QA Certification & Core Platform Readiness"),
        ("prereq-qa38", "QA-38", "Production Security & Privacy Governance"),
        ("prereq-qa39", "QA-39", "Production Deployment Infrastructure Verified"),
        ("prereq-qa41", "QA-41", "Staff Training & Operational Documentation"),
        ("prereq-qa42", "QA-42", "Organizational Acceptance & Sign-Off"),
        ("prereq-qa43", "QA-43", "Complete Integrated Pantry-Day Simulation"),
        ("prereq-org-approval", "ORG-AUTH", "Organizational Approval Documented"),
        ("prereq-backup", "DR-BACKUP", "Backup Scheduling & Restore Drill Verified"),
        ("prereq-monitoring", "MON-ACTIVE", "Operational Monitoring & Alerting Active"),
        ("prereq-staff", "STAFF-TRAIN", "Pilot Staff Trained on Workflows"),
        ("prereq-fallback", "FALLBACK", "Manual Fallback Procedures Approved"),
    ]
    return [
        PilotPrerequisite(prereq_id=pid, code=code, title=title)
        for pid, code, title in items
    ]


class PilotService:
    """Manages controlled production pilot readiness, execution, and governance."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._stage: PilotStage = PilotStage.PREPARATION
        self._prerequisites: dict[str, PilotPrerequisite] = {
            item.prereq_id: item for item in _default_prerequisites()
        }
        self._authorization: PilotAuthorization = PilotAuthorization(
            authorized=False,
            real_data_authorized=False,
            sole_system_of_record=False,
        )
        self._admin_accounts: dict[str, PilotAdminAccount] = {}
        self._comparisons: list[PilotRecordComparison] = []
        self._issues: dict[str, PilotIssue] = {}
        self._metrics: list[PilotPerformanceMetric] = []
        self._decision: PilotManagementDecision = PilotManagementDecision(
            decision=PilotDecisionType.PENDING,
            sole_system_of_record=False,
        )
        self._audit: list[PilotAuditEntry] = []

    def _record_audit(self, action: str, actor: str, details: dict[str, Any]) -> None:
        self._audit.append(
            PilotAuditEntry(
                entry_id=f"paud-{uuid4().hex[:10]}",
                action=action,
                actor=actor,
                details=details,
                timestamp=_utc_now(),
            )
        )

    def list_prerequisites(self) -> list[PilotPrerequisite]:
        return list(self._prerequisites.values())

    def verify_prerequisite(
        self,
        prereq_id: str,
        payload: PrerequisiteVerifyRequest,
        actor: str = "admin",
    ) -> PilotPrerequisite:
        prereq = self._prerequisites.get(prereq_id)
        if prereq is None:
            raise KeyError(f"Prerequisite '{prereq_id}' not found.")
        updated = prereq.model_copy(
            update={
                "status": PrerequisiteStatus.VERIFIED,
                "verified_by": payload.verified_by,
                "verified_at": _utc_now(),
                "notes": payload.notes,
            }
        )
        self._prerequisites[prereq_id] = updated
        self._record_audit(
            action="verify_prerequisite",
            actor=actor,
            details={"prereq_id": prereq_id, "code": updated.code, "verified_by": payload.verified_by},
        )
        return updated

    def all_prerequisites_met(self) -> bool:
        return all(
            p.status == PrerequisiteStatus.VERIFIED for p in self._prerequisites.values()
        )

    def create_admin_account(
        self,
        payload: PilotAdminAccountCreate,
        actor: str = "admin",
    ) -> PilotAdminAccount:
        if any(a.username.lower() == payload.username.lower() for a in self._admin_accounts.values()):
            raise ValueError(f"Administrator account '{payload.username}' already exists.")
        if not payload.mfa_enabled:
            raise ValueError("MFA must be enabled for all production pilot administrator accounts.")
        account = PilotAdminAccount(
            account_id=f"padm-{uuid4().hex[:8]}",
            username=payload.username,
            role=payload.role,
            mfa_enabled=payload.mfa_enabled,
            permissions_verified=payload.permissions_verified,
            created_by=actor,
            created_at=_utc_now(),
        )
        self._admin_accounts[account.account_id] = account
        self._record_audit(
            action="create_admin_account",
            actor=actor,
            details={"account_id": account.account_id, "username": account.username, "role": account.role},
        )
        return account

    def list_admin_accounts(self) -> list[PilotAdminAccount]:
        return list(self._admin_accounts.values())

    def authorize_pilot(
        self,
        payload: PilotAuthorizationRequest,
        actor: str = "executive_director",
    ) -> PilotAuthorization:
        if not payload.real_data_authorized:
            raise ValueError(
                "Explicit authorization for controlled real data introduction is required."
            )
        self._authorization = PilotAuthorization(
            authorized=True,
            authorized_by=payload.authorized_by,
            approver_title=payload.approver_title,
            scope_summary=payload.scope_summary,
            real_data_authorized=True,
            sole_system_of_record=False,  # Never automatically sole system of record
            authorized_at=_utc_now(),
            notes=payload.notes,
        )
        if self._stage == PilotStage.PREPARATION:
            self._stage = PilotStage.AUTHORIZED
        self._record_audit(
            action="authorize_pilot",
            actor=actor,
            details={
                "authorized_by": payload.authorized_by,
                "scope_summary": payload.scope_summary,
                "sole_system_of_record": False,
            },
        )
        return self._authorization

    def start_pilot(self, actor: str = "admin") -> PilotReadinessSummary:
        if not self.all_prerequisites_met():
            missing = [
                p.code for p in self._prerequisites.values() if p.status != PrerequisiteStatus.VERIFIED
            ]
            raise ValueError(f"Cannot start pilot; unverified prerequisites: {', '.join(missing)}")
        if not self._authorization.authorized or not self._authorization.real_data_authorized:
            raise ValueError("Cannot start pilot without documented organizational authorization.")
        if not self._admin_accounts:
            raise ValueError("At least one authorized administrator account must be created before pilot launch.")
        self._stage = PilotStage.ACTIVE_PILOT
        self._record_audit(
            action="start_pilot",
            actor=actor,
            details={"stage": self._stage.value, "sole_system_of_record": False},
        )
        return self.get_summary()

    def record_comparison(
        self,
        payload: PilotRecordComparisonCreate,
        actor: str = "staff",
    ) -> PilotRecordComparison:
        if self._stage not in {PilotStage.ACTIVE_PILOT, PilotStage.UNDER_REVIEW}:
            raise ValueError("Record comparisons can only be logged while the pilot is active or under review.")
        comp = PilotRecordComparison(
            comparison_id=f"pcmp-{uuid4().hex[:8]}",
            domain=payload.domain,
            harborlight_record_id=payload.harborlight_record_id,
            legacy_reference_id=payload.legacy_reference_id,
            matched=payload.matched,
            discrepancy_notes=payload.discrepancy_notes,
            recorded_by=payload.recorded_by,
            recorded_at=_utc_now(),
        )
        self._comparisons.append(comp)
        self._record_audit(
            action="record_comparison",
            actor=actor,
            details={"comparison_id": comp.comparison_id, "domain": comp.domain, "matched": comp.matched},
        )
        return comp

    def list_comparisons(self) -> list[PilotRecordComparison]:
        return list(reversed(self._comparisons))

    def log_issue(
        self,
        payload: PilotIssueCreate,
        actor: str = "staff",
    ) -> PilotIssue:
        issue = PilotIssue(
            issue_id=f"piss-{uuid4().hex[:8]}",
            title=payload.title,
            category=payload.category,
            severity=payload.severity,
            status=PilotIssueStatus.OPEN,
            description=payload.description,
            reported_by=payload.reported_by,
            reported_at=_utc_now(),
        )
        self._issues[issue.issue_id] = issue
        self._record_audit(
            action="log_issue",
            actor=actor,
            details={"issue_id": issue.issue_id, "severity": issue.severity.value, "category": issue.category.value},
        )
        return issue

    def resolve_issue(
        self,
        issue_id: str,
        payload: PilotIssueResolveRequest,
        actor: str = "admin",
    ) -> PilotIssue:
        issue = self._issues.get(issue_id)
        if issue is None:
            raise KeyError(f"Pilot issue '{issue_id}' not found.")
        updated = issue.model_copy(
            update={
                "status": PilotIssueStatus.RESOLVED,
                "resolved_by": payload.resolved_by,
                "resolution_notes": payload.resolution_notes,
                "resolved_at": _utc_now(),
            }
        )
        self._issues[issue_id] = updated
        self._record_audit(
            action="resolve_issue",
            actor=actor,
            details={"issue_id": issue_id, "resolved_by": payload.resolved_by},
        )
        return updated

    def list_issues(self) -> list[PilotIssue]:
        return list(reversed(list(self._issues.values())))

    def record_metric(
        self,
        payload: PilotPerformanceMetricCreate,
        actor: str = "staff",
    ) -> PilotPerformanceMetric:
        within = (
            payload.value <= payload.target_threshold
            if payload.lower_is_better
            else payload.value >= payload.target_threshold
        )
        metric = PilotPerformanceMetric(
            metric_id=f"pmet-{uuid4().hex[:8]}",
            metric_name=payload.metric_name,
            value=payload.value,
            unit=payload.unit,
            target_threshold=payload.target_threshold,
            within_target=within,
            recorded_by=payload.recorded_by,
            recorded_at=_utc_now(),
        )
        self._metrics.append(metric)
        self._record_audit(
            action="record_metric",
            actor=actor,
            details={"metric_id": metric.metric_id, "metric_name": metric.metric_name, "within_target": within},
        )
        return metric

    def list_metrics(self) -> list[PilotPerformanceMetric]:
        return list(reversed(self._metrics))

    def record_management_decision(
        self,
        payload: PilotManagementDecisionRequest,
        actor: str = "executive_director",
    ) -> PilotManagementDecision:
        if payload.decision == PilotDecisionType.PENDING:
            raise ValueError("Management decision must be 'continue', 'expand', or 'pause'.")
        self._decision = PilotManagementDecision(
            decision=payload.decision,
            decided_by=payload.decided_by,
            rationale=payload.rationale,
            sole_system_of_record=False,  # Explicitly prohibited from auto-switching
            next_review_date=payload.next_review_date,
            decided_at=_utc_now(),
        )
        if payload.decision == PilotDecisionType.PAUSE:
            self._stage = PilotStage.PAUSED
        else:
            self._stage = PilotStage.UNDER_REVIEW
        self._record_audit(
            action="record_management_decision",
            actor=actor,
            details={
                "decision": payload.decision.value,
                "decided_by": payload.decided_by,
                "sole_system_of_record": False,
            },
        )
        return self._decision

    def list_audit_log(self) -> list[PilotAuditEntry]:
        return list(reversed(self._audit))

    def get_summary(self) -> PilotReadinessSummary:
        prereqs = list(self._prerequisites.values())
        verified_count = sum(1 for p in prereqs if p.status == PrerequisiteStatus.VERIFIED)
        total_comps = len(self._comparisons)
        matched_comps = sum(1 for c in self._comparisons if c.matched)
        match_rate = round((matched_comps / total_comps) * 100.0, 2) if total_comps else 100.0
        open_issues = [i for i in self._issues.values() if i.status != PilotIssueStatus.RESOLVED]
        critical_open = sum(1 for i in open_issues if i.severity == PilotIssueSeverity.CRITICAL)
        return PilotReadinessSummary(
            stage=self._stage,
            prerequisites_verified=verified_count,
            prerequisites_total=len(prereqs),
            all_prerequisites_met=(verified_count == len(prereqs)),
            authorization=self._authorization,
            admin_accounts_count=len(self._admin_accounts),
            comparisons_total=total_comps,
            comparisons_matched=matched_comps,
            match_rate_pct=match_rate,
            open_issues_count=len(open_issues),
            critical_open_issues=critical_open,
            performance_metrics_count=len(self._metrics),
            management_decision=self._decision,
            sole_system_of_record=False,
        )


_pilot_service = PilotService()


def get_pilot_service() -> PilotService:
    return _pilot_service
