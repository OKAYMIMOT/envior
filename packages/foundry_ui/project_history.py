"""UI-13 — Project History engine, canonical state/timeline bridge & HTML renderer.

Reuses existing ENVIOR modules (`packages.common_models.project_state` and
`packages.foundry_ui.evolution_timeline`) and L3-verified ENVIOR capabilities
to provide a single-source-of-truth, chronologically filterable Project History
across Guided, Builder, and Expert modes.
"""

from __future__ import annotations

import hashlib
import html
import json
from datetime import UTC, datetime
from uuid import uuid4

from packages.common_models.project_history import (
    HistoryActorKind,
    HistoryEventCategory,
    HistoryEvidenceRef,
    HistoryExperienceMode,
    HistoryFilterQuery,
    HistoryObjectLink,
    HistoryRollbackPreview,
    HistorySortOrder,
    HistoryVerificationStatus,
    ProjectHistoryEvent,
    ProjectHistorySummary,
    RecordHistoryEventRequest,
)
from packages.common_models.project_state import (
    CanonicalProjectStateStore,
    EventSource,
    ProjectEvent,
    ProjectEventType,
)
from packages.foundry_ui.evolution_timeline import (
    ProjectEvolutionTimelineService,
    TimelineEvent,
    TimelineEventKind,
)

# L3-verified ENVIOR capabilities reused by UI-13 Project History (reuse-first; never rebuilt).
L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Containerized runtime blueprint serving Project History API & HTML views",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Structured Pydantic v2 schemas for history events, object links, and evidence",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI Control Plane API subsystem for /api/v1/ux/history/*",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Approval & rollback audit notification container blueprint",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Agent execution & handoff event schemas recorded in Project History",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Semantic capability/repository selection & memory provenance schemas",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Mode-aware progressive disclosure gating across Guided, Builder, and Expert",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Deployment, quota, and release billing audit integration patterns",
    },
}

_GENESIS_HASH = "0" * 64

_PROJECT_EVENT_CATEGORY_MAP: dict[ProjectEventType, HistoryEventCategory] = {
    ProjectEventType.PROJECT_CREATED: HistoryEventCategory.BRIEF_REQUIREMENT,
    ProjectEventType.CONTRACT_ATTACHED: HistoryEventCategory.BRIEF_REQUIREMENT,
    ProjectEventType.METADATA_UPDATED: HistoryEventCategory.BRIEF_REQUIREMENT,
    ProjectEventType.DISCOVERY_LINKED: HistoryEventCategory.CAPABILITY_SELECTION,
    ProjectEventType.WORKFLOW_ATTACHED: HistoryEventCategory.AGENT_EXECUTION,
    ProjectEventType.STATE_TRANSITIONED: HistoryEventCategory.DEPLOYMENT_ROLLBACK,
    ProjectEventType.STATE_MIGRATED: HistoryEventCategory.DEPLOYMENT_ROLLBACK,
    ProjectEventType.STATE_RECOVERED: HistoryEventCategory.DEPLOYMENT_ROLLBACK,
}

_TIMELINE_KIND_CATEGORY_MAP: dict[TimelineEventKind, HistoryEventCategory] = {
    TimelineEventKind.COMMIT: HistoryEventCategory.CODE_COMMIT,
    TimelineEventKind.DECISION: HistoryEventCategory.APPROVAL_DECISION,
    TimelineEventKind.REUSE: HistoryEventCategory.CAPABILITY_SELECTION,
    TimelineEventKind.FAILURE: HistoryEventCategory.VERIFICATION_TEST,
    TimelineEventKind.REPAIR: HistoryEventCategory.LEARNING_EVALUATION,
    TimelineEventKind.RELEASE: HistoryEventCategory.DEPLOYMENT_ROLLBACK,
}

_CATEGORY_ROUTE_HASH: dict[HistoryEventCategory, str] = {
    HistoryEventCategory.BRIEF_REQUIREMENT: "#/projects",
    HistoryEventCategory.BLUEPRINT_REVISION: "#/assembly-floor",
    HistoryEventCategory.CAPABILITY_SELECTION: "#/intelligence-library",
    HistoryEventCategory.AGENT_EXECUTION: "#/agent-observatory",
    HistoryEventCategory.CODE_COMMIT: "#/evolution-timeline",
    HistoryEventCategory.VERIFICATION_TEST: "#/tests",
    HistoryEventCategory.DEPLOYMENT_ROLLBACK: "#/previews",
    HistoryEventCategory.APPROVAL_DECISION: "#/overview",
    HistoryEventCategory.LEARNING_EVALUATION: "#/reports",
}


class ProjectHistoryValidationError(ValueError):
    """Raised when a Project History request violates integrity or filter rules."""


class ProjectHistoryNotFoundError(KeyError):
    """Raised when a requested project history event does not exist."""


def _compute_provenance_hash(
    *,
    event_id: str,
    project_id: str,
    category: HistoryEventCategory,
    title: str,
    actor: str,
    timestamp: datetime,
    project_version: int,
    object_id: str,
    prev_hash: str,
) -> str:
    payload = json.dumps(
        {
            "event_id": event_id,
            "project_id": project_id,
            "category": category.value,
            "title": title,
            "actor": actor,
            "timestamp": timestamp.isoformat(),
            "project_version": project_version,
            "object_id": object_id,
            "prev_hash": prev_hash,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _source_to_actor_kind(source: EventSource) -> HistoryActorKind:
    if source == EventSource.UI:
        return HistoryActorKind.HUMAN
    if source == EventSource.AGENT:
        return HistoryActorKind.AGENT
    return HistoryActorKind.SYSTEM


class ProjectHistoryEngine:
    """In-process canonical Project History engine with hash-chain integrity."""

    def __init__(self) -> None:
        self._events_by_project: dict[str, list[ProjectHistoryEvent]] = {}
        self._project_names: dict[str, str] = {}

    def record_event(
        self,
        project_id: str,
        request: RecordHistoryEventRequest,
        *,
        project_name: str | None = None,
    ) -> ProjectHistoryEvent:
        """Append a validated, hash-chained history event for a project."""
        pid = project_id.strip()
        if not pid:
            raise ProjectHistoryValidationError("project_id must not be empty.")
        if project_name:
            self._project_names[pid] = project_name.strip()

        events = self._events_by_project.setdefault(pid, [])
        event_id = request.event_id or f"hist-{uuid4().hex[:12]}"
        if any(existing.event_id == event_id for existing in events):
            raise ProjectHistoryValidationError(
                f"Duplicate event_id '{event_id}' for project '{pid}'."
            )

        current_max_version = max((e.project_version for e in events), default=0)
        version = (
            request.project_version
            if request.project_version is not None
            else current_max_version + 1
        )
        if request.rollback_target_version is not None and request.rollback_target_version >= version:
            raise ProjectHistoryValidationError(
                "rollback_target_version must be strictly less than project_version."
            )

        ts = request.timestamp or datetime.now(UTC)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=UTC)

        prev_hash = events[-1].provenance_hash if events else _GENESIS_HASH
        assert prev_hash is not None
        prov_hash = _compute_provenance_hash(
            event_id=event_id,
            project_id=pid,
            category=request.category,
            title=request.title,
            actor=request.actor,
            timestamp=ts,
            project_version=version,
            object_id=request.object_link.object_id,
            prev_hash=prev_hash,
        )

        event = ProjectHistoryEvent(
            event_id=event_id,
            project_id=pid,
            category=request.category,
            title=request.title,
            summary=request.summary,
            actor=request.actor,
            actor_kind=request.actor_kind,
            timestamp=ts,
            project_version=version,
            object_link=request.object_link,
            evidence=list(request.evidence),
            related_event_id=request.related_event_id,
            is_reversible=request.is_reversible,
            rollback_target_version=request.rollback_target_version,
            provenance_hash=prov_hash,
            prev_provenance_hash=prev_hash,
            metadata=dict(request.metadata),
        )
        events.append(event)
        return event

    def ingest_canonical_project_events(
        self,
        store: CanonicalProjectStateStore,
        project_id: str,
    ) -> list[ProjectHistoryEvent]:
        """Bridge append-only events from CanonicalProjectStateStore into Project History without duplicates."""
        canonical_events: list[ProjectEvent] = store.get_events(project_id)
        existing_ids = {e.event_id for e in self._events_by_project.get(project_id, [])}
        ingested: list[ProjectHistoryEvent] = []
        for ce in canonical_events:
            if ce.event_id in existing_ids:
                continue
            category = _PROJECT_EVENT_CATEGORY_MAP.get(
                ce.event_type, HistoryEventCategory.BRIEF_REQUIREMENT
            )
            title = ce.event_type.value.replace(".", " ").replace("_", " ").title()
            if ce.from_state and ce.to_state:
                summary = (
                    f"Lifecycle transition {ce.from_state.value} -> {ce.to_state.value} "
                    f"(seq {ce.seq})"
                )
            else:
                summary = f"Canonical project event {ce.event_type.value} (seq {ce.seq})"

            ev = self.record_event(
                project_id,
                RecordHistoryEventRequest(
                    event_id=ce.event_id,
                    category=category,
                    title=title,
                    summary=summary,
                    actor=ce.actor,
                    actor_kind=_source_to_actor_kind(ce.source),
                    timestamp=ce.timestamp,
                    project_version=ce.resulting_version,
                    object_link=HistoryObjectLink(
                        object_type="project_state",
                        object_id=f"{project_id}@v{ce.resulting_version}",
                        label=f"Project v{ce.resulting_version}",
                        route_hash=_CATEGORY_ROUTE_HASH[category],
                        api_href=f"/api/v1/projects/{project_id}",
                    ),
                    evidence=[
                        HistoryEvidenceRef(
                            evidence_id=f"ps-{ce.seq}",
                            source_kind="project_state_event",
                            source_ref=f"project_state:{project_id}:seq:{ce.seq}",
                            verification_status=HistoryVerificationStatus.PASS,
                            content_hash=ce.event_hash,
                        )
                    ],
                    is_reversible=ce.event_type
                    in {
                        ProjectEventType.STATE_TRANSITIONED,
                        ProjectEventType.CONTRACT_ATTACHED,
                    },
                    metadata={
                        "source": ce.source.value,
                        "event_type": ce.event_type.value,
                        "seq": str(ce.seq),
                    },
                ),
            )
            ingested.append(ev)
        return ingested

    def ingest_evolution_timeline(
        self,
        timeline_service: ProjectEvolutionTimelineService,
        project_id: str,
    ) -> list[ProjectHistoryEvent]:
        """Bridge events from ProjectEvolutionTimelineService into Project History without duplicates."""
        summary = timeline_service.get_timeline(project_id)
        existing_ids = {e.event_id for e in self._events_by_project.get(project_id, [])}
        ordered = sorted(summary.events, key=lambda e: (e.occurred_at, e.event_id))
        ingested: list[ProjectHistoryEvent] = []
        for te in ordered:
            if te.event_id in existing_ids:
                continue
            ingested.append(self._ingest_single_timeline_event(project_id, te))
        return ingested

    def _ingest_single_timeline_event(
        self, project_id: str, te: TimelineEvent
    ) -> ProjectHistoryEvent:
        category = _TIMELINE_KIND_CATEGORY_MAP[te.kind]
        verification_status = (
            HistoryVerificationStatus.FAIL
            if te.kind == TimelineEventKind.FAILURE
            else HistoryVerificationStatus.NOT_RUN
        )
        evidence: list[HistoryEvidenceRef] = []
        if te.source_ref:
            evidence.append(
                HistoryEvidenceRef(
                    source_kind=f"evolution_{te.kind.value}",
                    source_ref=te.source_ref,
                    commit_sha=te.source_ref if te.kind == TimelineEventKind.COMMIT else None,
                    verification_status=verification_status,
                )
            )
        return self.record_event(
            project_id,
            RecordHistoryEventRequest(
                event_id=te.event_id,
                category=category,
                title=te.title,
                summary=te.summary,
                actor=te.actor,
                actor_kind=HistoryActorKind.AGENT
                if "agent" in te.actor.lower()
                else HistoryActorKind.HUMAN,
                timestamp=te.occurred_at,
                object_link=HistoryObjectLink(
                    object_type=f"timeline_{te.kind.value}",
                    object_id=te.source_ref or te.event_id,
                    label=te.title,
                    route_hash=_CATEGORY_ROUTE_HASH[category],
                ),
                evidence=evidence,
                related_event_id=te.related_event_id,
                is_reversible=te.kind in {TimelineEventKind.RELEASE, TimelineEventKind.COMMIT},
                metadata=dict(te.metadata),
            ),
        )

    def verify_hash_chain(self, project_id: str) -> bool:
        """Verify the SHA-256 provenance hash chain for a project's history."""
        events = self._events_by_project.get(project_id, [])
        prev_hash = _GENESIS_HASH
        for ev in events:
            if ev.prev_provenance_hash != prev_hash:
                return False
            expected = _compute_provenance_hash(
                event_id=ev.event_id,
                project_id=ev.project_id,
                category=ev.category,
                title=ev.title,
                actor=ev.actor,
                timestamp=ev.timestamp,
                project_version=ev.project_version,
                object_id=ev.object_link.object_id,
                prev_hash=prev_hash,
            )
            if ev.provenance_hash != expected:
                return False
            prev_hash = expected
        return True

    def get_event(self, project_id: str, event_id: str) -> ProjectHistoryEvent:
        """Fetch a single project history event by ID."""
        for ev in self._events_by_project.get(project_id, []):
            if ev.event_id == event_id:
                return ev
        raise ProjectHistoryNotFoundError(
            f"History event '{event_id}' not found for project '{project_id}'."
        )

    def query_history(
        self,
        project_id: str,
        *,
        mode: HistoryExperienceMode = HistoryExperienceMode.BUILDER,
        filters: HistoryFilterQuery | None = None,
        project_name: str | None = None,
    ) -> ProjectHistorySummary:
        """Return a filtered, chronologically ordered Project History summary."""
        flt = filters or HistoryFilterQuery()
        all_events = list(self._events_by_project.get(project_id, []))
        resolved_name = (
            project_name.strip()
            if project_name
            else self._project_names.get(project_id, project_id)
        )

        # Compute facets across all canonical project events before filtering.
        counts_by_category: dict[str, int] = {cat.value: 0 for cat in HistoryEventCategory}
        actors_set: set[str] = set()
        versions_set: set[int] = set()
        for ev in all_events:
            counts_by_category[ev.category.value] = (
                counts_by_category.get(ev.category.value, 0) + 1
            )
            actors_set.add(ev.actor)
            versions_set.add(ev.project_version)

        filtered = self._apply_filters(all_events, flt)
        reverse = flt.order == HistorySortOrder.DESC
        filtered.sort(key=lambda e: (e.timestamp, e.project_version, e.event_id), reverse=reverse)

        filtered_total = len(filtered)
        page = filtered[flt.offset : flt.offset + flt.limit]
        projected = [self._project_for_mode(ev, mode) for ev in page]

        latest_version = max(versions_set, default=0)
        latest_event_at = max((e.timestamp for e in all_events), default=None)

        return ProjectHistorySummary(
            project_id=project_id,
            project_name=resolved_name,
            mode=mode,
            total_events=len(all_events),
            filtered_events=filtered_total,
            latest_project_version=latest_version,
            latest_event_at=latest_event_at,
            hash_chain_verified=self.verify_hash_chain(project_id),
            counts_by_category=counts_by_category,
            actors=sorted(actors_set),
            versions=sorted(versions_set, reverse=True),
            events=projected,
            l3_capabilities_reused=sorted(L3_VERIFIED_CAPABILITIES.keys()),
        )

    def preview_rollback(
        self,
        project_id: str,
        target_version: int,
    ) -> HistoryRollbackPreview:
        """Compute a truthful rollback impact preview without mutating project state."""
        all_events = list(self._events_by_project.get(project_id, []))
        if not all_events:
            return HistoryRollbackPreview(
                project_id=project_id,
                current_version=0,
                target_version=target_version,
                supported=False,
                requires_human_approval=True,
                reason="No project history recorded yet; nothing to roll back.",
            )

        current_version = max(e.project_version for e in all_events)
        if target_version >= current_version:
            raise ProjectHistoryValidationError(
                f"target_version ({target_version}) must be less than current_version ({current_version})."
            )

        checkpoints = [e for e in all_events if e.project_version == target_version]
        after = sorted(
            [e for e in all_events if e.project_version > target_version],
            key=lambda e: (e.timestamp, e.project_version),
            reverse=True,
        )
        reversible_checkpoint = next(
            (e for e in reversed(checkpoints) if e.is_reversible),
            checkpoints[-1] if checkpoints else None,
        )
        if reversible_checkpoint is None:
            return HistoryRollbackPreview(
                project_id=project_id,
                current_version=current_version,
                target_version=target_version,
                supported=False,
                requires_human_approval=True,
                reason=f"No recorded checkpoint exists for project version v{target_version}.",
                events_after_target=after,
            )

        supported = any(e.is_reversible for e in checkpoints)
        reason = (
            f"Reversible checkpoint found at v{target_version}; rolling back affects "
            f"{len(after)} subsequent event(s) and requires explicit human approval."
            if supported
            else (
                f"Version v{target_version} has no reversible checkpoint marked; "
                "automated rollback is unavailable."
            )
        )
        return HistoryRollbackPreview(
            project_id=project_id,
            current_version=current_version,
            target_version=target_version,
            supported=supported,
            requires_human_approval=True,
            reason=reason,
            events_after_target=after,
            target_checkpoint_event=reversible_checkpoint,
        )

    @staticmethod
    def _apply_filters(
        events: list[ProjectHistoryEvent], flt: HistoryFilterQuery
    ) -> list[ProjectHistoryEvent]:
        out: list[ProjectHistoryEvent] = []
        allowed_categories = set(flt.categories)
        actor_q = flt.actor.strip().lower() if flt.actor else None
        search_q = flt.search.strip().lower() if flt.search else None

        for ev in events:
            if allowed_categories and ev.category not in allowed_categories:
                continue
            if actor_q and actor_q not in ev.actor.lower():
                continue
            if flt.actor_kind is not None and ev.actor_kind != flt.actor_kind:
                continue
            if flt.project_version is not None and ev.project_version != flt.project_version:
                continue
            if flt.reversible_only and not ev.is_reversible:
                continue
            if flt.from_timestamp is not None and ev.timestamp < flt.from_timestamp:
                continue
            if flt.to_timestamp is not None and ev.timestamp > flt.to_timestamp:
                continue
            if search_q:
                haystack = " ".join(
                    [
                        ev.event_id,
                        ev.title,
                        ev.summary,
                        ev.actor,
                        ev.category.value,
                        ev.object_link.object_id,
                        ev.object_link.label,
                        " ".join(e.source_ref for e in ev.evidence),
                    ]
                ).lower()
                if search_q not in haystack:
                    continue
            out.append(ev)
        return out

    @staticmethod
    def _project_for_mode(
        ev: ProjectHistoryEvent, mode: HistoryExperienceMode
    ) -> ProjectHistoryEvent:
        """Project canonical event density for Guided/Builder/Expert without altering source truth."""
        if mode == HistoryExperienceMode.GUIDED:
            return ev.model_copy(
                update={
                    "metadata": {},
                    "prev_provenance_hash": None,
                }
            )
        if mode == HistoryExperienceMode.BUILDER:
            return ev.model_copy(update={"prev_provenance_hash": None})
        return ev


def render_project_history_html(summary: ProjectHistorySummary) -> str:
    """Render server-side ENVIOR dark-first HTML for UI-13 Project History (Stitch Canvas aligned)."""
    esc = html.escape
    chain_badge = (
        '<span class="pill pill-pass">Hash Chain Verified</span>'
        if summary.hash_chain_verified
        else '<span class="pill pill-fail">Hash Chain Unverified</span>'
    )

    category_pills = "".join(
        f'<span class="pill pill-neutral">{esc(cat)}: {count}</span>'
        for cat, count in summary.counts_by_category.items()
        if count > 0
    )

    if not summary.events:
        timeline_html = (
            '<div class="empty-state">No project history events recorded for the active filters.</div>'
        )
    else:
        rows: list[str] = []
        for ev in summary.events:
            evidence_html = "".join(
                f'<span class="mono-chip">{esc(ref.source_kind)}: {esc(ref.source_ref)} '
                f'[{esc(ref.verification_status.value)}]</span>'
                for ref in ev.evidence
            )
            hash_html = (
                f'<div class="meta-line mono">sha256: {esc(ev.provenance_hash[:16])}</div>'
                if ev.provenance_hash and summary.mode == HistoryExperienceMode.EXPERT
                else ""
            )
            link_html = (
                f'<a class="obj-link" href="{esc(ev.object_link.route_hash)}">'
                f'{esc(ev.object_link.label)} ({esc(ev.object_link.object_id)})</a>'
                if ev.object_link.route_hash
                else f'<span class="obj-link">{esc(ev.object_link.label)} ({esc(ev.object_link.object_id)})</span>'
            )
            rows.append(
                f"""
                <article class="history-card" data-category="{esc(ev.category.value)}">
                  <div class="card-top">
                    <span class="pill pill-accent">{esc(ev.category.value)}</span>
                    <span class="mono-chip">v{ev.project_version}</span>
                    <span class="meta-line">{esc(ev.actor)} ({esc(ev.actor_kind.value)})</span>
                    <time class="meta-line mono">{esc(ev.timestamp.isoformat())}</time>
                  </div>
                  <h3>{esc(ev.title)}</h3>
                  <p>{esc(ev.summary)}</p>
                  <div class="card-footer">
                    {link_html}
                    <div class="evidence-row">{evidence_html}</div>
                  </div>
                  {hash_html}
                </article>
                """
            )
        timeline_html = "\n".join(rows)

    return f"""<!doctype html>
<html lang="en" data-theme="dark">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>ENVIOR — Project History ({esc(summary.project_name)})</title>
  <style>
    :root {{
      --bg-canvas: #0b0c0e;
      --bg-surface: #14161a;
      --bg-elevated: #22262e;
      --border-subtle: #262a32;
      --text-primary: #f1f3f5;
      --text-secondary: #a1a8b3;
      --text-muted: #6b7280;
      --accent: #315c4b;
      --emerald: #10b981;
      --amber: #d97706;
      --rose: #f43f5e;
      --sky: #06b6d4;
    }}
    body {{
      margin: 0;
      padding: 24px;
      background: var(--bg-canvas);
      color: var(--text-primary);
      font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    }}
    .shell {{ max-width: 1200px; margin: 0 auto; display: flex; flex-direction: column; gap: 16px; }}
    .header {{
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: 12px;
      padding: 18px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 12px;
    }}
    .pill {{ padding: 3px 10px; border-radius: 999px; font-size: 11px; font-weight: 600; }}
    .pill-accent {{ background: var(--accent); color: #ffffff; }}
    .pill-pass {{ background: rgba(16,185,129,0.16); color: var(--emerald); }}
    .pill-fail {{ background: rgba(244,63,94,0.16); color: var(--rose); }}
    .pill-neutral {{ background: var(--bg-elevated); color: var(--text-secondary); }}
    .mono {{ font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; }}
    .mono-chip {{
      font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 11px;
      padding: 2px 8px;
      border-radius: 6px;
      background: var(--bg-elevated);
      color: var(--text-secondary);
    }}
    .history-card {{
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: 12px;
      padding: 16px 18px;
      display: flex;
      flex-direction: column;
      gap: 8px;
    }}
    .card-top, .card-footer, .evidence-row, .pill-row {{
      display: flex;
      align-items: center;
      flex-wrap: wrap;
      gap: 8px;
    }}
    .meta-line {{ color: var(--text-muted); font-size: 12px; }}
    .obj-link {{ color: var(--sky); text-decoration: none; font-size: 12.5px; font-weight: 500; }}
    .empty-state {{
      background: var(--bg-surface);
      border: 1px dashed var(--border-subtle);
      border-radius: 12px;
      padding: 28px;
      text-align: center;
      color: var(--text-secondary);
    }}
  </style>
</head>
<body>
  <main class="shell">
    <header class="header">
      <div>
        <h1 style="margin:0;font-size:18px;">Project History — {esc(summary.project_name)}</h1>
        <div class="meta-line mono">project_id={esc(summary.project_id)} · mode={esc(summary.mode.value)} · events={summary.filtered_events}/{summary.total_events} · latest=v{summary.latest_project_version}</div>
      </div>
      <div class="pill-row">{chain_badge}</div>
    </header>
    <section class="pill-row">{category_pills}</section>
    <section class="shell">{timeline_html}</section>
  </main>
</body>
</html>"""
