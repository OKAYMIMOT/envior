"""Evidence-backed capability audit engine for Harborlight Big Bear Production (PR 1.2 / 5.2)."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, field_validator


class CapabilityStatus(str, Enum):
    VERIFIED = "verified"
    PARTIAL = "partial"
    BROKEN = "broken"
    MISSING = "missing"
    NOT_APPLICABLE = "not applicable"


class ReadinessLevel(str, Enum):
    NOT_READY = "not ready"
    DEMO_READY = "demo-ready"
    PRODUCTION_READY = "production-ready"


class EvidenceRecord(BaseModel):
    """Concrete verification evidence for a capability."""

    evidence_id: str = Field(..., min_length=1)
    source_path: str = Field(..., min_length=1)
    test_name: Optional[str] = None
    ci_run_url: Optional[str] = None
    manual_verification: Optional[str] = None
    recorded_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    notes: str = ""

    def is_verifiable(self) -> bool:
        """A capability cannot be verified on code/README presence alone."""
        return bool(
            (self.test_name and self.test_name.strip())
            or (self.ci_run_url and self.ci_run_url.strip())
            or (self.manual_verification and self.manual_verification.strip())
        )


class CapabilityEntry(BaseModel):
    """Maps a Harborlight capability across UI, API, service, DB, permission, and test layers."""

    capability_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    domain: str = Field(..., min_length=1)
    phase: str = Field(..., min_length=1)
    status: CapabilityStatus
    screen: Optional[str] = None
    route: Optional[str] = None
    service: Optional[str] = None
    model: Optional[str] = None
    migration: Optional[str] = None
    permission: Optional[str] = None
    integration: Optional[str] = None
    failure_behavior: str = "Not yet verified."
    evidence: list[EvidenceRecord] = Field(default_factory=list)

    @field_validator("status")
    @classmethod
    def validate_status(cls, value: CapabilityStatus) -> CapabilityStatus:
        return value

    def has_verifiable_evidence(self) -> bool:
        return any(e.is_verifiable() for e in self.evidence)


class EvidenceSubmission(BaseModel):
    """Payload to attach new evidence and optionally update capability status."""

    source_path: str = Field(..., min_length=1)
    test_name: Optional[str] = None
    ci_run_url: Optional[str] = None
    manual_verification: Optional[str] = None
    notes: str = ""
    new_status: Optional[CapabilityStatus] = None


class KnownLimitation(BaseModel):
    limitation_id: str
    area: str
    severity: str
    description: str
    pantry_decision_required: bool = False
    owner: str = "Envior / Big Bear Pantry Leadership"


class TestCatalogEntry(BaseModel):
    scenario_id: int
    title: str
    layer: str
    status: CapabilityStatus
    command: str
    notes: str = ""


class ProductionEvidenceItem(BaseModel):
    register_id: str
    pr_code: str
    artifact: str
    verification_command: str
    result: str
    recorded_at: str


class AuditSummary(BaseModel):
    total_capabilities: int
    verified: int
    partial: int
    broken: int
    missing: int
    not_applicable: int
    readiness: ReadinessLevel
    readiness_reason: str


def _seed_capabilities() -> list[CapabilityEntry]:
    return [
        CapabilityEntry(
            capability_id="CAP-001",
            name="Evidence-Backed Capability Audit & Matrix",
            domain="Governance & Audit",
            phase="Phase 1 (5.2)",
            status=CapabilityStatus.VERIFIED,
            screen="/ui/audit",
            route="/api/v1/audit/capabilities",
            service="app.capability_audit.CapabilityAuditService",
            model="CapabilityEntry",
            migration="N/A (in-memory seeded registry)",
            permission="staff:audit:read",
            integration="None",
            failure_behavior="Rejects marking a capability verified without test, CI, or manual verification evidence (HTTP 422).",
            evidence=[
                EvidenceRecord(
                    evidence_id="EV-001",
                    source_path="app/capability_audit.py",
                    test_name="tests/test_capability_audit_pr1_2.py::test_verified_requires_evidence",
                    manual_verification="Verified /api/v1/audit/summary and /ui/audit render deterministic counts.",
                    notes="PR 1.2 baseline capability audit engine.",
                )
            ],
        ),
        CapabilityEntry(
            capability_id="CAP-002",
            name="Household Identity & Duplicate Warning",
            domain="Intake & Case Management",
            phase="Phase 2 (6.1)",
            status=CapabilityStatus.MISSING,
            screen="/ui/households",
            route="/api/v1/households",
            service="Pending PR 03",
            model="Household",
            migration="Pending",
            permission="staff:households:read",
            integration="None",
            failure_behavior="Not implemented in workspace yet; requires pantry-approved field list.",
            evidence=[],
        ),
        CapabilityEntry(
            capability_id="CAP-003",
            name="Public & Staff Intake Workflow",
            domain="Intake & Case Management",
            phase="Phase 2 (6.1)",
            status=CapabilityStatus.MISSING,
            screen="/ui/intake",
            route="/api/v1/intake",
            service="Pending PR 04",
            model="IntakeRequest",
            migration="Pending",
            permission="public:intake:create / staff:intake:manage",
            integration="Rate limiter / anti-enumeration",
            failure_behavior="Not implemented; must prevent household enumeration.",
            evidence=[],
        ),
        CapabilityEntry(
            capability_id="CAP-004",
            name="Inventory Ledger & Transaction Integrity",
            domain="Inventory & Food Safety",
            phase="Phase 2 (6.3)",
            status=CapabilityStatus.MISSING,
            screen="/ui/inventory",
            route="/api/v1/inventory/ledger",
            service="Pending PR 06",
            model="InventoryMovement",
            migration="Pending",
            permission="staff:inventory:write",
            integration="PostgreSQL row-level locking",
            failure_behavior="Not implemented; must prevent negative or over-reserved stock.",
            evidence=[],
        ),
        CapabilityEntry(
            capability_id="CAP-005",
            name="Lots, Expiration, Quarantine & Recall Block",
            domain="Inventory & Food Safety",
            phase="Phase 2 (6.4)",
            status=CapabilityStatus.MISSING,
            screen="/ui/inventory/lots",
            route="/api/v1/inventory/lots",
            service="Pending PR 07",
            model="InventoryLot",
            migration="Pending",
            permission="staff:inventory:safety",
            integration="None",
            failure_behavior="Not implemented; held/expired/recalled lots must be blocked at service boundary.",
            evidence=[],
        ),
        CapabilityEntry(
            capability_id="CAP-006",
            name="Donation Receiving & One-Time Stock Posting",
            domain="Inventory & Food Safety",
            phase="Phase 2 (6.5)",
            status=CapabilityStatus.MISSING,
            screen="/ui/donations",
            route="/api/v1/donations",
            service="Pending PR 08",
            model="DonationReceipt",
            migration="Pending",
            permission="staff:donations:receive",
            integration="None",
            failure_behavior="Not implemented; rejected stock must never enter available inventory.",
            evidence=[],
        ),
        CapabilityEntry(
            capability_id="CAP-007",
            name="Distribution Sessions & Walk-In / Appointment Capacity",
            domain="Distribution & Fulfillment",
            phase="Phase 2 (6.6)",
            status=CapabilityStatus.MISSING,
            screen="/ui/distributions",
            route="/api/v1/distributions/sessions",
            service="Pending PR 10",
            model="DistributionSession",
            migration="Pending",
            permission="staff:distribution:manage",
            integration="None",
            failure_behavior="Not implemented; requires Big Bear confirmation on appointment vs walk-in rules.",
            evidence=[],
        ),
        CapabilityEntry(
            capability_id="CAP-008",
            name="Consent-Gated Communications & Opt-Out",
            domain="Communications & AI",
            phase="Phase 2 (6.9)",
            status=CapabilityStatus.MISSING,
            screen="/ui/communications",
            route="/api/v1/communications",
            service="Pending PR 16",
            model="ConsentRecord",
            migration="Pending",
            permission="staff:comms:send",
            integration="SMS / Email provider (unconfigured)",
            failure_behavior="Not implemented; no outbound send permitted without valid consent.",
            evidence=[],
        ),
        CapabilityEntry(
            capability_id="CAP-009",
            name="Advisory AI Assistant with Deterministic Fallback",
            domain="Communications & AI",
            phase="Phase 3 (7.1)",
            status=CapabilityStatus.MISSING,
            screen="/ui/assistant",
            route="/api/v1/ai/assist",
            service="Pending PR 17",
            model="AdvisoryDraft",
            migration="N/A",
            permission="staff:ai:use",
            integration="Optional LLM provider (AI-off mode mandatory)",
            failure_behavior="Core operations must remain usable when AI is disabled or unavailable.",
            evidence=[],
        ),
        CapabilityEntry(
            capability_id="CAP-010",
            name="Director Dashboard & Reconciled Reports",
            domain="Reporting & Management",
            phase="Phase 3 (7.2)",
            status=CapabilityStatus.MISSING,
            screen="/ui/reports",
            route="/api/v1/reports/director",
            service="Pending PR 18",
            model="ReportMetric",
            migration="N/A",
            permission="director:reports:read",
            integration="None",
            failure_behavior="Not implemented; metrics must reconcile against source records.",
            evidence=[],
        ),
    ]


def _seed_limitations() -> list[KnownLimitation]:
    return [
        KnownLimitation(
            limitation_id="LIM-001",
            area="Real Beneficiary Data",
            severity="high",
            description="No real beneficiary data is permitted until independent privacy/security review and written pantry leadership sign-off.",
            pantry_decision_required=True,
        ),
        KnownLimitation(
            limitation_id="LIM-002",
            area="Big Bear Workflow Discovery",
            severity="high",
            description="Local eligibility rules, appointment vs walk-in model, and required household fields are not invented and await pantry leadership confirmation.",
            pantry_decision_required=True,
        ),
        KnownLimitation(
            limitation_id="LIM-003",
            area="Operational Modules",
            severity="medium",
            description="Intake, inventory ledger, donations, distributions, volunteers, referrals, and communications are tracked as missing until their respective PRs pass full tests.",
            pantry_decision_required=False,
        ),
    ]


def _seed_test_catalog() -> list[TestCatalogEntry]:
    return [
        TestCatalogEntry(
            scenario_id=1,
            title="Public intake and anti-enumeration",
            layer="API / Security",
            status=CapabilityStatus.MISSING,
            command="pytest tests/test_intake_pr04.py",
            notes="Scheduled for PR 04.",
        ),
        TestCatalogEntry(
            scenario_id=2,
            title="Staff intake and duplicate warning",
            layer="API / Service",
            status=CapabilityStatus.MISSING,
            command="pytest tests/test_households_pr03.py",
            notes="Scheduled for PR 03.",
        ),
        TestCatalogEntry(
            scenario_id=5,
            title="Stock ledger reconciliation",
            layer="DB / Service",
            status=CapabilityStatus.MISSING,
            command="pytest tests/test_inventory_pr06.py",
            notes="Scheduled for PR 06.",
        ),
        TestCatalogEntry(
            scenario_id=7,
            title="Expiry, quarantine, and recall block",
            layer="API / Service",
            status=CapabilityStatus.MISSING,
            command="pytest tests/test_lots_pr07.py",
            notes="Scheduled for PR 07.",
        ),
        TestCatalogEntry(
            scenario_id=20,
            title="Evidence-backed capability audit enforcement",
            layer="Unit / API",
            status=CapabilityStatus.VERIFIED,
            command="pytest tests/test_capability_audit_pr1_2.py",
            notes="Verifies no capability can be marked verified without concrete evidence.",
        ),
    ]


def _seed_evidence_register() -> list[ProductionEvidenceItem]:
    return [
        ProductionEvidenceItem(
            register_id="REG-001",
            pr_code="PR 1.2",
            artifact="docs/CAPABILITY_MATRIX.md & app/capability_audit.py",
            verification_command="pytest tests/test_capability_audit_pr1_2.py -q",
            result="verified (workspace unit & API suite)",
            recorded_at=datetime.now(timezone.utc).isoformat(),
        )
    ]


class CapabilityAuditService:
    """Manages evidence-backed capabilities, limitations, test catalog, and evidence register."""

    def __init__(self) -> None:
        self._capabilities: dict[str, CapabilityEntry] = {
            c.capability_id: c for c in _seed_capabilities()
        }
        self._limitations: list[KnownLimitation] = _seed_limitations()
        self._test_catalog: list[TestCatalogEntry] = _seed_test_catalog()
        self._evidence_register: list[ProductionEvidenceItem] = _seed_evidence_register()

    def list_capabilities(
        self,
        status: Optional[CapabilityStatus] = None,
        domain: Optional[str] = None,
        q: Optional[str] = None,
    ) -> list[CapabilityEntry]:
        items = list(self._capabilities.values())
        if status is not None:
            items = [c for c in items if c.status == status]
        if domain:
            domain_lower = domain.strip().lower()
            items = [c for c in items if c.domain.lower() == domain_lower]
        if q:
            q_lower = q.strip().lower()
            items = [
                c
                for c in items
                if q_lower in c.name.lower()
                or q_lower in c.capability_id.lower()
                or q_lower in c.domain.lower()
            ]
        return items

    def get_capability(self, capability_id: str) -> Optional[CapabilityEntry]:
        return self._capabilities.get(capability_id)

    def add_evidence(
        self, capability_id: str, submission: EvidenceSubmission
    ) -> CapabilityEntry:
        cap = self._capabilities.get(capability_id)
        if cap is None:
            raise KeyError(f"Capability '{capability_id}' not found.")

        new_ev = EvidenceRecord(
            evidence_id=f"EV-{len(cap.evidence) + 1:03d}-{capability_id}",
            source_path=submission.source_path,
            test_name=submission.test_name,
            ci_run_url=submission.ci_run_url,
            manual_verification=submission.manual_verification,
            notes=submission.notes,
        )

        candidate_evidence = [*cap.evidence, new_ev]
        target_status = submission.new_status or cap.status

        if target_status == CapabilityStatus.VERIFIED and not any(
            e.is_verifiable() for e in candidate_evidence
        ):
            raise ValueError(
                "Cannot mark capability as 'verified' without concrete test_name, ci_run_url, or manual_verification evidence."
            )

        updated = cap.model_copy(
            update={"evidence": candidate_evidence, "status": target_status}
        )
        self._capabilities[capability_id] = updated
        return updated

    def summary(self) -> AuditSummary:
        caps = list(self._capabilities.values())
        verified = sum(1 for c in caps if c.status == CapabilityStatus.VERIFIED)
        partial = sum(1 for c in caps if c.status == CapabilityStatus.PARTIAL)
        broken = sum(1 for c in caps if c.status == CapabilityStatus.BROKEN)
        missing = sum(1 for c in caps if c.status == CapabilityStatus.MISSING)
        not_applicable = sum(
            1 for c in caps if c.status == CapabilityStatus.NOT_APPLICABLE
        )

        if broken > 0 or missing > 0 or partial > 0:
            readiness = ReadinessLevel.NOT_READY
            reason = (
                f"{missing} missing, {partial} partial, and {broken} broken capabilities "
                "remain before demo or production release."
            )
        else:
            readiness = ReadinessLevel.DEMO_READY
            reason = "All tracked capabilities have verification evidence; production go-live still requires leadership sign-off."

        return AuditSummary(
            total_capabilities=len(caps),
            verified=verified,
            partial=partial,
            broken=broken,
            missing=missing,
            not_applicable=not_applicable,
            readiness=readiness,
            readiness_reason=reason,
        )

    def list_limitations(self) -> list[KnownLimitation]:
        return list(self._limitations)

    def list_test_catalog(self) -> list[TestCatalogEntry]:
        return list(self._test_catalog)

    def list_evidence_register(self) -> list[ProductionEvidenceItem]:
        return list(self._evidence_register)
