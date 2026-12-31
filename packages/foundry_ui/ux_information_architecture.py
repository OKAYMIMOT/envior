"""P6-01 — UX Information Architecture & User Journeys Engine.

Simplifies ENVIOR's product surface before adding new screens by defining:
- 5 consolidated navigation groups (removing redundant nav & duplicate status surfaces)
- 10 canonical user journey maps with one clear primary action per step
- Progressive disclosure views (PRIMARY -> SECONDARY -> EXPERT)
- Automated IA acceptance audit verifying every P6-01 gate
"""

from __future__ import annotations

from packages.common_models.ux_information_architecture import (
    ConsolidationRule,
    DisclosureLevel,
    ExperienceMode,
    InformationArchitectureAudit,
    InformationArchitectureRouteMap,
    JourneyId,
    JourneyStep,
    NavigationGroup,
    PrimaryAction,
    ProgressiveDisclosureLayer,
    ProgressiveJourneyView,
    ProgressiveStepView,
    RouteMapAudit,
    RouteMapEntry,
    RouteMigrationDisposition,
    ScreenDefinition,
    TargetDestination,
    UserJourneyMap,
    UXInformationArchitecture,
)

# L3-verified ENVIOR capabilities reused by P6-01 (reuse-first; never rebuilt).
L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Containerized runtime blueprint for serving UX IA & dashboard assets",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Structured Pydantic v2 validation for journeys, screens, and audit gates",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI Control Plane API subsystem for /api/v1/ux/information-architecture",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Approval & milestone notification container blueprint in user journeys",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Multi-agent handoff & observatory telemetry schemas for build monitoring",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Semantic capability search & catalog retrieval schemas",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Progressive disclosure & feature-flag gating across Guided/Builder/Expert modes",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Budget, quota, and delivery-tier API integration patterns",
    },
}


def _build_canonical_screens() -> list[ScreenDefinition]:
    """Build the simplified, task-mapped ENVIOR screen registry."""
    return [
        ScreenDefinition(
            screen_id="overview",
            label="Command Center",
            route_hash="#/overview",
            nav_group=NavigationGroup.HOME,
            primary_user_task="Orient on current workspace health, active blockers, and the single next recommended action.",
            supported_journeys=[
                JourneyId.FIRST_TIME_USER,
                JourneyId.MONITOR_AUTONOMOUS_BUILD,
                JourneyId.IMPROVE_ENVIOR,
            ],
            canonical_status_surface="workspace_command_status",
            min_disclosure=DisclosureLevel.PRIMARY,
            api_endpoints=["/health", "/api/v1/projects", "/api/v1/ux/information-architecture"],
        ),
        ScreenDefinition(
            screen_id="projects",
            label="Project Brief Studio",
            route_hash="#/projects",
            nav_group=NavigationGroup.BUILD,
            primary_user_task="Create a new project contract or import an existing repository for analysis.",
            supported_journeys=[
                JourneyId.FIRST_TIME_USER,
                JourneyId.CREATE_NEW_PROJECT,
                JourneyId.ANALYZE_EXISTING_REPO,
            ],
            canonical_status_surface="project_contract_status",
            min_disclosure=DisclosureLevel.PRIMARY,
            api_endpoints=["/api/v1/projects", "/api/v1/templates", "/api/v1/intelligence/ingest"],
        ),
        ScreenDefinition(
            screen_id="intelligence-library",
            label="Capability Catalog",
            route_hash="#/intelligence-library",
            nav_group=NavigationGroup.DISCOVER,
            primary_user_task="Search, filter, and compare L3-verified reusable capabilities before writing new code.",
            supported_journeys=[
                JourneyId.FIRST_TIME_USER,
                JourneyId.EXPLORE_CATALOG,
                JourneyId.INSPECT_SOURCE_PROVENANCE,
            ],
            canonical_status_surface="catalog_maturity_status",
            min_disclosure=DisclosureLevel.PRIMARY,
            api_endpoints=["/api/v1/catalog/capabilities", "/api/v1/capabilities"],
        ),
        ScreenDefinition(
            screen_id="software-galaxy",
            label="Software Galaxy & DNA",
            route_hash="#/software-galaxy",
            nav_group=NavigationGroup.DISCOVER,
            primary_user_task="Inspect repository Software DNA, dependency graphs, and immutable source commit provenance.",
            supported_journeys=[
                JourneyId.ANALYZE_EXISTING_REPO,
                JourneyId.EXPLORE_CATALOG,
                JourneyId.INSPECT_SOURCE_PROVENANCE,
            ],
            canonical_status_surface="provenance_graph_status",
            min_disclosure=DisclosureLevel.SECONDARY,
            api_endpoints=["/api/v1/knowledge-graph", "/api/v1/evidence/claim-graph"],
        ),
        ScreenDefinition(
            screen_id="assembly-floor",
            label="Architecture & Assembly",
            route_hash="#/assembly-floor",
            nav_group=NavigationGroup.BUILD,
            primary_user_task="Compare architecture options, verify compatibility, and approve the composition blueprint.",
            supported_journeys=[
                JourneyId.CREATE_NEW_PROJECT,
                JourneyId.APPROVE_ARCHITECTURE,
                JourneyId.IMPROVE_ENVIOR,
            ],
            canonical_status_surface="architecture_approval_status",
            min_disclosure=DisclosureLevel.PRIMARY,
            api_endpoints=["/api/v1/architecture/options", "/api/v1/factory/assemble"],
        ),
        ScreenDefinition(
            screen_id="agent-observatory",
            label="Build & Agent Observatory",
            route_hash="#/agent-observatory",
            nav_group=NavigationGroup.BUILD,
            primary_user_task="Monitor live autonomous build stages, agent tasks, budget burn, and pause/resume controls.",
            supported_journeys=[
                JourneyId.MONITOR_AUTONOMOUS_BUILD,
                JourneyId.IMPROVE_ENVIOR,
            ],
            canonical_status_surface="autonomous_build_status",
            min_disclosure=DisclosureLevel.SECONDARY,
            api_endpoints=["/api/v1/jobs", "/api/v1/commands"],
        ),
        ScreenDefinition(
            screen_id="tests",
            label="Verification Center",
            route_hash="#/tests",
            nav_group=NavigationGroup.VERIFY,
            primary_user_task="Inspect test, browser, performance, security, and fault-injection failures and trigger repairs.",
            supported_journeys=[
                JourneyId.MONITOR_AUTONOMOUS_BUILD,
                JourneyId.REVIEW_FAILED_VERIFICATION,
                JourneyId.IMPROVE_ENVIOR,
            ],
            canonical_status_surface="verification_gate_status",
            min_disclosure=DisclosureLevel.PRIMARY,
            api_endpoints=[
                "/api/v1/testing/browser-verification",
                "/api/v1/testing/performance-verification",
                "/api/v1/testing/fault-injection",
            ],
        ),
        ScreenDefinition(
            screen_id="reports",
            label="Evidence & Release Dossier",
            route_hash="#/reports",
            nav_group=NavigationGroup.VERIFY,
            primary_user_task="Review reproducible release decision dossiers, source provenance chains, and sign-off waivers.",
            supported_journeys=[
                JourneyId.REVIEW_FAILED_VERIFICATION,
                JourneyId.INSPECT_SOURCE_PROVENANCE,
                JourneyId.EXPORT_DELIVER_PROJECT,
            ],
            canonical_status_surface="release_dossier_status",
            min_disclosure=DisclosureLevel.PRIMARY,
            api_endpoints=[
                "/api/v1/testing/release-dossier/evaluate",
                "/api/v1/testing/release-dossier/dossiers",
            ],
        ),
        ScreenDefinition(
            screen_id="previews",
            label="Delivery & Live Previews",
            route_hash="#/previews",
            nav_group=NavigationGroup.OPERATE,
            primary_user_task="Verify live preview deployments and export or deliver the verified project package.",
            supported_journeys=[
                JourneyId.EXPORT_DELIVER_PROJECT,
            ],
            canonical_status_surface="delivery_preview_status",
            min_disclosure=DisclosureLevel.PRIMARY,
            api_endpoints=["/api/v1/lab/environments", "/api/v1/foundry/projects"],
        ),
        ScreenDefinition(
            screen_id="evolution-timeline",
            label="Self-Improvement & Evolution",
            route_hash="#/evolution-timeline",
            nav_group=NavigationGroup.OPERATE,
            primary_user_task="Propose, sandbox-test, and review gated improvements to ENVIOR itself.",
            supported_journeys=[
                JourneyId.IMPROVE_ENVIOR,
            ],
            canonical_status_surface="evolution_pipeline_status",
            min_disclosure=DisclosureLevel.EXPERT,
            api_endpoints=["/api/v1/builder/runs", "/api/v1/memory/entries"],
        ),
        ScreenDefinition(
            screen_id="settings",
            label="Workspace & Access Settings",
            route_hash="#/settings",
            nav_group=NavigationGroup.OPERATE,
            primary_user_task="Configure API credentials, RBAC permissions, budget quotas, and progressive disclosure mode.",
            supported_journeys=[
                JourneyId.FIRST_TIME_USER,
                JourneyId.EXPORT_DELIVER_PROJECT,
            ],
            canonical_status_surface="workspace_settings_status",
            min_disclosure=DisclosureLevel.SECONDARY,
            api_endpoints=["/api/v1/auth/me", "/health"],
        ),
    ]


def _build_consolidation_rules() -> list[ConsolidationRule]:
    """Document redundant navigation and duplicate status surfaces consolidated by P6-01."""
    return [
        ConsolidationRule(
            rule_id="CONSOL-01",
            legacy_surface="Separate 'Environments' top-level nav tab duplicating preview deployment status",
            surface_kind="redundant_navigation",
            consolidated_into_screen_id="previews",
            reason="Users think in terms of live previews and deliverables rather than raw environment records.",
        ),
        ConsolidationRule(
            rule_id="CONSOL-02",
            legacy_surface="Separate 'Simulations' and 'Security' top-level nav tabs duplicating verification gates",
            surface_kind="redundant_navigation",
            consolidated_into_screen_id="tests",
            reason="All verification evidence (unit, browser, security, performance, fault injection) belongs in one Verification Center.",
        ),
        ConsolidationRule(
            rule_id="CONSOL-03",
            legacy_surface="Separate 'Observability' top-level nav tab duplicating agent/build telemetry",
            surface_kind="redundant_navigation",
            consolidated_into_screen_id="agent-observatory",
            reason="Live build progress, audit events, and agent traces share one observatory surface with progressive disclosure.",
        ),
        ConsolidationRule(
            rule_id="CONSOL-04",
            legacy_surface="Duplicate 'Project Inbox' status widget repeating Overview active queue banner",
            surface_kind="duplicate_status_surface",
            consolidated_into_screen_id="overview",
            reason="Command Center owns the single canonical workspace status and next-recommended-action surface.",
        ),
        ConsolidationRule(
            rule_id="CONSOL-05",
            legacy_surface="Separate 'Product Viewer' nav item duplicating live preview launch",
            surface_kind="redundant_navigation",
            consolidated_into_screen_id="previews",
            reason="Embedded product preview opens directly inside Delivery & Live Previews once verification passes.",
        ),
    ]


def _build_canonical_journeys() -> list[UserJourneyMap]:
    """Build all 10 canonical P6-01 user journey maps."""
    return [
        # 1. First-time user
        UserJourneyMap(
            journey_id=JourneyId.FIRST_TIME_USER,
            title="First-Time User Onboarding",
            persona="New Builder or Product Lead",
            objective="Understand ENVIOR's foundry workflow and launch a first project or repo audit without reading internal docs.",
            recommended_mode=ExperienceMode.GUIDED,
            entry_screen_id="overview",
            completion_outcome="User has verified workspace readiness and started their first project brief.",
            steps=[
                JourneyStep(
                    step_id="ftu-1",
                    order=1,
                    title="Orient in Command Center",
                    user_goal="Confirm control-plane health and pick a starting path.",
                    screen_id="overview",
                    primary_action=PrimaryAction(
                        action_id="start-first-project",
                        label="Start Your First Project",
                        target_screen_id="projects",
                        api_endpoint="/api/v1/projects",
                        description="Navigate to Project Brief Studio with Guided defaults enabled.",
                    ),
                    secondary_actions=["Explore verified capabilities"],
                    disclosure=ProgressiveDisclosureLayer(
                        summary="See workspace status and choose whether to build a new app or analyze an existing repo.",
                        builder_details=[
                            "Inspect connected control-plane health and available templates."
                        ],
                        expert_details=[
                            "Verify /health status, RBAC role headers, and local/remote model routing policy."
                        ],
                    ),
                    entry_criteria="User lands on ENVIOR with zero active projects.",
                    exit_criteria="User selects a primary starting path.",
                ),
                JourneyStep(
                    step_id="ftu-2",
                    order=2,
                    title="Preview Reusable Capabilities",
                    user_goal="See that ENVIOR composes verified L3 modules rather than generating everything from scratch.",
                    screen_id="intelligence-library",
                    primary_action=PrimaryAction(
                        action_id="select-starter-capability",
                        label="Continue to Project Brief",
                        target_screen_id="projects",
                        api_endpoint="/api/v1/catalog/capabilities",
                        description="Carry selected L3 starter capabilities into the new project brief.",
                    ),
                    secondary_actions=["Filter by L3 maturity"],
                    disclosure=ProgressiveDisclosureLayer(
                        summary="Browse ready-made, verified building blocks you can reuse immediately.",
                        builder_details=[
                            "Review capability contracts, license compatibility, and maturity badges (L0-L5)."
                        ],
                        expert_details=[
                            "Inspect immutable source commit SHAs and capability ingestion manifests."
                        ],
                    ),
                    entry_criteria="User wants to understand available foundry capabilities.",
                    exit_criteria="User confirms reuse-first workflow and opens Project Brief Studio.",
                ),
                JourneyStep(
                    step_id="ftu-3",
                    order=3,
                    title="Confirm Mode & Workspace Defaults",
                    user_goal="Confirm Guided mode and budget guardrails before running any build.",
                    screen_id="settings",
                    primary_action=PrimaryAction(
                        action_id="save-guided-defaults",
                        label="Save Defaults & Create Project",
                        target_screen_id="projects",
                        api_endpoint="/api/v1/auth/me",
                        description="Persist Guided disclosure preference and open Project Brief creation.",
                    ),
                    secondary_actions=["Switch to Builder or Expert mode"],
                    disclosure=ProgressiveDisclosureLayer(
                        summary="Keep technical complexity hidden until needed with safe default budgets.",
                        builder_details=[
                            "Review active permission boundaries and default verification gates."
                        ],
                        expert_details=[
                            "Configure API tokens, Unleash disclosure flags, and Stripe/budget quotas."
                        ],
                    ),
                    entry_criteria="User is ready to confirm workspace preferences.",
                    exit_criteria="Onboarding complete; user is in Project Brief Studio.",
                ),
            ],
        ),
        # 2. Create a new project
        UserJourneyMap(
            journey_id=JourneyId.CREATE_NEW_PROJECT,
            title="Create a New Project",
            persona="Founder, Product Manager, or Engineer",
            objective="Capture a clear project brief, bind verified capabilities, and generate a reviewable architecture plan.",
            recommended_mode=ExperienceMode.GUIDED,
            entry_screen_id="projects",
            completion_outcome="Project contract is persisted and architecture options are ready for approval.",
            steps=[
                JourneyStep(
                    step_id="cnp-1",
                    order=1,
                    title="Define Project Brief & Constraints",
                    user_goal="Describe the target product, users, and non-negotiable constraints in plain language.",
                    screen_id="projects",
                    primary_action=PrimaryAction(
                        action_id="create-project-contract",
                        label="Create Project Brief",
                        target_screen_id="projects",
                        api_endpoint="/api/v1/projects",
                        description="Persist the canonical project contract and initialize project state.",
                    ),
                    secondary_actions=["Start from a verified template"],
                    disclosure=ProgressiveDisclosureLayer(
                        summary="Enter a project name, goal, and target outcome.",
                        builder_details=[
                            "Specify required capabilities, compliance constraints, and acceptance criteria."
                        ],
                        expert_details=[
                            "Edit raw ProjectContract JSON schema, budget caps, and custom verification policies."
                        ],
                    ),
                    entry_criteria="User opens Project Brief Studio.",
                    exit_criteria="Canonical project record is created with a valid contract.",
                ),
                JourneyStep(
                    step_id="cnp-2",
                    order=2,
                    title="Generate Architecture Proposal",
                    user_goal="Produce concrete architecture alternatives grounded in L3 catalog capabilities.",
                    screen_id="assembly-floor",
                    primary_action=PrimaryAction(
                        action_id="generate-architecture-options",
                        label="Generate Architecture Options",
                        target_screen_id="assembly-floor",
                        api_endpoint="/api/v1/architecture/options",
                        description="Synthesize architecture alternatives maximizing L3 capability reuse.",
                    ),
                    secondary_actions=["Pin specific catalog capabilities"],
                    disclosure=ProgressiveDisclosureLayer(
                        summary="Let ENVIOR propose the simplest verified blueprint for your brief.",
                        builder_details=[
                            "Compare reuse ratio, estimated build time, and compatibility warnings across options."
                        ],
                        expert_details=[
                            "Inspect component graph topology, adapter synthesis plans, and data architecture schemas."
                        ],
                    ),
                    entry_criteria="Project contract exists.",
                    exit_criteria="At least two architecture options are ready for human approval.",
                ),
            ],
        ),
        # 3. Analyze an existing repository
        UserJourneyMap(
            journey_id=JourneyId.ANALYZE_EXISTING_REPO,
            title="Analyze an Existing Repository",
            persona="Staff Engineer or Tech Lead",
            objective="Ingest an external repository, extract its Software DNA, and identify reusable or risky components.",
            recommended_mode=ExperienceMode.BUILDER,
            entry_screen_id="projects",
            completion_outcome="Repository Software DNA, dependency graph, and provenance records are indexed.",
            steps=[
                JourneyStep(
                    step_id="aer-1",
                    order=1,
                    title="Submit Repository for Ingestion",
                    user_goal="Provide a Git repository URL and commit/branch target for read-only analysis.",
                    screen_id="projects",
                    primary_action=PrimaryAction(
                        action_id="ingest-repository",
                        label="Analyze Repository",
                        target_screen_id="software-galaxy",
                        api_endpoint="/api/v1/intelligence/ingest",
                        description="Queue sandboxed ingestion and Software DNA extraction.",
                    ),
                    secondary_actions=["Attach existing project context"],
                    disclosure=ProgressiveDisclosureLayer(
                        summary="Paste a repository link to map its architecture and reusable building blocks.",
                        builder_details=[
                            "Select branch/commit pin, license scanner, and capability extraction scope."
                        ],
                        expert_details=[
                            "Configure AST parsers, Qdrant embedding index targets, and ingestion sandbox limits."
                        ],
                    ),
                    entry_criteria="User has a target repository URL.",
                    exit_criteria="Ingestion job completes and extracts Software DNA.",
                ),
                JourneyStep(
                    step_id="aer-2",
                    order=2,
                    title="Inspect Extracted Software DNA",
                    user_goal="Explore subsystems, dependencies, licenses, and candidate capabilities.",
                    screen_id="software-galaxy",
                    primary_action=PrimaryAction(
                        action_id="promote-reusable-capability",
                        label="Review Capability Candidates",
                        target_screen_id="intelligence-library",
                        api_endpoint="/api/v1/knowledge-graph",
                        description="Inspect extracted capabilities and promote verified modules to the catalog.",
                    ),
                    secondary_actions=["Export architecture gap report"],
                    disclosure=ProgressiveDisclosureLayer(
                        summary="View a clean visual map of the repository's modules and health.",
                        builder_details=[
                            "Filter nodes by language, framework, license, and dependency risk."
                        ],
                        expert_details=[
                            "Inspect raw commit SHA provenance, AST symbol edges, and claim-evidence links."
                        ],
                    ),
                    entry_criteria="Software DNA graph is populated.",
                    exit_criteria="User understands repository structure and reusable components.",
                ),
            ],
        ),
        # 4. Explore catalog capabilities
        UserJourneyMap(
            journey_id=JourneyId.EXPLORE_CATALOG,
            title="Explore Catalog Capabilities",
            persona="Solution Architect or Builder",
            objective="Discover, filter, and compare L3-verified capabilities and understand their compatibility.",
            recommended_mode=ExperienceMode.BUILDER,
            entry_screen_id="intelligence-library",
            completion_outcome="User selects verified capabilities with clear maturity and license evidence.",
            steps=[
                JourneyStep(
                    step_id="ecc-1",
                    order=1,
                    title="Search & Filter Capability Catalog",
                    user_goal="Narrow the catalog by problem domain, language, maturity level, and license.",
                    screen_id="intelligence-library",
                    primary_action=PrimaryAction(
                        action_id="search-catalog-capabilities",
                        label="Filter Verified Capabilities",
                        target_screen_id="intelligence-library",
                        api_endpoint="/api/v1/catalog/capabilities",
                        description="Query catalog records with maturity and license filters.",
                    ),
                    secondary_actions=["Compare two capabilities side by side"],
                    disclosure=ProgressiveDisclosureLayer(
                        summary="Search verified capabilities by what they do in plain English.",
                        builder_details=[
                            "Filter by L3+ maturity, license class, and framework compatibility."
                        ],
                        expert_details=[
                            "Query Qdrant vector similarity scores and formal CapabilityContract schemas."
                        ],
                    ),
                    entry_criteria="User opens Capability Catalog.",
                    exit_criteria="Matching verified capabilities are listed.",
                ),
                JourneyStep(
                    step_id="ecc-2",
                    order=2,
                    title="Inspect Compatibility & Dependencies",
                    user_goal="Verify how a chosen capability fits into the broader dependency graph.",
                    screen_id="software-galaxy",
                    primary_action=PrimaryAction(
                        action_id="inspect-capability-graph",
                        label="Inspect Dependency Impact",
                        target_screen_id="software-galaxy",
                        api_endpoint="/api/v1/knowledge-graph",
                        description="Open the capability's dependency and compatibility overlay in Software Galaxy.",
                    ),
                    secondary_actions=["Add capability to active project"],
                    disclosure=ProgressiveDisclosureLayer(
                        summary="See what this capability connects to and whether it is safe to reuse.",
                        builder_details=[
                            "Inspect upstream/downstream dependencies and adapter requirements."
                        ],
                        expert_details=[
                            "Review commit provenance, benchmark latency, and security scan artifacts."
                        ],
                    ),
                    entry_criteria="User selects a capability record.",
                    exit_criteria="User confirms compatibility and provenance.",
                ),
            ],
        ),
        # 5. Approve architecture
        UserJourneyMap(
            journey_id=JourneyId.APPROVE_ARCHITECTURE,
            title="Approve Architecture",
            persona="Engineering Lead or Product Owner",
            objective="Review proposed architecture options, understand tradeoffs, and issue an explicit approval to build.",
            recommended_mode=ExperienceMode.BUILDER,
            entry_screen_id="assembly-floor",
            completion_outcome="Selected architecture blueprint is approved and locked for autonomous assembly.",
            steps=[
                JourneyStep(
                    step_id="aa-1",
                    order=1,
                    title="Compare Architecture Tradeoffs",
                    user_goal="Evaluate reuse vs. custom code, cost, risk, and compatibility warnings.",
                    screen_id="assembly-floor",
                    primary_action=PrimaryAction(
                        action_id="select-architecture-option",
                        label="Select Recommended Blueprint",
                        target_screen_id="assembly-floor",
                        api_endpoint="/api/v1/architecture/options",
                        description="Highlight the preferred architecture option for final sign-off.",
                    ),
                    secondary_actions=["Request revised option with stricter constraints"],
                    disclosure=ProgressiveDisclosureLayer(
                        summary="Compare plain-language pros, cons, and reuse percentages for each option.",
                        builder_details=[
                            "Inspect component breakdown, compatibility warnings, and data-flow diagram."
                        ],
                        expert_details=[
                            "Inspect adapter synthesis contracts, schema migrations, and threat model notes."
                        ],
                    ),
                    entry_criteria="Architecture options have been generated.",
                    exit_criteria="User selects a single candidate architecture.",
                ),
                JourneyStep(
                    step_id="aa-2",
                    order=2,
                    title="Sign Off & Authorize Assembly",
                    user_goal="Record an explicit human approval gate before autonomous execution begins.",
                    screen_id="assembly-floor",
                    primary_action=PrimaryAction(
                        action_id="approve-architecture-blueprint",
                        label="Approve & Start Assembly",
                        target_screen_id="agent-observatory",
                        api_endpoint="/api/v1/factory/assemble",
                        requires_approval=True,
                        description="Record immutable human approval and dispatch the assembly pipeline.",
                    ),
                    secondary_actions=["Save as draft without executing"],
                    disclosure=ProgressiveDisclosureLayer(
                        summary="Approve this blueprint so ENVIOR can begin building inside an isolated workspace.",
                        builder_details=[
                            "Confirm budget cap, target verification gates, and milestone notifications."
                        ],
                        expert_details=[
                            "Inspect signed approval audit payload and dispatched worker job IDs."
                        ],
                    ),
                    entry_criteria="Candidate architecture is selected with zero unresolved blocking conflicts.",
                    exit_criteria="Approval recorded and build pipeline transitions to active execution.",
                ),
            ],
        ),
        # 6. Monitor an autonomous build
        UserJourneyMap(
            journey_id=JourneyId.MONITOR_AUTONOMOUS_BUILD,
            title="Monitor an Autonomous Build",
            persona="Builder or Operator",
            objective="Track truthful build progress, budget consumption, and blockers without fake telemetry.",
            recommended_mode=ExperienceMode.BUILDER,
            entry_screen_id="overview",
            completion_outcome="User observes verified milestone completion or intervenes cleanly on blockers.",
            steps=[
                JourneyStep(
                    step_id="mab-1",
                    order=1,
                    title="Check High-Level Build Health",
                    user_goal="See current stage, last verified milestone, and whether any human action is needed.",
                    screen_id="overview",
                    primary_action=PrimaryAction(
                        action_id="open-live-observatory",
                        label="Open Build Observatory",
                        target_screen_id="agent-observatory",
                        api_endpoint="/api/v1/jobs",
                        description="Drill into real-time stage execution and agent activity.",
                    ),
                    secondary_actions=["Pause queued jobs"],
                    disclosure=ProgressiveDisclosureLayer(
                        summary="See current milestone progress and whether anything is waiting on you.",
                        builder_details=[
                            "Track active vs. queued tasks, budget burn, and recent gate outcomes."
                        ],
                        expert_details=[
                            "Inspect canonical project event stream and durable workflow job states."
                        ],
                    ),
                    entry_criteria="Autonomous build is running or queued.",
                    exit_criteria="User knows exact build status and enters Observatory if deeper inspection is needed.",
                ),
                JourneyStep(
                    step_id="mab-2",
                    order=2,
                    title="Inspect Live Agent Execution",
                    user_goal="Follow active agent tasks, repair attempts, and verification checkpoints.",
                    screen_id="agent-observatory",
                    primary_action=PrimaryAction(
                        action_id="inspect-verification-results",
                        label="View Verification Gates",
                        target_screen_id="tests",
                        api_endpoint="/api/v1/testing/browser-verification",
                        description="Transition to Verification Center as soon as test gates complete.",
                    ),
                    secondary_actions=["Cancel or pause active run"],
                    disclosure=ProgressiveDisclosureLayer(
                        summary="Watch each build stage complete with honest, event-driven status updates.",
                        builder_details=[
                            "Inspect per-PR execution status, reused capabilities, and retry counts."
                        ],
                        expert_details=[
                            "Inspect OpenAI-swarm handoff traces, model routing decisions, and raw logs."
                        ],
                    ),
                    entry_criteria="Build Observatory is open.",
                    exit_criteria="Build reaches verification or surfaces an actionable blocker.",
                ),
            ],
        ),
        # 7. Review failed verification
        UserJourneyMap(
            journey_id=JourneyId.REVIEW_FAILED_VERIFICATION,
            title="Review Failed Verification",
            persona="QA Lead or Engineer",
            objective="Understand exactly why a verification gate failed, inspect evidence, and dispatch a targeted repair or waiver.",
            recommended_mode=ExperienceMode.BUILDER,
            entry_screen_id="tests",
            completion_outcome="Failure root cause is understood and either repaired or transparently documented.",
            steps=[
                JourneyStep(
                    step_id="rfv-1",
                    order=1,
                    title="Triage Failing Verification Gates",
                    user_goal="See which concrete gates failed (unit, browser, security, performance, or fault injection).",
                    screen_id="tests",
                    primary_action=PrimaryAction(
                        action_id="inspect-failure-evidence",
                        label="Inspect Failure Evidence",
                        target_screen_id="tests",
                        api_endpoint="/api/v1/testing/fault-injection",
                        description="Open the failing gate's reproducible logs, diffs, and screenshots.",
                    ),
                    secondary_actions=["Trigger targeted autonomous repair"],
                    disclosure=ProgressiveDisclosureLayer(
                        summary="See a plain-language summary of what failed and why release is blocked.",
                        builder_details=[
                            "Inspect failing test assertions, affected files, and remediation hints."
                        ],
                        expert_details=[
                            "Inspect raw stack traces, browser DOM snapshots, and p95 latency histograms."
                        ],
                    ),
                    entry_criteria="One or more verification gates report FAIL or BLOCKED.",
                    exit_criteria="User identifies the blocking failure and root cause.",
                ),
                JourneyStep(
                    step_id="rfv-2",
                    order=2,
                    title="Evaluate Release Impact & Decision",
                    user_goal="Review how the failure affects the Release Decision Dossier and whether a time-bound waiver is permitted.",
                    screen_id="reports",
                    primary_action=PrimaryAction(
                        action_id="review-release-dossier",
                        label="Open Release Decision Dossier",
                        target_screen_id="reports",
                        api_endpoint="/api/v1/testing/release-dossier/evaluate",
                        requires_approval=True,
                        description="Review blocking reasons, required repairs, or scoped waiver eligibility.",
                    ),
                    secondary_actions=["Re-run verification after fix"],
                    disclosure=ProgressiveDisclosureLayer(
                        summary="See what works, what does not work, and what must be fixed before release.",
                        builder_details=[
                            "Review requirement-to-evidence matrix and blocking risk severity."
                        ],
                        expert_details=[
                            "Verify deterministic dossier SHA-256 hash and regeneration equivalence."
                        ],
                    ),
                    entry_criteria="Failure evidence has been reviewed.",
                    exit_criteria="User dispatches repair or records an audited release decision.",
                ),
            ],
        ),
        # 8. Inspect source provenance
        UserJourneyMap(
            journey_id=JourneyId.INSPECT_SOURCE_PROVENANCE,
            title="Inspect Source Provenance",
            persona="Security Reviewer or Compliance Auditor",
            objective="Trace any capability, claim, or generated artifact back to its immutable source commit, license, and test evidence.",
            recommended_mode=ExperienceMode.EXPERT,
            entry_screen_id="software-galaxy",
            completion_outcome="Complete provenance chain is verified from source commit to release dossier.",
            steps=[
                JourneyStep(
                    step_id="isp-1",
                    order=1,
                    title="Trace Artifact to Source Commit",
                    user_goal="Locate the exact repository, commit SHA, and license backing a capability or claim.",
                    screen_id="software-galaxy",
                    primary_action=PrimaryAction(
                        action_id="open-provenance-chain",
                        label="Trace Provenance Chain",
                        target_screen_id="software-galaxy",
                        api_endpoint="/api/v1/evidence/claim-graph",
                        description="Expand the immutable commit and claim-evidence provenance chain.",
                    ),
                    secondary_actions=["Jump to capability contract"],
                    disclosure=ProgressiveDisclosureLayer(
                        summary="Confirm where each reused component came from and its license status.",
                        builder_details=[
                            "Verify commit SHA, ingestion timestamp, and maturity level (L0-L5)."
                        ],
                        expert_details=[
                            "Inspect raw claim-evidence graph nodes, SPDX license IDs, and SBOM hashes."
                        ],
                    ),
                    entry_criteria="User selects a capability, claim, or build artifact.",
                    exit_criteria="Source provenance links are verified.",
                ),
                JourneyStep(
                    step_id="isp-2",
                    order=2,
                    title="Verify Reproducible Evidence Dossier",
                    user_goal="Confirm that provenance and verification evidence match the immutable release dossier.",
                    screen_id="reports",
                    primary_action=PrimaryAction(
                        action_id="verify-dossier-reproducibility",
                        label="Verify Dossier Integrity",
                        target_screen_id="reports",
                        api_endpoint="/api/v1/testing/release-dossier/dossiers",
                        description="Recompute and verify deterministic dossier equivalence.",
                    ),
                    secondary_actions=["Export compliance provenance bundle"],
                    disclosure=ProgressiveDisclosureLayer(
                        summary="Confirm that all release claims are backed by reproducible evidence.",
                        builder_details=[
                            "Inspect build provenance records and verification timestamps."
                        ],
                        expert_details=[
                            "Run deterministic regeneration check and compare content_sha256 digests."
                        ],
                    ),
                    entry_criteria="Source provenance chain is inspected.",
                    exit_criteria="Provenance integrity is confirmed.",
                ),
            ],
        ),
        # 9. Export/deliver a project
        UserJourneyMap(
            journey_id=JourneyId.EXPORT_DELIVER_PROJECT,
            title="Export and Deliver a Project",
            persona="Product Owner or Delivery Engineer",
            objective="Confirm release readiness, inspect the live preview, and export or deliver the verified project bundle.",
            recommended_mode=ExperienceMode.GUIDED,
            entry_screen_id="reports",
            completion_outcome="Verified project deliverable is exported or deployed with its evidence dossier.",
            steps=[
                JourneyStep(
                    step_id="edp-1",
                    order=1,
                    title="Confirm Release Readiness",
                    user_goal="Verify the release decision is READY and all required human approvals are signed.",
                    screen_id="reports",
                    primary_action=PrimaryAction(
                        action_id="confirm-release-approval",
                        label="Confirm Release Sign-Off",
                        target_screen_id="previews",
                        api_endpoint="/api/v1/testing/release-dossier/evaluate",
                        requires_approval=True,
                        description="Finalize release sign-off and proceed to live delivery preview.",
                    ),
                    secondary_actions=["Download evidence dossier JSON"],
                    disclosure=ProgressiveDisclosureLayer(
                        summary="Confirm all checks passed and review any known limitations before delivery.",
                        builder_details=[
                            "Inspect deployment/rollback proof and requirement coverage matrix."
                        ],
                        expert_details=[
                            "Inspect signed approval records, SBOM digest, and waiver audit trail."
                        ],
                    ),
                    entry_criteria="All mandatory verification gates have passed.",
                    exit_criteria="Release dossier is approved for delivery.",
                ),
                JourneyStep(
                    step_id="edp-2",
                    order=2,
                    title="Verify Live Preview & Export Deliverable",
                    user_goal="Interact with the live preview and export the repository/container deliverable.",
                    screen_id="previews",
                    primary_action=PrimaryAction(
                        action_id="export-verified-project",
                        label="Export & Deliver Project",
                        target_screen_id="previews",
                        api_endpoint="/api/v1/foundry/projects",
                        description="Package the verified repository, DESIGN.md, and release dossier for delivery.",
                    ),
                    secondary_actions=["Open live preview in full tab"],
                    disclosure=ProgressiveDisclosureLayer(
                        summary="Preview your working app and download or deploy the finished package.",
                        builder_details=[
                            "Verify preview health endpoint, container blueprint, and rollback target."
                        ],
                        expert_details=[
                            "Inspect deployment manifest, environment variables, and delivery webhook logs."
                        ],
                    ),
                    entry_criteria="Release sign-off is complete.",
                    exit_criteria="Project deliverable is exported or deployed.",
                ),
            ],
        ),
        # 10. Improve ENVIOR itself
        UserJourneyMap(
            journey_id=JourneyId.IMPROVE_ENVIOR,
            title="Improve ENVIOR Itself",
            persona="ENVIOR Core Maintainer",
            objective="Run a gated, sandboxed self-improvement cycle on ENVIOR with independent verification before merge.",
            recommended_mode=ExperienceMode.EXPERT,
            entry_screen_id="evolution-timeline",
            completion_outcome="Self-improvement PR passes isolated verification and awaits explicit maintainer merge.",
            steps=[
                JourneyStep(
                    step_id="ie-1",
                    order=1,
                    title="Select Scoped Self-Improvement Target",
                    user_goal="Pick an audited roadmap slice or recurring failure pattern to fix inside ENVIOR.",
                    screen_id="evolution-timeline",
                    primary_action=PrimaryAction(
                        action_id="propose-self-improvement",
                        label="Draft Improvement Proposal",
                        target_screen_id="assembly-floor",
                        api_endpoint="/api/v1/builder/runs",
                        description="Create a sandboxed improvement branch and scope contract.",
                    ),
                    secondary_actions=["Review engineering memory lessons"],
                    disclosure=ProgressiveDisclosureLayer(
                        summary="Choose one focused ENVIOR improvement backed by real failure or roadmap evidence.",
                        builder_details=[
                            "Review non-goals, affected modules, and security boundary impact."
                        ],
                        expert_details=[
                            "Inspect engineering memory entries, benchmark baselines, and sandbox quotas."
                        ],
                    ),
                    entry_criteria="Maintainer initiates a gated self-improvement task.",
                    exit_criteria="Scoped improvement proposal is queued for isolated execution.",
                ),
                JourneyStep(
                    step_id="ie-2",
                    order=2,
                    title="Verify in Isolated Sandbox & Gate Merge",
                    user_goal="Run full independent tests and review diff before any change touches main.",
                    screen_id="tests",
                    primary_action=PrimaryAction(
                        action_id="verify-self-improvement-pr",
                        label="Run Independent Verification",
                        target_screen_id="tests",
                        api_endpoint="/api/v1/testing/release-dossier/evaluate",
                        requires_approval=True,
                        description="Execute isolated pytest/ruff/security checks and require explicit merge approval.",
                    ),
                    secondary_actions=["Inspect live agent diff in Observatory"],
                    disclosure=ProgressiveDisclosureLayer(
                        summary="Ensure the self-improvement passes every automated check before human merge.",
                        builder_details=[
                            "Compare before/after test pass rates and regression checks."
                        ],
                        expert_details=[
                            "Audit security boundary invariants, model routing policy, and PR evidence dossier."
                        ],
                    ),
                    entry_criteria="Sandboxed patch is ready for verification.",
                    exit_criteria="All gates pass and human maintainer approves or rejects merge.",
                ),
            ],
        ),
    ]


def audit_information_architecture(
    *,
    screens: list[ScreenDefinition],
    journeys: list[UserJourneyMap],
    consolidation_rules: list[ConsolidationRule],
) -> InformationArchitectureAudit:
    """Verify all 4 P6-01 acceptance criteria against the given IA definition."""
    violations: list[str] = []
    screen_ids = {s.screen_id for s in screens}

    # 1. All 10 required journeys must be present.
    present_journey_ids = {j.journey_id for j in journeys}
    missing_journeys = sorted(jid.value for jid in JourneyId if jid not in present_journey_ids)
    if missing_journeys:
        violations.append(f"Missing required P6-01 journeys: {', '.join(missing_journeys)}")

    # 2. Each journey step has one clear primary action & valid screen references.
    single_primary_ok = True
    progressive_ok = True
    for journey in journeys:
        if journey.entry_screen_id not in screen_ids:
            violations.append(
                f"Journey '{journey.journey_id.value}' references unknown entry screen '{journey.entry_screen_id}'."
            )
        for step in journey.steps:
            if step.screen_id not in screen_ids:
                violations.append(
                    f"Step '{step.step_id}' references unknown screen '{step.screen_id}'."
                )
            if step.primary_action.target_screen_id not in screen_ids:
                single_primary_ok = False
                violations.append(
                    f"Step '{step.step_id}' primary action targets unknown screen "
                    f"'{step.primary_action.target_screen_id}'."
                )
            if (
                not step.disclosure.summary.strip()
                or not step.disclosure.builder_details
                or not step.disclosure.expert_details
            ):
                progressive_ok = False
                violations.append(
                    f"Step '{step.step_id}' is missing complete progressive disclosure layers."
                )

    # 3. Zero redundant navigation (unique screen_ids, unique route_hashes, valid consolidation targets).
    zero_redundant_nav = True
    if len(screen_ids) != len(screens):
        zero_redundant_nav = False
        violations.append("Duplicate screen_id entries detected in navigation.")
    route_hashes = [s.route_hash for s in screens]
    if len(route_hashes) != len(set(route_hashes)):
        zero_redundant_nav = False
        violations.append("Duplicate route_hash entries detected in navigation.")
    for rule in consolidation_rules:
        if rule.consolidated_into_screen_id not in screen_ids:
            zero_redundant_nav = False
            violations.append(
                f"Consolidation rule '{rule.rule_id}' targets unknown screen "
                f"'{rule.consolidated_into_screen_id}'."
            )
    if not consolidation_rules:
        zero_redundant_nav = False
        violations.append(
            "No consolidation rules documented for redundant navigation/status surfaces."
        )

    # 4. Zero duplicate status surfaces (each screen owns a unique canonical_status_surface).
    status_surfaces = [s.canonical_status_surface for s in screens]
    zero_dup_status = len(status_surfaces) == len(set(status_surfaces))
    if not zero_dup_status:
        violations.append("Duplicate canonical_status_surface detected across screens.")

    # 5. Every screen maps to a real user task and is referenced by at least one journey.
    referenced_screens: set[str] = set()
    for journey in journeys:
        referenced_screens.add(journey.entry_screen_id)
        for step in journey.steps:
            referenced_screens.add(step.screen_id)
            referenced_screens.add(step.primary_action.target_screen_id)

    every_screen_mapped = True
    for screen in screens:
        if not screen.primary_user_task.strip():
            every_screen_mapped = False
            violations.append(f"Screen '{screen.screen_id}' has no primary_user_task.")
        if screen.screen_id not in referenced_screens:
            every_screen_mapped = False
            violations.append(
                f"Orphan screen '{screen.screen_id}' is not mapped to any user journey."
            )

    passed = (
        len(violations) == 0
        and single_primary_ok
        and zero_redundant_nav
        and zero_dup_status
        and progressive_ok
        and every_screen_mapped
    )

    return InformationArchitectureAudit(
        passed=passed,
        journey_count=len(journeys),
        screen_count=len(screens),
        consolidation_count=len(consolidation_rules),
        single_primary_action_per_step=single_primary_ok,
        zero_redundant_navigation=zero_redundant_nav,
        zero_duplicate_status_surfaces=zero_dup_status,
        progressive_disclosure_complete=progressive_ok,
        every_screen_maps_to_real_task=every_screen_mapped,
        violations=violations,
    )


def build_ux_information_architecture() -> UXInformationArchitecture:
    """Assemble and audit the canonical P6-01 ENVIOR UX Information Architecture."""
    screens = _build_canonical_screens()
    journeys = _build_canonical_journeys()
    consolidations = _build_consolidation_rules()
    audit = audit_information_architecture(
        screens=screens,
        journeys=journeys,
        consolidation_rules=consolidations,
    )
    return UXInformationArchitecture(
        l3_reused_capabilities=L3_VERIFIED_CAPABILITIES,
        nav_groups=list(NavigationGroup),
        screens=screens,
        journeys=journeys,
        consolidation_rules=consolidations,
        audit=audit,
    )


def project_journey_disclosure(
    journey: UserJourneyMap,
    level: DisclosureLevel = DisclosureLevel.PRIMARY,
) -> ProgressiveJourneyView:
    """Return a progressively disclosed view of a journey for the requested depth tier."""
    projected_steps: list[ProgressiveStepView] = []
    for step in journey.steps:
        builder_details = (
            list(step.disclosure.builder_details)
            if level in {DisclosureLevel.SECONDARY, DisclosureLevel.EXPERT}
            else []
        )
        expert_details = (
            list(step.disclosure.expert_details) if level == DisclosureLevel.EXPERT else []
        )
        projected_steps.append(
            ProgressiveStepView(
                step_id=step.step_id,
                order=step.order,
                title=step.title,
                user_goal=step.user_goal,
                screen_id=step.screen_id,
                primary_action=step.primary_action,
                disclosure_level=level,
                summary=step.disclosure.summary,
                builder_details=builder_details,
                expert_details=expert_details,
            )
        )
    return ProgressiveJourneyView(
        journey_id=journey.journey_id,
        title=journey.title,
        persona=journey.persona,
        objective=journey.objective,
        recommended_mode=journey.recommended_mode,
        disclosure_level=level,
        steps=projected_steps,
    )


class UXInformationArchitectureRegistry:
    """In-process registry serving ENVIOR's canonical P6-01 & UI-02 UX Information Architecture."""

    def __init__(self) -> None:
        self._architecture: UXInformationArchitecture = build_ux_information_architecture()
        self._route_map: InformationArchitectureRouteMap = build_route_map(
            screens=self._architecture.screens,
        )
        self._journeys_by_id: dict[str, UserJourneyMap] = {
            j.journey_id.value: j for j in self._architecture.journeys
        }
        self._screens_by_id: dict[str, ScreenDefinition] = {
            s.screen_id: s for s in self._architecture.screens
        }
        self._routes_by_legacy: dict[str, RouteMapEntry] = {
            _normalize_route_key(r.legacy_route): r for r in self._route_map.routes
        }

    def get_architecture(self) -> UXInformationArchitecture:
        return self._architecture

    def get_audit(self) -> InformationArchitectureAudit:
        return self._architecture.audit

    def get_route_map(self) -> InformationArchitectureRouteMap:
        return self._route_map

    def list_routes(
        self,
        destination: TargetDestination | None = None,
        surface_type: str | None = None,
    ) -> list[RouteMapEntry]:
        routes = list(self._route_map.routes)
        if destination is not None:
            routes = [r for r in routes if r.target_destination == destination]
        if surface_type is not None:
            routes = [r for r in routes if r.surface_type == surface_type]
        return routes

    def resolve_legacy_route(self, legacy_route: str) -> RouteMapEntry | None:
        key = _normalize_route_key(legacy_route)
        if key == "#/self-build":
            return self._routes_by_legacy.get("#/project-inbox")
        return self._routes_by_legacy.get(key)

    def list_journeys(self) -> list[UserJourneyMap]:
        return list(self._architecture.journeys)

    def get_journey(self, journey_id: str) -> UserJourneyMap | None:
        return self._journeys_by_id.get(journey_id)

    def get_progressive_journey(
        self,
        journey_id: str,
        level: DisclosureLevel = DisclosureLevel.PRIMARY,
    ) -> ProgressiveJourneyView | None:
        journey = self.get_journey(journey_id)
        if journey is None:
            return None
        return project_journey_disclosure(journey, level=level)

    def list_screens(self, nav_group: NavigationGroup | None = None) -> list[ScreenDefinition]:
        if nav_group is None:
            return list(self._architecture.screens)
        return [s for s in self._architecture.screens if s.nav_group == nav_group]

    def get_screen(self, screen_id: str) -> ScreenDefinition | None:
        return self._screens_by_id.get(screen_id)

    def list_consolidations(self) -> list[ConsolidationRule]:
        return list(self._architecture.consolidation_rules)


# ---------------------------------------------------------------------------
# UI-02 — Target Information Architecture & Route Map
# ---------------------------------------------------------------------------

PRIMARY_TARGET_DESTINATIONS: tuple[TargetDestination, ...] = (
    TargetDestination.HOME,
    TargetDestination.BUILD,
    TargetDestination.INTELLIGENCE,
    TargetDestination.OBSERVATORY,
    TargetDestination.EVOLUTION,
)

ALL_17_DASHBOARD_SECTIONS: tuple[str, ...] = (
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
)


def _normalize_route_key(raw: str) -> str:
    """Normalize a dashboard hash, bare section name, or /ui path for lookup."""
    cleaned = raw.strip()
    if cleaned.startswith("#/"):
        return cleaned.lower()
    if cleaned.startswith("/"):
        return cleaned.rstrip("/").lower() or "/"
    return f"#/{cleaned.lstrip('#/').lower()}"


def _build_route_map_entries() -> list[RouteMapEntry]:
    """Build the complete UI-02 route map covering all 17 dashboard views and 6 server /ui routes."""
    return [
        # --- 17 Dashboard Hash Routes (apps/dashboard/src/App.tsx) ---
        RouteMapEntry(
            route_id="dash-overview",
            legacy_route="#/overview",
            surface_type="dashboard_hash",
            current_label="01 Overview",
            target_destination=TargetDestination.HOME,
            target_subview="Portfolio & Command Overview",
            canonical_route="#/overview",
            canonical_screen_id="overview",
            preserves_project_context=True,
            deep_link_pattern="#/overview?project={project_id}",
            breadcrumbs=["Home", "Overview"],
            disposition=RouteMigrationDisposition.ADAPT,
            backend_endpoints=["/health", "/api/v1/projects", "/api/v1/foundry-home"],
            migration_notes="Preserve #/overview as the Home landing route; consolidate inbox status banner here.",
        ),
        RouteMapEntry(
            route_id="dash-projects",
            legacy_route="#/projects",
            surface_type="dashboard_hash",
            current_label="02 Projects",
            target_destination=TargetDestination.BUILD,
            target_subview="Project Brief Studio & Portfolio",
            canonical_route="#/projects",
            canonical_screen_id="projects",
            preserves_project_context=True,
            deep_link_pattern="#/projects?project={project_id}",
            breadcrumbs=["Build", "Projects"],
            disposition=RouteMigrationDisposition.ADAPT,
            backend_endpoints=["/api/v1/projects", "/api/v1/templates"],
            migration_notes="Retain #/projects as Build entry and project portfolio; evolve into Project Brief Studio.",
        ),
        RouteMapEntry(
            route_id="dash-environments",
            legacy_route="#/environments",
            surface_type="dashboard_hash",
            current_label="03 Environments",
            target_destination=TargetDestination.BUILD,
            target_subview="Project Workspace / Preview & Environments",
            canonical_route="#/previews",
            canonical_screen_id="previews",
            preserves_project_context=True,
            deep_link_pattern="#/previews?project={project_id}&tab=environments",
            breadcrumbs=["Build", "Project Workspace", "Preview", "Environments"],
            disposition=RouteMigrationDisposition.CONSOLIDATE,
            backend_endpoints=["/api/v1/environments", "/api/v1/lab/environments"],
            migration_notes="Keep #/environments active during migration; consolidate into Build -> Preview once parity passes.",
        ),
        RouteMapEntry(
            route_id="dash-tests",
            legacy_route="#/tests",
            surface_type="dashboard_hash",
            current_label="04 Test Runs",
            target_destination=TargetDestination.BUILD,
            target_subview="Project Workspace / Verification Center",
            canonical_route="#/tests",
            canonical_screen_id="tests",
            preserves_project_context=True,
            deep_link_pattern="#/tests?project={project_id}&run={run_id}",
            breadcrumbs=["Build", "Project Workspace", "Verification"],
            disposition=RouteMigrationDisposition.ADAPT,
            backend_endpoints=["/api/v1/test-runs", "/api/v1/verification-center"],
            migration_notes="Primary Verification Center route within Project Workspace; absorbs simulations and security gates.",
        ),
        RouteMapEntry(
            route_id="dash-simulations",
            legacy_route="#/simulations",
            surface_type="dashboard_hash",
            current_label="05 Simulations",
            target_destination=TargetDestination.BUILD,
            target_subview="Project Workspace / Verification (Fault Injection)",
            canonical_route="#/tests",
            canonical_screen_id="tests",
            preserves_project_context=True,
            deep_link_pattern="#/tests?project={project_id}&gate=fault-injection",
            breadcrumbs=["Build", "Project Workspace", "Verification", "Simulations"],
            disposition=RouteMigrationDisposition.CONSOLIDATE,
            backend_endpoints=["/api/v1/simulations", "/api/v1/testing/fault-injection"],
            migration_notes="Preserve route until Verification Center exposes full fault-injection tab parity.",
        ),
        RouteMapEntry(
            route_id="dash-security",
            legacy_route="#/security",
            surface_type="dashboard_hash",
            current_label="06 Security",
            target_destination=TargetDestination.BUILD,
            target_subview="Project Workspace / Verification (Security Gates)",
            canonical_route="#/tests",
            canonical_screen_id="tests",
            preserves_project_context=True,
            deep_link_pattern="#/tests?project={project_id}&gate=security",
            breadcrumbs=["Build", "Project Workspace", "Verification", "Security"],
            disposition=RouteMigrationDisposition.CONSOLIDATE,
            backend_endpoints=["/api/v1/security/findings"],
            migration_notes="Preserve route until security findings and waivers are unified inside Verification Center.",
        ),
        RouteMapEntry(
            route_id="dash-observability",
            legacy_route="#/observability",
            surface_type="dashboard_hash",
            current_label="07 Observability",
            target_destination=TargetDestination.OBSERVATORY,
            target_subview="Execution Traces & Audit Logs",
            canonical_route="#/agent-observatory",
            canonical_screen_id="agent-observatory",
            preserves_project_context=True,
            deep_link_pattern="#/agent-observatory?project={project_id}&tab=logs",
            breadcrumbs=["Observatory", "Traces & Logs"],
            disposition=RouteMigrationDisposition.CONSOLIDATE,
            backend_endpoints=["/api/v1/audit-events", "/api/v1/agent-observatory"],
            migration_notes="Consolidate audit events and traces under Observatory while keeping #/observability functional.",
        ),
        RouteMapEntry(
            route_id="dash-reports",
            legacy_route="#/reports",
            surface_type="dashboard_hash",
            current_label="08 Reports & Evidence",
            target_destination=TargetDestination.BUILD,
            target_subview="Project Workspace / Evidence & Release Dossier",
            canonical_route="#/reports",
            canonical_screen_id="reports",
            preserves_project_context=True,
            deep_link_pattern="#/reports?project={project_id}&dossier={dossier_id}",
            breadcrumbs=["Build", "Project Workspace", "Verification", "Evidence & Reports"],
            disposition=RouteMigrationDisposition.KEEP,
            backend_endpoints=["/api/v1/reports", "/api/v1/testing/release-dossier/dossiers"],
            migration_notes="Keep #/reports as canonical evidence and release dossier surface.",
        ),
        RouteMapEntry(
            route_id="dash-settings",
            legacy_route="#/settings",
            surface_type="dashboard_hash",
            current_label="09 Settings & Team",
            target_destination=TargetDestination.UTILITY,
            target_subview="Workspace Settings, Account & Access",
            canonical_route="#/settings",
            canonical_screen_id="settings",
            preserves_project_context=True,
            deep_link_pattern="#/settings?section={tab}",
            breadcrumbs=["Utility", "Settings"],
            disposition=RouteMigrationDisposition.KEEP,
            backend_endpoints=["/api/v1/auth/me", "/health"],
            migration_notes="Move from competing primary nav item to persistent utility rail per Master Spec §3.",
        ),
        RouteMapEntry(
            route_id="dash-previews",
            legacy_route="#/previews",
            surface_type="dashboard_hash",
            current_label="10 Previews",
            target_destination=TargetDestination.BUILD,
            target_subview="Project Workspace / Preview & Delivery",
            canonical_route="#/previews",
            canonical_screen_id="previews",
            preserves_project_context=True,
            deep_link_pattern="#/previews?project={project_id}&env={env_id}",
            breadcrumbs=["Build", "Project Workspace", "Preview"],
            disposition=RouteMigrationDisposition.ADAPT,
            backend_endpoints=["/api/v1/lab/environments", "/api/v1/foundry/projects"],
            migration_notes="Canonical Preview surface in Project Workspace; absorbs embedded product viewer.",
        ),
        RouteMapEntry(
            route_id="dash-product-viewer",
            legacy_route="#/product-viewer",
            surface_type="dashboard_hash",
            current_label="11 Product Viewer",
            target_destination=TargetDestination.BUILD,
            target_subview="Project Workspace / Embedded Preview Frame",
            canonical_route="#/previews",
            canonical_screen_id="previews",
            preserves_project_context=True,
            deep_link_pattern="#/previews?project={project_id}&mode=embed",
            breadcrumbs=["Build", "Project Workspace", "Preview", "Live Frame"],
            disposition=RouteMigrationDisposition.CONSOLIDATE,
            backend_endpoints=["/api/v1/foundry/projects"],
            migration_notes="Consolidate iframe preview directly into Build -> Preview with environment/data-mode banner.",
        ),
        RouteMapEntry(
            route_id="dash-project-inbox",
            legacy_route="#/project-inbox",
            surface_type="dashboard_hash",
            current_label="12 Project Inbox",
            target_destination=TargetDestination.HOME,
            target_subview="Active Runs, Queue & Approvals",
            canonical_route="#/overview",
            canonical_screen_id="overview",
            preserves_project_context=True,
            deep_link_pattern="#/overview?panel=inbox",
            breadcrumbs=["Home", "Active Runs & Queue"],
            disposition=RouteMigrationDisposition.CONSOLIDATE,
            backend_endpoints=["/api/v1/builder/runs", "/api/v1/projects"],
            migration_notes="Consolidate autonomous inbox queue into Home Overview and Observatory intervention queue.",
        ),
        RouteMapEntry(
            route_id="dash-software-galaxy",
            legacy_route="#/software-galaxy",
            surface_type="dashboard_hash",
            current_label="13 Software Galaxy",
            target_destination=TargetDestination.INTELLIGENCE,
            target_subview="Repository Explorer & Software DNA",
            canonical_route="#/software-galaxy",
            canonical_screen_id="software-galaxy",
            preserves_project_context=True,
            deep_link_pattern="#/software-galaxy?node={node_id}",
            breadcrumbs=["Intelligence", "Repository Explorer"],
            disposition=RouteMigrationDisposition.KEEP,
            backend_endpoints=["/api/v1/galaxy", "/api/v1/knowledge-graph"],
            migration_notes="Keep #/software-galaxy under Intelligence; pair graph with accessible list/table inspector.",
        ),
        RouteMapEntry(
            route_id="dash-intelligence-library",
            legacy_route="#/intelligence-library",
            surface_type="dashboard_hash",
            current_label="14 Intelligence Library",
            target_destination=TargetDestination.INTELLIGENCE,
            target_subview="Capability Explorer & Provenance",
            canonical_route="#/intelligence-library",
            canonical_screen_id="intelligence-library",
            preserves_project_context=True,
            deep_link_pattern="#/intelligence-library?capability={capability_id}",
            breadcrumbs=["Intelligence", "Capability Explorer"],
            disposition=RouteMigrationDisposition.KEEP,
            backend_endpoints=["/api/v1/catalog/capabilities", "/api/v1/capabilities"],
            migration_notes="Keep #/intelligence-library as Capability Explorer inside Intelligence destination.",
        ),
        RouteMapEntry(
            route_id="dash-assembly-floor",
            legacy_route="#/assembly-floor",
            surface_type="dashboard_hash",
            current_label="15 Assembly Floor",
            target_destination=TargetDestination.BUILD,
            target_subview="Project Workspace / Blueprint & Workshop",
            canonical_route="#/assembly-floor",
            canonical_screen_id="assembly-floor",
            preserves_project_context=True,
            deep_link_pattern="#/assembly-floor?project={project_id}&node={component_id}",
            breadcrumbs=["Build", "Project Workspace", "Blueprint & Workshop"],
            disposition=RouteMigrationDisposition.ADAPT,
            backend_endpoints=["/api/v1/architecture/options", "/api/v1/factory/assemble"],
            migration_notes="Canonical Blueprint & Workshop route in Build; links directly to Architecture Sandbox.",
        ),
        RouteMapEntry(
            route_id="dash-evolution-timeline",
            legacy_route="#/evolution-timeline",
            surface_type="dashboard_hash",
            current_label="16 Evolution Timeline",
            target_destination=TargetDestination.EVOLUTION,
            target_subview="Engineering Control Plane & Release History",
            canonical_route="#/evolution-timeline",
            canonical_screen_id="evolution-timeline",
            preserves_project_context=True,
            deep_link_pattern="#/evolution-timeline?proposal={proposal_id}",
            breadcrumbs=["Evolution", "Engineering Control Plane"],
            disposition=RouteMigrationDisposition.ADAPT,
            backend_endpoints=["/api/v1/builder/runs", "/api/v1/memory/entries"],
            migration_notes="Anchor route for Evolution destination covering proposals, benchmarks, and rollback history.",
        ),
        RouteMapEntry(
            route_id="dash-agent-observatory",
            legacy_route="#/agent-observatory",
            surface_type="dashboard_hash",
            current_label="17 Agent Observatory",
            target_destination=TargetDestination.OBSERVATORY,
            target_subview="Live Activity & Agent Execution",
            canonical_route="#/agent-observatory",
            canonical_screen_id="agent-observatory",
            preserves_project_context=True,
            deep_link_pattern="#/agent-observatory?run={run_id}&assignment={assignment_id}",
            breadcrumbs=["Observatory", "Live Activity"],
            disposition=RouteMigrationDisposition.KEEP,
            backend_endpoints=["/api/v1/agent-observatory", "/api/v1/jobs"],
            migration_notes="Anchor route for Observatory destination covering live runs, approvals, and cost telemetry.",
        ),
        # --- 6 Server-Rendered /ui Routes (apps/control-plane/app/*_routes.py) ---
        RouteMapEntry(
            route_id="server-foundry-home",
            legacy_route="/ui/foundry-home",
            surface_type="server_ui",
            current_label="Foundry Home Command Center",
            target_destination=TargetDestination.HOME,
            target_subview="Command Center (Server UI)",
            canonical_route="/ui/foundry-home",
            canonical_screen_id="overview",
            preserves_project_context=True,
            deep_link_pattern="/ui/foundry-home?project_id={project_id}",
            breadcrumbs=["Home", "Command Center"],
            disposition=RouteMigrationDisposition.KEEP,
            backend_endpoints=["/api/v1/foundry-home"],
            migration_notes="Server-rendered P6-03 command center; keep active alongside SPA #/overview.",
        ),
        RouteMapEntry(
            route_id="server-agent-observatory",
            legacy_route="/ui/agent-observatory",
            surface_type="server_ui",
            current_label="Agent Observatory & Workflow Timeline",
            target_destination=TargetDestination.OBSERVATORY,
            target_subview="Workflow Timeline & Causal Inspector",
            canonical_route="/ui/agent-observatory",
            canonical_screen_id="agent-observatory",
            preserves_project_context=True,
            deep_link_pattern="/ui/agent-observatory?assignment_id={assignment_id}",
            breadcrumbs=["Observatory", "Workflow Timeline"],
            disposition=RouteMigrationDisposition.KEEP,
            backend_endpoints=["/api/v1/agent-observatory"],
            migration_notes="Server-rendered P6-06 observatory; keep active with deep links to assignments.",
        ),
        RouteMapEntry(
            route_id="server-verification-center",
            legacy_route="/ui/verification-center",
            surface_type="server_ui",
            current_label="Verification Center",
            target_destination=TargetDestination.BUILD,
            target_subview="Project Workspace / Independent Verification",
            canonical_route="/ui/verification-center",
            canonical_screen_id="tests",
            preserves_project_context=True,
            deep_link_pattern="/ui/verification-center?session_id={session_id}",
            breadcrumbs=["Build", "Project Workspace", "Verification Center"],
            disposition=RouteMigrationDisposition.KEEP,
            backend_endpoints=["/api/v1/verification-center"],
            migration_notes="Server-rendered P6-07 verification center; keep active with evidence deep links.",
        ),
        RouteMapEntry(
            route_id="server-cost-telemetry",
            legacy_route="/ui/cost-telemetry",
            surface_type="server_ui",
            current_label="Cost & Performance Telemetry",
            target_destination=TargetDestination.OBSERVATORY,
            target_subview="Resource, Budget & Cost Usage",
            canonical_route="/ui/cost-telemetry",
            canonical_screen_id="agent-observatory",
            preserves_project_context=True,
            deep_link_pattern="/ui/cost-telemetry?project_id={project_id}",
            breadcrumbs=["Observatory", "Cost & Performance"],
            disposition=RouteMigrationDisposition.KEEP,
            backend_endpoints=["/api/v1/cost-telemetry/dashboard"],
            migration_notes="Server-rendered P7-06 cost telemetry mapped under Observatory -> Resource & Cost Usage.",
        ),
        RouteMapEntry(
            route_id="server-architecture-sandbox",
            legacy_route="/api/v1/ux/architecture-sandbox/sessions/{sandbox_id}/ui",
            surface_type="server_ui",
            current_label="Architecture Sandbox & Assembly Floor",
            target_destination=TargetDestination.BUILD,
            target_subview="Project Workspace / Blueprint Sandbox",
            canonical_route="/api/v1/ux/architecture-sandbox/sessions/{sandbox_id}/ui",
            canonical_screen_id="assembly-floor",
            preserves_project_context=True,
            deep_link_pattern="/api/v1/ux/architecture-sandbox/sessions/{sandbox_id}/ui",
            breadcrumbs=["Build", "Project Workspace", "Blueprint"],
            disposition=RouteMigrationDisposition.KEEP,
            backend_endpoints=["/api/v1/ux/architecture-sandbox"],
            migration_notes="Server-rendered P6-05 interactive architecture sandbox mapped to Build -> Blueprint.",
        ),
        RouteMapEntry(
            route_id="server-accessibility-benchmark",
            legacy_route="/api/v1/ux/accessibility-benchmark/ui",
            surface_type="server_ui",
            current_label="UX Accessibility & Usability Benchmark",
            target_destination=TargetDestination.EVOLUTION,
            target_subview="Evaluations & Accessibility Benchmarks",
            canonical_route="/api/v1/ux/accessibility-benchmark/ui",
            canonical_screen_id="evolution-timeline",
            preserves_project_context=False,
            deep_link_pattern="/api/v1/ux/accessibility-benchmark/ui",
            breadcrumbs=["Evolution", "Evaluations & Benchmarks"],
            disposition=RouteMigrationDisposition.KEEP,
            backend_endpoints=["/api/v1/ux/accessibility-benchmark"],
            migration_notes="Server-rendered P6-08 WCAG/usability benchmark mapped under Evolution -> Evaluations.",
        ),
    ]


def audit_route_map(
    *,
    routes: list[RouteMapEntry],
    screens: list[ScreenDefinition],
    expected_dashboard_sections: tuple[str, ...] = ALL_17_DASHBOARD_SECTIONS,
) -> RouteMapAudit:
    """Verify all UI-02 information architecture & route map invariants."""
    violations: list[str] = []
    screen_ids = {s.screen_id for s in screens}

    # 1. Unique route_ids and legacy_routes.
    route_ids = [r.route_id for r in routes]
    if len(route_ids) != len(set(route_ids)):
        violations.append("Duplicate route_id entries detected in UI-02 route map.")
    legacy_keys = [_normalize_route_key(r.legacy_route) for r in routes]
    if len(legacy_keys) != len(set(legacy_keys)):
        violations.append("Duplicate legacy_route entries detected in UI-02 route map.")

    # 2. All 5 primary destinations covered.
    covered_destinations = {r.target_destination for r in routes}
    missing_destinations = [
        d.value for d in PRIMARY_TARGET_DESTINATIONS if d not in covered_destinations
    ]
    all_five_covered = len(missing_destinations) == 0
    if missing_destinations:
        violations.append(f"Missing primary UI-02 destinations: {', '.join(missing_destinations)}")

    # 3. Every one of the 17 dashboard sections is mapped (zero unmapped legacy routes).
    mapped_legacy_set = set(legacy_keys)
    unmapped_sections = [
        sec for sec in expected_dashboard_sections if f"#/{sec}" not in mapped_legacy_set
    ]
    zero_unmapped = len(unmapped_sections) == 0
    if unmapped_sections:
        violations.append(f"Unmapped legacy dashboard sections: {', '.join(unmapped_sections)}")

    # 4. Every route references a valid canonical screen and no canonical screen is orphaned.
    referenced_screens: set[str] = set()
    deep_links_ok = True
    for r in routes:
        if r.canonical_screen_id not in screen_ids:
            violations.append(
                f"Route '{r.route_id}' references unknown canonical_screen_id '{r.canonical_screen_id}'."
            )
        else:
            referenced_screens.add(r.canonical_screen_id)
        if not r.deep_link_pattern.strip() or not r.breadcrumbs:
            deep_links_ok = False
            violations.append(f"Route '{r.route_id}' is missing deep_link_pattern or breadcrumbs.")

    orphan_screens = sorted(screen_ids - referenced_screens)
    zero_orphans = len(orphan_screens) == 0
    if orphan_screens:
        violations.append(
            f"Orphan canonical screens with no mapped route: {', '.join(orphan_screens)}"
        )

    # 5. Settings must live in UTILITY (non-competing with primary destinations per Master Spec §3).
    settings_routes = [r for r in routes if r.canonical_screen_id == "settings"]
    settings_non_competing = bool(settings_routes) and all(
        r.target_destination == TargetDestination.UTILITY for r in settings_routes
    )
    if not settings_non_competing:
        violations.append(
            "Settings route must be placed in TargetDestination.UTILITY, not a competing primary destination."
        )

    dashboard_count = sum(1 for r in routes if r.surface_type == "dashboard_hash")
    server_ui_count = sum(1 for r in routes if r.surface_type == "server_ui")

    passed = (
        len(violations) == 0
        and all_five_covered
        and zero_unmapped
        and zero_orphans
        and settings_non_competing
        and deep_links_ok
    )

    return RouteMapAudit(
        passed=passed,
        total_routes=len(routes),
        dashboard_sections_mapped=dashboard_count,
        server_ui_routes_mapped=server_ui_count,
        all_five_destinations_covered=all_five_covered,
        zero_unmapped_legacy_routes=zero_unmapped,
        zero_orphan_canonical_screens=zero_orphans,
        settings_non_competing=settings_non_competing,
        deep_links_defined=deep_links_ok,
        violations=violations,
    )


def build_route_map(
    *,
    screens: list[ScreenDefinition] | None = None,
) -> InformationArchitectureRouteMap:
    """Assemble and audit the canonical UI-02 Information Architecture + Route Map."""
    canonical_screens = screens if screens is not None else _build_canonical_screens()
    routes = _build_route_map_entries()
    audit = audit_route_map(routes=routes, screens=canonical_screens)
    return InformationArchitectureRouteMap(
        l3_reused_capabilities=L3_VERIFIED_CAPABILITIES,
        primary_destinations=list(PRIMARY_TARGET_DESTINATIONS),
        utility_destinations=[TargetDestination.UTILITY],
        routes=routes,
        audit=audit,
    )
