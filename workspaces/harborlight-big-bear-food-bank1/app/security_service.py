"""Service layer for PR QA-38 — Production Security and Privacy Governance."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any

from app.security_models import (
    DataDeletionRequest,
    DataDeletionRequestCreate,
    DataRetentionPolicyRecord,
    DeletionStatus,
    FindingSeverity,
    FindingStatus,
    IndependentReviewCreate,
    IndependentReviewSignoff,
    SecurityAuditEntry,
    SecurityControlDomain,
    SecurityFinding,
    SecurityFindingCreate,
    SecurityFindingResolve,
    SecurityGovernanceSummary,
    SecurityScanCreate,
    SecurityScanRecord,
    SensitiveDataRedactionResult,
)

ADMIN_ROLES = {"admin", "security_officer", "compliance_officer"}
READ_ROLES = {"admin", "security_officer", "compliance_officer", "staff", "case_manager", "readonly"}
SUBMIT_ROLES = {"admin", "security_officer", "compliance_officer", "staff", "case_manager"}

_REDACTION_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    ("ssn", re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED-SSN]"),
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED-EMAIL]"),
    (
        "phone",
        re.compile(r"(?<!\w)(?:\+?1[-.\s]?)?(?:\(\d{3}\)|\d{3})[-.\s]\d{3}[-.\s]\d{4}(?!\w)"),
        "[REDACTED-PHONE]",
    ),
    (
        "secret_token",
        re.compile(r"\b(?:sk-[A-Za-z0-9]{12,}|Bearer\s+[A-Za-z0-9\-._~+/]+=*|ghp_[A-Za-z0-9]{20,})\b"),
        "[REDACTED-SECRET]",
    ),
    (
        "credit_card",
        re.compile(r"\b(?:\d{4}[-\s]?){3}\d{4}\b"),
        "[REDACTED-CARD]",
    ),
]


class SecurityPermissionError(PermissionError):
    """Raised when an actor lacks RBAC permission for a security governance action."""


class SecurityNotFoundError(KeyError):
    """Raised when a security governance resource cannot be found."""


class SecurityGovernanceService:
    """In-memory production security and privacy governance engine with hash-chained audit logs."""

    def __init__(self) -> None:
        self._findings: dict[str, SecurityFinding] = {}
        self._retention_policies: list[DataRetentionPolicyRecord] = []
        self._deletion_requests: dict[str, DataDeletionRequest] = {}
        self._scans: list[SecurityScanRecord] = []
        self._reviews: list[IndependentReviewSignoff] = []
        self._audit_log: list[SecurityAuditEntry] = []
        self._seq = 0
        self._seed_defaults()

    def _next_id(self, prefix: str) -> str:
        self._seq += 1
        return f"{prefix}-{self._seq:04d}"

    def _compute_hash(
        self,
        previous_hash: str,
        timestamp: datetime,
        actor: str,
        role: str,
        action: str,
        details: dict[str, Any],
    ) -> str:
        payload = json.dumps(
            {
                "previous_hash": previous_hash,
                "timestamp": timestamp.isoformat(),
                "actor": actor,
                "role": role,
                "action": action,
                "details": details,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _append_audit(self, actor: str, role: str, action: str, details: dict[str, Any]) -> SecurityAuditEntry:
        previous_hash = self._audit_log[-1].entry_hash if self._audit_log else "GENESIS"
        ts = datetime.now(timezone.utc)
        entry_hash = self._compute_hash(previous_hash, ts, actor, role, action, details)
        entry = SecurityAuditEntry(
            entry_id=self._next_id("SEC-AUD"),
            timestamp=ts,
            actor=actor,
            role=role,
            action=action,
            details=details,
            previous_hash=previous_hash,
            entry_hash=entry_hash,
        )
        self._audit_log.append(entry)
        return entry

    def _require_role(self, role: str, allowed: set[str], action: str) -> None:
        if role not in allowed:
            raise SecurityPermissionError(f"Role '{role}' is not permitted to perform '{action}'.")

    def _seed_defaults(self) -> None:
        self._retention_policies = [
            DataRetentionPolicyRecord(
                policy_id="RET-001",
                data_category="household_intake_records",
                retention_days=1095,
                deletion_method="anonymize",
                legal_hold_supported=True,
                contains_pii=True,
                notes="Retained 3 years for USDA/TEFAP & grant audit compliance, then anonymized.",
            ),
            DataRetentionPolicyRecord(
                policy_id="RET-002",
                data_category="distribution_and_inventory_ledgers",
                retention_days=1825,
                deletion_method="archive_and_purge",
                legal_hold_supported=True,
                contains_pii=False,
                notes="Retained 5 years for food safety traceability and recall audits.",
            ),
            DataRetentionPolicyRecord(
                policy_id="RET-003",
                data_category="donor_and_donation_records",
                retention_days=2555,
                deletion_method="anonymize",
                legal_hold_supported=True,
                contains_pii=True,
                notes="Retained 7 years for nonprofit financial and donor stewardship records.",
            ),
            DataRetentionPolicyRecord(
                policy_id="RET-004",
                data_category="ai_assistant_prompts_and_logs",
                retention_days=90,
                deletion_method="hard_delete",
                legal_hold_supported=False,
                contains_pii=False,
                notes="PII-redacted before storage; purged after 90 days.",
            ),
            DataRetentionPolicyRecord(
                policy_id="RET-005",
                data_category="security_and_access_audit_logs",
                retention_days=1095,
                deletion_method="archive_immutable",
                legal_hold_supported=True,
                contains_pii=False,
                notes="Hash-chained immutable security audit logs retained for 3 years.",
            ),
        ]
        self._append_audit(
            actor="system",
            role="admin",
            action="initialize_security_governance",
            details={"retention_policies": len(self._retention_policies)},
        )

    def create_finding(
        self, payload: SecurityFindingCreate, actor: str, role: str
    ) -> SecurityFinding:
        self._require_role(role, SUBMIT_ROLES, "create_finding")
        finding = SecurityFinding(
            finding_id=self._next_id("SEC-FND"),
            domain=payload.domain,
            severity=payload.severity,
            status=FindingStatus.OPEN,
            title=payload.title,
            description=payload.description,
            remediation_plan=payload.remediation_plan,
            component=payload.component,
            reported_by=actor,
        )
        self._findings[finding.finding_id] = finding
        self._append_audit(
            actor=actor,
            role=role,
            action="create_finding",
            details={
                "finding_id": finding.finding_id,
                "domain": finding.domain.value,
                "severity": finding.severity.value,
            },
        )
        return finding

    def list_findings(
        self,
        role: str,
        severity: FindingSeverity | None = None,
        status: FindingStatus | None = None,
        domain: SecurityControlDomain | None = None,
    ) -> list[SecurityFinding]:
        self._require_role(role, READ_ROLES, "list_findings")
        items = list(self._findings.values())
        if severity is not None:
            items = [f for f in items if f.severity == severity]
        if status is not None:
            items = [f for f in items if f.status == status]
        if domain is not None:
            items = [f for f in items if f.domain == domain]
        return items

    def resolve_finding(
        self, finding_id: str, payload: SecurityFindingResolve, actor: str, role: str
    ) -> SecurityFinding:
        self._require_role(role, ADMIN_ROLES, "resolve_finding")
        finding = self._findings.get(finding_id)
        if not finding:
            raise SecurityNotFoundError(f"Security finding '{finding_id}' not found.")
        finding.status = payload.status
        finding.resolved_by = actor
        finding.resolved_at = datetime.now(timezone.utc)
        finding.resolution_notes = payload.resolution_notes
        self._append_audit(
            actor=actor,
            role=role,
            action="resolve_finding",
            details={
                "finding_id": finding_id,
                "status": payload.status.value,
                "severity": finding.severity.value,
            },
        )
        return finding

    def list_retention_policies(self, role: str) -> list[DataRetentionPolicyRecord]:
        self._require_role(role, READ_ROLES, "list_retention_policies")
        return list(self._retention_policies)

    def create_deletion_request(
        self, payload: DataDeletionRequestCreate, actor: str, role: str
    ) -> DataDeletionRequest:
        self._require_role(role, SUBMIT_ROLES, "create_deletion_request")
        req = DataDeletionRequest(
            request_id=self._next_id("SEC-DEL"),
            subject_type=payload.subject_type,
            subject_id=payload.subject_id,
            reason=payload.reason,
            deletion_mode=payload.deletion_mode,
            requested_by=actor,
        )
        self._deletion_requests[req.request_id] = req
        self._append_audit(
            actor=actor,
            role=role,
            action="create_deletion_request",
            details={
                "request_id": req.request_id,
                "subject_type": req.subject_type,
                "deletion_mode": req.deletion_mode,
            },
        )
        return req

    def list_deletion_requests(self, role: str) -> list[DataDeletionRequest]:
        self._require_role(role, READ_ROLES, "list_deletion_requests")
        return list(self._deletion_requests.values())

    def approve_deletion_request(
        self, request_id: str, actor: str, role: str
    ) -> DataDeletionRequest:
        self._require_role(role, ADMIN_ROLES, "approve_deletion_request")
        req = self._deletion_requests.get(request_id)
        if not req:
            raise SecurityNotFoundError(f"Deletion request '{request_id}' not found.")
        req.status = DeletionStatus.APPROVED_AND_EXECUTED
        req.approved_by = actor
        req.completed_at = datetime.now(timezone.utc)
        self._append_audit(
            actor=actor,
            role=role,
            action="approve_deletion_request",
            details={
                "request_id": req.request_id,
                "subject_type": req.subject_type,
                "deletion_mode": req.deletion_mode,
            },
        )
        return req

    def redact_sensitive_data(
        self, text: str, actor: str, role: str
    ) -> SensitiveDataRedactionResult:
        self._require_role(role, SUBMIT_ROLES, "redact_sensitive_data")
        redacted = text
        counts: dict[str, int] = {}
        total = 0
        for label, pattern, replacement in _REDACTION_PATTERNS:
            redacted, n = pattern.subn(replacement, redacted)
            if n > 0:
                counts[label] = n
                total += n
        self._append_audit(
            actor=actor,
            role=role,
            action="redact_sensitive_data",
            details={"total_redactions": total, "categories": list(counts.keys())},
        )
        return SensitiveDataRedactionResult(
            redacted_text=redacted,
            total_redactions=total,
            redactions_by_type=counts,
        )

    def record_scan(
        self, payload: SecurityScanCreate, actor: str, role: str
    ) -> SecurityScanRecord:
        self._require_role(role, ADMIN_ROLES, "record_scan")
        passed = payload.critical_count == 0 and payload.high_count == 0
        record = SecurityScanRecord(
            scan_id=self._next_id("SEC-SCN"),
            scan_type=payload.scan_type,
            tool_name=payload.tool_name,
            critical_count=payload.critical_count,
            high_count=payload.high_count,
            medium_count=payload.medium_count,
            low_count=payload.low_count,
            passed=passed,
            executed_by=actor,
            notes=payload.notes,
        )
        self._scans.append(record)
        self._append_audit(
            actor=actor,
            role=role,
            action="record_scan",
            details={
                "scan_id": record.scan_id,
                "scan_type": record.scan_type,
                "passed": passed,
                "critical": record.critical_count,
                "high": record.high_count,
            },
        )
        return record

    def list_scans(self, role: str) -> list[SecurityScanRecord]:
        self._require_role(role, READ_ROLES, "list_scans")
        return list(self._scans)

    def record_independent_review(
        self, payload: IndependentReviewCreate, actor: str, role: str
    ) -> IndependentReviewSignoff:
        self._require_role(role, ADMIN_ROLES, "record_independent_review")
        review = IndependentReviewSignoff(
            review_id=self._next_id("SEC-REV"),
            reviewer_name=payload.reviewer_name,
            reviewer_organization=payload.reviewer_organization,
            scope=payload.scope,
            status=payload.status,
            summary=payload.summary,
            recorded_by=actor,
        )
        self._reviews.append(review)
        self._append_audit(
            actor=actor,
            role=role,
            action="record_independent_review",
            details={
                "review_id": review.review_id,
                "reviewer_organization": review.reviewer_organization,
                "status": review.status,
            },
        )
        return review

    def list_independent_reviews(self, role: str) -> list[IndependentReviewSignoff]:
        self._require_role(role, READ_ROLES, "list_independent_reviews")
        return list(self._reviews)

    def verify_audit_integrity(self) -> bool:
        expected_prev = "GENESIS"
        for entry in self._audit_log:
            if entry.previous_hash != expected_prev:
                return False
            recomputed = self._compute_hash(
                previous_hash=entry.previous_hash,
                timestamp=entry.timestamp,
                actor=entry.actor,
                role=entry.role,
                action=entry.action,
                details=entry.details,
            )
            if entry.entry_hash != recomputed:
                return False
            expected_prev = entry.entry_hash
        return True

    def list_audit_log(self, role: str) -> tuple[list[SecurityAuditEntry], bool]:
        self._require_role(role, READ_ROLES, "list_audit_log")
        return list(reversed(self._audit_log)), self.verify_audit_integrity()

    def evaluate_release_readiness(self, role: str) -> SecurityGovernanceSummary:
        self._require_role(role, READ_ROLES, "evaluate_release_readiness")
        open_critical = sum(
            1
            for f in self._findings.values()
            if f.status == FindingStatus.OPEN and f.severity == FindingSeverity.CRITICAL
        )
        open_high = sum(
            1
            for f in self._findings.values()
            if f.status == FindingStatus.OPEN and f.severity == FindingSeverity.HIGH
        )
        audit_valid = self.verify_audit_integrity()
        approved_reviews = sum(
            1 for r in self._reviews if r.status in {"approved", "approved_with_conditions"}
        )

        # Latest scan per scan_type must pass if scans exist; require both dependency_scan and static_analysis
        latest_by_type: dict[str, SecurityScanRecord] = {}
        for scan in self._scans:
            latest_by_type[scan.scan_type] = scan
        has_required_scans = (
            "dependency_scan" in latest_by_type and "static_analysis" in latest_by_type
        )
        scans_passed = has_required_scans and all(s.passed for s in latest_by_type.values())

        blocking_reasons: list[str] = []
        if open_critical > 0:
            blocking_reasons.append(f"{open_critical} unresolved critical security finding(s).")
        if open_high > 0:
            blocking_reasons.append(f"{open_high} unresolved high-severity security finding(s).")
        if not audit_valid:
            blocking_reasons.append("Security audit log hash chain integrity check failed.")
        if not has_required_scans:
            blocking_reasons.append(
                "Required dependency_scan and static_analysis scans have not both been recorded."
            )
        elif not scans_passed:
            blocking_reasons.append("One or more latest security scans failed with critical/high findings.")
        if approved_reviews == 0:
            blocking_reasons.append("No approved independent security/privacy review signoff recorded.")

        release_blocked = len(blocking_reasons) > 0
        return SecurityGovernanceSummary(
            release_ready=not release_blocked,
            release_blocked=release_blocked,
            blocking_reasons=blocking_reasons,
            open_critical_findings=open_critical,
            open_high_findings=open_high,
            total_findings=len(self._findings),
            audit_chain_valid=audit_valid,
            audit_entry_count=len(self._audit_log),
            independent_reviews_approved=approved_reviews,
            latest_scans_passed=scans_passed,
            domains_covered=len(SecurityControlDomain),
        )


security_service = SecurityGovernanceService()
