"""UI-05 Home / Portfolio & UI-06 Project Workspace Shell Engine.

Reuses ENVIOR's canonical FoundryCommandCenter (P6-03) and WorkspaceShellEngine (UI-04)
to deliver an evidence-honest portfolio overview and 8-tab Project Workspace Shell
with zero fabricated progress or simulated live activity.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from packages.common_models.foundry_home import (
    FoundryCommandCenter,
    FoundryHomeSnapshot,
    RecoveryState,
)
from packages.common_models.home_portfolio_workspace import (
    ActionPriority,
    HomePortfolioSnapshot,
    NoticeSeverity,
    PortfolioProjectCard,
    ProgressCalculation,
    ProjectWorkspaceShellSnapshot,
    ProjectWorkspaceTab,
    ProjectWorkspaceTabSpec,
    RecentDecisionItem,
    SuggestedNextAction,
    SystemNotice,
    VerificationSummary,
)
from packages.common_models.project_state import ProjectLifecycleState

# L3-verified ENVIOR capabilities reused by UI-05 / UI-06 (reuse-first; never rebuilt).
L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Containerized runtime blueprint hosting the Home / Portfolio and Project Workspace Shell",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Structured Pydantic v2 contracts for portfolio cards, verification rollups, and workspace tabs",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI Control Plane API subsystem serving /api/v1/ux/home-portfolio and project workspace shell",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Notification & operational alert delivery blueprint backing Home system notices",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Multi-agent run & task state contracts surfaced in active runs and Workshop tab badges",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Semantic capability & provenance retrieval schemas linked from Blueprint and Intelligence",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Progressive disclosure gating for Guided / Builder / Expert tab visibility and controls",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Budget & cost telemetry attribution patterns reused in project health and Settings",
    },
}

_PRIORITY_ORDER: dict[ActionPriority, int] = {
    ActionPriority.CRITICAL: 0,
    ActionPriority.HIGH: 1,
    ActionPriority.MEDIUM: 2,
    ActionPriority.LOW: 3,
}


def _to_iso(value: Any) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, str) and value.strip():
        return value
    return datetime.now(UTC).isoformat()


def _derive_verification_summary(snap: FoundryHomeSnapshot | None) -> VerificationSummary:
    if snap is None:
        return VerificationSummary(passed=0, failed=0, not_run=0, unverified=0)

    failed = sum(
        1 for f in snap.recent_failures if f.recovery_state != RecoveryState.RECOVERED
    )
    passed = snap.completed_requirements + (1 if snap.last_verified_milestone else 0)
    unverified = len(snap.remaining_requirements)
    not_run = 0 if (passed > 0 or failed > 0) else max(0, unverified)
    if not_run > 0:
        unverified = 0
    return VerificationSummary(
        passed=passed,
        failed=failed,
        not_run=not_run,
        unverified=unverified,
    )


def _derive_progress(snap: FoundryHomeSnapshot | None) -> ProgressCalculation:
    if snap is None:
        return ProgressCalculation(
            completed_units=0,
            total_units=0,
            formula_explanation=(
                "No canonical requirements or verified milestones recorded yet; "
                "progress is unreported rather than estimated."
            ),
            source="unreported",
        )

    total_reqs = snap.total_requirements
    completed_reqs = snap.completed_requirements
    milestone_bonus = 1 if snap.last_verified_milestone is not None else 0

    if total_reqs > 0:
        return ProgressCalculation(
            completed_units=completed_reqs,
            total_units=total_reqs,
            formula_explanation=(
                f"{completed_reqs} of {total_reqs} canonical requirements verified "
                f"(derived from {snap.event_count} project events)."
            ),
            source="requirements_and_milestones",
        )

    if milestone_bonus > 0 and snap.last_verified_milestone is not None:
        return ProgressCalculation(
            completed_units=1,
            total_units=1,
            formula_explanation=(
                f"1 verified milestone recorded ('{snap.last_verified_milestone.label}') "
                f"with no open requirement backlog."
            ),
            source="requirements_and_milestones",
        )

    return ProgressCalculation(
        completed_units=0,
        total_units=0,
        formula_explanation=(
            "0 requirements and 0 verified milestones recorded; progress remains unreported."
        ),
        source="unreported",
    )


def _derive_next_action(
    project_id: str,
    snap: FoundryHomeSnapshot | None,
) -> SuggestedNextAction:
    if snap is None:
        return SuggestedNextAction(
            action_id=f"act-{project_id}-brief",
            project_id=project_id,
            title="Define project brief & requirements",
            rationale="Project has no canonical requirements or verification runs yet.",
            evidence_ref=f"project:{project_id}",
            priority=ActionPriority.MEDIUM,
            target_tab=ProjectWorkspaceTab.REQUIREMENTS,
            supported=True,
        )

    unrecovered = [
        f for f in snap.recent_failures if f.recovery_state != RecoveryState.RECOVERED
    ]
    if unrecovered:
        top = unrecovered[0]
        return SuggestedNextAction(
            action_id=f"act-{project_id}-recover-{top.failure_id}",
            project_id=project_id,
            title=f"Resolve failure: {top.summary}",
            rationale=top.recovery_action_hint or "Unrecovered failure blocks verification.",
            evidence_ref=f"failure:{top.failure_id}",
            priority=ActionPriority.CRITICAL,
            target_tab=ProjectWorkspaceTab.VERIFICATION,
            supported=True,
        )

    if snap.pending_approvals:
        apr = snap.pending_approvals[0]
        return SuggestedNextAction(
            action_id=f"act-{project_id}-approve-{apr.approval_id}",
            project_id=project_id,
            title=f"Review approval gate: {apr.title}",
            rationale=apr.reason or "Pending human approval is gating downstream execution.",
            evidence_ref=f"approval:{apr.approval_id}",
            priority=ActionPriority.HIGH,
            target_tab=ProjectWorkspaceTab.OVERVIEW,
            supported=True,
        )

    open_blockers = [b for b in snap.blockers if not b.resolved]
    if open_blockers:
        blk = open_blockers[0]
        return SuggestedNextAction(
            action_id=f"act-{project_id}-unblock-{blk.blocker_id}",
            project_id=project_id,
            title=f"Clear blocker: {blk.title}",
            rationale=blk.reason,
            evidence_ref=f"blocker:{blk.blocker_id}",
            priority=ActionPriority.HIGH,
            target_tab=ProjectWorkspaceTab.WORKSHOP,
            supported=True,
        )

    if snap.remaining_requirements:
        req = snap.remaining_requirements[0]
        return SuggestedNextAction(
            action_id=f"act-{project_id}-req-{req.requirement_id}",
            project_id=project_id,
            title=f"Implement & verify requirement: {req.title}",
            rationale=f"{len(snap.remaining_requirements)} requirement(s) remain unverified.",
            evidence_ref=f"requirement:{req.requirement_id}",
            priority=ActionPriority.MEDIUM,
            target_tab=ProjectWorkspaceTab.REQUIREMENTS,
            supported=True,
        )

    rec = snap.next_recommended_action
    return SuggestedNextAction(
        action_id=f"act-{project_id}-next",
        project_id=project_id,
        title=rec.title,
        rationale=rec.rationale,
        evidence_ref=f"events:{snap.event_count}",
        priority=ActionPriority.LOW,
        target_tab=ProjectWorkspaceTab.VERIFICATION,
        supported=True,
    )


def _derive_build_status(snap: FoundryHomeSnapshot | None) -> str:
    if snap is None:
        return "not_started"
    if any(f.recovery_state != RecoveryState.RECOVERED for f in snap.recent_failures):
        return "failed"
    if snap.active_work:
        return "running"
    if snap.queued_work:
        return "queued"
    if snap.last_verified_milestone is not None:
        return "verified"
    return "idle"


class HomePortfolioWorkspaceEngine:
    """Builds UI-05 Home / Portfolio and UI-06 Project Workspace Shell read models."""

    def __init__(self) -> None:
        self._active_tabs: dict[str, ProjectWorkspaceTab] = {}

    def get_active_tab(self, project_id: str) -> ProjectWorkspaceTab:
        return self._active_tabs.get(project_id, ProjectWorkspaceTab.OVERVIEW)

    def set_active_tab(
        self,
        project_id: str,
        tab: ProjectWorkspaceTab,
    ) -> ProjectWorkspaceTab:
        self._active_tabs[project_id] = tab
        return tab

    def build_home_portfolio(
        self,
        *,
        command_center: FoundryCommandCenter | None = None,
        db_projects: Sequence[Any] = (),
        status_filter: str | None = None,
        query: str | None = None,
    ) -> HomePortfolioSnapshot:
        """Aggregate canonical projects, runs, blockers, actions, notices, and decisions."""
        snapshots_by_id: dict[str, FoundryHomeSnapshot] = {}
        if command_center is not None:
            for home_snap in command_center.list_foundry_homes():
                snapshots_by_id[home_snap.project_id] = home_snap

        db_by_id: dict[str, Any] = {}
        for proj in db_projects:
            pid = str(getattr(proj, "id", ""))
            if pid:
                db_by_id[pid] = proj

        all_ids = sorted(set(snapshots_by_id.keys()) | set(db_by_id.keys()))
        cards: list[PortfolioProjectCard] = []
        actions: list[SuggestedNextAction] = []
        decisions: list[RecentDecisionItem] = []

        for pid in all_ids:
            snap: FoundryHomeSnapshot | None = snapshots_by_id.get(pid)
            db_proj = db_by_id.get(pid)

            name = (
                snap.project_name
                if snap is not None
                else str(getattr(db_proj, "name", pid))
            )
            slug = str(getattr(db_proj, "slug", pid))
            description = str(getattr(db_proj, "description", "") or "")
            lifecycle_state = (
                snap.lifecycle_state if snap is not None else ProjectLifecycleState.DRAFT
            )
            health_status = snap.health_status if snap is not None else "unverified"
            active_runs = len(snap.active_work) + len(snap.queued_work) if snap else 0
            open_blockers = (
                sum(1 for b in snap.blockers if not b.resolved) if snap else 0
            )
            pending_approvals = len(snap.pending_approvals) if snap else 0
            verification = _derive_verification_summary(snap)
            progress = _derive_progress(snap)
            next_action = _derive_next_action(pid, snap)
            last_activity = (
                _to_iso(snap.last_updated_at)
                if snap is not None
                else _to_iso(getattr(db_proj, "created_at", None))
            )

            card = PortfolioProjectCard(
                project_id=pid,
                name=name,
                slug=slug,
                description=description,
                lifecycle_state=lifecycle_state,
                health_status=health_status,
                active_runs_count=active_runs,
                open_blockers_count=open_blockers,
                pending_approvals_count=pending_approvals,
                verification=verification,
                progress=progress,
                last_activity_at=last_activity,
                next_recommended_action=next_action,
                workspace_route=f"#/projects/{pid}/overview",
                is_simulated=False,
            )

            if status_filter:
                sf = status_filter.strip().lower()
                if card.lifecycle_state.value.lower() != sf and card.health_status.lower() != sf:
                    continue
            if query:
                q = query.strip().lower()
                if q not in card.name.lower() and q not in card.slug.lower() and q not in card.project_id.lower():
                    continue

            cards.append(card)
            actions.append(next_action)

            if snap is not None and snap.last_verified_milestone is not None:
                ms = snap.last_verified_milestone
                decisions.append(
                    RecentDecisionItem(
                        decision_id=f"ms-{pid}-{ms.milestone_id}",
                        project_id=pid,
                        title=ms.label,
                        outcome="verified_milestone",
                        actor="verifier",
                        decided_at=_to_iso(ms.verified_at),
                        evidence_ref=ms.evidence_ref,
                    )
                )

        actions.sort(key=lambda a: (_PRIORITY_ORDER[a.priority], a.project_id))

        total_active_runs = sum(c.active_runs_count for c in cards)
        total_blockers = sum(c.open_blockers_count for c in cards)
        total_approvals = sum(c.pending_approvals_count for c in cards)

        notices: list[SystemNotice] = []
        if not cards:
            notices.append(
                SystemNotice(
                    notice_id="notice-empty-portfolio",
                    severity=NoticeSeverity.INFO,
                    title="No projects in portfolio",
                    message=(
                        "Create a project or start a Project Brief to populate "
                        "your ENVIOR portfolio. No demo fixtures are fabricated."
                    ),
                    source="home_portfolio",
                )
            )
        if total_blockers > 0:
            notices.append(
                SystemNotice(
                    notice_id="notice-open-blockers",
                    severity=NoticeSeverity.WARNING,
                    title=f"{total_blockers} open blocker(s) require attention",
                    message="Inspect blocked projects to review root cause and resolution steps.",
                    source="foundry_command_center",
                )
            )
        if total_approvals > 0:
            notices.append(
                SystemNotice(
                    notice_id="notice-pending-approvals",
                    severity=NoticeSeverity.INFO,
                    title=f"{total_approvals} approval gate(s) awaiting decision",
                    message="High-impact actions remain paused until explicitly approved.",
                    source="governance",
                )
            )

        return HomePortfolioSnapshot(
            projects=cards,
            total_projects=len(cards),
            active_runs_count=total_active_runs,
            open_blockers_count=total_blockers,
            pending_approvals_count=total_approvals,
            suggested_next_actions=actions[:10],
            system_notices=notices,
            recent_decisions=decisions[:10],
            has_simulated_data=False,
        )

    def build_project_workspace_shell(
        self,
        *,
        project_id: str,
        active_tab: ProjectWorkspaceTab | None = None,
        experience_mode: str = "guided",
        command_center: FoundryCommandCenter | None = None,
        db_project: Any | None = None,
    ) -> ProjectWorkspaceShellSnapshot | None:
        """Build the UI-06 Project Workspace Shell snapshot for a single project."""
        snap: FoundryHomeSnapshot | None = None
        if command_center is not None:
            try:
                snap = command_center.get_foundry_home(project_id)
            except Exception:
                snap = None

        if snap is None and db_project is None:
            return None

        resolved_tab = active_tab or self.get_active_tab(project_id)
        self._active_tabs[project_id] = resolved_tab

        name = (
            snap.project_name
            if snap is not None
            else str(getattr(db_project, "name", project_id))
        )
        purpose = str(getattr(db_project, "description", "") or "")
        lifecycle_state = (
            snap.lifecycle_state if snap is not None else ProjectLifecycleState.DRAFT
        )
        current_version = (
            f"v{snap.version}.0-canonical" if snap is not None else "v0.1.0-draft"
        )
        progress = _derive_progress(snap)
        verification = _derive_verification_summary(snap)
        open_blockers = sum(1 for b in snap.blockers if not b.resolved) if snap else 0
        pending_approvals = len(snap.pending_approvals) if snap else 0
        active_work_count = len(snap.active_work) + len(snap.queued_work) if snap else 0
        req_count = snap.total_requirements if snap else 0
        event_count = snap.event_count if snap else 0
        build_status = _derive_build_status(snap)
        next_action = _derive_next_action(project_id, snap)

        success_criteria = (
            [r.title for r in snap.remaining_requirements[:5]]
            if snap and snap.remaining_requirements
            else []
        )

        ver_tone = (
            "rose"
            if verification.failed > 0
            else "emerald"
            if verification.overall_status.value == "PASS"
            else "amber"
        )

        tabs = [
            ProjectWorkspaceTabSpec(
                tab=ProjectWorkspaceTab.OVERVIEW,
                label="Overview",
                description="Lifecycle state, derived progress, blockers, verification rollup, and next action.",
                available=True,
                badge_count=open_blockers + pending_approvals,
                badge_tone="rose" if open_blockers > 0 else "amber" if pending_approvals > 0 else "default",
                min_mode="guided",
                canonical_route=f"#/projects/{project_id}/overview",
            ),
            ProjectWorkspaceTabSpec(
                tab=ProjectWorkspaceTab.REQUIREMENTS,
                label="Requirements",
                description="Searchable requirements, acceptance criteria, and code-to-test traceability.",
                available=True,
                badge_count=req_count,
                badge_tone="sky" if req_count > 0 else "default",
                min_mode="guided",
                canonical_route=f"#/projects/{project_id}/requirements",
            ),
            ProjectWorkspaceTabSpec(
                tab=ProjectWorkspaceTab.BLUEPRINT,
                label="Blueprint",
                description="Interactive architecture model, boundaries, and reused L3 capabilities.",
                available=True,
                badge_count=0,
                badge_tone="default",
                min_mode="builder",
                canonical_route=f"#/projects/{project_id}/blueprint",
            ),
            ProjectWorkspaceTabSpec(
                tab=ProjectWorkspaceTab.WORKSHOP,
                label="Workshop",
                description="Task plan, code/build execution, and active agent work items.",
                available=True,
                badge_count=active_work_count,
                badge_tone="sky" if active_work_count > 0 else "default",
                min_mode="builder",
                canonical_route=f"#/projects/{project_id}/workshop",
            ),
            ProjectWorkspaceTabSpec(
                tab=ProjectWorkspaceTab.PREVIEW,
                label="Preview",
                description="Live local or sandbox preview environment for the project.",
                available=True,
                badge_count=0,
                badge_tone="default",
                min_mode="guided",
                canonical_route=f"#/projects/{project_id}/preview",
            ),
            ProjectWorkspaceTabSpec(
                tab=ProjectWorkspaceTab.VERIFICATION,
                label="Verification",
                description="Independent test, security, and gate evidence (NOT_RUN is never PASS).",
                available=True,
                badge_count=verification.failed if verification.failed > 0 else verification.passed,
                badge_tone=ver_tone,
                min_mode="guided",
                canonical_route=f"#/projects/{project_id}/verification",
            ),
            ProjectWorkspaceTabSpec(
                tab=ProjectWorkspaceTab.HISTORY,
                label="History",
                description="Append-only canonical project events, milestones, and release history.",
                available=True,
                badge_count=event_count,
                badge_tone="default",
                min_mode="builder",
                canonical_route=f"#/projects/{project_id}/history",
            ),
            ProjectWorkspaceTabSpec(
                tab=ProjectWorkspaceTab.SETTINGS,
                label="Settings",
                description="Project configuration, budgets, integrations, and governance policies.",
                available=True,
                badge_count=0,
                badge_tone="default",
                min_mode="expert",
                canonical_route=f"#/projects/{project_id}/settings",
            ),
        ]

        return ProjectWorkspaceShellSnapshot(
            project_id=project_id,
            name=name,
            purpose=purpose,
            lifecycle_state=lifecycle_state,
            current_version=current_version,
            active_tab=resolved_tab,
            tabs=tabs,
            brief_summary=purpose or f"Canonical workspace for {name}.",
            success_criteria=success_criteria,
            progress=progress,
            active_blockers_count=open_blockers,
            pending_approvals_count=pending_approvals,
            build_status=build_status,
            verification=verification,
            recent_activity_count=event_count,
            next_recommended_action=next_action,
            experience_mode=experience_mode,
            canonical_event_count=event_count,
            is_simulated=False,
        )
