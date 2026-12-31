"""Core service & Stitch-ready HTML renderer for UI-24 Migration Completion & Release Sign-Off."""

from __future__ import annotations

from datetime import UTC, datetime
from html import escape
from urllib.parse import urlencode
from uuid import uuid4

from packages.common_models.migration_completion import (
    CapabilityMatrixEntry,
    CapabilityMaturityTag,
    DeepLinkResolutionResult,
    DefinitionOfDoneItem,
    DoDCriterionStatus,
    LegacyRouteDispositionRecord,
    LegacyRouteLifecycleState,
    MigrationCompletionSummary,
    ParityStatus,
    ReleaseSignOffAuditEvent,
    ReleaseSignOffState,
    SignOffDecision,
)
from packages.common_models.rbac import Permission, Role, has_permission
from packages.common_models.ux_information_architecture import (
    RouteMigrationDisposition,
    TargetDestination,
)
from packages.foundry_ui.ux_information_architecture import UXInformationArchitectureRegistry

# ---------------------------------------------------------------------------
# L3-Verified ENVIOR Capabilities Reused by UI-24 (Zero Rebuild)
# ---------------------------------------------------------------------------

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Structured release sign-off & migration readiness container blueprint",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Typed Pydantic contracts for route disposition, DoD checklist & audit events",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "Authoritative FastAPI Control Plane endpoints for migration & sign-off",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Release sign-off notification & deprecation digest delivery contract",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Multi-slice handoff & operator approval audit trail schemas",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Indexed route-map & capability-matrix query/filter metadata contracts",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Reversible per-route feature flags for safe legacy route cutover & rollback",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Idempotent release-gate state transitions & immutable audit event ledger",
    },
}


# ---------------------------------------------------------------------------
# Domain Exceptions
# ---------------------------------------------------------------------------


class MigrationNotFoundError(KeyError):
    """Raised when a route_id, legacy route, or DoD criterion does not exist."""


class MigrationParityGateError(ValueError):
    """Raised when an operation violates fail-closed parity or release-signoff gates."""


class MigrationAuthorizationError(PermissionError):
    """Raised when the caller's RBAC role lacks permission for the requested transition."""


class MigrationStateError(ValueError):
    """Raised when a requested payload or state transition is invalid."""


# ---------------------------------------------------------------------------
# Canonical Section 19 Definition of Done (15 Criteria)
# ---------------------------------------------------------------------------

_DEFAULT_DOD_CRITERIA: tuple[tuple[str, str, str], ...] = (
    ("DOD-01", "Users can understand ENVIOR's purpose and current state from Home", "UI-05"),
    (
        "DOD-02",
        "A project can be created and managed through a consistent Project Workspace",
        "UI-06",
    ),
    (
        "DOD-03",
        "Requirements trace to Blueprint elements, implementation tasks, and independent evidence",
        "UI-08",
    ),
    (
        "DOD-04",
        "Blueprint supports both interactive graph and accessible structured inspection",
        "UI-09",
    ),
    (
        "DOD-05",
        "Intelligence sources and reused capabilities have clear provenance and quality state",
        "UI-14",
    ),
    ("DOD-06", "Discovery research is integrated into the same project lifecycle", "UI-18"),
    ("DOD-07", "Workshop and Observatory show actual durable execution state", "UI-19"),
    (
        "DOD-08",
        "Verification reports independent results and never infers unrelated gates",
        "UI-12",
    ),
    (
        "DOD-09",
        "Evolution proposals are evidence-backed, isolated, evaluated, approved, and reversible",
        "UI-22",
    ),
    ("DOD-10", "Guided, Builder, and Expert modes share one source of truth", "UI-04"),
    (
        "DOD-11",
        "All major workflows have loading, empty, error, stale, simulated, permission, and success states",
        "UI-23",
    ),
    ("DOD-12", "The interface is responsive and accessible (WCAG 2.2 AA)", "UI-23"),
    ("DOD-13", "Existing functioning features remain available through migration", "UI-24"),
    ("DOD-14", "Automated tests cover critical end-to-end workflows", "UI-23"),
    (
        "DOD-15",
        "Documentation accurately describes what is live, partial, experimental, and planned",
        "UI-24",
    ),
)


# ---------------------------------------------------------------------------
# Honest UI Capability Matrix (UI-01..UI-24)
# ---------------------------------------------------------------------------

_DEFAULT_CAPABILITY_MATRIX: tuple[CapabilityMatrixEntry, ...] = (
    CapabilityMatrixEntry(
        pr_code="UI-01",
        title="Current-State UI Audit",
        destination="evolution",
        canonical_route="/api/v1/ux/audit",
        status=CapabilityMaturityTag.FUNCTIONAL,
        backend_contract="/api/v1/ux/audit",
        notes="Audits all 17 dashboard hash views and 6 server-rendered /ui routes.",
    ),
    CapabilityMatrixEntry(
        pr_code="UI-02",
        title="Information Architecture & Route Map",
        destination="home",
        canonical_route="/api/v1/ux/information-architecture/route-map",
        status=CapabilityMaturityTag.FUNCTIONAL,
        backend_contract="/api/v1/ux/information-architecture/route-map",
        notes="Maps all 23 legacy routes to 5 primary destinations + 1 utility rail.",
    ),
    CapabilityMatrixEntry(
        pr_code="UI-03",
        title="Design Tokens & Shared Component Foundation",
        destination="utility",
        canonical_route="/api/v1/ux/design-tokens",
        status=CapabilityMaturityTag.FUNCTIONAL,
        backend_contract="/api/v1/ux/design-tokens",
        notes="Canonical dark/light tokens, typography, spacing, and WCAG contrast verification.",
    ),
    CapabilityMatrixEntry(
        pr_code="UI-04",
        title="Persistent Workspace Shell & Experience Modes",
        destination="home",
        canonical_route="/api/v1/ux/workspace-shell/ui",
        status=CapabilityMaturityTag.FUNCTIONAL,
        backend_contract="/api/v1/ux/workspace-shell",
        notes="Guided, Builder, and Expert modes share one authoritative project data model.",
    ),
    CapabilityMatrixEntry(
        pr_code="UI-05",
        title="Home / Portfolio Workspace",
        destination="home",
        canonical_route="/api/v1/ux/home/ui",
        status=CapabilityMaturityTag.FUNCTIONAL,
        backend_contract="/api/v1/ux/home",
        notes="Portfolio overview, active runs, blockers, and suggested next actions.",
    ),
    CapabilityMatrixEntry(
        pr_code="UI-06",
        title="Project Workspace Shell",
        destination="build",
        canonical_route="#/projects",
        status=CapabilityMaturityTag.FUNCTIONAL,
        backend_contract="/api/v1/projects",
        notes="Consistent project context across Build, Intelligence, and Observatory tabs.",
    ),
    CapabilityMatrixEntry(
        pr_code="UI-07",
        title="Project Brief Studio",
        destination="build",
        canonical_route="/api/v1/ux/project-brief-studio/ui",
        status=CapabilityMaturityTag.FUNCTIONAL,
        backend_contract="/api/v1/ux/project-brief-studio",
        notes="Structured project brief authoring, readiness scoring, and Discovery handoff.",
    ),
    CapabilityMatrixEntry(
        pr_code="UI-08",
        title="Requirements & Traceability",
        destination="build",
        canonical_route="/api/v1/ux/requirements-traceability/ui",
        status=CapabilityMaturityTag.FUNCTIONAL,
        backend_contract="/api/v1/ux/requirements-traceability",
        notes="Links requirements to Blueprint nodes, tasks, and independent evidence.",
    ),
    CapabilityMatrixEntry(
        pr_code="UI-09",
        title="Blueprint (Graph + Structured Inspection)",
        destination="build",
        canonical_route="/api/v1/ux/blueprint/ui",
        status=CapabilityMaturityTag.FUNCTIONAL,
        backend_contract="/api/v1/ux/blueprint",
        notes="Interactive graph paired with accessible structured inspection.",
    ),
    CapabilityMatrixEntry(
        pr_code="UI-10",
        title="Workshop",
        destination="build",
        canonical_route="/api/v1/ux/workshop/ui",
        status=CapabilityMaturityTag.FUNCTIONAL,
        backend_contract="/api/v1/ux/workshop",
        notes="Durable task execution, artifacts, and repair workflow tracking.",
    ),
    CapabilityMatrixEntry(
        pr_code="UI-11",
        title="Project Preview",
        destination="build",
        canonical_route="/api/v1/ux/preview/projects/{project_id}/ui",
        status=CapabilityMaturityTag.FUNCTIONAL,
        backend_contract="/api/v1/ux/preview",
        notes="Truthful live vs simulated preview guard with synthetic data default.",
    ),
    CapabilityMatrixEntry(
        pr_code="UI-12",
        title="Verification Center",
        destination="build",
        canonical_route="/ui/verification-center",
        status=CapabilityMaturityTag.FUNCTIONAL,
        backend_contract="/api/v1/verification-center",
        notes="Independent verification gates; NOT_RUN never inferred as PASS.",
    ),
    CapabilityMatrixEntry(
        pr_code="UI-13",
        title="Project History",
        destination="build",
        canonical_route="/api/v1/ux/project-history/ui",
        status=CapabilityMaturityTag.FUNCTIONAL,
        backend_contract="/api/v1/ux/project-history",
        notes="Chronological event timeline with SHA-256 provenance hash chain.",
    ),
    CapabilityMatrixEntry(
        pr_code="UI-14",
        title="Intelligence Environment",
        destination="intelligence",
        canonical_route="/api/v1/ux/intelligence/ui",
        status=CapabilityMaturityTag.FUNCTIONAL,
        backend_contract="/api/v1/ux/intelligence",
        notes="Connected Repository, Capability, Memory, and Discovery workspace.",
    ),
    CapabilityMatrixEntry(
        pr_code="UI-15",
        title="Repository Explorer",
        destination="intelligence",
        canonical_route="/api/v1/ux/repository-explorer/ui",
        status=CapabilityMaturityTag.FUNCTIONAL,
        backend_contract="/api/v1/ux/repository-explorer",
        notes="Analyzed vs Discovered separation, pinned SHA snapshots, re-ingest.",
    ),
    CapabilityMatrixEntry(
        pr_code="UI-16",
        title="Capability Explorer",
        destination="intelligence",
        canonical_route="/api/v1/ux/capability-explorer/ui",
        status=CapabilityMaturityTag.FUNCTIONAL,
        backend_contract="/api/v1/ux/capability-explorer",
        notes="Evidence-backed L0-L5 maturity, compatibility checks, Blueprint attach.",
    ),
    CapabilityMatrixEntry(
        pr_code="UI-17",
        title="Engineering Memory",
        destination="intelligence",
        canonical_route="/api/v1/ux/engineering-memory/ui",
        status=CapabilityMaturityTag.FUNCTIONAL,
        backend_contract="/api/v1/ux/engineering-memory",
        notes="Epistemic uncertainty, contradictions, staleness, and outcome impact.",
    ),
    CapabilityMatrixEntry(
        pr_code="UI-18",
        title="Discovery Workbench",
        destination="intelligence",
        canonical_route="/api/v1/ux/discovery-workbench/ui",
        status=CapabilityMaturityTag.FUNCTIONAL,
        backend_contract="/api/v1/ux/discovery-workbench",
        notes="Explicit Live vs Simulated separation with Brief Studio handoff.",
    ),
    CapabilityMatrixEntry(
        pr_code="UI-19",
        title="Observatory — Execution & Agent Operations",
        destination="observatory",
        canonical_route="/api/v1/ux/observatory/ui",
        status=CapabilityMaturityTag.FUNCTIONAL,
        backend_contract="/api/v1/ux/observatory",
        notes="Zero fabricated activity, graph/table workflow view, RBAC interventions.",
    ),
    CapabilityMatrixEntry(
        pr_code="UI-20",
        title="Agent/Task Detail & Intervention Queue",
        destination="observatory",
        canonical_route="/api/v1/ux/agent-detail/ui",
        status=CapabilityMaturityTag.FUNCTIONAL,
        backend_contract="/api/v1/ux/agent-detail",
        notes="Observable evidence trail (no private CoT), 8 intervention categories, RBAC.",
    ),
    CapabilityMatrixEntry(
        pr_code="UI-21",
        title="Model, Tool & Cost Inspection",
        destination="observatory",
        canonical_route="/api/v1/ux/model-tool-cost/ui",
        status=CapabilityMaturityTag.FUNCTIONAL,
        backend_contract="/api/v1/ux/model-tool-cost",
        notes="Measured-only telemetry, secret redaction, strict model-policy enforcement.",
    ),
    CapabilityMatrixEntry(
        pr_code="UI-22",
        title="Evolution / Engineering Control Plane",
        destination="evolution",
        canonical_route="#/evolution-timeline",
        status=CapabilityMaturityTag.PARTIAL,
        backend_contract="/api/v1/self-improvement/proposals",
        notes="Backend proposal & release-gate APIs live; dedicated UI-22 control plane slice tracked.",
    ),
    CapabilityMatrixEntry(
        pr_code="UI-23",
        title="Cross-Workflow E2E, Accessibility & Performance Hardening",
        destination="evolution",
        canonical_route="/api/v1/ux/hardening/ui",
        status=CapabilityMaturityTag.FUNCTIONAL,
        backend_contract="/api/v1/ux/hardening",
        notes="15 E2E workflows, WCAG 2.2 AA audits, and latency/payload budgets.",
    ),
    CapabilityMatrixEntry(
        pr_code="UI-24",
        title="Migration Completion, Legacy Route Disposition & Release Sign-Off",
        destination="evolution",
        canonical_route="/api/v1/ux/migration-completion/ui",
        status=CapabilityMaturityTag.FUNCTIONAL,
        backend_contract="/api/v1/ux/migration-completion",
        notes="Fail-closed parity gates, Unleash feature-flag cutover, DoD checklist & RBAC sign-off.",
    ),
)


def _flag_key_for_route(route_id: str) -> str:
    safe_id = route_id.replace("-", "_").replace("/", "_").strip("_").lower()
    return f"envior.ui.route.{safe_id}.canonical"


def _normalize_legacy_key(raw: str) -> str:
    cleaned = raw.strip()
    if "?" in cleaned:
        cleaned = cleaned.split("?", 1)[0]
    if cleaned.startswith("/"):
        return cleaned.rstrip("/") or "/"
    if cleaned.startswith("#/"):
        return cleaned
    if cleaned.startswith("#"):
        return f"#/{cleaned.lstrip('#/')}"
    return f"#/{cleaned.lstrip('/')}"


class MigrationCompletionService:
    """Authoritative UI-24 service governing legacy route disposition and release sign-off."""

    def __init__(self, ia_registry: UXInformationArchitectureRegistry | None = None) -> None:
        self._ia_registry = ia_registry or UXInformationArchitectureRegistry()
        route_map = self._ia_registry.get_route_map()

        self._routes: dict[str, LegacyRouteDispositionRecord] = {}
        self._legacy_index: dict[str, str] = {}

        for entry in route_map.routes:
            initial_lifecycle = (
                LegacyRouteLifecycleState.REDIRECT_WITH_COMPAT
                if entry.disposition == RouteMigrationDisposition.CONSOLIDATE
                else LegacyRouteLifecycleState.ACTIVE_LEGACY
            )
            record = LegacyRouteDispositionRecord(
                route_id=entry.route_id,
                legacy_route=entry.legacy_route,
                surface_type=entry.surface_type,
                current_label=entry.current_label,
                target_destination=entry.target_destination,
                target_subview=entry.target_subview,
                canonical_route=entry.canonical_route,
                canonical_screen_id=entry.canonical_screen_id,
                deep_link_pattern=entry.deep_link_pattern,
                disposition=entry.disposition,
                lifecycle_state=initial_lifecycle,
                parity_status=ParityStatus.NOT_RUN,
                parity_evidence_ref=None,
                feature_flag_key=_flag_key_for_route(entry.route_id),
                feature_flag_enabled=False,
                deep_link_compatible=True,
                rollback_supported=True,
                migration_notes=entry.migration_notes,
            )
            self._routes[record.route_id] = record
            self._legacy_index[_normalize_legacy_key(record.legacy_route)] = record.route_id

        self._dod: dict[str, DefinitionOfDoneItem] = {
            dod_id: DefinitionOfDoneItem(
                dod_id=dod_id,
                title=title,
                owner_pr=owner_pr,
                status=DoDCriterionStatus.NOT_RUN,
            )
            for dod_id, title, owner_pr in _DEFAULT_DOD_CRITERIA
        }
        self._capability_matrix: list[CapabilityMatrixEntry] = list(_DEFAULT_CAPABILITY_MATRIX)
        self._audit_trail: list[ReleaseSignOffAuditEvent] = []
        self._signoff_decision: SignOffDecision = SignOffDecision.PENDING
        self._signed_off_by: str | None = None
        self._signed_off_at: datetime | None = None

    def _append_audit(
        self,
        *,
        action: str,
        actor: str,
        role: Role,
        target_id: str,
        outcome: str,
        rationale: str = "",
    ) -> ReleaseSignOffAuditEvent:
        event = ReleaseSignOffAuditEvent(
            event_id=f"mig-evt-{uuid4().hex[:10]}",
            action=action,
            actor=actor,
            role=role.value,
            target_id=target_id,
            outcome=outcome,
            rationale=rationale,
            timestamp=datetime.now(UTC),
        )
        self._audit_trail.append(event)
        return event

    # -- Route Disposition Operations ---------------------------------------

    def list_route_dispositions(
        self,
        *,
        destination: TargetDestination | None = None,
        surface_type: str | None = None,
        lifecycle_state: LegacyRouteLifecycleState | None = None,
        disposition: RouteMigrationDisposition | None = None,
    ) -> list[LegacyRouteDispositionRecord]:
        results = list(self._routes.values())
        if destination is not None:
            results = [r for r in results if r.target_destination == destination]
        if surface_type is not None:
            results = [r for r in results if r.surface_type == surface_type]
        if lifecycle_state is not None:
            results = [r for r in results if r.lifecycle_state == lifecycle_state]
        if disposition is not None:
            results = [r for r in results if r.disposition == disposition]
        return results

    def get_route_disposition(self, route_id: str) -> LegacyRouteDispositionRecord:
        record = self._routes.get(route_id)
        if record is None:
            raise MigrationNotFoundError(
                f"Route '{route_id}' not found in UI-24 disposition registry."
            )
        return record

    def record_route_parity(
        self,
        route_id: str,
        *,
        status: ParityStatus,
        evidence_ref: str | None,
        actor: str,
        role: Role = Role.PROJECT_ADMIN,
    ) -> LegacyRouteDispositionRecord:
        record = self.get_route_disposition(route_id)
        cleaned_evidence = (evidence_ref or "").strip() or None
        if status == ParityStatus.PASSED and not cleaned_evidence:
            raise MigrationParityGateError(
                f"Route '{route_id}' cannot be marked parity PASSED without a non-empty evidence_ref."
            )

        updated = record.model_copy(
            update={
                "parity_status": status,
                "parity_evidence_ref": cleaned_evidence,
                "updated_at": datetime.now(UTC),
                "updated_by": actor,
            }
        )
        self._routes[route_id] = updated
        self._append_audit(
            action="record_route_parity",
            actor=actor,
            role=role,
            target_id=route_id,
            outcome=status.value,
            rationale=cleaned_evidence or "no evidence_ref",
        )
        return updated

    def transition_route_lifecycle(
        self,
        route_id: str,
        *,
        target_state: LegacyRouteLifecycleState,
        actor: str,
        role: Role,
        rationale: str = "",
    ) -> LegacyRouteDispositionRecord:
        record = self.get_route_disposition(route_id)

        # Server-side RBAC: retirement requires PLATFORM_ADMINISTER; other transitions require PROJECT_CREATE
        required_perm = (
            Permission.PLATFORM_ADMINISTER
            if target_state == LegacyRouteLifecycleState.RETIRED
            else Permission.PROJECT_CREATE
        )
        if not has_permission(role, required_perm, is_project_member=True):
            self._append_audit(
                action="transition_route_lifecycle",
                actor=actor,
                role=role,
                target_id=route_id,
                outcome="unauthorized_attempt",
                rationale=f"Requires {required_perm.value} for {target_state.value}",
            )
            raise MigrationAuthorizationError(
                f"Role '{role.value}' lacks '{required_perm.value}' required for lifecycle '{target_state.value}'."
            )

        # Fail-closed parity gate (Master Spec §18): never retire or flag-retire without proven parity
        if target_state in {
            LegacyRouteLifecycleState.FEATURE_FLAGGED_RETIREMENT,
            LegacyRouteLifecycleState.RETIRED,
        } and (record.parity_status != ParityStatus.PASSED or not record.parity_evidence_ref):
            raise MigrationParityGateError(
                f"Cannot transition route '{route_id}' to '{target_state.value}': "
                f"parity_status is '{record.parity_status.value}' (PASSED + evidence_ref required)."
            )

        flag_enabled = target_state in {
            LegacyRouteLifecycleState.FEATURE_FLAGGED_RETIREMENT,
            LegacyRouteLifecycleState.RETIRED,
        }
        updated = record.model_copy(
            update={
                "lifecycle_state": target_state,
                "feature_flag_enabled": flag_enabled,
                "updated_at": datetime.now(UTC),
                "updated_by": actor,
            }
        )
        self._routes[route_id] = updated
        self._append_audit(
            action="transition_route_lifecycle",
            actor=actor,
            role=role,
            target_id=route_id,
            outcome=target_state.value,
            rationale=rationale or f"Flag {record.feature_flag_key}={flag_enabled}",
        )
        return updated

    def resolve_deep_link(
        self,
        legacy_route: str,
        *,
        query_params: dict[str, str] | None = None,
    ) -> DeepLinkResolutionResult:
        normalized = _normalize_legacy_key(legacy_route)
        route_id = self._legacy_index.get(normalized)
        if route_id is None:
            raise MigrationNotFoundError(
                f"Legacy route '{legacy_route}' is not registered in the UI-24 disposition map."
            )
        record = self._routes[route_id]
        preserved = {k: v for k, v in (query_params or {}).items() if v != ""}
        resolved_url = record.canonical_route
        if preserved:
            sep = "&" if "?" in resolved_url else "?"
            resolved_url = f"{resolved_url}{sep}{urlencode(preserved)}"

        return DeepLinkResolutionResult(
            route_id=record.route_id,
            legacy_route=record.legacy_route,
            canonical_route=record.canonical_route,
            resolved_url=resolved_url,
            target_destination=record.target_destination,
            disposition=record.disposition,
            lifecycle_state=record.lifecycle_state,
            parity_status=record.parity_status,
            feature_flag_key=record.feature_flag_key,
            compat_shim_active=record.lifecycle_state != LegacyRouteLifecycleState.RETIRED,
            preserved_query_params=preserved,
        )

    # -- Definition of Done & Capability Matrix -----------------------------

    def list_dod_criteria(self) -> list[DefinitionOfDoneItem]:
        return list(self._dod.values())

    def update_dod_criterion(
        self,
        dod_id: str,
        *,
        status: DoDCriterionStatus,
        evidence_ref: str | None,
        actor: str,
        role: Role = Role.PROJECT_ADMIN,
        notes: str = "",
    ) -> DefinitionOfDoneItem:
        item = self._dod.get(dod_id)
        if item is None:
            raise MigrationNotFoundError(f"Definition of Done criterion '{dod_id}' not found.")
        cleaned_evidence = (evidence_ref or "").strip() or None
        if status == DoDCriterionStatus.PASSED and not cleaned_evidence:
            raise MigrationParityGateError(
                f"DoD criterion '{dod_id}' cannot be marked PASSED without a non-empty evidence_ref."
            )
        updated = item.model_copy(
            update={
                "status": status,
                "evidence_ref": cleaned_evidence,
                "notes": notes.strip(),
                "updated_at": datetime.now(UTC),
                "updated_by": actor,
            }
        )
        self._dod[dod_id] = updated
        self._append_audit(
            action="update_dod_criterion",
            actor=actor,
            role=role,
            target_id=dod_id,
            outcome=status.value,
            rationale=cleaned_evidence or notes,
        )
        return updated

    def list_capability_matrix(
        self,
        *,
        status: CapabilityMaturityTag | None = None,
    ) -> list[CapabilityMatrixEntry]:
        if status is None:
            return list(self._capability_matrix)
        return [c for c in self._capability_matrix if c.status == status]

    # -- Release Sign-Off Gate & Summary ------------------------------------

    def compute_blocking_reasons(self) -> list[str]:
        reasons: list[str] = []
        unverified_routes = [
            r.route_id for r in self._routes.values() if r.parity_status != ParityStatus.PASSED
        ]
        if unverified_routes:
            reasons.append(
                f"{len(unverified_routes)} of {len(self._routes)} legacy routes lack PASSED parity "
                f"evidence (first: {', '.join(unverified_routes[:4])})."
            )

        incomplete_dod = [
            d.dod_id for d in self._dod.values() if d.status != DoDCriterionStatus.PASSED
        ]
        if incomplete_dod:
            reasons.append(
                f"{len(incomplete_dod)} of {len(self._dod)} Definition of Done criteria are not PASSED "
                f"(first: {', '.join(incomplete_dod[:4])})."
            )
        return reasons

    def get_signoff_state(self) -> ReleaseSignOffState:
        blockers = self.compute_blocking_reasons()
        return ReleaseSignOffState(
            decision=self._signoff_decision,
            eligible_for_signoff=len(blockers) == 0,
            blocking_reasons=blockers,
            signed_off_by=self._signed_off_by,
            signed_off_at=self._signed_off_at,
            audit_trail=list(self._audit_trail),
        )

    def submit_release_signoff(
        self,
        *,
        decision: SignOffDecision,
        actor: str,
        role: Role,
        rationale: str = "",
    ) -> ReleaseSignOffState:
        if decision == SignOffDecision.PENDING:
            raise MigrationStateError("Cannot explicitly submit PENDING as a sign-off decision.")

        if not has_permission(role, Permission.PLATFORM_ADMINISTER, is_project_member=True):
            self._append_audit(
                action="submit_release_signoff",
                actor=actor,
                role=role,
                target_id="UI-24",
                outcome="unauthorized_attempt",
                rationale=f"Requires {Permission.PLATFORM_ADMINISTER.value}",
            )
            raise MigrationAuthorizationError(
                f"Role '{role.value}' lacks '{Permission.PLATFORM_ADMINISTER.value}' required for release sign-off."
            )

        blockers = self.compute_blocking_reasons()
        if decision == SignOffDecision.APPROVED and blockers:
            raise MigrationParityGateError(
                f"Release sign-off APPROVED blocked: {'; '.join(blockers)}"
            )

        self._signoff_decision = decision
        if decision == SignOffDecision.APPROVED:
            self._signed_off_by = actor
            self._signed_off_at = datetime.now(UTC)
        elif decision == SignOffDecision.ROLLED_BACK:
            # Reversible rollback: restore any retired/flagged routes back to compat/active
            for rid, rec in list(self._routes.items()):
                if rec.lifecycle_state in {
                    LegacyRouteLifecycleState.RETIRED,
                    LegacyRouteLifecycleState.FEATURE_FLAGGED_RETIREMENT,
                }:
                    restored_state = (
                        LegacyRouteLifecycleState.REDIRECT_WITH_COMPAT
                        if rec.disposition == RouteMigrationDisposition.CONSOLIDATE
                        else LegacyRouteLifecycleState.ACTIVE_LEGACY
                    )
                    self._routes[rid] = rec.model_copy(
                        update={
                            "lifecycle_state": restored_state,
                            "feature_flag_enabled": False,
                            "updated_at": datetime.now(UTC),
                            "updated_by": actor,
                        }
                    )

        self._append_audit(
            action="submit_release_signoff",
            actor=actor,
            role=role,
            target_id="UI-24",
            outcome=decision.value,
            rationale=rationale or f"Release sign-off transitioned to {decision.value}",
        )
        return self.get_signoff_state()

    def get_summary(self) -> MigrationCompletionSummary:
        routes = list(self._routes.values())
        lifecycle_counts: dict[str, int] = {state.value: 0 for state in LegacyRouteLifecycleState}
        for r in routes:
            lifecycle_counts[r.lifecycle_state.value] = (
                lifecycle_counts.get(r.lifecycle_state.value, 0) + 1
            )

        cap_counts: dict[str, int] = {tag.value: 0 for tag in CapabilityMaturityTag}
        for c in self._capability_matrix:
            cap_counts[c.status.value] = cap_counts.get(c.status.value, 0) + 1

        signoff = self.get_signoff_state()
        return MigrationCompletionSummary(
            total_legacy_routes=len(routes),
            dashboard_routes_total=sum(1 for r in routes if r.surface_type == "dashboard_hash"),
            server_ui_routes_total=sum(1 for r in routes if r.surface_type == "server_ui"),
            parity_passed_count=sum(1 for r in routes if r.parity_status == ParityStatus.PASSED),
            parity_not_run_count=sum(1 for r in routes if r.parity_status == ParityStatus.NOT_RUN),
            parity_failed_count=sum(1 for r in routes if r.parity_status == ParityStatus.FAILED),
            routes_by_lifecycle=lifecycle_counts,
            dod_passed_count=sum(
                1 for d in self._dod.values() if d.status == DoDCriterionStatus.PASSED
            ),
            dod_total_count=len(self._dod),
            capability_matrix_counts=cap_counts,
            eligible_for_signoff=signoff.eligible_for_signoff,
            blocking_reasons=signoff.blocking_reasons,
            release_signoff=signoff,
            l3_reused_capabilities=L3_VERIFIED_CAPABILITIES,
        )


# ---------------------------------------------------------------------------
# Stitch-Ready WCAG 2.2 AA Dark-First HTML Renderer
# ---------------------------------------------------------------------------


def _status_pill(label: str, tone: str) -> str:
    icon_map = {
        "emerald": "&#10003;",
        "amber": "&#9888;",
        "rose": "&#10007;",
        "sky": "&#9679;",
        "muted": "&#9675;",
    }
    icon = icon_map.get(tone, "&#9679;")
    return f'<span class="pill pill-{escape(tone)}">{icon} {escape(label)}</span>'


def _parity_tone(status: ParityStatus) -> str:
    if status == ParityStatus.PASSED:
        return "emerald"
    if status == ParityStatus.FAILED:
        return "rose"
    if status == ParityStatus.WAIVED:
        return "sky"
    return "amber"


def _dod_tone(status: DoDCriterionStatus) -> str:
    if status == DoDCriterionStatus.PASSED:
        return "emerald"
    if status == DoDCriterionStatus.FAILED:
        return "rose"
    return "amber"


def _cap_tone(tag: CapabilityMaturityTag) -> str:
    if tag == CapabilityMaturityTag.FUNCTIONAL:
        return "emerald"
    if tag in {CapabilityMaturityTag.PARTIAL, CapabilityMaturityTag.SIMULATED}:
        return "amber"
    if tag == CapabilityMaturityTag.BLOCKED:
        return "rose"
    return "sky"


def render_migration_completion_html(
    service: MigrationCompletionService,
    *,
    experience_mode: str = "builder",
    project_id: str | None = None,
) -> str:
    """Render the Stitch-ready WCAG 2.2 AA UI-24 Migration Completion & Release Sign-Off view."""
    summary = service.get_summary()
    routes = service.list_route_dispositions()
    dod_items = service.list_dod_criteria()
    cap_matrix = service.list_capability_matrix()

    gate_tone = "emerald" if summary.eligible_for_signoff else "rose"
    gate_headline = (
        "Release Sign-Off Eligible — All Parity & Definition of Done Gates Passed"
        if summary.eligible_for_signoff
        else "Release Sign-Off Blocked (Fail-Closed) — Independent Evidence Required"
    )

    blockers_html = ""
    if summary.blocking_reasons:
        items = "".join(f"<li>{escape(reason)}</li>" for reason in summary.blocking_reasons)
        blockers_html = f'<ul class="blocker-list">{items}</ul>'

    route_rows = []
    for r in routes:
        flag_label = f"{r.feature_flag_key} ({'ON' if r.feature_flag_enabled else 'OFF'})"
        route_rows.append(
            "<tr>"
            f'<td><code>{escape(r.legacy_route)}</code><div class="sub">{escape(r.current_label)}</div></td>'
            f'<td><code>{escape(r.canonical_route)}</code><div class="sub">{escape(r.target_destination.value)} &middot; {escape(r.surface_type)}</div></td>'
            f"<td>{_status_pill(r.disposition.value.upper(), 'sky')}</td>"
            f"<td>{_status_pill(r.lifecycle_state.value.upper(), 'muted' if r.lifecycle_state == LegacyRouteLifecycleState.ACTIVE_LEGACY else 'emerald')}</td>"
            f"<td>{_status_pill(r.parity_status.value.upper(), _parity_tone(r.parity_status))}</td>"
            f"<td><code>{escape(flag_label)}</code></td>"
            "</tr>"
        )

    dod_rows = []
    for d in dod_items:
        ev = d.evidence_ref or "Not recorded yet"
        dod_rows.append(
            "<tr>"
            f"<td><code>{escape(d.dod_id)}</code></td>"
            f"<td>{escape(d.title)}</td>"
            f"<td><code>{escape(d.owner_pr)}</code></td>"
            f"<td>{_status_pill(d.status.value.upper(), _dod_tone(d.status))}</td>"
            f"<td><code>{escape(ev)}</code></td>"
            "</tr>"
        )

    cap_rows = []
    for c in cap_matrix:
        cap_rows.append(
            "<tr>"
            f"<td><code>{escape(c.pr_code)}</code></td>"
            f"<td>{escape(c.title)}</td>"
            f"<td><code>{escape(c.canonical_route)}</code></td>"
            f"<td>{_status_pill(c.status.value.upper(), _cap_tone(c.status))}</td>"
            f"<td>{escape(c.notes)}</td>"
            "</tr>"
        )

    l3_chips = "".join(
        f'<div class="cap-chip"><code>{escape(slug)}</code>'
        f'<span class="sub">{escape(meta["role"])}</span></div>'
        for slug, meta in L3_VERIFIED_CAPABILITIES.items()
    )

    project_pill = (
        f'<span class="pill pill-sky">project: {escape(project_id)}</span>'
        if project_id
        else '<span class="pill pill-muted">scope: platform-wide</span>'
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>ENVIOR UI-24 — Migration Completion, Legacy Route Disposition &amp; Release Sign-Off</title>
  <style>
    :root {{
      --bg-canvas: #0b0c0e;
      --bg-sidebar: #101215;
      --bg-surface: #14161a;
      --bg-elevated: #22262e;
      --border-subtle: #262a32;
      --border-strong: #363c48;
      --text-primary: #f4f4f5;
      --text-secondary: #a1a1aa;
      --text-muted: #71717a;
      --accent: #315c4b;
      --accent-hover: #3d725d;
      --emerald: #10b981;
      --amber: #d97706;
      --rose: #f43f5e;
      --sky: #06b6d4;
      --font-sans: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      --font-mono: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: var(--bg-canvas);
      color: var(--text-primary);
      font-family: var(--font-sans);
      font-size: 14px;
      line-height: 1.5;
    }}
    a:focus-visible, button:focus-visible {{
      outline: 2px solid var(--sky);
      outline-offset: 2px;
    }}
    .skip-link {{
      position: absolute;
      left: -9999px;
      top: 8px;
      background: var(--accent);
      color: #fff;
      padding: 8px 14px;
      border-radius: 8px;
      text-decoration: none;
      z-index: 100;
    }}
    .skip-link:focus {{ left: 16px; }}
    header {{
      position: sticky;
      top: 0;
      z-index: 20;
      min-height: 58px;
      padding: 12px 24px;
      background: var(--bg-sidebar);
      border-bottom: 1px solid var(--border-subtle);
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
    }}
    .brand {{ font-size: 16px; font-weight: 600; letter-spacing: -0.01em; }}
    .meta-row {{ display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }}
    nav {{
      background: var(--bg-surface);
      border-bottom: 1px solid var(--border-subtle);
      padding: 10px 24px;
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
    }}
    nav a {{
      color: var(--text-secondary);
      text-decoration: none;
      padding: 6px 12px;
      border-radius: 8px;
      font-size: 12.5px;
      border: 1px solid var(--border-subtle);
      background: var(--bg-elevated);
    }}
    nav a:hover {{ background: var(--accent); color: #fff; border-color: var(--accent-hover); }}
    main {{
      max-width: 1280px;
      margin: 0 auto;
      padding: 24px;
      display: flex;
      flex-direction: column;
      gap: 18px;
    }}
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
      gap: 12px;
    }}
    .card {{
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: 12px;
      padding: 18px;
    }}
    .kpi-label {{
      font-size: 11px;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--text-secondary);
    }}
    .kpi-value {{
      font-family: var(--font-mono);
      font-size: 22px;
      font-weight: 600;
      margin-top: 6px;
    }}
    .callout {{
      border-radius: 10px;
      padding: 14px 16px;
      background: var(--bg-elevated);
      border: 1px solid var(--border-strong);
      border-left-width: 4px;
    }}
    .callout-emerald {{ border-left-color: var(--emerald); }}
    .callout-rose {{ border-left-color: var(--rose); }}
    .blocker-list {{ margin: 8px 0 0 18px; color: var(--text-secondary); font-size: 13px; }}
    h2 {{ margin: 0 0 12px 0; font-size: 15px; font-weight: 600; }}
    .table-wrap {{ width: 100%; overflow-x: auto; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; }}
    th, td {{
      text-align: left;
      padding: 10px 12px;
      border-bottom: 1px solid var(--border-subtle);
      vertical-align: top;
    }}
    th {{
      font-size: 11px;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      color: var(--text-secondary);
    }}
    code {{
      font-family: var(--font-mono);
      font-size: 12px;
      color: var(--text-primary);
    }}
    .sub {{ font-size: 11.5px; color: var(--text-secondary); margin-top: 2px; }}
    .pill {{
      display: inline-flex;
      align-items: center;
      gap: 4px;
      padding: 2px 10px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 600;
      white-space: nowrap;
      border: 1px solid transparent;
    }}
    .pill-emerald {{ background: rgba(16,185,129,0.16); color: var(--emerald); border-color: rgba(16,185,129,0.35); }}
    .pill-amber {{ background: rgba(217,119,6,0.16); color: var(--amber); border-color: rgba(217,119,6,0.35); }}
    .pill-rose {{ background: rgba(244,63,94,0.16); color: var(--rose); border-color: rgba(244,63,94,0.35); }}
    .pill-sky {{ background: rgba(6,182,212,0.16); color: var(--sky); border-color: rgba(6,182,212,0.35); }}
    .pill-muted {{ background: var(--bg-elevated); color: var(--text-secondary); border-color: var(--border-strong); }}
    .cap-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
      gap: 10px;
    }}
    .cap-chip {{
      background: var(--bg-elevated);
      border: 1px solid var(--border-subtle);
      border-radius: 8px;
      padding: 10px 12px;
      display: flex;
      flex-direction: column;
      gap: 4px;
    }}
    @media (max-width: 768px) {{
      header, nav, main {{ padding: 14px; }}
    }}
    @media (prefers-reduced-motion: reduce) {{
      *, *::before, *::after {{ transition: none !important; animation: none !important; }}
    }}
  </style>
</head>
<body>
  <a class="skip-link" href="#main-content">Skip to main content</a>
  <header role="banner">
    <div class="brand">ENVIOR &middot; UI-24 Migration Completion &amp; Release Sign-Off</div>
    <div class="meta-row">
      {project_pill}
      <span class="pill pill-muted">mode: {escape(experience_mode)}</span>
      {_status_pill(f"signoff: {summary.release_signoff.decision.value}", gate_tone)}
    </div>
  </header>
  <nav aria-label="Migration Completion Sections">
    <a href="#gate-status">Release Sign-Off Gate</a>
    <a href="#route-disposition">Legacy Route Disposition ({summary.total_legacy_routes})</a>
    <a href="#dod-checklist">Definition of Done ({summary.dod_passed_count}/{summary.dod_total_count})</a>
    <a href="#capability-matrix">Capability Matrix ({len(cap_matrix)})</a>
    <a href="#l3-provenance">L3 Capabilities ({len(L3_VERIFIED_CAPABILITIES)})</a>
  </nav>
  <main id="main-content" role="main">
    <section class="kpi-grid" aria-label="Migration Summary Metrics">
      <div class="card">
        <div class="kpi-label">Legacy Routes Mapped</div>
        <div class="kpi-value">{summary.total_legacy_routes}</div>
        <div class="sub">{summary.dashboard_routes_total} dashboard &middot; {summary.server_ui_routes_total} server /ui</div>
      </div>
      <div class="card">
        <div class="kpi-label">Parity Verified</div>
        <div class="kpi-value">{summary.parity_passed_count}/{summary.total_legacy_routes}</div>
        <div class="sub">{summary.parity_not_run_count} not_run &middot; {summary.parity_failed_count} failed</div>
      </div>
      <div class="card">
        <div class="kpi-label">Definition of Done</div>
        <div class="kpi-value">{summary.dod_passed_count}/{summary.dod_total_count}</div>
        <div class="sub">Master Spec &sect;19 Criteria</div>
      </div>
      <div class="card">
        <div class="kpi-label">Sign-Off Status</div>
        <div class="kpi-value">{escape(summary.release_signoff.decision.value.upper())}</div>
        <div class="sub">Reversible via Unleash flags</div>
      </div>
    </section>

    <section id="gate-status" class="card" aria-live="polite">
      <h2>Release Sign-Off Gate &amp; Rollback Contract</h2>
      <div class="callout callout-{gate_tone}">
        <strong>{escape(gate_headline)}</strong>
        {blockers_html}
      </div>
      <p class="sub" style="margin-top:10px;"><strong>Rollback Plan:</strong> {escape(summary.release_signoff.rollback_plan)}</p>
    </section>

    <section id="route-disposition" class="card">
      <h2>Legacy Route Disposition &amp; Reversible Feature Flags</h2>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Legacy Route</th>
              <th>Canonical Target</th>
              <th>Disposition</th>
              <th>Lifecycle</th>
              <th>Parity</th>
              <th>Unleash Feature Flag</th>
            </tr>
          </thead>
          <tbody>
            {"".join(route_rows)}
          </tbody>
        </table>
      </div>
    </section>

    <section id="dod-checklist" class="card">
      <h2>Master Spec &sect;19 Definition of Done Checklist</h2>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>Criterion</th>
              <th>Owner PR</th>
              <th>Status</th>
              <th>Evidence Ref</th>
            </tr>
          </thead>
          <tbody>
            {"".join(dod_rows)}
          </tbody>
        </table>
      </div>
    </section>

    <section id="capability-matrix" class="card">
      <h2>UI Capability Matrix (UI-01&ndash;UI-24)</h2>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>PR</th>
              <th>Vertical Slice</th>
              <th>Canonical Route</th>
              <th>Status</th>
              <th>Notes</th>
            </tr>
          </thead>
          <tbody>
            {"".join(cap_rows)}
          </tbody>
        </table>
      </div>
    </section>

    <section id="l3-provenance" class="card">
      <h2>Reused L3-Verified ENVIOR Capabilities</h2>
      <div class="cap-grid">
        {l3_chips}
      </div>
    </section>
  </main>
</body>
</html>
"""
