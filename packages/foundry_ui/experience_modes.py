"""P6-02 — Guided, Builder, and Expert Experience Modes Engine.

Serves non-technical users and advanced engineers within one unified ENVIOR
product by projecting the same canonical project state, RBAC permissions,
workflow context, and live backend connectivity into three progressive modes:

- Guided mode: plain-language intake, recommended defaults, small number of
  consequential choices, and clear approvals/progress.
- Builder mode: requirements, architecture, catalog, tasks, previews, and
  verification evidence.
- Expert mode: logs, traces, model routing, runtime configuration, API details,
  and advanced controls.
"""

from __future__ import annotations

import hashlib
import json
import threading
from datetime import UTC, datetime
from uuid import uuid4

from packages.common_models.experience_modes import (
    BackendConnectivityStatus,
    BackendFeatureBinding,
    ConsequentialChoice,
    FeatureAvailability,
    ModeAcceptanceAudit,
    ModeFeatureId,
    ModeProfile,
    ModeProjection,
    ModeSessionState,
    ModeSwitchRecord,
    RecommendedDefault,
    WorkflowContextDraft,
    WorkflowContextUpdateRequest,
)
from packages.common_models.project_state import ProjectLifecycleState
from packages.common_models.rbac import ROLE_PERMISSIONS, Permission, Role, has_permission
from packages.common_models.ux_information_architecture import (
    DisclosureLevel,
    ExperienceMode,
)
from packages.foundry_ui.ux_information_architecture import L3_VERIFIED_CAPABILITIES

_MODE_RANK: dict[ExperienceMode, int] = {
    ExperienceMode.GUIDED: 0,
    ExperienceMode.BUILDER: 1,
    ExperienceMode.EXPERT: 2,
}

GUIDED_RECOMMENDED_DEFAULTS: tuple[RecommendedDefault, ...] = (
    RecommendedDefault(
        key="architecture_template",
        label="Starter Architecture",
        value="web-application",
        rationale="Balanced API + UI blueprint backed by L3-verified ENVIOR capabilities.",
    ),
    RecommendedDefault(
        key="environment_tier",
        label="Verification Sandbox",
        value="sandbox",
        rationale="Isolated ephemeral environment with automated health and security gates.",
    ),
    RecommendedDefault(
        key="reuse_policy",
        label="Capability Reuse Policy",
        value="l3_verified_first",
        rationale="Prefer L3-verified catalog capabilities before generating custom code.",
    ),
    RecommendedDefault(
        key="approval_policy",
        label="Human Approval Gates",
        value="consequential_actions_only",
        rationale="Pause only for architecture approval, destructive actions, or production deploy.",
    ),
)

GUIDED_CONSEQUENTIAL_CHOICES: tuple[ConsequentialChoice, ...] = (
    ConsequentialChoice(
        choice_id="delivery_target",
        label="Delivery Target",
        plain_language_prompt="Where should ENVIOR publish your verified preview?",
        options=["Isolated Preview Sandbox", "Staging Environment", "Exportable Source Bundle"],
        recommended_default="Isolated Preview Sandbox",
    ),
    ConsequentialChoice(
        choice_id="data_sensitivity",
        label="Data Privacy Level",
        plain_language_prompt="Will this project handle sensitive or regulated user data?",
        options=["Standard Internal Data", "Customer PII (Strict Isolation)"],
        recommended_default="Standard Internal Data",
    ),
    ConsequentialChoice(
        choice_id="autonomy_level",
        label="Approval Checkpoints",
        plain_language_prompt="How often should ENVIOR pause for your sign-off?",
        options=["Approve Architecture & Release Only", "Approve Every Milestone"],
        recommended_default="Approve Architecture & Release Only",
    ),
)

FEATURE_BINDINGS: tuple[BackendFeatureBinding, ...] = (
    # Guided mode features
    BackendFeatureBinding(
        feature_id=ModeFeatureId.PLAIN_LANGUAGE_INTAKE,
        label="Plain-Language Intake",
        description="Describe the product goal in plain language to initialize a project contract.",
        category=ExperienceMode.GUIDED,
        min_mode=ExperienceMode.GUIDED,
        api_endpoint="/api/v1/projects",
        required_permission=Permission.PROJECT_CREATE,
    ),
    BackendFeatureBinding(
        feature_id=ModeFeatureId.RECOMMENDED_DEFAULTS,
        label="Recommended Defaults",
        description="Apply pre-validated starter templates and L3 reuse defaults automatically.",
        category=ExperienceMode.GUIDED,
        min_mode=ExperienceMode.GUIDED,
        api_endpoint="/api/v1/templates",
        required_permission=Permission.PROJECT_READ,
    ),
    BackendFeatureBinding(
        feature_id=ModeFeatureId.CONSEQUENTIAL_CHOICES,
        label="Consequential Choices",
        description="Surface only high-impact product, privacy, and approval decisions.",
        category=ExperienceMode.GUIDED,
        min_mode=ExperienceMode.GUIDED,
        api_endpoint="/api/v1/ux/modes",
        required_permission=Permission.PROJECT_READ,
    ),
    BackendFeatureBinding(
        feature_id=ModeFeatureId.APPROVALS_AND_PROGRESS,
        label="Clear Approvals & Progress",
        description="Track plain-language milestone progress and approve pending checkpoints.",
        category=ExperienceMode.GUIDED,
        min_mode=ExperienceMode.GUIDED,
        api_endpoint="/api/v1/jobs",
        required_permission=Permission.PROJECT_READ,
    ),
    # Builder mode features
    BackendFeatureBinding(
        feature_id=ModeFeatureId.REQUIREMENTS_EDITOR,
        label="Requirements & Contracts",
        description="Inspect and refine structured requirements, acceptance criteria, and contracts.",
        category=ExperienceMode.BUILDER,
        min_mode=ExperienceMode.BUILDER,
        api_endpoint="/api/v1/projects",
        required_permission=Permission.PROJECT_READ,
    ),
    BackendFeatureBinding(
        feature_id=ModeFeatureId.ARCHITECTURE_WORKSPACE,
        label="Architecture Options",
        description="Compare architecture options, trade-offs, and component topology.",
        category=ExperienceMode.BUILDER,
        min_mode=ExperienceMode.BUILDER,
        api_endpoint="/api/v1/architecture/options",
        required_permission=Permission.PROJECT_READ,
    ),
    BackendFeatureBinding(
        feature_id=ModeFeatureId.CAPABILITY_CATALOG,
        label="Capability Catalog",
        description="Search and reuse L3-verified ENVIOR capabilities and Software DNA.",
        category=ExperienceMode.BUILDER,
        min_mode=ExperienceMode.BUILDER,
        api_endpoint="/api/v1/capabilities",
        required_permission=Permission.PROJECT_READ,
    ),
    BackendFeatureBinding(
        feature_id=ModeFeatureId.TASK_PLANNER,
        label="Task & Build Queue",
        description="Inspect queued build slices, PR dependencies, and execution status.",
        category=ExperienceMode.BUILDER,
        min_mode=ExperienceMode.BUILDER,
        api_endpoint="/api/v1/jobs",
        required_permission=Permission.PROJECT_READ,
    ),
    BackendFeatureBinding(
        feature_id=ModeFeatureId.LIVE_PREVIEWS,
        label="Live Previews",
        description="Launch and inspect isolated ephemeral previews of built workspaces.",
        category=ExperienceMode.BUILDER,
        min_mode=ExperienceMode.BUILDER,
        api_endpoint="/api/v1/builds",
        required_permission=Permission.ENV_CREATE,
    ),
    BackendFeatureBinding(
        feature_id=ModeFeatureId.VERIFICATION_EVIDENCE,
        label="Verification Evidence",
        description="Review test runs, release dossiers, and reproducible validation reports.",
        category=ExperienceMode.BUILDER,
        min_mode=ExperienceMode.BUILDER,
        api_endpoint="/api/v1/testing/release-dossier",
        required_permission=Permission.PROJECT_READ,
    ),
    # Expert mode features
    BackendFeatureBinding(
        feature_id=ModeFeatureId.RAW_LOGS,
        label="Audit & Execution Logs",
        description="Inspect raw append-only audit events and build worker logs.",
        category=ExperienceMode.EXPERT,
        min_mode=ExperienceMode.EXPERT,
        api_endpoint="/api/v1/audit-events",
        required_permission=Permission.PROJECT_READ,
    ),
    BackendFeatureBinding(
        feature_id=ModeFeatureId.DISTRIBUTED_TRACES,
        label="Traces & Telemetry",
        description="Inspect live telemetry, fault injection traces, and agent observatory spans.",
        category=ExperienceMode.EXPERT,
        min_mode=ExperienceMode.EXPERT,
        api_endpoint="/api/v1/telemetry/dashboard",
        required_permission=Permission.PROJECT_READ,
    ),
    BackendFeatureBinding(
        feature_id=ModeFeatureId.MODEL_ROUTING,
        label="Model Routing Policy",
        description="Inspect enforced planning/execution model routing and local Ollama tiers.",
        category=ExperienceMode.EXPERT,
        min_mode=ExperienceMode.EXPERT,
        api_endpoint="/api/v1/engineering-memory",
        required_permission=Permission.PROJECT_READ,
    ),
    BackendFeatureBinding(
        feature_id=ModeFeatureId.RUNTIME_CONFIGURATION,
        label="Runtime Configuration",
        description="Manage environment lifecycle transitions, quotas, and infrastructure settings.",
        category=ExperienceMode.EXPERT,
        min_mode=ExperienceMode.EXPERT,
        api_endpoint="/api/v1/environments",
        required_permission=Permission.ENV_DEPLOY,
    ),
    BackendFeatureBinding(
        feature_id=ModeFeatureId.API_DETAILS,
        label="OpenAPI & Control Plane Details",
        description="Inspect authoritative FastAPI endpoints, payloads, and schema contracts.",
        category=ExperienceMode.EXPERT,
        min_mode=ExperienceMode.EXPERT,
        api_endpoint="/openapi.json",
        required_permission=Permission.PROJECT_READ,
    ),
    BackendFeatureBinding(
        feature_id=ModeFeatureId.ADVANCED_CONTROLS,
        label="Advanced Infrastructure Controls",
        description="Execute low-level commands, chaos simulations, and security lab audits.",
        category=ExperienceMode.EXPERT,
        min_mode=ExperienceMode.EXPERT,
        api_endpoint="/api/v1/commands",
        required_permission=Permission.INFRA_MANAGE,
    ),
)

MODE_PROFILES: dict[ExperienceMode, ModeProfile] = {
    ExperienceMode.GUIDED: ModeProfile(
        mode=ExperienceMode.GUIDED,
        label="Guided",
        subtitle="Plain-language intake, smart defaults, and clear approvals",
        audience="Founders, PMs, domain experts, and first-time users",
        disclosure_level=DisclosureLevel.PRIMARY,
        visible_screens=["overview", "projects", "previews", "reports"],
        features=[
            ModeFeatureId.PLAIN_LANGUAGE_INTAKE,
            ModeFeatureId.RECOMMENDED_DEFAULTS,
            ModeFeatureId.CONSEQUENTIAL_CHOICES,
            ModeFeatureId.APPROVALS_AND_PROGRESS,
        ],
        max_consequential_choices=3,
    ),
    ExperienceMode.BUILDER: ModeProfile(
        mode=ExperienceMode.BUILDER,
        label="Builder",
        subtitle="Requirements, architecture, catalog, tasks, previews, and evidence",
        audience="Product engineers, tech leads, and solution architects",
        disclosure_level=DisclosureLevel.SECONDARY,
        visible_screens=[
            "overview",
            "projects",
            "environments",
            "tests",
            "reports",
            "previews",
            "product-viewer",
            "project-inbox",
            "software-galaxy",
            "intelligence-library",
            "assembly-floor",
        ],
        features=[
            ModeFeatureId.PLAIN_LANGUAGE_INTAKE,
            ModeFeatureId.RECOMMENDED_DEFAULTS,
            ModeFeatureId.CONSEQUENTIAL_CHOICES,
            ModeFeatureId.APPROVALS_AND_PROGRESS,
            ModeFeatureId.REQUIREMENTS_EDITOR,
            ModeFeatureId.ARCHITECTURE_WORKSPACE,
            ModeFeatureId.CAPABILITY_CATALOG,
            ModeFeatureId.TASK_PLANNER,
            ModeFeatureId.LIVE_PREVIEWS,
            ModeFeatureId.VERIFICATION_EVIDENCE,
        ],
        max_consequential_choices=None,
    ),
    ExperienceMode.EXPERT: ModeProfile(
        mode=ExperienceMode.EXPERT,
        label="Expert",
        subtitle="Logs, traces, model routing, configuration, API details, and advanced controls",
        audience="Platform engineers, SREs, and security reviewers",
        disclosure_level=DisclosureLevel.EXPERT,
        visible_screens=[
            "overview",
            "projects",
            "environments",
            "tests",
            "simulations",
            "security",
            "observability",
            "reports",
            "settings",
            "previews",
            "product-viewer",
            "project-inbox",
            "software-galaxy",
            "intelligence-library",
            "assembly-floor",
            "evolution-timeline",
            "agent-observatory",
        ],
        features=list(ModeFeatureId),
        max_consequential_choices=None,
    ),
}


def _context_checksum(context: WorkflowContextDraft) -> str:
    """Compute a deterministic SHA-256 digest of workflow context to verify zero loss."""
    canonical = json.dumps(context.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


class ExperienceModeEngine:
    """Unified engine managing Guided, Builder, and Expert mode sessions.

    Guarantees:
    1. All three modes share the exact same project state and RBAC permissions.
    2. Switching modes preserves 100% of user input and workflow context.
    3. Backend connectivity is evaluated uniformly—no feature is ever falsely
       available in any mode when its backend endpoint is disconnected.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._sessions: dict[str, ModeSessionState] = {}
        self._backend_status: dict[str, BackendConnectivityStatus] = {
            binding.api_endpoint: BackendConnectivityStatus.CONNECTED
            for binding in FEATURE_BINDINGS
        }

    def list_profiles(self) -> list[ModeProfile]:
        """Return ordered mode profiles: Guided, Builder, Expert."""
        return [
            MODE_PROFILES[ExperienceMode.GUIDED],
            MODE_PROFILES[ExperienceMode.BUILDER],
            MODE_PROFILES[ExperienceMode.EXPERT],
        ]

    def get_profile(self, mode: ExperienceMode) -> ModeProfile:
        """Return the canonical ModeProfile for the requested mode."""
        return MODE_PROFILES[mode]

    def get_or_create_session(
        self,
        project_id: str,
        *,
        role: Role = Role.DEVELOPER,
        is_project_member: bool = True,
        project_lifecycle_state: ProjectLifecycleState = ProjectLifecycleState.DRAFT,
        initial_mode: ExperienceMode = ExperienceMode.GUIDED,
    ) -> ModeSessionState:
        """Return the shared project session, creating it once if needed."""
        with self._lock:
            existing = self._sessions.get(project_id)
            if existing is not None:
                return existing.model_copy(deep=True)

            session = ModeSessionState(
                session_id=f"uxm-{uuid4().hex[:12]}",
                project_id=project_id,
                project_lifecycle_state=project_lifecycle_state,
                role=role,
                is_project_member=is_project_member,
                active_mode=initial_mode,
            )
            self._sessions[project_id] = session
            return session.model_copy(deep=True)

    def update_project_state(
        self,
        project_id: str,
        *,
        project_lifecycle_state: ProjectLifecycleState | None = None,
        role: Role | None = None,
        is_project_member: bool | None = None,
    ) -> ModeSessionState:
        """Update canonical project state or permissions shared by all modes."""
        with self._lock:
            session = self._sessions.get(project_id)
            if session is None:
                session = ModeSessionState(
                    session_id=f"uxm-{uuid4().hex[:12]}",
                    project_id=project_id,
                )
                self._sessions[project_id] = session

            if project_lifecycle_state is not None:
                session.project_lifecycle_state = project_lifecycle_state
            if role is not None:
                session.role = role
            if is_project_member is not None:
                session.is_project_member = is_project_member
            session.updated_at = datetime.now(UTC)
            return session.model_copy(deep=True)

    def update_context(
        self,
        project_id: str,
        update: WorkflowContextUpdateRequest,
    ) -> ModeSessionState:
        """Merge user input into the shared workflow context without erasing untouched fields."""
        with self._lock:
            session = self._sessions.get(project_id)
            if session is None:
                session = ModeSessionState(
                    session_id=f"uxm-{uuid4().hex[:12]}",
                    project_id=project_id,
                )
                self._sessions[project_id] = session

            ctx = session.context
            if update.active_screen_id is not None:
                ctx.active_screen_id = update.active_screen_id
            if update.active_journey_id is not None:
                ctx.active_journey_id = update.active_journey_id
            if update.intake_prompt is not None:
                ctx.intake_prompt = update.intake_prompt
            if update.project_name is not None:
                ctx.project_name = update.project_name
            if update.project_slug is not None:
                ctx.project_slug = update.project_slug
            if update.selected_choices is not None:
                ctx.selected_choices = {**ctx.selected_choices, **update.selected_choices}
            if update.pending_approval_ids is not None:
                ctx.pending_approval_ids = list(update.pending_approval_ids)
            if update.unsaved_form_fields is not None:
                ctx.unsaved_form_fields = {**ctx.unsaved_form_fields, **update.unsaved_form_fields}
            if update.selected_environment_id is not None:
                ctx.selected_environment_id = update.selected_environment_id
            if update.notes is not None:
                ctx.notes = update.notes

            session.updated_at = datetime.now(UTC)
            return session.model_copy(deep=True)

    def switch_mode(
        self,
        project_id: str,
        target_mode: ExperienceMode,
    ) -> ModeSessionState:
        """Switch experience mode while preserving project state, permissions, and context."""
        with self._lock:
            session = self._sessions.get(project_id)
            if session is None:
                session = ModeSessionState(
                    session_id=f"uxm-{uuid4().hex[:12]}",
                    project_id=project_id,
                )
                self._sessions[project_id] = session

            if session.active_mode != target_mode:
                checksum = _context_checksum(session.context)
                session.mode_switch_history.append(
                    ModeSwitchRecord(
                        from_mode=session.active_mode,
                        to_mode=target_mode,
                        context_checksum=checksum,
                    )
                )
                session.active_mode = target_mode
                session.updated_at = datetime.now(UTC)

            return session.model_copy(deep=True)

    def set_backend_connectivity(
        self,
        endpoint: str,
        status: BackendConnectivityStatus,
    ) -> dict[str, BackendConnectivityStatus]:
        """Update live connectivity for a backend endpoint (or '*' for all endpoints)."""
        with self._lock:
            if endpoint == "*":
                for key in list(self._backend_status):
                    self._backend_status[key] = status
            else:
                self._backend_status[endpoint] = status
            return dict(self._backend_status)

    def sync_connected_routes(
        self, registered_routes: set[str]
    ) -> dict[str, BackendConnectivityStatus]:
        """Mark features connected only when their backend endpoint exists in registered_routes."""
        with self._lock:
            for binding in FEATURE_BINDINGS:
                ep = binding.api_endpoint
                is_registered = ep in registered_routes or any(
                    route == ep or route.startswith(f"{ep}/") for route in registered_routes
                )
                self._backend_status[ep] = (
                    BackendConnectivityStatus.CONNECTED
                    if is_registered
                    else BackendConnectivityStatus.DISCONNECTED
                )
            return dict(self._backend_status)

    def get_projection(
        self,
        project_id: str,
        *,
        role: Role | None = None,
        is_project_member: bool | None = None,
        mode_override: ExperienceMode | None = None,
    ) -> ModeProjection:
        """Build the truthful ModeProjection for a project session."""
        with self._lock:
            session = self._sessions.get(project_id)
            if session is None:
                session = ModeSessionState(
                    session_id=f"uxm-{uuid4().hex[:12]}",
                    project_id=project_id,
                    role=role or Role.DEVELOPER,
                    is_project_member=True if is_project_member is None else is_project_member,
                    active_mode=mode_override or ExperienceMode.GUIDED,
                )
                self._sessions[project_id] = session
            else:
                if role is not None:
                    session.role = role
                if is_project_member is not None:
                    session.is_project_member = is_project_member
                if mode_override is not None and mode_override != session.active_mode:
                    self.switch_mode(project_id, mode_override)
                    session = self._sessions[project_id]

            profile = MODE_PROFILES[session.active_mode]
            active_rank = _MODE_RANK[session.active_mode]
            effective_permissions = sorted(
                [
                    perm
                    for perm in ROLE_PERMISSIONS[session.role]
                    if has_permission(
                        session.role,
                        perm,
                        is_project_member=session.is_project_member,
                    )
                ],
                key=lambda p: p.value,
            )

            evaluated: list[FeatureAvailability] = []
            for binding in FEATURE_BINDINGS:
                visible = _MODE_RANK[binding.min_mode] <= active_rank
                permitted = has_permission(
                    session.role,
                    binding.required_permission,
                    is_project_member=session.is_project_member,
                )
                endpoint_status = self._backend_status.get(
                    binding.api_endpoint,
                    BackendConnectivityStatus.DISCONNECTED,
                )
                backend_connected = endpoint_status == BackendConnectivityStatus.CONNECTED
                available = visible and permitted and backend_connected

                reason: str | None = None
                if not backend_connected:
                    reason = f"backend_{endpoint_status.value}"
                elif not permitted:
                    reason = f"permission_denied:{binding.required_permission.value}"
                elif not visible:
                    reason = f"requires_mode:{binding.min_mode.value}"

                evaluated.append(
                    FeatureAvailability(
                        feature_id=binding.feature_id,
                        label=binding.label,
                        description=binding.description,
                        category=binding.category,
                        api_endpoint=binding.api_endpoint,
                        required_permission=binding.required_permission,
                        visible_in_mode=visible,
                        permitted=permitted,
                        backend_connected=backend_connected,
                        available=available,
                        unavailable_reason=reason,
                    )
                )

            choices = [
                ConsequentialChoice(
                    choice_id=choice.choice_id,
                    label=choice.label,
                    plain_language_prompt=choice.plain_language_prompt,
                    options=list(choice.options),
                    recommended_default=choice.recommended_default,
                    selected_value=session.context.selected_choices.get(
                        choice.choice_id,
                        choice.recommended_default,
                    ),
                )
                for choice in GUIDED_CONSEQUENTIAL_CHOICES
            ]

            return ModeProjection(
                session=session.model_copy(deep=True),
                profile=profile,
                effective_permissions=effective_permissions,
                features=evaluated,
                available_feature_ids=[f.feature_id for f in evaluated if f.available],
                unavailable_features=[f for f in evaluated if not f.available],
                guided_defaults=list(GUIDED_RECOMMENDED_DEFAULTS),
                consequential_choices=choices,
                visible_screens=list(profile.visible_screens),
                backend_status=dict(self._backend_status),
                l3_reused_capabilities=L3_VERIFIED_CAPABILITIES,
            )

    def run_acceptance_audit(self) -> ModeAcceptanceAudit:
        """Verify all P6-02 acceptance criteria in an isolated sandbox engine."""
        violations: list[str] = []
        probe = ExperienceModeEngine()
        pid = "audit-p6-02"

        probe.get_or_create_session(
            pid,
            role=Role.PROJECT_ADMIN,
            is_project_member=True,
            project_lifecycle_state=ProjectLifecycleState.PLANNING,
            initial_mode=ExperienceMode.GUIDED,
        )
        probe.update_context(
            pid,
            WorkflowContextUpdateRequest(
                active_screen_id="projects",
                intake_prompt="Build an invoice reconciliation portal",
                project_name="Invoice Sync",
                project_slug="invoice-sync",
                selected_choices={"delivery_target": "Staging Environment"},
                pending_approval_ids=["apr-101"],
                unsaved_form_fields={"owner_team": "finops"},
                notes="Preserve across mode switches",
            ),
        )
        guided_proj = probe.get_projection(pid)
        before_checksum = _context_checksum(guided_proj.session.context)

        probe.switch_mode(pid, ExperienceMode.BUILDER)
        builder_proj = probe.get_projection(pid)
        probe.switch_mode(pid, ExperienceMode.EXPERT)
        expert_proj = probe.get_projection(pid)
        probe.switch_mode(pid, ExperienceMode.GUIDED)
        returned_proj = probe.get_projection(pid)

        # 1. Shared project state and permissions across all modes
        shared_state_ok = (
            guided_proj.session.project_lifecycle_state
            == builder_proj.session.project_lifecycle_state
            == expert_proj.session.project_lifecycle_state
            == ProjectLifecycleState.PLANNING
            and guided_proj.effective_permissions
            == builder_proj.effective_permissions
            == expert_proj.effective_permissions
        )
        if not shared_state_ok:
            violations.append("Project state or RBAC permissions diverged across modes.")

        # 2. Context preserved across mode switches
        context_ok = (
            before_checksum
            == _context_checksum(builder_proj.session.context)
            == _context_checksum(expert_proj.session.context)
            == _context_checksum(returned_proj.session.context)
        )
        if not context_ok:
            violations.append("Workflow context or user input was lost during mode switching.")

        # 3. No false availability when backend is disconnected
        probe.set_backend_connectivity("/api/v1/builds", BackendConnectivityStatus.DISCONNECTED)
        no_false_avail = True
        for mode in (ExperienceMode.GUIDED, ExperienceMode.BUILDER, ExperienceMode.EXPERT):
            probe.switch_mode(pid, mode)
            proj = probe.get_projection(pid)
            preview_feat = next(
                f for f in proj.features if f.feature_id == ModeFeatureId.LIVE_PREVIEWS
            )
            if preview_feat.available or preview_feat.backend_connected:
                no_false_avail = False
                violations.append(
                    f"Feature 'live_previews' was falsely available in '{mode.value}' while disconnected."
                )

        # 4. Mode completeness checks
        guided_required = {
            ModeFeatureId.PLAIN_LANGUAGE_INTAKE,
            ModeFeatureId.RECOMMENDED_DEFAULTS,
            ModeFeatureId.CONSEQUENTIAL_CHOICES,
            ModeFeatureId.APPROVALS_AND_PROGRESS,
        }
        builder_required = {
            ModeFeatureId.REQUIREMENTS_EDITOR,
            ModeFeatureId.ARCHITECTURE_WORKSPACE,
            ModeFeatureId.CAPABILITY_CATALOG,
            ModeFeatureId.TASK_PLANNER,
            ModeFeatureId.LIVE_PREVIEWS,
            ModeFeatureId.VERIFICATION_EVIDENCE,
        }
        expert_required = {
            ModeFeatureId.RAW_LOGS,
            ModeFeatureId.DISTRIBUTED_TRACES,
            ModeFeatureId.MODEL_ROUTING,
            ModeFeatureId.RUNTIME_CONFIGURATION,
            ModeFeatureId.API_DETAILS,
            ModeFeatureId.ADVANCED_CONTROLS,
        }

        guided_complete = guided_required.issubset(
            set(MODE_PROFILES[ExperienceMode.GUIDED].features)
        ) and (
            len(GUIDED_CONSEQUENTIAL_CHOICES)
            <= (MODE_PROFILES[ExperienceMode.GUIDED].max_consequential_choices or 0)
        )
        builder_complete = builder_required.issubset(
            set(MODE_PROFILES[ExperienceMode.BUILDER].features)
        )
        expert_complete = expert_required.issubset(
            set(MODE_PROFILES[ExperienceMode.EXPERT].features)
        )

        if not guided_complete:
            violations.append(
                "Guided mode is missing required capabilities or exceeds choice limit."
            )
        if not builder_complete:
            violations.append("Builder mode is missing required engineering capabilities.")
        if not expert_complete:
            violations.append("Expert mode is missing required diagnostic/control capabilities.")

        return ModeAcceptanceAudit(
            passed=len(violations) == 0,
            shared_project_state_and_permissions=shared_state_ok,
            context_preserved_across_mode_switches=context_ok,
            no_false_availability_when_backend_disconnected=no_false_avail,
            guided_mode_complete=guided_complete,
            builder_mode_complete=builder_complete,
            expert_mode_complete=expert_complete,
            violations=violations,
        )
