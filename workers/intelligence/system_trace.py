"""P0-04: End-to-end system trace and architecture ownership map.

Provides a machine-verifiable canonical model of the ENVIOR pipeline from
user input to memory update, including module ownership, input/output
contracts, state transitions, failure behavior, duplicate state-store
audits, local SQLite vs production RDS/SQS ownership, API/event contracts,
and flagged disconnected UI / simulated features.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CANONICAL_STAGE_ORDER: tuple[str, ...] = (
    "user_input",
    "project_state",
    "requirements",
    "discovery",
    "catalog_retrieval",
    "architecture",
    "composition",
    "build",
    "tests",
    "independent_verification",
    "preview",
    "delivery",
    "memory_update",
)


@dataclass(frozen=True)
class StageTransition:
    """Represents one stage transition in the end-to-end ENVIOR trace."""

    stage: str
    next_stage: str | None
    owner_module: str
    input_contract: str
    output_contract: str
    state_transition: str
    failure_behavior: str


@dataclass(frozen=True)
class StateStoreAudit:
    """Documents a state store and whether it is canonical or duplicate/parallel."""

    name: str
    location: str
    kind: str
    owner_module: str
    is_duplicate_or_parallel: bool
    notes: str


@dataclass(frozen=True)
class StorageOwnershipPolicy:
    """Clarifies local SQLite vs production RDS/SQS ownership and sync."""

    local_store: str
    production_store: str
    queue_transport: str
    in_process_bus: str
    synchronization_mode: str
    owner_modules: tuple[str, ...]


@dataclass(frozen=True)
class ApiEventContract:
    """Documents an API or event contract and its versioning strategy."""

    name: str
    transport: str
    version: str
    owner_module: str
    schema_summary: str


@dataclass(frozen=True)
class UiAuditFinding:
    """Flags disconnected UI controls or simulated features."""

    surface: str
    location: str
    category: str
    description: str


@dataclass(frozen=True)
class SystemTraceMap:
    """Complete P0-04 end-to-end system trace and architecture ownership map."""

    version: str
    transitions: tuple[StageTransition, ...]
    state_stores: tuple[StateStoreAudit, ...]
    storage_policy: StorageOwnershipPolicy
    api_event_contracts: tuple[ApiEventContract, ...]
    ui_audit_findings: tuple[UiAuditFinding, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the trace map to a JSON-compatible dictionary."""
        return {
            "version": self.version,
            "transitions": [t.__dict__ for t in self.transitions],
            "state_stores": [s.__dict__ for s in self.state_stores],
            "storage_policy": {
                **self.storage_policy.__dict__,
                "owner_modules": list(self.storage_policy.owner_modules),
            },
            "api_event_contracts": [c.__dict__ for c in self.api_event_contracts],
            "ui_audit_findings": [f.__dict__ for f in self.ui_audit_findings],
        }


def build_canonical_system_trace() -> SystemTraceMap:
    """Build the verified P0-04 end-to-end system trace for ENVIOR."""
    transitions = (
        StageTransition(
            stage="user_input",
            next_stage="project_state",
            owner_module="apps/control-plane/app/command_routes.py",
            input_contract="POST /api/v1/command or CLI prompt payload (prompt, workspace_id, actor)",
            output_contract="Validated CommandRequest / ProjectCreate payload",
            state_transition="NONE -> REQUEST_RECEIVED",
            failure_behavior="Return HTTP 400/422 with validation errors; no project record mutated.",
        ),
        StageTransition(
            stage="project_state",
            next_stage="requirements",
            owner_module="apps/control-plane/app/models.py",
            input_contract="Validated ProjectCreate / CommandRequest",
            output_contract="Persisted Project & Run rows in SQLAlchemy DB (apps/control-plane/app/db.py)",
            state_transition="REQUEST_RECEIVED -> PROJECT_INITIALIZED",
            failure_behavior="Rollback SQLAlchemy transaction; return HTTP 500/409 on constraint error.",
        ),
        StageTransition(
            stage="requirements",
            next_stage="discovery",
            owner_module="workers/foundry/intake.py",
            input_contract="Raw user prompt + project metadata",
            output_contract="Structured requirements spec (workers/foundry/spec_generator.py)",
            state_transition="PROJECT_INITIALIZED -> REQUIREMENTS_DEFINED",
            failure_behavior="Emit structured intake error and halt before architecture/discovery.",
        ),
        StageTransition(
            stage="discovery",
            next_stage="catalog_retrieval",
            owner_module="apps/control-plane/app/discovery_routes.py",
            input_contract="Structured requirements + domain problem signals",
            output_contract="Discovery evidence bundle & validated problem/opportunity records",
            state_transition="REQUIREMENTS_DEFINED -> DISCOVERY_COMPLETED",
            failure_behavior="Log discovery failure; degrade to explicit unverified-discovery flag.",
        ),
        StageTransition(
            stage="catalog_retrieval",
            next_stage="architecture",
            owner_module="workers/intelligence/capability_search.py",
            input_contract="Requirements capability queries + compatibility constraints",
            output_contract="Ranked L0-L5 capability candidates from capability catalog",
            state_transition="DISCOVERY_COMPLETED -> CAPABILITIES_RETRIEVED",
            failure_behavior="Return empty candidate set with gap_discovery trigger.",
        ),
        StageTransition(
            stage="architecture",
            next_stage="composition",
            owner_module="workers/foundry/planner_v2.py",
            input_contract="Requirements spec + retrieved capabilities + compatibility matrix",
            output_contract="ApplicationBlueprint & ArchitectureGraph (workers/foundry/architecture_graph.py)",
            state_transition="CAPABILITIES_RETRIEVED -> ARCHITECTURE_PLANNED",
            failure_behavior="Reject invalid dependency graph in planning_verification; return plan errors.",
        ),
        StageTransition(
            stage="composition",
            next_stage="build",
            owner_module="workers/foundry/reuse_first_assembly.py",
            input_contract="ApplicationBlueprint + verified capability modules",
            output_contract="Assembled backend/frontend workspace files & PR roadmap",
            state_transition="ARCHITECTURE_PLANNED -> WORKSPACE_COMPOSED",
            failure_behavior="Quarantine partial assembly; report missing capabilities via missing_capability_generator.",
        ),
        StageTransition(
            stage="build",
            next_stage="tests",
            owner_module="workers/foundry/project_aware_builder.py",
            input_contract="Composed workspace directory + build environment spec",
            output_contract="Built application artifacts & dependency lock/install result",
            state_transition="WORKSPACE_COMPOSED -> BUILD_SUCCEEDED",
            failure_behavior="Mark run BUILD_FAILED; trigger bounded_repair or fail fast on quota breach.",
        ),
        StageTransition(
            stage="tests",
            next_stage="independent_verification",
            owner_module="workers/testing/runner.py",
            input_contract="Built workspace + generated/unit/integration test suites",
            output_contract="Structured pytest/lint/integration test report",
            state_transition="BUILD_SUCCEEDED -> TESTS_PASSED",
            failure_behavior="Route failures to failure_diagnosis / autonomous_repair_loop up to retry cap.",
        ),
        StageTransition(
            stage="independent_verification",
            next_stage="preview",
            owner_module="workers/testing/independent_product_verifier.py",
            input_contract="Built workspace + test reports + security/policy gates",
            output_contract="14-gate independent verification verdict (PASS/FAIL + evidence)",
            state_transition="TESTS_PASSED -> VERIFIED",
            failure_behavior="Block promotion/delivery; persist gate failure evidence and mark VERIFICATION_FAILED.",
        ),
        StageTransition(
            stage="preview",
            next_stage="delivery",
            owner_module="apps/control-plane/app/lab_routes.py",
            input_contract="Verified workspace + environment profile",
            output_contract="Live preview handle/URL + health check status",
            state_transition="VERIFIED -> PREVIEW_READY",
            failure_behavior="Tear down unhealthy preview container/process and report PREVIEW_FAILED.",
        ),
        StageTransition(
            stage="delivery",
            next_stage="memory_update",
            owner_module="workers/foundry/product_packaging.py",
            input_contract="Verified workspace + product_completion_report",
            output_contract="Packaged deliverable bundle & promotion record (workers/foundry/promotion.py)",
            state_transition="PREVIEW_READY -> DELIVERED",
            failure_behavior="Abort promotion; retain last verified artifact without mutating release tag.",
        ),
        StageTransition(
            stage="memory_update",
            next_stage=None,
            owner_module="workers/intelligence/durable_memory.py",
            input_contract="Delivery outcome, reuse telemetry, and verification evidence",
            output_contract="Updated engineering memory & learning_loop records",
            state_transition="DELIVERED -> MEMORY_UPDATED",
            failure_behavior="Log non-fatal memory persistence error to audit log; do not revoke delivery.",
        ),
    )

    state_stores = (
        StateStoreAudit(
            name="Control Plane Primary DB",
            location="apps/control-plane/app/db.py (DATABASE_URL)",
            kind="postgresql_or_sqlite",
            owner_module="apps/control-plane/app/db.py",
            is_duplicate_or_parallel=False,
            notes="Canonical relational store for projects, runs, jobs, and capabilities.",
        ),
        StateStoreAudit(
            name="Root SQLite envior_app.db",
            location="envior_app.db",
            kind="sqlite",
            owner_module="apps/control-plane/app/db.py",
            is_duplicate_or_parallel=True,
            notes="Parallel local SQLite file at repo root duplicating apps/control-plane/envior_app.db.",
        ),
        StateStoreAudit(
            name="Control Plane SQLite envior_app.db",
            location="apps/control-plane/envior_app.db",
            kind="sqlite",
            owner_module="apps/control-plane/app/db.py",
            is_duplicate_or_parallel=True,
            notes="Local SQLite file inside apps/control-plane/; diverges from root envior_app.db and local.db.",
        ),
        StateStoreAudit(
            name="Legacy local.db",
            location="local.db",
            kind="sqlite",
            owner_module="app/db.py",
            is_duplicate_or_parallel=True,
            notes="Parallel SQLite store used by root app/ prototype outside apps/control-plane/.",
        ),
        StateStoreAudit(
            name="MDS / Discovery SQLite Stores",
            location="data/mds_state.db and data/audit_dscvrysrch.db",
            kind="sqlite",
            owner_module="apps/control-plane/app/discovery_routes.py",
            is_duplicate_or_parallel=True,
            notes="Separate Discovery/MDS SQLite databases not unified with Control Plane migrations.",
        ),
        StateStoreAudit(
            name="Catalog Memory JSON Files",
            location="catalog_memory.json and workspaces/*/catalog_memory.json",
            kind="json_file",
            owner_module="workers/intelligence/durable_memory.py",
            is_duplicate_or_parallel=True,
            notes="Parallel JSON state duplicated at repo root and inside individual workspaces.",
        ),
        StateStoreAudit(
            name="Autonomous Runner Inbox State",
            location="project-inbox/runner_status.json and project-inbox/builder_state/",
            kind="json_file",
            owner_module="scripts/envior_autonomous_runner.py",
            is_duplicate_or_parallel=True,
            notes="Undocumented file-based handoff between autonomous runner scripts and control plane.",
        ),
    )

    storage_policy = StorageOwnershipPolicy(
        local_store="SQLite (envior_app.db) when DATABASE_URL points to sqlite:///",
        production_store="Amazon RDS PostgreSQL via DATABASE_URL (postgresql+psycopg://...)",
        queue_transport="Amazon SQS polled by workers/jobs/sqs_worker.py with S3 result archival",
        in_process_bus="In-memory EventBus (apps/control-plane/app/events/bus.py) with idempotency & DLQ",
        synchronization_mode="None (isolated per environment); no bidirectional SQLite<->RDS sync",
        owner_modules=(
            "apps/control-plane/app/db.py",
            "apps/control-plane/app/events/bus.py",
            "workers/jobs/sqs_worker.py",
        ),
    )

    api_event_contracts = (
        ApiEventContract(
            name="Control Plane REST API",
            transport="HTTP/JSON",
            version="v1 (/api/v1)",
            owner_module="apps/control-plane/app/main.py",
            schema_summary="Pydantic v2 request/response schemas in apps/control-plane/app/schemas.py.",
        ),
        ApiEventContract(
            name="In-Process EventBus Contract",
            transport="in-memory pub/sub",
            version="unversioned-v0 (dataclass Event)",
            owner_module="apps/control-plane/app/events/bus.py",
            schema_summary="Event(topic, payload, event_id, idempotency_key, timestamp, attempts, status).",
        ),
        ApiEventContract(
            name="SQS Job Message Contract",
            transport="AWS SQS JSON body + S3 result.json",
            version="unversioned-v0 (job_type/target dict)",
            owner_module="workers/jobs/sqs_worker.py",
            schema_summary="JSON message with job_type (repo_analyze|security_gate|integration_test) and target.",
        ),
    )

    ui_audit_findings = (
        UiAuditFinding(
            surface="Control Plane / Dashboard Preview & Builder Controls",
            location="apps/control-plane/app/real_engine.py",
            category="simulated_fallback",
            description="Some builder/preview flows fall back to synthetic/local stubs when live AWS/sandbox credentials are absent.",
        ),
        UiAuditFinding(
            surface="Simulation Worker Modules",
            location="workers/simulation",
            category="simulated_feature",
            description="Simulation utilities exist alongside real execution paths and must be clearly gated from production verification.",
        ),
        UiAuditFinding(
            surface="Dashboard UI Routes",
            location="apps/dashboard",
            category="disconnected_ui_risk",
            description="Dashboard thin-client views must bind strictly to /api/v1 endpoints; unverified buttons/links are tracked by tests/test_ui_button_and_link_integrity.py.",
        ),
    )

    return SystemTraceMap(
        version="1.0.0",
        transitions=transitions,
        state_stores=state_stores,
        storage_policy=storage_policy,
        api_event_contracts=api_event_contracts,
        ui_audit_findings=ui_audit_findings,
    )


def validate_system_trace(trace: SystemTraceMap, repo_root: Path) -> list[str]:
    """Validate that the system trace satisfies all P0-04 acceptance criteria.

    Returns a list of validation error strings (empty list means valid).
    """
    errors: list[str] = []

    stages = tuple(t.stage for t in trace.transitions)
    if stages != CANONICAL_STAGE_ORDER:
        errors.append(
            f"Stage order mismatch: expected {CANONICAL_STAGE_ORDER}, got {stages}"
        )

    for idx, transition in enumerate(trace.transitions):
        expected_next = (
            CANONICAL_STAGE_ORDER[idx + 1]
            if idx + 1 < len(CANONICAL_STAGE_ORDER)
            else None
        )
        if transition.next_stage != expected_next:
            errors.append(
                f"Stage {transition.stage} next_stage={transition.next_stage!r}, expected {expected_next!r}"
            )
        owner_path = repo_root / transition.owner_module
        if not owner_path.exists():
            errors.append(
                f"Stage {transition.stage} owner_module does not exist: {transition.owner_module}"
            )
        for field_name in (
            "input_contract",
            "output_contract",
            "state_transition",
            "failure_behavior",
        ):
            if not getattr(transition, field_name).strip():
                errors.append(f"Stage {transition.stage} missing {field_name}")

    if not any(s.is_duplicate_or_parallel for s in trace.state_stores):
        errors.append("Expected at least one duplicate/parallel state store audit entry.")

    for owner in trace.storage_policy.owner_modules:
        if not (repo_root / owner).exists():
            errors.append(f"Storage policy owner module does not exist: {owner}")

    if not trace.api_event_contracts:
        errors.append("Expected at least one API/event contract entry.")

    if not trace.ui_audit_findings:
        errors.append("Expected at least one UI/simulated feature audit finding.")

    return errors
