"""UI-14 — Connected Intelligence Environment Engine & Stitch-ready HTML Renderer.

Unifies Repository Explorer (UI-15), Capability Explorer (UI-16), Engineering
Memory (UI-17), Discovery Workbench (UI-18), and Shared Provenance (Section 8.5)
into a single evidence-centered workspace that preserves active project context
across Guided, Builder, and Expert modes.
"""

from __future__ import annotations

import html
import uuid
from typing import Any

from packages.common_models.intelligence_environment import (
    AttachCapabilityRequest,
    BlueprintCapabilityAttachment,
    CapabilitySummary,
    DiscoverySourceMode,
    DiscoverySummary,
    IntelligenceEnvironmentState,
    IntelligenceExperienceMode,
    IntelligenceOverviewMetrics,
    IntelligenceSearchHit,
    IntelligenceSearchRequest,
    IntelligenceSearchResponse,
    IntelligenceTab,
    MaturityDefinition,
    MaturityLevel,
    MemorySummary,
    MemoryValidationState,
    ProvenanceChainResponse,
    ProvenanceEntityKind,
    ProvenanceRecord,
    RepositoryAnalysisState,
    RepositorySummary,
)

# L3-verified ENVIOR capabilities reused by UI-14 (reuse-first; never rebuilt).
L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Containerized runtime blueprint serving the Intelligence Environment UI",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Structured Pydantic v2 contracts for repositories, capabilities, memory, discovery, and provenance",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI Control Plane API subsystem for /api/v1/ux/intelligence",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Notification and digest delivery blueprint for stale-source and conflict alerts",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Multi-agent attribution schemas for provenance actor/agent lineage",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Unified cross-catalog search hit and vector-ready retrieval contracts",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Progressive disclosure gating across Guided, Builder, and Expert modes",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Usage and outcome attribution patterns across project Blueprint attachments",
    },
}

_VERIFIED_MATURITY_LEVELS: frozenset[MaturityLevel] = frozenset(
    {MaturityLevel.L3, MaturityLevel.L4, MaturityLevel.L5}
)

MATURITY_DEFINITIONS: list[MaturityDefinition] = [
    MaturityDefinition(
        level=MaturityLevel.L0,
        label="L0 — Discovered",
        summary="Indexed from a repository or scan without contract validation or tests.",
        required_evidence=["source_repository", "source_commit"],
        score_alone_sufficient=False,
    ),
    MaturityDefinition(
        level=MaturityLevel.L1,
        label="L1 — Extracted",
        summary="Files and interfaces extracted with license detection; no execution proof yet.",
        required_evidence=["source_repository", "source_commit", "license", "source_files"],
        score_alone_sufficient=False,
    ),
    MaturityDefinition(
        level=MaturityLevel.L2,
        label="L2 — Contracted",
        summary="Formal interface contract and dependency declaration validated statically.",
        required_evidence=["formal_contract", "dependency_manifest", "static_checks"],
        score_alone_sufficient=False,
    ),
    MaturityDefinition(
        level=MaturityLevel.L3,
        label="L3 — Verified",
        summary="Independently tested in isolation with passing test and security scan evidence.",
        required_evidence=["isolated_test_pass", "security_scan_evidence", "pinned_commit"],
        score_alone_sufficient=False,
    ),
    MaturityDefinition(
        level=MaturityLevel.L4,
        label="L4 — Composed & Proven",
        summary="Reused in at least one composed project with passing end-to-end verification.",
        required_evidence=["isolated_test_pass", "prior_project_e2e_pass", "compatibility_record"],
        score_alone_sufficient=False,
    ),
    MaturityDefinition(
        level=MaturityLevel.L5,
        label="L5 — Production Hardened",
        summary="Repeated multi-project reuse with operational telemetry and regression history.",
        required_evidence=["multi_project_usage", "operational_telemetry", "regression_suite_pass"],
        score_alone_sufficient=False,
    ),
]

_MODE_DISCLOSED_SECTIONS: dict[IntelligenceExperienceMode, list[str]] = {
    IntelligenceExperienceMode.GUIDED: [
        "overview_metrics",
        "verified_recommendations",
        "project_context_banner",
        "plain_language_provenance",
    ],
    IntelligenceExperienceMode.BUILDER: [
        "overview_metrics",
        "verified_recommendations",
        "project_context_banner",
        "plain_language_provenance",
        "repository_explorer",
        "capability_explorer",
        "engineering_memory",
        "discovery_workbench",
        "compatibility_and_conflicts",
        "blueprint_attachments",
    ],
    IntelligenceExperienceMode.EXPERT: [
        "overview_metrics",
        "verified_recommendations",
        "project_context_banner",
        "plain_language_provenance",
        "repository_explorer",
        "capability_explorer",
        "engineering_memory",
        "discovery_workbench",
        "compatibility_and_conflicts",
        "blueprint_attachments",
        "raw_provenance_graph",
        "commit_and_analyzer_metadata",
        "maturity_evidence_matrix",
    ],
}


class IntelligenceNotFoundError(LookupError):
    """Raised when a requested intelligence entity or provenance record is missing."""


class IntelligenceValidationError(ValueError):
    """Raised when an operation violates truthfulness, maturity, or quarantine rules."""


class IntelligenceEnvironmentEngine:
    """In-memory canonical engine for UI-14 Intelligence Environment."""

    def __init__(self) -> None:
        self._repositories: dict[str, RepositorySummary] = {}
        self._capabilities: dict[str, CapabilitySummary] = {}
        self._memories: dict[str, MemorySummary] = {}
        self._discoveries: dict[str, DiscoverySummary] = {}
        self._provenance: dict[str, ProvenanceRecord] = {}
        self._entity_to_provenance: dict[str, str] = {}
        self._attachments: dict[str, BlueprintCapabilityAttachment] = {}

    def upsert_repository(self, repo: RepositorySummary) -> RepositorySummary:
        """Register or update a repository summary and record its provenance."""
        self._repositories[repo.repository_id] = repo
        prov_id = self._entity_to_provenance.get(
            repo.repository_id, f"prov-repo-{repo.repository_id}"
        )
        self._provenance[prov_id] = ProvenanceRecord(
            provenance_id=prov_id,
            entity_id=repo.repository_id,
            entity_kind=ProvenanceEntityKind.REPOSITORY,
            original_source=repo.source_url or f"{repo.source_host}/{repo.name}",
            exact_version_or_commit=repo.pinned_commit or "unpinned",
            license_and_constraints=f"{repo.license} ({repo.compliance_status})",
            extraction_or_analysis_version=repo.analyzer_version or "not_analyzed",
            evidence_and_tests=(
                [f"analysis_state:{repo.analysis_state.value}"]
                if repo.analysis_state == RepositoryAnalysisState.ANALYZED
                else []
            ),
            linked_entity_ids=list(repo.extracted_capability_ids),
            actor_or_agent="repository-ingestor",
        )
        self._entity_to_provenance[repo.repository_id] = prov_id
        return repo

    def upsert_capability(self, cap: CapabilitySummary) -> CapabilitySummary:
        """Register or update a capability, enforcing evidence-backed maturity."""
        if cap.maturity in _VERIFIED_MATURITY_LEVELS and not cap.maturity_evidence:
            raise IntelligenceValidationError(
                f"Capability '{cap.capability_id}' cannot claim maturity {cap.maturity.value} "
                "without explicit maturity_evidence (score alone is insufficient)."
            )
        self._capabilities[cap.capability_id] = cap
        prov_id = self._entity_to_provenance.get(cap.capability_id, f"prov-cap-{cap.capability_id}")
        linked: list[str] = []
        if cap.source_repository_id:
            linked.append(cap.source_repository_id)
        self._provenance[prov_id] = ProvenanceRecord(
            provenance_id=prov_id,
            entity_id=cap.capability_id,
            entity_kind=ProvenanceEntityKind.CAPABILITY,
            original_source=cap.source_repository_id or "unspecified-repository",
            exact_version_or_commit=cap.source_commit or "unpinned",
            license_and_constraints=cap.license,
            extraction_or_analysis_version="capability-extractor",
            evidence_and_tests=list(cap.maturity_evidence),
            compatibility_assessment=cap.compatibility_status,
            modifications_or_adapters=list(cap.missing_adapters),
            projects_using=list(cap.prior_project_usage),
            source_files=list(cap.source_files),
            linked_entity_ids=linked,
            actor_or_agent="capability-catalog",
        )
        self._entity_to_provenance[cap.capability_id] = prov_id
        return cap

    def upsert_memory(self, mem: MemorySummary) -> MemorySummary:
        """Register or update an engineering memory item, surfacing conflicts."""
        normalized = mem
        if mem.contradictions and mem.validation_state in {
            MemoryValidationState.PROPOSED,
            MemoryValidationState.VERIFIED,
        }:
            normalized = mem.model_copy(
                update={"validation_state": MemoryValidationState.CONTRADICTED}
            )
        self._memories[normalized.memory_id] = normalized
        prov_id = self._entity_to_provenance.get(
            normalized.memory_id, f"prov-mem-{normalized.memory_id}"
        )
        self._provenance[prov_id] = ProvenanceRecord(
            provenance_id=prov_id,
            entity_id=normalized.memory_id,
            entity_kind=ProvenanceEntityKind.MEMORY,
            original_source=normalized.source_project_id or "engineering-memory",
            exact_version_or_commit=normalized.version,
            evidence_and_tests=list(normalized.supporting_evidence),
            projects_using=list(normalized.applied_in_projects),
            outcomes_and_failures=list(normalized.contradictions),
            actor_or_agent="engineering-memory",
        )
        self._entity_to_provenance[normalized.memory_id] = prov_id
        return normalized

    def upsert_discovery(self, disc: DiscoverySummary) -> DiscoverySummary:
        """Register or update a Discovery Workbench opportunity record."""
        self._discoveries[disc.opportunity_id] = disc
        prov_id = self._entity_to_provenance.get(
            disc.opportunity_id, f"prov-disc-{disc.opportunity_id}"
        )
        self._provenance[prov_id] = ProvenanceRecord(
            provenance_id=prov_id,
            entity_id=disc.opportunity_id,
            entity_kind=ProvenanceEntityKind.DISCOVERY,
            original_source=f"discovery:{disc.source_mode.value}",
            exact_version_or_commit=disc.source_freshness,
            evidence_and_tests=list(disc.corroborating_evidence),
            outcomes_and_failures=list(disc.contradictory_evidence),
            projects_using=([disc.linked_brief_project_id] if disc.linked_brief_project_id else []),
            actor_or_agent="discovery-workbench",
        )
        self._entity_to_provenance[disc.opportunity_id] = prov_id
        return disc

    def attach_capability_to_blueprint(
        self, request: AttachCapabilityRequest
    ) -> BlueprintCapabilityAttachment:
        """Attach a non-quarantined capability to a project Blueprint with provenance."""
        cap = self._capabilities.get(request.capability_id)
        if cap is None:
            raise IntelligenceNotFoundError(
                f"Capability '{request.capability_id}' not found in Intelligence Environment."
            )
        if cap.quarantined:
            raise IntelligenceValidationError(
                f"Capability '{request.capability_id}' is quarantined and cannot be attached."
            )

        attachment_id = f"att-{uuid.uuid4().hex[:10]}"
        prov_id = f"prov-node-{request.architecture_node_id}"
        linked_ids = [cap.capability_id]
        if cap.source_repository_id:
            linked_ids.append(cap.source_repository_id)

        self._provenance[prov_id] = ProvenanceRecord(
            provenance_id=prov_id,
            entity_id=request.architecture_node_id,
            entity_kind=ProvenanceEntityKind.ARCHITECTURE_NODE,
            original_source=cap.source_repository_id or cap.capability_id,
            exact_version_or_commit=cap.source_commit or "unpinned",
            license_and_constraints=cap.license,
            extraction_or_analysis_version="blueprint-attachment",
            evidence_and_tests=list(cap.maturity_evidence),
            compatibility_assessment=cap.compatibility_status,
            modifications_or_adapters=(
                [request.adapter_notes] if request.adapter_notes else list(cap.missing_adapters)
            ),
            projects_using=[request.project_id],
            source_files=list(cap.source_files),
            linked_entity_ids=linked_ids,
            actor_or_agent=request.actor,
        )
        self._entity_to_provenance[request.architecture_node_id] = prov_id

        if request.project_id not in cap.prior_project_usage:
            updated_usage = [*cap.prior_project_usage, request.project_id]
            self._capabilities[cap.capability_id] = cap.model_copy(
                update={"prior_project_usage": updated_usage}
            )

        attachment = BlueprintCapabilityAttachment(
            attachment_id=attachment_id,
            project_id=request.project_id,
            architecture_node_id=request.architecture_node_id,
            capability_id=cap.capability_id,
            provenance_id=prov_id,
            source_repository_id=cap.source_repository_id,
            source_commit=cap.source_commit or "unpinned",
            license=cap.license,
            maturity=cap.maturity,
            adapter_notes=request.adapter_notes,
            actor=request.actor,
        )
        self._attachments[attachment_id] = attachment
        return attachment

    def resolve_provenance_chain(self, entity_id: str) -> ProvenanceChainResponse:
        """Trace an entity (e.g. architecture node or capability) to source and evidence."""
        root_prov_id = self._entity_to_provenance.get(entity_id)
        if root_prov_id is None or root_prov_id not in self._provenance:
            raise IntelligenceNotFoundError(f"No provenance record found for entity '{entity_id}'.")

        visited_entities: set[str] = set()
        queue: list[str] = [entity_id]
        chain: list[ProvenanceRecord] = []
        repos: list[RepositorySummary] = []
        caps: list[CapabilitySummary] = []
        warnings: list[str] = []

        while queue:
            current_id = queue.pop(0)
            if current_id in visited_entities:
                continue
            visited_entities.add(current_id)

            prov_id = self._entity_to_provenance.get(current_id)
            if prov_id and prov_id in self._provenance:
                rec = self._provenance[prov_id]
                chain.append(rec)
                if rec.exact_version_or_commit in {"", "unknown", "unpinned"}:
                    warnings.append(
                        f"Entity '{current_id}' lacks a pinned commit or immutable version."
                    )
                if not rec.evidence_and_tests:
                    warnings.append(f"Entity '{current_id}' has no linked verification evidence.")
                for linked_id in rec.linked_entity_ids:
                    if linked_id not in visited_entities:
                        queue.append(linked_id)

            if current_id in self._repositories:
                repos.append(self._repositories[current_id])
            if current_id in self._capabilities:
                caps.append(self._capabilities[current_id])

        related_projects = {p for rec in chain for p in rec.projects_using if p}
        related_memories = [
            m
            for m in self._memories.values()
            if m.memory_id in visited_entities
            or (m.source_project_id and m.source_project_id in related_projects)
            or any(p in related_projects for p in m.applied_in_projects)
        ]
        related_discoveries = [
            d
            for d in self._discoveries.values()
            if d.opportunity_id in visited_entities
            or (d.linked_brief_project_id and d.linked_brief_project_id in related_projects)
        ]

        return ProvenanceChainResponse(
            root_entity_id=entity_id,
            chain=chain,
            source_repositories=repos,
            capabilities=caps,
            related_memories=related_memories,
            related_discoveries=related_discoveries,
            completeness_warnings=warnings,
        )

    def search(self, request: IntelligenceSearchRequest) -> IntelligenceSearchResponse:
        """Unified cross-catalog search across all four Intelligence sub-views."""
        q = request.query.strip().lower()
        selected_tabs = (
            set(request.tabs)
            if request.tabs
            else {
                IntelligenceTab.REPOSITORIES,
                IntelligenceTab.CAPABILITIES,
                IntelligenceTab.MEMORY,
                IntelligenceTab.DISCOVERY,
            }
        )
        hits: list[IntelligenceSearchHit] = []

        if IntelligenceTab.REPOSITORIES in selected_tabs:
            for repo in self._repositories.values():
                if (
                    request.only_analyzed_repositories
                    and repo.analysis_state != RepositoryAnalysisState.ANALYZED
                ):
                    continue
                haystack = " ".join(
                    [
                        repo.repository_id,
                        repo.name,
                        repo.source_host,
                        repo.license,
                        *repo.languages,
                        *repo.frameworks,
                    ]
                ).lower()
                if q and q not in haystack:
                    continue
                hits.append(
                    IntelligenceSearchHit(
                        entity_id=repo.repository_id,
                        entity_kind=ProvenanceEntityKind.REPOSITORY,
                        title=repo.name,
                        subtitle=f"{repo.source_host} · {repo.license}",
                        status_badge=repo.analysis_state.value.upper(),
                        is_stale_or_conflicted=repo.analysis_state
                        in {RepositoryAnalysisState.STALE, RepositoryAnalysisState.FAILED},
                        provenance_id=self._entity_to_provenance.get(repo.repository_id),
                        metadata={"pinned_commit": repo.pinned_commit},
                    )
                )

        if IntelligenceTab.CAPABILITIES in selected_tabs:
            for cap in self._capabilities.values():
                if request.maturity is not None and cap.maturity != request.maturity:
                    continue
                haystack = " ".join(
                    [
                        cap.capability_id,
                        cap.name,
                        cap.summary,
                        cap.license,
                        *cap.languages,
                        *cap.frameworks,
                    ]
                ).lower()
                if q and q not in haystack:
                    continue
                hits.append(
                    IntelligenceSearchHit(
                        entity_id=cap.capability_id,
                        entity_kind=ProvenanceEntityKind.CAPABILITY,
                        title=cap.name,
                        subtitle=cap.summary or f"{cap.license} · {cap.compatibility_status}",
                        status_badge=(
                            f"{cap.maturity.value} (QUARANTINED)"
                            if cap.quarantined
                            else cap.maturity.value
                        ),
                        is_stale_or_conflicted=cap.quarantined,
                        provenance_id=self._entity_to_provenance.get(cap.capability_id),
                        metadata={
                            "maturity": cap.maturity.value,
                            "evidence_count": len(cap.maturity_evidence),
                        },
                    )
                )

        if IntelligenceTab.MEMORY in selected_tabs:
            for mem in self._memories.values():
                haystack = " ".join(
                    [
                        mem.memory_id,
                        mem.statement,
                        mem.context_and_applicability,
                        mem.source_project_id,
                    ]
                ).lower()
                if q and q not in haystack:
                    continue
                hits.append(
                    IntelligenceSearchHit(
                        entity_id=mem.memory_id,
                        entity_kind=ProvenanceEntityKind.MEMORY,
                        title=mem.statement[:90],
                        subtitle=mem.context_and_applicability
                        or f"Confidence {mem.confidence:.2f}",
                        status_badge=mem.validation_state.value.upper(),
                        is_stale_or_conflicted=mem.validation_state
                        in {MemoryValidationState.CONTRADICTED, MemoryValidationState.STALE},
                        provenance_id=self._entity_to_provenance.get(mem.memory_id),
                        metadata={
                            "confidence": mem.confidence,
                            "contradictions_count": len(mem.contradictions),
                        },
                    )
                )

        if IntelligenceTab.DISCOVERY in selected_tabs:
            for disc in self._discoveries.values():
                is_sim = disc.source_mode == DiscoverySourceMode.SIMULATED
                if is_sim and not request.include_simulated:
                    continue
                haystack = " ".join(
                    [
                        disc.opportunity_id,
                        disc.title,
                        disc.problem_statement,
                        *disc.hypotheses,
                    ]
                ).lower()
                if q and q not in haystack:
                    continue
                hits.append(
                    IntelligenceSearchHit(
                        entity_id=disc.opportunity_id,
                        entity_kind=ProvenanceEntityKind.DISCOVERY,
                        title=disc.title,
                        subtitle=disc.problem_statement[:120] or disc.source_freshness,
                        status_badge=f"{disc.source_mode.value.upper()} RESEARCH",
                        is_simulated=is_sim,
                        is_stale_or_conflicted=bool(disc.contradictory_evidence),
                        provenance_id=self._entity_to_provenance.get(disc.opportunity_id),
                        metadata={
                            "source_mode": disc.source_mode.value,
                            "source_count": disc.source_count,
                        },
                    )
                )

        simulated_hits = sum(1 for h in hits if h.is_simulated)
        return IntelligenceSearchResponse(
            query=request.query,
            total_hits=len(hits),
            simulated_hits=simulated_hits,
            hits=hits,
        )

    def get_state(
        self,
        *,
        tab: IntelligenceTab = IntelligenceTab.OVERVIEW,
        mode: IntelligenceExperienceMode = IntelligenceExperienceMode.BUILDER,
        project_id: str | None = None,
        query: str = "",
        include_simulated: bool = True,
    ) -> IntelligenceEnvironmentState:
        """Build the canonical Intelligence Environment state for the active view."""
        repos = list(self._repositories.values())
        caps = list(self._capabilities.values())
        mems = list(self._memories.values())
        discs = [
            d
            for d in self._discoveries.values()
            if include_simulated or d.source_mode != DiscoverySourceMode.SIMULATED
        ]
        attachments = (
            [a for a in self._attachments.values() if a.project_id == project_id]
            if project_id
            else list(self._attachments.values())
        )

        metrics = IntelligenceOverviewMetrics(
            repositories_total=len(repos),
            repositories_analyzed=sum(
                1 for r in repos if r.analysis_state == RepositoryAnalysisState.ANALYZED
            ),
            repositories_discovered_only=sum(
                1 for r in repos if r.analysis_state == RepositoryAnalysisState.DISCOVERED
            ),
            capabilities_total=len(caps),
            capabilities_l3_plus=sum(
                1 for c in caps if c.maturity in _VERIFIED_MATURITY_LEVELS and not c.quarantined
            ),
            capabilities_quarantined=sum(1 for c in caps if c.quarantined),
            memories_total=len(mems),
            memories_conflicted_or_stale=sum(
                1
                for m in mems
                if m.validation_state
                in {MemoryValidationState.CONTRADICTED, MemoryValidationState.STALE}
            ),
            discoveries_total=len(self._discoveries),
            discoveries_live=sum(
                1 for d in self._discoveries.values() if d.source_mode == DiscoverySourceMode.LIVE
            ),
            discoveries_simulated=sum(
                1
                for d in self._discoveries.values()
                if d.source_mode == DiscoverySourceMode.SIMULATED
            ),
            provenance_records_total=len(self._provenance),
            blueprint_attachments_total=len(attachments),
        )

        return IntelligenceEnvironmentState(
            active_tab=tab,
            experience_mode=mode,
            active_project_id=project_id,
            query=query,
            include_simulated=include_simulated,
            metrics=metrics,
            maturity_definitions=list(MATURITY_DEFINITIONS),
            repositories=repos,
            capabilities=caps,
            memories=mems,
            discoveries=discs,
            provenance_records=list(self._provenance.values()),
            blueprint_attachments=attachments,
            disclosed_sections=list(_MODE_DISCLOSED_SECTIONS[mode]),
            reused_l3_capabilities=dict(L3_VERIFIED_CAPABILITIES),
        )


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def render_intelligence_environment_html(state: IntelligenceEnvironmentState) -> str:
    """Render the dark-first Intelligence Environment HTML for Google Stitch Canvas."""
    tab_items = [
        (IntelligenceTab.OVERVIEW, "Overview"),
        (IntelligenceTab.REPOSITORIES, "Repository Explorer"),
        (IntelligenceTab.CAPABILITIES, "Capability Explorer"),
        (IntelligenceTab.MEMORY, "Engineering Memory"),
        (IntelligenceTab.DISCOVERY, "Discovery Workbench"),
        (IntelligenceTab.PROVENANCE, "Shared Provenance"),
    ]
    project_q = (
        f"&amp;project_id={_esc(state.active_project_id)}" if state.active_project_id else ""
    )
    aria_current = ' aria-current="page"'
    nav_html = "".join(
        f'<a class="tab-btn{" active" if t == state.active_tab else ""}" '
        f'href="?tab={t.value}&amp;mode={state.experience_mode.value}{project_q}"'
        f"{aria_current if t == state.active_tab else ''}>{label}</a>"
        for t, label in tab_items
    )

    project_banner = (
        f'<div class="context-banner" role="status">'
        f'Active Project Context: <span class="mono">{_esc(state.active_project_id)}</span> '
        f'· Mode: <span class="pill pill-accent">{_esc(state.experience_mode.value.upper())}</span>'
        f"</div>"
        if state.active_project_id
        else f'<div class="context-banner" role="status">'
        f"Global Intelligence Scope · Mode: "
        f'<span class="pill pill-accent">{_esc(state.experience_mode.value.upper())}</span>'
        f"</div>"
    )

    repo_rows = (
        "".join(
            f'<li class="item-row">'
            f"<div><strong>{_esc(r.name)}</strong> "
            f'<span class="mono muted">{_esc(r.source_host)} · {_esc(r.pinned_commit or "unpinned")}</span></div>'
            f'<span class="pill {"pill-emerald" if r.analysis_state == RepositoryAnalysisState.ANALYZED else "pill-amber"}">'
            f"{_esc(r.analysis_state.value.upper())}</span>"
            f"</li>"
            for r in state.repositories
        )
        or '<li class="empty-row">No repositories registered yet.</li>'
    )

    cap_rows = (
        "".join(
            f'<li class="item-row">'
            f"<div><strong>{_esc(c.name)}</strong> "
            f'<span class="mono muted">{_esc(c.license)} · evidence={len(c.maturity_evidence)}</span></div>'
            f'<span class="pill {"pill-rose" if c.quarantined else ("pill-emerald" if c.maturity in _VERIFIED_MATURITY_LEVELS else "pill-amber")}">'
            f"{_esc(c.maturity.value)}{' · QUARANTINED' if c.quarantined else ''}</span>"
            f"</li>"
            for c in state.capabilities
        )
        or '<li class="empty-row">No capabilities registered yet.</li>'
    )

    mem_rows = (
        "".join(
            f'<li class="item-row">'
            f"<div><strong>{_esc(m.statement)}</strong> "
            f'<span class="mono muted">conf={m.confidence:.2f} · conflicts={len(m.contradictions)}</span></div>'
            f'<span class="pill {"pill-rose" if m.validation_state in {MemoryValidationState.CONTRADICTED, MemoryValidationState.STALE} else "pill-sky"}">'
            f"{_esc(m.validation_state.value.upper())}</span>"
            f"</li>"
            for m in state.memories
        )
        or '<li class="empty-row">No engineering memory entries recorded yet.</li>'
    )

    disc_rows = (
        "".join(
            f'<li class="item-row">'
            f"<div><strong>{_esc(d.title)}</strong> "
            f'<span class="mono muted">sources={d.source_count} · freshness={_esc(d.source_freshness)}</span></div>'
            f'<span class="pill {"pill-amber" if d.source_mode == DiscoverySourceMode.SIMULATED else ("pill-emerald" if d.source_mode == DiscoverySourceMode.LIVE else "pill-muted")}">'
            f"{_esc(d.source_mode.value.upper())}</span>"
            f"</li>"
            for d in state.discoveries
        )
        or '<li class="empty-row">No discovery opportunities recorded yet.</li>'
    )

    maturity_rows = "".join(
        f'<tr><td class="mono">{_esc(d.level.value)}</td>'
        f"<td>{_esc(d.label)}</td>"
        f'<td class="mono muted">{_esc(", ".join(d.required_evidence))}</td></tr>'
        for d in state.maturity_definitions
    )

    m = state.metrics
    return f"""<!doctype html>
<html lang="en" data-theme="dark">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>ENVIOR — Intelligence Environment (UI-14)</title>
  <style>
    :root {{
      --bg-canvas: #0b0c0e;
      --bg-surface: #14161a;
      --bg-elevated: #22262e;
      --border-subtle: #262a32;
      --border-strong: #363c48;
      --text-primary: #f1f3f5;
      --text-secondary: #a1a8b3;
      --text-muted: #6b7280;
      --accent: #315c4b;
      --accent-hover: #3d725d;
      --emerald: #10b981;
      --amber: #d97706;
      --rose: #f43f5e;
      --sky: #06b6d4;
      --focus-ring: #06b6d4;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: var(--bg-canvas);
      color: var(--text-primary);
      font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      line-height: 1.5;
    }}
    .skip-link {{
      position: absolute; left: -999px; top: 8px; background: var(--accent); color: #fff;
      padding: 10px 14px; border-radius: 8px; z-index: 999; text-decoration: none;
    }}
    .skip-link:focus-visible {{ left: 16px; outline: 3px solid var(--focus-ring); outline-offset: 2px; }}
    header.topbar {{
      min-height: 58px; padding: 10px 24px; background: var(--bg-surface);
      border-bottom: 1px solid var(--border-subtle);
      display: flex; align-items: center; justify-content: space-between; gap: 16px; flex-wrap: wrap;
    }}
    .brand {{ font-size: 14px; font-weight: 700; letter-spacing: 0.04em; }}
    nav.tab-bar {{
      display: flex; gap: 8px; flex-wrap: wrap; padding: 12px 24px;
      background: var(--bg-surface); border-bottom: 1px solid var(--border-subtle);
    }}
    .tab-btn {{
      display: inline-flex; align-items: center; min-height: 44px; padding: 8px 14px;
      border-radius: 8px; border: 1px solid var(--border-subtle);
      background: var(--bg-elevated); color: var(--text-secondary);
      text-decoration: none; font-size: 13px; font-weight: 600;
    }}
    .tab-btn.active {{ background: var(--accent); border-color: var(--accent-hover); color: #fff; }}
    .tab-btn:focus-visible {{ outline: 3px solid var(--focus-ring); outline-offset: 2px; }}
    main {{ max-width: 1280px; margin: 0 auto; padding: 24px; display: flex; flex-direction: column; gap: 18px; }}
    .context-banner {{
      padding: 12px 16px; border-radius: 10px; background: var(--bg-surface);
      border: 1px solid var(--border-strong); font-size: 13px; color: var(--text-secondary);
    }}
    .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; }}
    .kpi-card, .panel {{
      background: var(--bg-surface); border: 1px solid var(--border-subtle);
      border-radius: 12px; padding: 18px;
    }}
    .kpi-label {{ font-size: 11px; text-transform: uppercase; letter-spacing: 0.06em; color: var(--text-secondary); }}
    .kpi-value {{ font-size: 24px; font-weight: 700; margin-top: 6px; }}
    .panel-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 16px; }}
    h1 {{ font-size: 20px; margin: 0; }}
    h2 {{ font-size: 15px; margin: 0 0 12px; }}
    .item-list {{ list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }}
    .item-row {{
      display: flex; align-items: center; justify-content: space-between; gap: 12px;
      padding: 10px 12px; border-radius: 8px; background: var(--bg-elevated);
      border: 1px solid var(--border-subtle); font-size: 13px;
    }}
    .empty-row {{ color: var(--text-muted); font-size: 13px; padding: 8px 0; }}
    .mono {{ font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; }}
    .muted {{ color: var(--text-secondary); }}
    .pill {{
      display: inline-flex; align-items: center; padding: 3px 10px; border-radius: 999px;
      font-size: 11px; font-weight: 600; white-space: nowrap;
    }}
    .pill-accent {{ background: var(--accent); color: #fff; }}
    .pill-emerald {{ background: rgba(16, 185, 129, 0.16); color: var(--emerald); }}
    .pill-amber {{ background: rgba(217, 119, 6, 0.18); color: var(--amber); }}
    .pill-rose {{ background: rgba(244, 63, 94, 0.18); color: var(--rose); }}
    .pill-sky {{ background: rgba(6, 182, 212, 0.18); color: var(--sky); }}
    .pill-muted {{ background: var(--bg-elevated); color: var(--text-secondary); }}
    table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
    th, td {{ text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--border-subtle); }}
    th {{ color: var(--text-secondary); font-size: 11px; text-transform: uppercase; }}
    @media (prefers-reduced-motion: reduce) {{
      * {{ animation-duration: 0.01ms !important; transition-duration: 0.01ms !important; scroll-behavior: auto !important; }}
    }}
    @media (max-width: 768px) {{
      main {{ padding: 16px; }}
      .panel-grid {{ grid-template-columns: 1fr; }}
    }}
  </style>
</head>
<body>
  <a class="skip-link" href="#main-content">Skip to main content</a>
  <header class="topbar">
    <div class="brand">ENVIOR · INTELLIGENCE ENVIRONMENT</div>
    <div class="mono muted">UI-14 · Provenance-Linked Knowledge Workspace</div>
  </header>
  <nav class="tab-bar" aria-label="Intelligence Environment Tabs">
    {nav_html}
  </nav>
  <main id="main-content">
    <h1>Connected Intelligence Environment</h1>
    {project_banner}
    <section class="kpi-grid" aria-label="Intelligence Summary Metrics">
      <div class="kpi-card">
        <div class="kpi-label">Repositories (Analyzed / Discovered)</div>
        <div class="kpi-value mono">{m.repositories_analyzed} / {m.repositories_discovered_only}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Capabilities (L3+ Verified / Total)</div>
        <div class="kpi-value mono">{m.capabilities_l3_plus} / {m.capabilities_total}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Memory (Conflicted or Stale / Total)</div>
        <div class="kpi-value mono">{m.memories_conflicted_or_stale} / {m.memories_total}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Discovery (Live / Simulated)</div>
        <div class="kpi-value mono">{m.discoveries_live} / {m.discoveries_simulated}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Provenance Records</div>
        <div class="kpi-value mono">{m.provenance_records_total}</div>
      </div>
    </section>
    <section class="panel-grid" aria-label="Connected Intelligence Catalogs">
      <article class="panel">
        <h2>Repository Explorer</h2>
        <ul class="item-list">{repo_rows}</ul>
      </article>
      <article class="panel">
        <h2>Capability Explorer</h2>
        <ul class="item-list">{cap_rows}</ul>
      </article>
      <article class="panel">
        <h2>Engineering Memory</h2>
        <ul class="item-list">{mem_rows}</ul>
      </article>
      <article class="panel">
        <h2>Discovery Workbench</h2>
        <ul class="item-list">{disc_rows}</ul>
      </article>
    </section>
    <section class="panel" aria-label="Documented Capability Maturity Definitions">
      <h2>Maturity Levels (L0–L5 Evidence Requirements)</h2>
      <table>
        <thead><tr><th>Level</th><th>Definition</th><th>Required Evidence</th></tr></thead>
        <tbody>{maturity_rows}</tbody>
      </table>
    </section>
  </main>
</body>
</html>"""
