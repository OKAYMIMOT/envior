"""Current-state inventory and Big Bear workflow discovery (PR 1.27 / PR 00).

Provides an evidence-gated workflow-to-stack mapping, a Big Bear pantry
leadership decision/question register (without inventing pantry-dependent
decisions), and live FastAPI route/UI introspection.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from fastapi import FastAPI
from pydantic import BaseModel, Field


class DiscoveryStatus(str, Enum):
    """Allowed capability/workflow verification states per PR 00."""

    VERIFIED = "verified"
    PARTIAL = "partial"
    BROKEN = "broken"
    MISSING = "missing"
    NOT_APPLICABLE = "not_applicable"


class QuestionStatus(str, Enum):
    """Lifecycle of a Big Bear pantry leadership discovery question."""

    OPEN = "open"
    ANSWERED = "answered"
    APPROVED = "approved"


_DISALLOWED_EVIDENCE_PREFIXES = (
    "readme",
    "model only",
    "route only",
    "agent claim",
    "assumed",
)


def _validate_evidence(evidence: list[str]) -> None:
    """Reject empty or non-evidence claims when marking a workflow verified."""
    cleaned = [item.strip() for item in evidence if item and item.strip()]
    if not cleaned:
        raise ValueError(
            "Cannot mark workflow 'verified' without concrete test or CI evidence."
        )
    for item in cleaned:
        lower = item.lower()
        if any(lower.startswith(prefix) for prefix in _DISALLOWED_EVIDENCE_PREFIXES):
            raise ValueError(
                f"Disallowed evidence claim '{item}': verification requires concrete test/CI evidence."
            )


class WorkflowMapping(BaseModel):
    """Maps a Big Bear pantry workflow across the full application stack."""

    workflow_id: str
    name: str
    domain: str
    status: DiscoveryStatus
    ui_screen: Optional[str] = None
    api_route: Optional[str] = None
    service_module: str
    db_or_store: str
    permission: str
    test_evidence: list[str] = Field(default_factory=list)
    integration: str = "none"
    gap_notes: str = ""


class WorkflowStatusUpdate(BaseModel):
    """Payload to update a workflow's discovery status and evidence."""

    status: DiscoveryStatus
    test_evidence: list[str] = Field(default_factory=list)
    gap_notes: Optional[str] = None


class PantryDecisionQuestion(BaseModel):
    """Tracks an unresolved or answered Big Bear pantry leadership question."""

    question_id: str
    topic: str
    question: str
    owner: str
    status: QuestionStatus = QuestionStatus.OPEN
    answer: Optional[str] = None
    approved_by: Optional[str] = None
    approved_at: Optional[str] = None
    blocking_workflows: list[str] = Field(default_factory=list)


class QuestionCreate(BaseModel):
    """Payload to add a new pantry discovery question."""

    question_id: str = Field(..., min_length=3, max_length=32)
    topic: str = Field(..., min_length=2, max_length=120)
    question: str = Field(..., min_length=5, max_length=500)
    owner: str = Field(..., min_length=2, max_length=120)
    blocking_workflows: list[str] = Field(default_factory=list)


class QuestionAnswerUpdate(BaseModel):
    """Payload to record an answer and optional leadership approval."""

    status: QuestionStatus
    answer: str = Field(..., min_length=2, max_length=1000)
    approved_by: Optional[str] = None


class DiscoverySummary(BaseModel):
    """Aggregate summary of current-state workflow discovery."""

    total_workflows: int
    by_status: dict[str, int]
    total_questions: int
    open_questions: int
    answered_questions: int
    approved_questions: int
    pantry_decisions_invented: bool = False


class LiveInventorySnapshot(BaseModel):
    """Live introspection of mounted FastAPI API routes and UI views."""

    app_title: str
    app_version: str
    total_routes: int
    api_route_count: int
    ui_route_count: int
    api_routes: list[str]
    ui_routes: list[str]


def _default_workflows() -> list[WorkflowMapping]:
    return [
        WorkflowMapping(
            workflow_id="WF-00",
            name="Current-State Inventory & Big Bear Workflow Discovery",
            domain="Governance & Discovery",
            status=DiscoveryStatus.VERIFIED,
            ui_screen="/ui/discovery",
            api_route="/api/v1/discovery/summary",
            service_module="app.workflow_discovery.WorkflowDiscoveryService",
            db_or_store="in-memory seeded discovery registry",
            permission="staff:audit:read",
            test_evidence=["tests/test_workflow_discovery_pr1_27.py"],
            integration="FastAPI live route introspection",
            gap_notes="PostgreSQL persistence for leadership sign-offs deferred to DB layer.",
        ),
        WorkflowMapping(
            workflow_id="WF-01",
            name="CI Recovery & Security Gate",
            domain="Platform & Security",
            status=DiscoveryStatus.VERIFIED,
            ui_screen="/ui/security",
            api_route="/api/v1/ci/security",
            service_module="app.ci_security.evaluate_security_checks",
            db_or_store="stateless runtime check evaluator",
            permission="staff:security:read",
            test_evidence=["tests/test_pr1_1_ci_security.py"],
            integration="GitHub Actions (.github/workflows/ci.yml)",
            gap_notes="Live GitHub Actions runner verification occurs in CI.",
        ),
        WorkflowMapping(
            workflow_id="WF-02",
            name="Evidence-Backed Capability Audit",
            domain="Governance & Discovery",
            status=DiscoveryStatus.VERIFIED,
            ui_screen="/ui/audit",
            api_route="/api/v1/audit/capabilities",
            service_module="app.capability_audit.CapabilityAuditService",
            db_or_store="in-memory seeded audit store",
            permission="staff:audit:read",
            test_evidence=["tests/test_capability_audit_pr1_2.py"],
            integration="none",
            gap_notes="Readiness remains NOT_READY until PostgreSQL & pilot approvals complete.",
        ),
        WorkflowMapping(
            workflow_id="WF-03",
            name="Household Identity, Privacy & Intake",
            domain="Intake & Case Management",
            status=DiscoveryStatus.PARTIAL,
            ui_screen="/",
            api_route="/api/v1/households",
            service_module="app.routes / app.store",
            db_or_store="in-memory store (PostgreSQL RLS pending)",
            permission="staff:households:read / public:intake:create",
            test_evidence=["tests/test_household_intake_pr1_4.py"],
            integration="none",
            gap_notes="Awaits Big Bear pantry leadership confirmation of required household fields (DQ-001).",
        ),
        WorkflowMapping(
            workflow_id="WF-04",
            name="Assessment, Assignment & Case Lifecycle",
            domain="Intake & Case Management",
            status=DiscoveryStatus.PARTIAL,
            ui_screen="/ui/cases",
            api_route="/api/v1/cases",
            service_module="app.case_lifecycle",
            db_or_store="in-memory case store (PostgreSQL pending)",
            permission="staff:cases:manage",
            test_evidence=["tests/test_case_lifecycle.py"],
            integration="none",
            gap_notes="Eligibility rules await Big Bear pantry leadership sign-off (DQ-002).",
        ),
        WorkflowMapping(
            workflow_id="WF-05",
            name="Inventory Ledger & Transaction Integrity",
            domain="Inventory & Food Safety",
            status=DiscoveryStatus.PARTIAL,
            ui_screen="/ui/inventory",
            api_route="/api/v1/inventory/items",
            service_module="app.inventory_ledger",
            db_or_store="in-memory ledger (PostgreSQL ACID pending)",
            permission="staff:inventory:write",
            test_evidence=["tests/test_inventory_ledger_pr1_6.py"],
            integration="Daily Ops brief binding",
            gap_notes="Requires PostgreSQL row-level locking for multi-terminal concurrency.",
        ),
        WorkflowMapping(
            workflow_id="WF-06",
            name="Lots, Expiration, Quarantine & Recall Block",
            domain="Inventory & Food Safety",
            status=DiscoveryStatus.VERIFIED,
            ui_screen="/ui/food-safety",
            api_route="/api/v1/food-safety/lots",
            service_module="app.food_safety",
            db_or_store="in-memory lot store",
            permission="staff:inventory:safety",
            test_evidence=["tests/test_food_safety_pr1_7.py"],
            integration="none",
            gap_notes="Quarantined and recalled lots are blocked from allocation.",
        ),
        WorkflowMapping(
            workflow_id="WF-07",
            name="Donations & Purchasing Receiving",
            domain="Inventory & Food Safety",
            status=DiscoveryStatus.VERIFIED,
            ui_screen="/ui/donations",
            api_route="/api/v1/donations",
            service_module="app.donations_purchasing",
            db_or_store="in-memory receiving store",
            permission="staff:donations:receive",
            test_evidence=["tests/test_donations_purchasing_pr1_8.py"],
            integration="none",
            gap_notes="One-time stock posting and rejected-stock exclusion verified in unit/API tests.",
        ),
        WorkflowMapping(
            workflow_id="WF-08",
            name="Distribution Sessions & Fulfillment",
            domain="Distribution & Fulfillment",
            status=DiscoveryStatus.PARTIAL,
            ui_screen="/ui/distributions",
            api_route="/api/v1/distributions/sessions",
            service_module="app.distribution_fulfillment",
            db_or_store="in-memory distribution store",
            permission="staff:distribution:manage",
            test_evidence=["tests/test_distribution_fulfillment_pr1_9.py"],
            integration="none",
            gap_notes="Awaits Big Bear confirmation of appointment vs walk-in rules (DQ-003).",
        ),
        WorkflowMapping(
            workflow_id="WF-09",
            name="Volunteer Shifts & Access",
            domain="Operations & Community",
            status=DiscoveryStatus.VERIFIED,
            ui_screen="/ui/volunteers",
            api_route="/api/v1/volunteers",
            service_module="app.volunteers",
            db_or_store="in-memory volunteer store",
            permission="staff:volunteers:manage",
            test_evidence=["tests/test_volunteers_pr1_10.py"],
            integration="none",
            gap_notes="Shift scheduling and scoped volunteer permissions verified.",
        ),
        WorkflowMapping(
            workflow_id="WF-10",
            name="Partner Referrals & Handoffs",
            domain="Operations & Community",
            status=DiscoveryStatus.VERIFIED,
            ui_screen="/ui/referrals",
            api_route="/api/v1/referrals",
            service_module="app.referrals",
            db_or_store="in-memory referral store",
            permission="staff:referrals:manage",
            test_evidence=["tests/test_referrals_pr1_11.py"],
            integration="none",
            gap_notes="Partner directory and consent-gated referral handoffs verified.",
        ),
        WorkflowMapping(
            workflow_id="WF-11",
            name="Consent-Gated Communications & Opt-Out",
            domain="Communications & AI",
            status=DiscoveryStatus.PARTIAL,
            ui_screen="/ui/communications",
            api_route="/api/v1/communications",
            service_module="app.communications",
            db_or_store="in-memory communications store",
            permission="staff:comms:send",
            test_evidence=["tests/test_communications_consent_pr1_12.py"],
            integration="SMS/email provider adapter pending approval",
            gap_notes="External SMS/email transport awaits approved provider & credentials (DQ-004).",
        ),
        WorkflowMapping(
            workflow_id="WF-12",
            name="Advisory AI Assistant with Safe Fallback",
            domain="Communications & AI",
            status=DiscoveryStatus.VERIFIED,
            ui_screen="/ui/ai-assistant",
            api_route="/api/v1/ai/assist",
            service_module="app.ai_assistant",
            db_or_store="stateless advisory service",
            permission="staff:ai:use",
            test_evidence=["tests/test_ai_assistant_pr1_13.py"],
            integration="Advisory-only; core workflows operate with AI disabled",
            gap_notes="Cannot autonomously determine eligibility, deny service, or mutate stock.",
        ),
        WorkflowMapping(
            workflow_id="WF-13",
            name="Director Dashboard & Reconciled Reports",
            domain="Reporting & Management",
            status=DiscoveryStatus.VERIFIED,
            ui_screen="/ui/director",
            api_route="/api/v1/director/reports",
            service_module="app.director_reports",
            db_or_store="in-memory reporting aggregator",
            permission="director:reports:read",
            test_evidence=["tests/test_director_reports_pr1_14.py"],
            integration="none",
            gap_notes="Grant/board reporting formats await Big Bear director confirmation (DQ-005).",
        ),
        WorkflowMapping(
            workflow_id="WF-14",
            name="Daily Operations Brief & Exception Queue",
            domain="Reporting & Management",
            status=DiscoveryStatus.VERIFIED,
            ui_screen="/ui/daily-ops",
            api_route="/api/v1/daily-ops/brief",
            service_module="app.daily_ops.daily_ops_service",
            db_or_store="bound to inventory ledger",
            permission="staff:ops:read",
            test_evidence=["tests/test_daily_ops_pr1_15.py"],
            integration="Inventory ledger binding",
            gap_notes="Operational brief reconciles against bound inventory ledger.",
        ),
        WorkflowMapping(
            workflow_id="WF-15",
            name="UX, Accessibility & Low-Connectivity Resilience",
            domain="Field Readiness",
            status=DiscoveryStatus.VERIFIED,
            ui_screen="/ui/low-connectivity",
            api_route="/api/v1/connectivity/drafts",
            service_module="app.ux_accessibility / app.low_connectivity",
            db_or_store="in-memory draft & idempotency store",
            permission="staff:ops:write",
            test_evidence=[
                "tests/test_ux_accessibility_pr1_16.py",
                "tests/test_low_connectivity_pr1_17.py",
            ],
            integration="none",
            gap_notes="Browser E2E accessibility audit on live deployment pending.",
        ),
        WorkflowMapping(
            workflow_id="WF-16",
            name="Multi-Location Inventory & Transfers",
            domain="Field Readiness",
            status=DiscoveryStatus.VERIFIED,
            ui_screen="/ui/multi-location",
            api_route="/api/v1/locations",
            service_module="app.multi_location",
            db_or_store="in-memory multi-location store",
            permission="staff:locations:manage",
            test_evidence=["tests/test_multi_location_pr1_18.py"],
            integration="none",
            gap_notes="Supports Big Bear main pantry and satellite distribution points.",
        ),
        WorkflowMapping(
            workflow_id="WF-17",
            name="Production Readiness: Env, Security, Backup, Monitoring, Migration & Go-Live",
            domain="Production Operations",
            status=DiscoveryStatus.PARTIAL,
            ui_screen="/ui/go-live",
            api_route="/api/v1/go-live/status",
            service_module="app.go_live / app.backup_dr / app.monitoring / app.security_privacy",
            db_or_store="in-memory governance registries",
            permission="admin:ops:manage",
            test_evidence=[
                "tests/test_environment_install_pr1_19.py",
                "tests/test_security_privacy_pr1_20.py",
                "tests/test_backup_dr_pr1_21.py",
                "tests/test_monitoring.py",
                "tests/test_migration_onboarding_pr1_23.py",
                "tests/test_go_live_gates_pr1_24.py",
            ],
            integration="Hosting provider & live PostgreSQL pending approval",
            gap_notes="Awaits approved hosting target and written Big Bear go-live sign-off.",
        ),
    ]


def _default_questions() -> list[PantryDecisionQuestion]:
    return [
        PantryDecisionQuestion(
            question_id="DQ-001",
            topic="Household Intake Fields & Privacy Minimization",
            question="Which household/person fields are legally or operationally required by Big Bear pantry leadership, and which must remain optional or omitted?",
            owner="Big Bear Pantry Director",
            status=QuestionStatus.OPEN,
            blocking_workflows=["WF-03"],
        ),
        PantryDecisionQuestion(
            question_id="DQ-002",
            topic="Eligibility & Case Assessment Criteria",
            question="What local eligibility criteria, service frequency limits, and exception-override approvals apply to Big Bear households?",
            owner="Big Bear Pantry Operations Lead",
            status=QuestionStatus.OPEN,
            blocking_workflows=["WF-04"],
        ),
        PantryDecisionQuestion(
            question_id="DQ-003",
            topic="Distribution Mode (Appointments vs. Walk-Ins)",
            question="Which Big Bear distribution days operate by appointment, walk-in queue, drive-through, or home delivery, and what are the per-session capacity caps?",
            owner="Big Bear Pantry Operations Lead",
            status=QuestionStatus.OPEN,
            blocking_workflows=["WF-08"],
        ),
        PantryDecisionQuestion(
            question_id="DQ-004",
            topic="Approved Communications Channel & Retention Policy",
            question="Which SMS/email provider (if any) is approved for beneficiary notifications, and what is the required data retention/deletion schedule?",
            owner="Big Bear Pantry Director & Project Owner",
            status=QuestionStatus.OPEN,
            blocking_workflows=["WF-11", "WF-17"],
        ),
        PantryDecisionQuestion(
            question_id="DQ-005",
            topic="Grant & Board Reporting Definitions",
            question="Which exact monthly/quarterly metrics and export formats are required by Big Bear's food bank partners, grantors, and board?",
            owner="Big Bear Pantry Director",
            status=QuestionStatus.OPEN,
            blocking_workflows=["WF-13"],
        ),
    ]


class WorkflowDiscoveryService:
    """In-memory registry for PR 00 current-state inventory and Big Bear discovery."""

    def __init__(self) -> None:
        self._workflows: dict[str, WorkflowMapping] = {
            wf.workflow_id: wf for wf in _default_workflows()
        }
        self._questions: dict[str, PantryDecisionQuestion] = {
            q.question_id: q for q in _default_questions()
        }

    def list_workflows(
        self,
        *,
        status: Optional[DiscoveryStatus] = None,
        domain: Optional[str] = None,
        q: Optional[str] = None,
    ) -> list[WorkflowMapping]:
        items = list(self._workflows.values())
        if status is not None:
            items = [item for item in items if item.status == status]
        if domain:
            dom_lower = domain.strip().lower()
            items = [item for item in items if dom_lower in item.domain.lower()]
        if q:
            needle = q.strip().lower()
            items = [
                item
                for item in items
                if needle in item.name.lower()
                or needle in item.workflow_id.lower()
                or needle in item.gap_notes.lower()
            ]
        return items

    def get_workflow(self, workflow_id: str) -> Optional[WorkflowMapping]:
        return self._workflows.get(workflow_id)

    def update_workflow_status(
        self, workflow_id: str, update: WorkflowStatusUpdate
    ) -> WorkflowMapping:
        existing = self._workflows.get(workflow_id)
        if existing is None:
            raise KeyError(f"Workflow '{workflow_id}' not found.")

        merged_evidence = (
            update.test_evidence if update.test_evidence else list(existing.test_evidence)
        )
        if update.status == DiscoveryStatus.VERIFIED:
            _validate_evidence(merged_evidence)

        updated = existing.model_copy(
            update={
                "status": update.status,
                "test_evidence": merged_evidence,
                "gap_notes": (
                    update.gap_notes if update.gap_notes is not None else existing.gap_notes
                ),
            }
        )
        self._workflows[workflow_id] = updated
        return updated

    def list_questions(
        self,
        *,
        status: Optional[QuestionStatus] = None,
        owner: Optional[str] = None,
    ) -> list[PantryDecisionQuestion]:
        items = list(self._questions.values())
        if status is not None:
            items = [item for item in items if item.status == status]
        if owner:
            owner_lower = owner.strip().lower()
            items = [item for item in items if owner_lower in item.owner.lower()]
        return items

    def add_question(self, payload: QuestionCreate) -> PantryDecisionQuestion:
        if payload.question_id in self._questions:
            raise ValueError(f"Question '{payload.question_id}' already exists.")
        question = PantryDecisionQuestion(
            question_id=payload.question_id,
            topic=payload.topic,
            question=payload.question,
            owner=payload.owner,
            status=QuestionStatus.OPEN,
            blocking_workflows=payload.blocking_workflows,
        )
        self._questions[question.question_id] = question
        return question

    def answer_question(
        self, question_id: str, update: QuestionAnswerUpdate
    ) -> PantryDecisionQuestion:
        existing = self._questions.get(question_id)
        if existing is None:
            raise KeyError(f"Question '{question_id}' not found.")

        if update.status == QuestionStatus.APPROVED and not (
            update.approved_by and update.approved_by.strip()
        ):
            raise ValueError(
                "Cannot mark a pantry-dependent decision 'approved' without an explicit 'approved_by' approver."
            )

        approved_at = (
            datetime.now(timezone.utc).isoformat()
            if update.status == QuestionStatus.APPROVED
            else existing.approved_at
        )
        updated = existing.model_copy(
            update={
                "status": update.status,
                "answer": update.answer.strip(),
                "approved_by": (
                    update.approved_by.strip()
                    if update.approved_by and update.approved_by.strip()
                    else existing.approved_by
                ),
                "approved_at": approved_at,
            }
        )
        self._questions[question_id] = updated
        return updated

    def summary(self) -> DiscoverySummary:
        counts = {s.value: 0 for s in DiscoveryStatus}
        for wf in self._workflows.values():
            counts[wf.status.value] += 1

        open_q = sum(1 for q in self._questions.values() if q.status == QuestionStatus.OPEN)
        answered_q = sum(
            1 for q in self._questions.values() if q.status == QuestionStatus.ANSWERED
        )
        approved_q = sum(
            1 for q in self._questions.values() if q.status == QuestionStatus.APPROVED
        )

        return DiscoverySummary(
            total_workflows=len(self._workflows),
            by_status=counts,
            total_questions=len(self._questions),
            open_questions=open_q,
            answered_questions=answered_q,
            approved_questions=approved_q,
            pantry_decisions_invented=False,
        )


def _collect_route_paths(routes: list[Any], prefix: str = "") -> list[str]:
    """Recursively collect route paths from flat routes and FastAPI _IncludedRouter wrappers."""
    paths: list[str] = []
    for route in routes:
        path = getattr(route, "path", None)
        if isinstance(path, str):
            paths.append(f"{prefix}{path}")
            continue
        original_router = getattr(route, "original_router", None)
        if original_router is not None:
            include_ctx = getattr(route, "include_context", None)
            inc_prefix = getattr(include_ctx, "prefix", "") if include_ctx is not None else ""
            sub_prefix = f"{prefix}{inc_prefix}"
            sub_routes = getattr(original_router, "routes", [])
            paths.extend(_collect_route_paths(sub_routes, prefix=sub_prefix))
    return paths


def build_live_inventory(app: FastAPI) -> LiveInventorySnapshot:
    """Inspect mounted FastAPI routes to report real current-state inventory."""
    api_routes: list[str] = []
    ui_routes: list[str] = []
    seen: set[str] = set()

    for path in _collect_route_paths(list(app.routes)):
        if path in seen:
            continue
        seen.add(path)
        if path.startswith("/api/"):
            api_routes.append(path)
        elif path == "/" or path.startswith("/ui"):
            ui_routes.append(path)

    api_routes.sort()
    ui_routes.sort()
    return LiveInventorySnapshot(
        app_title=app.title,
        app_version=app.version,
        total_routes=len(seen),
        api_route_count=len(api_routes),
        ui_route_count=len(ui_routes),
        api_routes=api_routes,
        ui_routes=ui_routes,
    )


workflow_discovery_service = WorkflowDiscoveryService()
