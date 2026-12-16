"""Phase 0 — Baseline, Big Bear workflow discovery, and CI/test architecture (PR 1.26).

Provides:
- Workflow-to-implementation mapping (UI, API, service, storage, permission, test, integration).
- Pantry leadership discovery question tracker (unresolved by default; never invents decisions).
- Test architecture layer catalog and deterministic fictional pantry seed data (zero real PII).
- Phase 0 baseline summary integrating CI & security gate status.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from app.ci_security import evaluate_security_checks


class CapabilityState(StrEnum):
    VERIFIED = "verified"
    PARTIAL = "partial"
    BROKEN = "broken"
    MISSING = "missing"
    NOT_APPLICABLE = "not_applicable"


class DiscoveryStatus(StrEnum):
    UNRESOLVED = "unresolved"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    NOT_APPLICABLE = "not_applicable"


class TestLayer(StrEnum):
    UNIT = "unit"
    SERVICE = "service"
    API_INTEGRATION = "api_integration"
    DB_PERSISTENCE = "db_persistence"
    BROWSER_E2E = "browser_e2e"
    SECURITY = "security"


class WorkflowMapping(BaseModel):
    workflow_id: str
    name: str
    domain: str
    ui_route: str
    api_route: str
    service_module: str
    storage_layer: str
    permission_role: str
    test_file: str
    integration: str
    status: CapabilityState
    evidence_note: str


class DiscoveryQuestion(BaseModel):
    question_id: str
    domain: str
    question: str
    owner: str
    status: DiscoveryStatus = DiscoveryStatus.UNRESOLVED
    answer: str | None = None
    answered_by: str | None = None
    approved_by: str | None = None
    approved_at: str | None = None
    updated_at: str | None = None


class DiscoveryAnswerRequest(BaseModel):
    answer: str = Field(..., min_length=3, max_length=2000)
    answered_by: str = Field(..., min_length=2, max_length=120)


class DiscoveryApprovalRequest(BaseModel):
    approved_by: str = Field(..., min_length=2, max_length=120)


class TestLayerSpec(BaseModel):
    layer: TestLayer
    command: str
    ci_job: str
    purpose: str
    deterministic_fixtures: bool = True


class FictionalHouseholdFixture(BaseModel):
    household_code: str
    display_label: str
    household_size: int
    preferred_language: str
    dietary_notes: str
    is_fictional: bool = True


class FictionalInventoryFixture(BaseModel):
    sku: str
    item_name: str
    category: str
    unit: str
    on_hand: int
    reserved: int
    available: int


class FictionalSeedBundle(BaseModel):
    seed: int
    is_fictional: bool = True
    pii_notice: str = "FABRICATED_TEST_DATA_ONLY — No real Big Bear beneficiary data."
    households: list[FictionalHouseholdFixture]
    inventory: list[FictionalInventoryFixture]


class Phase0BaselineSummary(BaseModel):
    pr: str = "PR 1.26"
    phase: str = "Phase 0 — Baseline, discovery, and CI"
    total_workflows: int
    verified_workflows: int
    partial_workflows: int
    missing_workflows: int
    total_discovery_questions: int
    unresolved_questions: int
    approved_questions: int
    ci_security_gate_pass: bool
    test_layers_defined: int
    checked_at: str


def _default_workflows() -> list[WorkflowMapping]:
    return [
        WorkflowMapping(
            workflow_id="wf-ci-security",
            name="CI Pipeline & Security Gate",
            domain="platform",
            ui_route="/ui/security",
            api_route="/api/v1/security/status",
            service_module="app.ci_security",
            storage_layer="stateless",
            permission_role="operator",
            test_file="tests/test_pr1_1_ci_security.py",
            integration="GitHub Actions (ruff + bandit + pytest)",
            status=CapabilityState.VERIFIED,
            evidence_note="Bandit B310 remediated; security headers middleware and CI workflow verified.",
        ),
        WorkflowMapping(
            workflow_id="wf-household-intake",
            name="Household Identity & Intake",
            domain="intake",
            ui_route="/",
            api_route="/api/v1/households",
            service_module="app.routes",
            storage_layer="in_memory_store",
            permission_role="staff",
            test_file="tests/test_household_intake_pr1_4.py",
            integration="none",
            status=CapabilityState.VERIFIED,
            evidence_note="Privacy-minimized intake, duplicate warning, and rate limiting tested.",
        ),
        WorkflowMapping(
            workflow_id="wf-case-lifecycle",
            name="Assessment, Assignment & Case Lifecycle",
            domain="case_management",
            ui_route="/ui/cases",
            api_route="/api/v1/cases",
            service_module="app.case_lifecycle",
            storage_layer="in_memory_store",
            permission_role="case_manager",
            test_file="tests/test_case_lifecycle.py",
            integration="none",
            status=CapabilityState.VERIFIED,
            evidence_note="Server-validated state transitions and actor audit history verified.",
        ),
        WorkflowMapping(
            workflow_id="wf-inventory-ledger",
            name="Inventory Ledger & Transactions",
            domain="inventory",
            ui_route="/ui/inventory",
            api_route="/api/v1/inventory",
            service_module="app.inventory_ledger",
            storage_layer="in_memory_ledger",
            permission_role="inventory_clerk",
            test_file="tests/test_inventory_ledger_pr1_6.py",
            integration="none",
            status=CapabilityState.VERIFIED,
            evidence_note="Canonical on-hand/reserved/available quantities with idempotency tested.",
        ),
        WorkflowMapping(
            workflow_id="wf-food-safety",
            name="Lots, Expiration, Quarantine & Recalls",
            domain="food_safety",
            ui_route="/ui/food-safety",
            api_route="/api/v1/food-safety",
            service_module="app.food_safety",
            storage_layer="in_memory_store",
            permission_role="food_safety_lead",
            test_file="tests/test_food_safety_pr1_7.py",
            integration="none",
            status=CapabilityState.VERIFIED,
            evidence_note="FEFO suggestions and blocked allocation of held/recalled stock verified.",
        ),
        WorkflowMapping(
            workflow_id="wf-donations-purchasing",
            name="Donations Receiving & Purchasing",
            domain="donations",
            ui_route="/ui/donations",
            api_route="/api/v1/donations",
            service_module="app.donations_purchasing",
            storage_layer="in_memory_store",
            permission_role="receiving_staff",
            test_file="tests/test_donations_purchasing_pr1_8.py",
            integration="none",
            status=CapabilityState.VERIFIED,
            evidence_note="One-time posting, partial acceptance, and rejected stock isolation tested.",
        ),
        WorkflowMapping(
            workflow_id="wf-distribution",
            name="Distribution Sessions & Fulfillment",
            domain="distribution",
            ui_route="/ui/distribution",
            api_route="/api/v1/distribution",
            service_module="app.distribution",
            storage_layer="in_memory_store",
            permission_role="distribution_staff",
            test_file="tests/test_distribution_fulfillment_pr1_9.py",
            integration="none",
            status=CapabilityState.VERIFIED,
            evidence_note="Session capacity, package allocation, and idempotent fulfillment verified.",
        ),
        WorkflowMapping(
            workflow_id="wf-volunteers",
            name="Volunteer Scheduling & Attendance",
            domain="people",
            ui_route="/ui/volunteers",
            api_route="/api/v1/volunteers",
            service_module="app.volunteers",
            storage_layer="in_memory_store",
            permission_role="volunteer_coordinator",
            test_file="tests/test_volunteers_pr1_10.py",
            integration="none",
            status=CapabilityState.VERIFIED,
            evidence_note="Shift lifecycle, capacity, and duplicate assignment prevention verified.",
        ),
        WorkflowMapping(
            workflow_id="wf-referrals",
            name="Partner Directory & Referral Tracking",
            domain="partners",
            ui_route="/ui/referrals",
            api_route="/api/v1/referrals",
            service_module="app.referrals",
            storage_layer="in_memory_store",
            permission_role="case_manager",
            test_file="tests/test_referrals_pr1_11.py",
            integration="none",
            status=CapabilityState.VERIFIED,
            evidence_note="Distinguishes referral sent from confirmed service received.",
        ),
        WorkflowMapping(
            workflow_id="wf-ai-assistant",
            name="Advisory AI Assistant",
            domain="ai",
            ui_route="/ui/ai-assistant",
            api_route="/api/v1/ai-assistant",
            service_module="app.ai_assistant",
            storage_layer="in_memory_store",
            permission_role="staff",
            test_file="tests/test_ai_assistant_pr1_13.py",
            integration="Gemini HTTPS (advisory only + deterministic fallback)",
            status=CapabilityState.VERIFIED,
            evidence_note="Strictly advisory; cannot determine eligibility or mutate stock.",
        ),
        WorkflowMapping(
            workflow_id="wf-backup-dr",
            name="Backup, Restore & Disaster Recovery",
            domain="operations",
            ui_route="/ui/backup-dr",
            api_route="/api/v1/backup-dr",
            service_module="app.backup_dr",
            storage_layer="snapshot_store",
            permission_role="admin",
            test_file="tests/test_backup_dr_pr1_21.py",
            integration="none",
            status=CapabilityState.VERIFIED,
            evidence_note="Isolated restore drills and checksum verification tested.",
        ),
        WorkflowMapping(
            workflow_id="wf-postgres-rls",
            name="PostgreSQL RLS & Concurrency Verification",
            domain="database",
            ui_route="/ui/phase0-discovery",
            api_route="/api/v1/phase0/test-layers",
            service_module="app.phase0_discovery",
            storage_layer="postgresql_target",
            permission_role="admin",
            test_file="tests/test_phase0_discovery_pr1_26.py",
            integration="PostgreSQL (staging/CI)",
            status=CapabilityState.PARTIAL,
            evidence_note="In-memory concurrency tested; live PostgreSQL RLS job pending staging DB.",
        ),
    ]


def _default_discovery_questions() -> list[DiscoveryQuestion]:
    return [
        DiscoveryQuestion(
            question_id="dq-01",
            domain="distribution",
            question="Does Big Bear operate appointment-only, walk-in, or hybrid distribution sessions?",
            owner="Big Bear Pantry Director",
        ),
        DiscoveryQuestion(
            question_id="dq-02",
            domain="intake",
            question="Which household/person fields are required vs prohibited under Big Bear privacy policy?",
            owner="Big Bear Pantry Director",
        ),
        DiscoveryQuestion(
            question_id="dq-03",
            domain="delivery",
            question="Are home delivery and food rescue pickup workflows required for initial launch?",
            owner="Big Bear Operations Lead",
        ),
        DiscoveryQuestion(
            question_id="dq-04",
            domain="purchasing",
            question="Does the pantry need supplier purchase orders and restocking workflows in Phase 2?",
            owner="Big Bear Inventory Coordinator",
        ),
        DiscoveryQuestion(
            question_id="dq-05",
            domain="privacy",
            question="What are the approved data retention, deletion, and export timelines for household records?",
            owner="Big Bear Pantry Director",
        ),
    ]


def _default_test_layers() -> list[TestLayerSpec]:
    return [
        TestLayerSpec(
            layer=TestLayer.UNIT,
            command="pytest -q tests/test_phase0_discovery_pr1_26.py tests/test_pr1_1_ci_security.py",
            ci_job="test-and-security",
            purpose="Fast deterministic unit tests for domain rules, validators, and state machines.",
        ),
        TestLayerSpec(
            layer=TestLayer.SERVICE,
            command="pytest -q tests/test_inventory_ledger_pr1_6.py tests/test_case_lifecycle.py",
            ci_job="test-and-security",
            purpose="Service-level invariants, idempotency, and ledger reconciliation.",
        ),
        TestLayerSpec(
            layer=TestLayer.API_INTEGRATION,
            command="pytest -q",
            ci_job="test-and-security",
            purpose="Full FastAPI TestClient route, permission, and UI HTML contract verification.",
        ),
        TestLayerSpec(
            layer=TestLayer.DB_PERSISTENCE,
            command="pytest -q -m db",
            ci_job="postgres-integration",
            purpose="PostgreSQL migration, locking, and Row-Level Security (RLS) verification.",
        ),
        TestLayerSpec(
            layer=TestLayer.BROWSER_E2E,
            command="playwright test",
            ci_job="browser-e2e",
            purpose="End-to-end browser workflow verification against fabricated pantry seed data.",
        ),
        TestLayerSpec(
            layer=TestLayer.SECURITY,
            command="ruff check app tests && bandit -r app -ll",
            ci_job="test-and-security",
            purpose="Static analysis, Bandit security gate (B310), and dependency hygiene.",
        ),
    ]


class Phase0DiscoveryService:
    """In-memory service managing Phase 0 baseline inventory, discovery Q&A, and test architecture."""

    def __init__(self) -> None:
        self._workflows: dict[str, WorkflowMapping] = {
            w.workflow_id: w for w in _default_workflows()
        }
        self._questions: dict[str, DiscoveryQuestion] = {
            q.question_id: q for q in _default_discovery_questions()
        }
        self._test_layers: list[TestLayerSpec] = _default_test_layers()

    def list_workflows(
        self,
        status: CapabilityState | None = None,
        q: str | None = None,
    ) -> list[WorkflowMapping]:
        items = list(self._workflows.values())
        if status is not None:
            items = [w for w in items if w.status == status]
        if q:
            needle = q.strip().lower()
            items = [
                w
                for w in items
                if needle in w.name.lower()
                or needle in w.domain.lower()
                or needle in w.workflow_id.lower()
            ]
        return items

    def get_workflow(self, workflow_id: str) -> WorkflowMapping | None:
        return self._workflows.get(workflow_id)

    def list_questions(
        self,
        status: DiscoveryStatus | None = None,
        domain: str | None = None,
    ) -> list[DiscoveryQuestion]:
        items = list(self._questions.values())
        if status is not None:
            items = [q for q in items if q.status == status]
        if domain:
            needle = domain.strip().lower()
            items = [q for q in items if q.domain.lower() == needle]
        return items

    def record_answer(
        self, question_id: str, payload: DiscoveryAnswerRequest
    ) -> DiscoveryQuestion:
        item = self._questions.get(question_id)
        if item is None:
            raise KeyError(f"Discovery question '{question_id}' not found.")
        updated = item.model_copy(
            update={
                "answer": payload.answer.strip(),
                "answered_by": payload.answered_by.strip(),
                "status": DiscoveryStatus.PENDING_APPROVAL,
                "updated_at": datetime.now(UTC).isoformat(),
            }
        )
        self._questions[question_id] = updated
        return updated

    def approve_question(
        self, question_id: str, payload: DiscoveryApprovalRequest
    ) -> DiscoveryQuestion:
        item = self._questions.get(question_id)
        if item is None:
            raise KeyError(f"Discovery question '{question_id}' not found.")
        if not item.answer:
            raise ValueError(
                f"Cannot approve '{question_id}' before a pantry leadership answer is recorded."
            )
        now = datetime.now(UTC).isoformat()
        updated = item.model_copy(
            update={
                "status": DiscoveryStatus.APPROVED,
                "approved_by": payload.approved_by.strip(),
                "approved_at": now,
                "updated_at": now,
            }
        )
        self._questions[question_id] = updated
        return updated

    def list_test_layers(self) -> list[TestLayerSpec]:
        return list(self._test_layers)

    def generate_fictional_seed(self, seed: int = 42) -> FictionalSeedBundle:
        """Return deterministic, strictly fabricated Big Bear pantry fixtures (zero real PII)."""
        offset = abs(seed) % 100
        households = [
            FictionalHouseholdFixture(
                household_code=f"BB-SYN-{100 + offset}",
                display_label="Pinecrest Fictional Family A",
                household_size=4,
                preferred_language="en",
                dietary_notes="No peanuts (synthetic fixture)",
            ),
            FictionalHouseholdFixture(
                household_code=f"BB-SYN-{101 + offset}",
                display_label="Summit Fictional Household B",
                household_size=2,
                preferred_language="es",
                dietary_notes="Low sodium preferred (synthetic fixture)",
            ),
            FictionalHouseholdFixture(
                household_code=f"BB-SYN-{102 + offset}",
                display_label="Lakeview Fictional Senior C",
                household_size=1,
                preferred_language="en",
                dietary_notes="Easy-open cans (synthetic fixture)",
            ),
        ]
        inventory = [
            FictionalInventoryFixture(
                sku="BB-CAN-BEANS-15OZ",
                item_name="Black Beans (15oz Can)",
                category="canned_protein",
                unit="can",
                on_hand=120 + offset,
                reserved=12,
                available=108 + offset,
            ),
            FictionalInventoryFixture(
                sku="BB-GRAIN-RICE-2LB",
                item_name="Long Grain Rice (2lb Bag)",
                category="dry_goods",
                unit="bag",
                on_hand=80 + offset,
                reserved=10,
                available=70 + offset,
            ),
            FictionalInventoryFixture(
                sku="BB-PROD-APPLES-3LB",
                item_name="Fresh Mountain Apples (3lb Bag)",
                category="produce",
                unit="bag",
                on_hand=45,
                reserved=5,
                available=40,
            ),
        ]
        return FictionalSeedBundle(
            seed=seed,
            households=households,
            inventory=inventory,
        )

    def baseline_summary(self) -> Phase0BaselineSummary:
        workflows = list(self._workflows.values())
        questions = list(self._questions.values())
        sec_checks = evaluate_security_checks()
        ci_pass = all(c.status == "pass" for c in sec_checks)
        return Phase0BaselineSummary(
            total_workflows=len(workflows),
            verified_workflows=sum(
                1 for w in workflows if w.status == CapabilityState.VERIFIED
            ),
            partial_workflows=sum(
                1 for w in workflows if w.status == CapabilityState.PARTIAL
            ),
            missing_workflows=sum(
                1 for w in workflows if w.status == CapabilityState.MISSING
            ),
            total_discovery_questions=len(questions),
            unresolved_questions=sum(
                1 for q in questions if q.status == DiscoveryStatus.UNRESOLVED
            ),
            approved_questions=sum(
                1 for q in questions if q.status == DiscoveryStatus.APPROVED
            ),
            ci_security_gate_pass=ci_pass,
            test_layers_defined=len(self._test_layers),
            checked_at=datetime.now(UTC).isoformat(),
        )


phase0_discovery_service = Phase0DiscoveryService()
