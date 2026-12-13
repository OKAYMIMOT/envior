# ENVIOR — Software Intelligence Foundry & POC Lab
## Master Architecture, Product Direction, and Antigravity Engineering Handoff

**Document type:** Authoritative product and engineering handoff  
**Repository:** `https://github.com/OKAYMIMOT/envior`  
**Product direction:** CLI + API-first AI Software Foundry with a continuously expanding Software Intelligence Library and integrated POC Lab  
**Status:** Target architecture and implementation directive; repository implementation must be audited before assuming any capability exists  
**Audience:** Google Antigravity and any AI/software engineering agent working on Envior  
**Operating principle:** Understand first. Preserve working systems. Build incrementally. Prove everything.

---

# 0. Mandatory instruction to the receiving agent

Treat this document as the current product-direction handoff for Envior. Read it before planning or changing the repository.

The direction is not merely to build a conventional POC Lab, a GitHub code search tool, or another AI coding assistant. Envior is intended to become:

> **An API-first AI Software Foundry that builds a structured, continuously improving understanding of software, reuses verified engineering capabilities, assembles and improves complete applications, and proves the results inside controlled POC environments.**

The original POC Lab remains important. It becomes the execution, experimentation, and validation pillar of the broader platform.

The foundational principle is:

> **Make engineering intelligence reusable. Do not make every project rediscover the same engineering knowledge.**

Every repository analyzed should improve Envior's understanding of software. Every successful project should contribute reusable, evidence-backed knowledge. Every failure should produce a useful engineering record, not an unverified rule. The tenth application should require less repeated work than the first because the platform has accumulated useful, validated knowledge.

## 0.1 What the agent must do first

Do not immediately begin a large implementation or rewrite.

1. Read this handoff completely.
2. Inspect the current repository, branches, commits, working tree, tests, CI, infrastructure, and existing agent instructions.
3. Read `AGENTS.md`, `CLAUDE.md`, `.github` instructions, and any existing project-specific rules if present.
4. Map what is implemented, partially implemented, planned only, broken, duplicated, or obsolete.
5. Identify the existing CLI/API-first changes and preserve them.
6. Compare the actual repository against this target architecture.
7. Produce an implementation-gap report with evidence and a dependency-ordered plan.
8. Propose the first small, testable milestone.
9. Do not claim a feature exists because it appears in a README, diagram, plan, or this document.
10. Do not replace functioning systems merely to match this proposed architecture.

**The repository is the implementation source of truth. This handoff is the product-direction source of truth.** When they differ, document the gap and plan a safe migration; do not silently assume either side is already complete.

## 0.2 Agent operating rules

- Audit before editing.
- Preserve functioning code and user decisions.
- Prefer small, reviewable pull requests.
- Use the existing project conventions unless there is evidence they are inadequate.
- Do not duplicate business logic between CLI, API, workers, and agent adapters.
- Keep the API authoritative; CLI and agents are clients.
- Do not expose unrestricted shell, host, cloud, or repository access to an AI agent.
- Treat external repositories and generated code as untrusted.
- Keep original source repositories immutable; work on isolated copies or derived workspaces.
- Track source provenance, version, license, and modifications.
- Never label code “verified,” “secure,” “production-ready,” or “compatible” without evidence and a defined scope.
- Do not silently skip failing tests or weaken security controls to make tests pass.
- Do not run destructive operations, publish releases, incur paid cloud costs, or create billable resources without the required approval.
- Do not request passwords, API keys, private keys, or cloud root credentials in chat.
- Use local inference and deterministic operations where appropriate, but do not force local models onto tasks they cannot perform reliably.
- Do not build an agent swarm or multi-model system before a measured need exists.
- Avoid mass GitHub ingestion before the ingestion, analysis, licensing, isolation, and quality controls work.
- After every meaningful change, run relevant tests and report exact evidence.
- Keep durable project instructions in version control and enforce critical permissions in code, not prompts alone.

---

# 1. Product definition and identity

## 1.1 Product name and positioning

**Envior — AI Software Foundry & POC Infrastructure**

Suggested concise description:

> An API-first platform for understanding existing software, discovering and validating reusable capabilities, composing new applications, and testing the results in isolated environments.

Longer description:

Envior combines software intelligence, reusable engineering knowledge, AI-assisted software composition, and controlled execution infrastructure. It analyzes complete repositories and individual capabilities, creates structured representations of their architecture and behavior, evaluates their suitability for reuse, and helps assemble new systems from verified components, subsystems, and blueprints. It then builds, tests, scans, and documents the resulting software in isolated environments.

Envior should also support ordinary POC workflows independently of software composition: experimenting with frameworks, models, infrastructure, integrations, and unfamiliar projects.

## 1.2 The three primary pillars

| Pillar | Responsibility | Representative capabilities |
|---|---|---|
| **Software Intelligence** | Understand software and retain useful engineering knowledge. | Repository ingestion, Software DNA, dependency graphs, code search, capability extraction, quality and license assessment, engineering memory. |
| **Software Foundry** | Plan, assemble, generate, adapt, and improve applications. | Requirement analysis, architecture planning, capability selection, compatibility checks, composition, code generation, project evolution. |
| **POC Lab** | Execute, experiment, validate, and report. | Isolated workspaces, containers, builds, tests, security scans, integrations, deployment experiments, artifacts, reproducible runs. |

The **CLI and API are the platform interfaces**, not a fourth product pillar. The web dashboard may remain as an optional client.

## 1.3 What Envior is not

Envior is not:
- Merely a dashboard for managing cloud resources.
- Merely a repository mirror or GitHub clone manager.
- Merely semantic code search.
- Merely an AI coding agent or prompt wrapper.
- A system that blindly concatenates code from unrelated projects.
- A guarantee that arbitrary software can be built without AI inference.
- A model-training project by default.
- A replacement for human review, software testing, or security engineering.

Its differentiated value should come from the complete workflow and accumulated evidence: **understand → evaluate → plan → compose → execute → validate → learn**.

---

# 2. Product objectives and success criteria

## 2.1 Primary objectives

1. Reverse-engineer and structurally understand complete software repositories.
2. Build a searchable, provenance-aware catalog of reusable software knowledge.
3. Represent reusable assets at component, subsystem, and blueprint levels.
4. Evaluate quality, security, license, compatibility, maturity, and reuse suitability.
5. Reuse stored knowledge to reduce repeated analysis and unnecessary model inference.
6. Assemble new applications using existing capabilities plus generated integration and missing functionality.
7. Run builds, tests, scans, and integration checks in isolated environments.
8. Retain validated results, failures, fixes, decisions, and lessons as engineering memory.
9. Support project evolution: analyze, upgrade, refactor, and validate existing applications.
10. Expose capabilities through a stable API and usable CLI, with controlled AI-agent access.
11. Keep the POC Lab useful for standalone experimentation and validation.
12. Measure whether Envior improves development time, cost, reliability, and reuse.

## 2.2 Non-goals for the initial implementation

Do not make these early requirements:
- Training a foundation model from scratch.
- Fine-tuning a model on every ingested repository.
- Ingesting all of GitHub.
- Supporting every programming language and framework at full fidelity immediately.
- Running many large local models concurrently.
- Automatically merging or deploying generated code to production without approval.
- Fully autonomous, unrestricted agents.
- A large marketplace with public submissions, ratings, payments, and vendor management.
- Perfect automatic integration of arbitrary components.
- Replacing all developer tools or IDEs.

Build the data model and architecture so future expansion is possible, but implement a narrow, demonstrably useful vertical slice first.

## 2.3 Measurable product outcomes

Envior must measure:
- Time from request to a working, tested application.
- Time spent analyzing repositories and planning.
- Percentage of selected capabilities actually reused.
- Percentage of generated code versus reused code.
- Build success rate.
- Unit, integration, and end-to-end test pass rates.
- Security findings by severity and disposition.
- Number of integration failures and repair attempts.
- Human interventions and approval requests.
- Local and remote model calls, tokens, latency, and cost.
- Infrastructure/runtime cost per successful task.
- Reuse success across independent projects.
- False-positive and false-negative rates in capability matching.
- Staleness of indexed repositories and capabilities.

Never report “X% of code reused” without defining the calculation. Lines of code are a weak metric. Prefer capability-level reuse and the amount of engineering work avoided.

---

# 3. CLI + API-first architecture

## 3.1 Authoritative architecture rule

**The API is the authoritative application interface. The CLI is a first-class API client. AI agents and external tools are also API clients.**

The CLI must not implement a second copy of business logic. API endpoints must call shared application services. Workers must call the same domain services or well-defined internal interfaces.

Recommended logical structure:

```text
Humans / CI / Antigravity / Other Agents / External Applications
                         |
                 +-------+-------+
                 |               |
                CLI         External Clients
                 |               |
                 +-------+-------+
                         |
                   Versioned API
                         |
              Authentication / Authorization
                         |
                 Application Services
                         |
       +-----------------+-------------------+
       |                 |                   |
 Software Intelligence  Software Foundry    POC Lab
       |                 |                   |
 Repository analysis    Project planner     Workspaces
 Software DNA           Capability selector  Containers
 Capability catalog     Composition engine   Build/test workers
 Engineering memory     Code generation       Security scanners
 Compatibility engine   Project evolution     Artifacts/results
       |                 |                   |
       +-----------------+-------------------+
                         |
           Persistence / Queue / Event Bus
                         |
       Databases / Object Storage / Search / Cache
                         |
              Controlled Infrastructure Adapters
                         |
               Local Runtime / Cloud Runtime
```

Governance is cross-cutting: identity, authorization, policy, audit, quotas, cost controls, provenance, approvals, and security apply to every layer.

## 3.2 API requirements

- Use explicit versioning, initially `/api/v1`.
- Publish an OpenAPI specification generated from the actual implementation.
- Define stable request/response schemas and error formats.
- Use pagination, filtering, sorting, and bounded result sizes.
- Support idempotency for operations that create resources or start jobs.
- Support asynchronous jobs for long-running ingestion, analysis, builds, scans, and composition.
- Provide job status, progress events, logs, cancellation, retry policy, and artifact references.
- Separate user-facing API from internal worker interfaces where appropriate.
- Apply authentication and authorization consistently.
- Add rate limits, quotas, request size limits, and execution budgets.
- Validate all inputs; never trust repository metadata or agent-provided paths.
- Provide health, readiness, and version endpoints.
- Maintain backward compatibility within a major API version where feasible.
- Record API and schema changes.
- Generate client types or SDKs from the OpenAPI contract where practical.

Suggested endpoint families (adapt to existing code; do not add all at once):

```text
/api/v1/health
/api/v1/projects
/api/v1/workspaces
/api/v1/repositories
/api/v1/analyses
/api/v1/software-dna
/api/v1/capabilities
/api/v1/blueprints
/api/v1/compatibility
/api/v1/compositions
/api/v1/jobs
/api/v1/executions
/api/v1/tests
/api/v1/security-scans
/api/v1/artifacts
/api/v1/engineering-memory
/api/v1/models
/api/v1/audit-events
```

The API should expose meaningful domain operations, not arbitrary database CRUD for every table.

## 3.3 CLI requirements

The CLI should be a complete, practical interface to Envior.

Requirements:
- Connect to a local or remote Envior API.
- Support configuration profiles and environment-variable overrides.
- Support interactive human output and machine-readable JSON.
- Use predictable exit codes.
- Provide `--help`, `--version`, `--quiet`, `--verbose`, `--json`, and timeout options where appropriate.
- Never print secrets.
- Support non-interactive execution for scripts and CI.
- Display job IDs and provide commands to inspect, stream, cancel, and retrieve job results.
- Handle expired credentials clearly.
- Avoid silently changing the active project or environment.
- Include shell completion if the existing stack supports it.
- Keep command names stable and document them.

Illustrative command groups (not a mandate to create all immediately):

```text
envior auth login
envior config show
envior status

envior project list
envior project create
envior project inspect

envior repo add
envior repo analyze
envior repo status
envior repo refresh

envior dna inspect
envior capability search
envior capability inspect
envior capability verify

envior blueprint list
envior blueprint inspect

envior plan create
envior plan inspect

envior compose
envior workspace create
envior build
envior test
envior scan
envior logs
envior job status
envior job cancel
envior artifact list

envior memory search
envior report
```

The CLI should invoke API operations and render their responses. If a CLI command requires a local-only operation, define that explicitly and keep its behavior separate from server-side operations.

## 3.4 Dashboard

The dashboard is optional. It should consume the same API and must not own core business logic.

Retain or improve it only when useful for:
- Project overview.
- Repository/capability exploration.
- Job progress and logs.
- Architecture visualizations.
- Execution history.
- Reports and artifacts.
- Policy and approval workflows.

Do not block CLI/API functionality on dashboard work.

---

# 4. Software Intelligence: repository reverse engineering

## 4.1 Repository ingestion pipeline

A repository should move through explicit states:

```text
Discovered
  → Source/License Preflight
  → Retrieved into Isolated Staging
  → Immutable Source Snapshot
  → Static Inventory
  → Dependency and Build Analysis
  → Structural/Architectural Analysis
  → Capability Extraction
  → Quality/Security Assessment
  → Evidence and Confidence Review
  → Indexed and Searchable
  → Refresh / Supersede / Archive
```

Every stage should record status, timestamps, tool versions, errors, and evidence. Partial analysis must remain distinguishable from complete analysis.

## 4.2 Source discovery and ingestion

Initial sources:
- User-provided Git repositories.
- Selected public GitHub repositories.
- The user's own repositories.
- Official framework/library repositories when useful.
- Local project directories explicitly authorized by the user.

Requirements:
- Start with a curated corpus, not mass cloning.
- Respect repository access controls and platform rate limits.
- Record repository URL, owner, name, commit SHA, branch/tag, release, retrieval time, and source type.
- Preserve a read-only source snapshot or reproducible reference to the exact commit.
- Never execute repository code during initial metadata inspection.
- Do not include secrets, `.env` files, private keys, credentials, or user data in indexes.
- Apply file-size, file-count, archive-depth, and processing-time limits.
- Detect generated files, vendored dependencies, binaries, and irrelevant artifacts.
- Provide exclusions and user-configurable analysis scope.
- Re-analyze when source commit changes; keep prior analysis history.

## 4.3 Software DNA

Software DNA is the structured representation of a repository and its internal relationships. It is not merely a generated README or an LLM summary.

It should capture:

**Identity**
- Repository identity and source provenance.
- Commit/release analyzed.
- License and license-detection confidence.
- Maintainer/activity signals where available.
- Analysis timestamp and analyzer versions.

**Technology**
- Languages and versions.
- Frameworks and versions.
- Package managers and lockfiles.
- Databases, queues, caches, and external services.
- Runtime and deployment targets.
- Infrastructure-as-code and container technologies.

**Structure**
- Applications, packages, modules, services, workers, and shared libraries.
- Entry points and executable commands.
- Important files and configuration.
- Module dependency graph.
- Internal and external service relationships.

**Interfaces**
- API routes and schemas.
- Events, queues, and message contracts.
- CLI commands.
- Database interfaces and migrations.
- External integrations.
- Environment variables and configuration contracts, with secret values excluded.

**Data**
- Models, schemas, entities, relationships, migrations.
- Data ownership and tenancy boundaries when inferable.
- Sensitive-data handling patterns.
- Data import/export interfaces.

**Behavior**
- Business workflows and state transitions.
- Background jobs and scheduled tasks.
- Error-handling patterns.
- Authentication and authorization flows.
- Important user journeys where tests or documentation provide evidence.

**Quality**
- Test suites and types.
- Build status and reproducibility.
- Coverage when measurable.
- Lint/type-check status.
- Static analysis and security findings.
- Dependency health and known vulnerabilities.
- Maintainability signals and technical debt.
- Documentation quality.

**Deployment and operations**
- Build and startup instructions.
- Container and infrastructure definitions.
- Health checks.
- Logging, metrics, tracing.
- Backup and recovery mechanisms where present.
- Deployment assumptions and external dependencies.

**Limitations and uncertainty**
- Missing tests.
- Unclear interfaces.
- Unverified behavior.
- Incomplete or stale documentation.
- Inferred facts versus observed facts.
- Confidence and supporting evidence.

Every important Software DNA claim should identify its evidence source: file path, symbol, manifest, test result, command output, documentation, or analyzer result. Keep facts, inferences, and model-generated hypotheses distinct.

## 4.4 Multi-language analysis strategy

Do not assume one parser or model can understand every stack equally well.

Use a layered strategy:
1. File and manifest detection.
2. Language-specific parsers and static-analysis tools.
3. Build-system and package-manager inspection.
4. Framework-specific analyzers where available.
5. Test discovery and execution in isolation.
6. Model-assisted interpretation for unresolved semantic questions.
7. Human review for high-impact or low-confidence findings.

Start with the stacks already present in Envior and the user's initial repositories. Expand based on actual project demand and measurable analyzer quality.

Possible future language families include Python, TypeScript/JavaScript, Java, Go, C#, Rust, PHP, Ruby, and others. Do not claim full support until tested.

---

# 5. Capability catalog and reusable software memory

## 5.1 Core concept

Do not treat the catalog as a folder of cloned repositories.

It is a structured index of reusable engineering assets, linked to immutable source provenance and validated implementations.

A capability may be:
- A function or library.
- A UI component.
- An API service.
- A worker.
- A subsystem.
- A complete application module.
- A deployment pattern.
- A tested integration.
- An architecture blueprint.
- A documented engineering solution.

## 5.2 Three reuse levels

| Level | Definition | Example |
|---|---|---|
| **Component** | A focused, relatively small capability with a defined interface. | Authentication adapter, file uploader, notification client. |
| **Subsystem** | Multiple components that work together to deliver a meaningful function. | Inventory management with models, APIs, workflows, tests, and UI. |
| **Blueprint** | A reusable application/system foundation with architecture and integration guidance. | Multi-tenant SaaS foundation or AI document-processing platform. |

Envior should prefer the highest reuse level that satisfies the requirement and passes compatibility checks. Do not decompose a proven subsystem into dozens of pieces without a reason.

## 5.3 Capability contract

Every capability intended for reuse should have a structured contract.

Minimum fields:

```yaml
capability:
  id: stable-unique-id
  name: descriptive-name
  version: semantic-or-source-derived-version
  level: component | subsystem | blueprint
  summary: concise-purpose
  source:
    repository: source-url
    commit: immutable-commit-sha
    path: source-path
    license: detected-license
    provenance_id: provenance-record
  implementation:
    languages: []
    frameworks: []
    runtime: []
    package_managers: []
  interfaces:
    inputs: []
    outputs: []
    api_contracts: []
    events: []
    cli_contracts: []
  dependencies:
    internal: []
    external: []
    services: []
    infrastructure: []
  requirements:
    environment: []
    permissions: []
    secrets_references: []
    resources: {}
  data:
    models: []
    migrations: []
    storage_assumptions: []
  quality:
    build_status: unknown
    tests_status: unknown
    security_status: unknown
    maturity: L0
    confidence: 0.0
  compatibility:
    supported_stacks: []
    known_conflicts: []
    adapters_required: []
  evidence:
    test_runs: []
    scan_runs: []
    evidence_refs: []
  reuse:
    allowed: unknown
    restrictions: []
    modifications: []
```

This is illustrative. Define and version a formal schema in the repository. Avoid untyped arbitrary JSON becoming the only contract.

## 5.4 Capability maturity levels

Use explicit maturity labels. A maturity label must be earned through evidence.

| Level | Meaning | Minimum evidence |
|---|---|---|
| **L0 — Discovered** | Found but not deeply analyzed. | Source identity and basic metadata. |
| **L1 — Analyzed** | Structure and purpose documented. | Software DNA and evidence-linked description. |
| **L2 — Contracted** | Interfaces, dependencies, requirements, and license understood. | Capability contract and dependency inventory. |
| **L3 — Verified** | Builds/tests/scans passed within a defined scope. | Reproducible test/build/scan records and known limitations. |
| **L4 — Integrated** | Successfully integrated into another application. | Integration evidence and regression results. |
| **L5 — Reused** | Reused successfully across multiple independent projects. | Multiple independent integration records and maintained provenance. |

Do not confuse “tests exist” with “tests pass.” Do not infer maturity from stars, downloads, popularity, or a polished README.

## 5.5 Quality and suitability scoring

Create a transparent scorecard, not an opaque AI rating.

Possible dimensions:
- Build reproducibility.
- Test quality and pass rate.
- Static-analysis findings.
- Security posture.
- Dependency health.
- License clarity and reuse restrictions.
- Documentation and interface clarity.
- Maintenance/activity indicators.
- Compatibility with target stack.
- Evidence confidence.
- Integration complexity.
- Proven reuse history.

Show dimension scores, evidence, unknowns, and weighting. A high score must never override a license restriction or critical security finding. Some criteria should be hard gates, not points.

Popularity is a discovery signal, not a quality verdict.

## 5.6 Source preservation and provenance

- Keep source snapshots immutable.
- Store derived patches and adaptations separately.
- Record every source file or component copied/adapted, where practical.
- Preserve required copyright and license notices.
- Track transitive dependencies and their licenses.
- Do not strip attribution.
- Do not assume that public GitHub code is unrestricted for reuse.
- Block or require legal review for incompatible, unknown, or restrictive licenses according to configured policy.
- Generate a provenance report for every composed application.
- Allow a capability to be deprecated, superseded, quarantined, or withdrawn without erasing historical evidence.

---

# 6. Compatibility and integration laboratory

This is a critical subsystem. Repository search alone cannot establish that two components work together.

## 6.1 Compatibility dimensions

Evaluate:
- Programming language and runtime versions.
- Framework versions.
- Package-manager and dependency constraints.
- Database engine and schema assumptions.
- Authentication and authorization models.
- Tenant and identity boundaries.
- API protocols and schemas.
- Event/message contracts.
- Data formats and serialization.
- Operating system and architecture.
- Container/runtime requirements.
- Infrastructure assumptions.
- Configuration and secret requirements.
- License compatibility.
- Security requirements.
- Performance/resource assumptions.

## 6.2 Compatibility result

Return explicit outcomes:
- Compatible based on verified evidence.
- Compatible with an adapter or migration.
- Potentially compatible; unverified.
- Incompatible.
- Blocked by license/security policy.
- Insufficient evidence.

Include reasons, affected interfaces, suggested remediation, and test requirements. Never collapse uncertainty into a simple “compatible” boolean.

## 6.3 Integration test harness

The POC Lab should be able to create an isolated integration workspace containing selected capabilities, adapters, test fixtures, and synthetic data.

Run:
- Dependency resolution.
- Compilation/build.
- Contract tests.
- API integration tests.
- Database migration tests.
- Authentication/authorization tests.
- Event and workflow tests.
- End-to-end tests where practical.
- Security scans.
- Resource and performance checks when relevant.

Persist the exact versions, configuration, logs, results, and artifacts.

---

# 7. Software composition and project factory

## 7.1 Target workflow

A user should be able to describe a desired application in natural language or structured requirements.

Example:

> Build a multi-tenant SaaS inventory management platform with AI forecasting, user permissions, reporting, notifications, and a documented API.

Envior should process the request as follows:

1. **Intake:** Parse the request, identify actors, workflows, data, constraints, integrations, and acceptance criteria.
2. **Clarification:** Ask only for information that materially changes architecture, permissions, cost, or acceptance.
3. **Requirements model:** Convert the request into a structured, versioned specification.
4. **Capability discovery:** Search components, subsystems, blueprints, prior projects, and engineering memory.
5. **Selection:** Rank candidate assets using suitability, maturity, compatibility, license, security, and evidence.
6. **Architecture:** Create a system design and explain reuse versus new implementation.
7. **Preflight:** Check licensing, dependencies, interfaces, data models, permissions, cost, and integration risk.
8. **Plan:** Create bounded tasks with dependencies, acceptance criteria, and approval gates.
9. **Workspace:** Create an isolated project workspace from pinned source versions.
10. **Composition:** Integrate selected assets, generate adapters, and implement missing features.
11. **Validation:** Build, test, scan, and run integration scenarios.
12. **Repair:** Diagnose and attempt bounded repairs; preserve logs and diffs.
13. **Review:** Present evidence, unresolved risks, and required human decisions.
14. **Delivery:** Produce source, architecture documentation, test/security reports, provenance manifest, and reproducible run instructions.
15. **Learning:** Propose new capabilities and lessons for the catalog; only promote them after validation and policy checks.

## 7.2 Reuse-first, not reuse-at-all-costs

The planner must choose among:
- Reuse unchanged.
- Reuse with configuration.
- Reuse with an adapter.
- Fork and adapt.
- Reimplement.
- Reject.

A component should not be reused merely because it exists. A clean, small implementation may be safer and cheaper than adapting an unsuitable subsystem.

Record why each choice was made.

## 7.3 Composition manifest

Every generated project should include a machine-readable manifest with:
- Original request and requirements version.
- Architecture version.
- Selected capabilities and exact source commits.
- Capability maturity and evidence references.
- Reuse mode for each asset.
- Generated files/modules.
- Adapters and migrations.
- Dependencies and license inventory.
- Model/provider/task records where policy permits.
- Build/test/scan run IDs.
- Human approvals.
- Known limitations and unresolved risks.

This makes a generated application auditable and reproducible.

## 7.4 Project blueprints

Eventually provide reusable starting points for common classes of systems:
- SaaS and multi-tenant applications.
- AI document-processing systems.
- Nonprofit operations and resource allocation.
- Inventory and logistics.
- Marketplaces and transaction workflows.
- Internal operations platforms.
- Cybersecurity tools and integrations.
- Research and experimentation environments.

Blueprints must be versioned, tested, and treated as starting architectures—not guarantees that every resulting application is production-ready.

---

# 8. Engineering memory and learning loop

## 8.1 Three sources of knowledge

**A. External software**
- Public and private repositories the user authorizes.
- Frameworks, libraries, official examples, and documented patterns.
- Source versions, licenses, and provenance.

**B. First-party projects**
- MovingOn.
- Harborlight.
- Filmbrain.
- Envior.
- Future user-authorized projects.

**C. Envior's own engineering history**
- Plans and architecture decisions.
- Builds and test results.
- Integration attempts.
- Failures and root causes.
- Repairs and regression results.
- Model evaluations.
- Human corrections and approvals.

## 8.2 Memory categories

Separate the following stores logically, even if the initial implementation uses one database:

1. **Repository memory:** What was analyzed and at which source version.
2. **Software DNA:** Structured repository and component understanding.
3. **Capability memory:** Reusable assets and contracts.
4. **Architecture memory:** Patterns, decisions, constraints, and trade-offs.
5. **Execution memory:** Jobs, commands, logs, artifacts, and test evidence.
6. **Failure/repair memory:** Symptoms, root causes, fixes, and verification.
7. **Project memory:** Requirements, decisions, accepted/rejected proposals, current state.
8. **Model evaluation memory:** Task performance, latency, cost, and reliability.
9. **Governance memory:** Approvals, policy decisions, provenance, and audit records.

## 8.3 Store evidence, not just conclusions

Example: an integration attempt discovers a dependency conflict.

Store:
- The task and environment.
- Exact source versions and lockfiles.
- Error output and logs.
- The suspected root cause, labeled as a hypothesis.
- The change made.
- Tests run before and after.
- Whether the fix passed.
- Known applicability conditions.
- Whether the fix was reviewed.
- Whether it is safe to recommend again.

A failed attempt must not become a reusable “solution” merely because an agent wrote a plausible explanation.

## 8.4 Confidence, freshness, and contradiction

Memory records should include:
- Evidence references.
- Confidence.
- Source and observation date.
- Applicable versions/stacks.
- Expiration or revalidation policy where needed.
- Superseded/contradicted status.
- Review status.

When evidence conflicts, preserve the conflict and surface it. Do not silently overwrite older findings.

## 8.5 Learning is not automatic model training

Initial learning should mean:
- Persist structured knowledge.
- Improve search and retrieval.
- Reuse verified patterns and fixes.
- Improve ranking using measured outcomes.
- Update templates and deterministic rules through reviewed changes.
- Evaluate prompts and model routing against task results.

Do not automatically fine-tune a model on raw repositories or unreviewed agent transcripts. Fine-tuning is a later, separate project requiring data rights, quality controls, evaluation sets, privacy review, and a demonstrated advantage over retrieval and tools.

---

# 9. Low-inference and cost-efficient operation

## 9.1 Design goal

Minimize repeated inference without sacrificing correctness.

The goal is not “zero AI.” The goal is to invoke AI only when deterministic tools, cached knowledge, and previously validated results are insufficient.

## 9.2 Four-level intelligence stack

| Level | Work | Preferred method |
|---|---|---|
| **1. Indexed memory** | Search source, symbols, metadata, dependency graphs, contracts, prior results. | Deterministic search/indexing. |
| **2. Deterministic engine** | Dependency checks, schema validation, version matching, policy gates, known recipes, job execution. | Normal code and tools. |
| **3. Local intelligence** | Classification, summarization, candidate ranking, simple planning, routine code interpretation. | One shared local inference service where capable. |
| **4. Advanced reasoning** | Novel architecture, ambiguous requirements, complex integration, difficult debugging, security reasoning. | Remote model and/or Antigravity with scoped tools. |

## 9.3 Caching and deduplication

Implement:
- Content hashes for files and repository snapshots.
- Incremental analysis based on changed files.
- Cache keys incorporating source commit, analyzer version, configuration, and model/prompt version where relevant.
- Reuse of prior successful test results only when environment and inputs match.
- Deduplication of identical repository versions and capability artifacts.
- Embedding reuse for unchanged content.
- Request/job idempotency.
- Shared dependency and package caches in isolated worker infrastructure, with integrity checks.

Never reuse stale results without checking their cache key and validity conditions.

## 9.4 Model gateway and routing

Use a provider-neutral model gateway:
- Local and remote providers behind a common interface.
- Task-based routing.
- Per-task budgets and timeouts.
- Retry and fallback rules.
- Provider health tracking.
- Token/cost/latency logging.
- Prompt and model version records.
- Redaction of secrets and sensitive content.
- Human approval where data is sent to external providers if policy requires it.

Benchmark candidate models—including GLM, Qwen, DeepSeek, and other available options—on Envior-specific tasks. Do not select models based only on advertised parameter counts or general leaderboards.

## 9.5 Local hardware assumptions

The user's current local machine has been described as a Ryzen AI 7 445 system with 32 GB RAM and Radeon 840M graphics. Treat this as a planning constraint, not a guarantee of acceleration support.

- Verify the actual OS, driver, runtime, memory, and backend support before selecting inference infrastructure.
- Do not assume ROCm or a particular GPU backend works.
- Begin with one local inference service and conservative model sizes/quantization.
- Avoid running multiple large models concurrently.
- Use local models for suitable bounded tasks; escalate complex tasks when quality is inadequate.
- Provide a no-local-model mode so Envior remains functional on other machines.

---

# 10. POC Lab and execution infrastructure

## 10.1 Role

The POC Lab remains the controlled execution and experimentation foundation.

It must support:
- Repository analysis in isolated environments.
- Build and test workspaces.
- Component compatibility experiments.
- Full application composition.
- Model/framework evaluations.
- Security scans.
- Integration testing.
- Deployment prototypes.
- Reproducible experiment records.

## 10.2 Isolation requirements

- Treat all external repository code and generated code as untrusted.
- Use ephemeral or resettable containers/VMs.
- Run as non-root where possible.
- Restrict network egress by default.
- Apply CPU, memory, disk, process, and time limits.
- Mount source snapshots read-only when possible.
- Keep credentials outside the workspace and inject short-lived scoped credentials only when needed.
- Never expose the host Docker socket to untrusted workloads.
- Separate control-plane credentials from worker credentials.
- Apply tenant/workspace isolation.
- Capture logs and artifacts through controlled channels.
- Destroy or archive workspaces according to explicit retention policies.

## 10.3 Execution lifecycle

```text
Request
  → Policy Preflight
  → Workspace Provisioning
  → Source/Dependency Preparation
  → Build
  → Test
  → Security Scan
  → Integration/Runtime Validation
  → Evidence Collection
  → Result Review
  → Artifact Publication
  → Workspace Cleanup/Retention
```

Each stage must be recorded and resumable where safe.

## 10.4 Reproducibility

Record:
- Source commit and generated diff.
- Container image digest.
- Runtime/toolchain versions.
- Dependency lockfiles.
- Environment configuration references (not secret values).
- Test commands and parameters.
- Resource limits.
- Model/provider and prompt version when applicable.
- Execution timestamps.
- Results and artifact hashes.

---

# 11. Agent and Antigravity integration

## 11.1 Role separation

Antigravity is a reasoning and development client. Envior is the system of record and execution authority.

Recommended architecture:

```text
Antigravity / Other Agents
          |
     MCP Adapter
          |
  Envior API + Policy Layer
          |
  Application Services
          |
  Isolated Workspaces / Workers
```

Use MCP where it provides a useful standard interface, but keep the API authoritative. MCP tools should call Envior services rather than implement independent business logic.

## 11.2 Agent tool principles

Expose narrow, typed tools, for example:
- `project.get_context`
- `repository.search`
- `repository.analyze`
- `software_dna.get`
- `capability.search`
- `capability.inspect`
- `compatibility.evaluate`
- `plan.create`
- `workspace.create`
- `workspace.read`
- `workspace.write`
- `build.start`
- `test.run`
- `security.scan`
- `job.get`
- `job.cancel`
- `logs.get`
- `artifact.list`
- `report.generate`

These are illustrative. Derive exact tool schemas from implemented API contracts.

Do not expose:
- Unrestricted host shell.
- Arbitrary cloud administrator credentials.
- Unrestricted filesystem access.
- Direct production database access.
- Unbounded spending or resource creation.
- Silent destructive actions.

Use scoped identities, least privilege, policy checks, quotas, audit logs, and explicit approval gates for high-risk actions.

## 11.3 Persistent agent instructions

Create or update repository-level instructions such as `AGENTS.md` (and provider-specific instruction files only where useful). These instructions should summarize:
- Product identity and architecture.
- API-first/CLI-client rule.
- Repository audit requirement.
- Development workflow.
- Security boundaries.
- Testing and evidence expectations.
- Approval requirements.
- Current milestone and known gaps.
- How to update project memory and handoff documentation.

Keep this file concise enough to be read reliably. Link to detailed architecture documents rather than duplicating the entire handoff into every agent instruction file.

**Prompt instructions are not security controls.** Enforce permissions, isolation, quotas, and approvals in the application.

## 11.4 Agent completion contract

Every agent task must conclude with:
- What changed.
- Files/modules affected.
- Tests and commands run.
- Exact pass/fail outcomes.
- Security scan outcomes where relevant.
- Evidence/artifact locations.
- Unresolved issues.
- Decisions requiring user approval.
- Next recommended milestone.

---

# 12. Security, governance, and trust

Security must be designed into the entire lifecycle.

## 12.1 Core controls

- Authentication and role-based or attribute-based authorization.
- Tenant and workspace boundaries.
- Least-privilege service identities.
- Secrets Manager or equivalent secret storage.
- Encryption in transit and at rest.
- Audit events for user, agent, and system actions.
- Dependency and container scanning.
- Secret scanning.
- Static analysis.
- Software bill of materials where appropriate.
- License detection and policy.
- Network egress controls.
- Resource quotas and spend limits.
- Approval gates for destructive, external, or billable actions.
- Retention and deletion policies.
- Backup and recovery for critical state.
- Security incident and quarantine workflows.

## 12.2 Risk tiers

Suggested action classes:

| Tier | Example | Default behavior |
|---|---|---|
| Low | Search catalog, inspect metadata, read project context. | Allowed within normal access scope. |
| Moderate | Analyze public repository, create disposable workspace, run tests. | Allowed under quotas and isolation. |
| Elevated | Add external dependency, use external model with project content, modify shared catalog. | Policy check; approval based on configuration. |
| High | Publish package, change cloud infrastructure, access sensitive data, modify production resources. | Explicit approval and audit. |
| Destructive | Delete repositories, data, environments, or persistent resources. | Explicit confirmation and recoverability check. |

The policy engine must be able to deny an operation even if an agent requests it.

## 12.3 Catalog trust and quarantine

- Quarantine repositories with suspicious scripts, secrets, malware indicators, or dangerous install behavior.
- Never execute install/build scripts during preflight.
- Separate static inspection from dynamic execution.
- Require isolation and approval policies before executing untrusted code.
- Mark unknown licenses and uncertain security status clearly.
- Prevent quarantined capabilities from being selected for composition.

---

# 13. Project evolution engine

Envior should eventually support existing applications, not only new projects.

Possible operations:
- Analyze an existing application and produce Software DNA.
- Identify outdated or vulnerable dependencies.
- Detect duplicated functionality.
- Find candidate capabilities to replace custom implementations.
- Recommend architectural improvements.
- Generate a migration plan.
- Refactor a subsystem in an isolated branch/workspace.
- Run regression and security tests.
- Compare before/after results.
- Produce a reviewable patch or pull request.

Do not automatically refactor a project merely because a newer pattern exists. Recommendations must account for compatibility, risk, maintenance cost, and measurable benefit.

---

# 14. Initial seed corpus and first proof

## 14.1 Start with a curated corpus

The initial user-owned repositories are:
- `MovingOn` — estate liquidation workflows, item identification/classification, pricing research, sell/keep/junk/donate decisions, and potential donation coordination.
- `Harborlight` — nonprofit operations, intake, resource allocation, inventory, donations, fulfillment, reporting.
- `Filmbrain` — specialized AI application and processing workflows.
- `Envior` — the platform itself, its POC infrastructure, CLI/API, orchestration, and engineering patterns.

These are the initial analysis candidates, not assumptions that their code is reusable or verified. Analyze their actual source at pinned commits. Preserve each project's distinct business domain and licensing/provenance boundaries.

## 14.2 First end-to-end demonstration

The first meaningful proof should be a new application—not another diagram or isolated repository summary.

Suggested demonstration:

**Build a small distribution/inventory operations application** using suitable capabilities discovered in the seed corpus and additional curated sources.

The demonstration should:
1. Analyze the four seed repositories.
2. Produce Software DNA for each.
3. Extract candidate components, subsystems, and blueprints.
4. Assign maturity levels with evidence.
5. Search and compare candidates for the new application.
6. Identify reuse, adaptation, and new-build decisions.
7. Generate a system architecture and composition manifest.
8. Assemble the application in a clean isolated workspace.
9. Build and run it.
10. Execute unit, integration, and end-to-end tests.
11. Run dependency, secret, static, and container scans as applicable.
12. Repair bounded failures.
13. Produce a final report with source provenance, test evidence, security findings, and limitations.
14. Propose eligible new capabilities for catalog promotion.

If the seed repositories do not contain suitable capabilities, use a small curated set of external repositories with compatible licenses. Do not force reuse simply to make the demo appear successful.

## 14.3 Baseline comparison

Build the same application using a conventional AI coding workflow without Envior's reusable library. Keep requirements, model access, and acceptance criteria as comparable as practical.

Compare:
- Total elapsed time.
- Human effort.
- Model tokens and cost.
- Number of generated files and changed lines (secondary metrics).
- Build/test results.
- Security findings.
- Integration failures.
- Reused capabilities and successful reuse rate.
- Maintenance and reproducibility.

Report the methodology and limitations. Do not cherry-pick the Envior run.

---

# 15. Development roadmap and implementation gates

This is a dependency-ordered roadmap, not a demand to implement every subsystem immediately. Map it against the actual repository and existing PR history. Merge or reorder milestones where implementation already exists. Do not create duplicate work.

## Phase 0 — Repository and architecture audit

**Objective:** Establish the real baseline.

Tasks:
- Inspect source tree, history, working tree, branches, tests, CI, deployment, infrastructure, and docs.
- Audit existing CLI and API implementation.
- Identify existing services, schemas, queues, databases, storage, workers, and dashboard.
- Identify security gaps, fake data, shadow files, redundant components, and known failures.
- Run the existing test/check commands.
- Produce architecture and gap reports.

Gate:
- A verified implementation map exists.
- No major implementation begins while critical baseline uncertainty remains.

## Phase 1 — API-first and CLI foundation

**Objective:** Ensure Envior can be operated through a stable API and CLI.

Tasks:
- Verify API is authoritative.
- Establish/version API contracts.
- Ensure shared application services own business logic.
- Ensure CLI is a thin API client.
- Add machine-readable output, stable exit codes, profiles, auth, and job inspection.
- Add API contract tests and CLI integration tests.
- Ensure a basic existing operation works through both API and CLI.

Gate:
- Same operation, same underlying service, same result semantics.
- CLI can target local and remote API instances.
- API documentation matches implementation.

## Phase 2 — Job execution and POC Lab hardening

**Objective:** Make long-running work safe and observable.

Tasks:
- Job lifecycle and persistence.
- Worker execution and cancellation.
- Isolated workspaces.
- Resource limits and network controls.
- Logs, events, artifacts, retention.
- Reproducible build/test execution.
- Audit and quota controls.

Gate:
- A job can be created, observed, cancelled, and audited.
- Untrusted code executes only within approved isolation.

## Phase 3 — Repository ingestion and Software DNA

**Objective:** Understand complete repositories.

Tasks:
- Repository registration and immutable source references.
- Static preflight and license inventory.
- File/language/manifest inventory.
- Dependency and build-system analysis.
- Module and service graph.
- API/data/workflow extraction.
- Test discovery and isolated validation.
- Evidence-linked Software DNA schema.
- Incremental analysis and re-analysis.

Gate:
- Analyze a curated repository and produce a useful, evidence-backed Software DNA report.
- Unknown or inferred facts remain labeled as such.

## Phase 4 — Capability catalog

**Objective:** Convert repository knowledge into reusable assets.

Tasks:
- Formal capability schema.
- Component/subsystem/blueprint levels.
- Provenance and license model.
- Maturity levels.
- Quality scorecards and hard policy gates.
- Search and filtering.
- Versioning, supersession, quarantine.
- CLI/API catalog operations.

Gate:
- A user can search, inspect, and understand why a capability is or is not reusable.

## Phase 5 — Compatibility and integration lab

**Objective:** Prove that selected assets can work together.

Tasks:
- Compatibility rules.
- Dependency and version analysis.
- Interface and schema checks.
- Adapter requirements.
- Isolated integration workspace.
- Contract and integration tests.
- Evidence-backed compatibility outcomes.

Gate:
- Envior can identify at least one incompatibility before composition and explain it.
- Compatible-with-adapter and unverified states are distinct.

## Phase 6 — Engineering memory

**Objective:** Retain validated engineering knowledge.

Tasks:
- Project and architecture decisions.
- Execution and failure records.
- Repair evidence.
- Retrieval and deduplication.
- Confidence/freshness/contradiction handling.
- Searchable engineering lessons.
- Promotion review for reusable solutions.

Gate:
- A repeated task can retrieve a previous verified solution and show why it applies.

## Phase 7 — Project planner and composition

**Objective:** Turn a request into a reusable, testable application.

Tasks:
- Requirement model.
- Architecture planner.
- Capability selection and ranking.
- Reuse-versus-build decisions.
- Composition manifest.
- Workspace assembly.
- Adapter and missing-feature generation.
- Bounded repair loop.

Gate:
- Produce a new application from a plan with traceable reuse decisions and a reproducible manifest.

## Phase 8 — Validation, reporting, and catalog promotion

**Objective:** Prove output quality and safely feed learning back into the library.

Tasks:
- Build/test/security gates.
- Evidence-based completion report.
- Provenance/SBOM/license report.
- Human review.
- Capability promotion workflow.
- Regression and rollback controls.

Gate:
- No capability is promoted to verified maturity without required evidence.
- The generated application has a complete validation report and known limitations.

## Phase 9 — Agent integration and model routing

**Objective:** Allow Antigravity and other agents to operate Envior safely and efficiently.

Tasks:
- MCP adapter over API services.
- Scoped tool definitions.
- Agent identities and permissions.
- Model gateway and task routing.
- Local inference benchmark.
- Remote model budget and audit.
- Durable agent instructions.

Gate:
- Agent completes the end-to-end demonstration using only authorized Envior interfaces.
- No unrestricted host or cloud access is required.

## Phase 10 — Project evolution and broader ecosystem

**Objective:** Expand beyond new application generation.

Tasks:
- Existing-project analysis and improvement plans.
- Safe refactoring workflows.
- More language/framework analyzers.
- Additional curated blueprints.
- Additional source connectors.
- Optional dashboard improvements.
- Team governance and organization-level policies.

Gate:
- Each expansion is supported by a real use case, tests, and measurable value.

---

# 16. Testing and definition of done

## 16.1 Required testing layers

- Unit tests for schemas, parsers, policy rules, ranking, and domain services.
- API contract tests.
- CLI command and output tests.
- Database migration tests.
- Worker lifecycle and retry tests.
- Repository ingestion fixtures.
- Software DNA golden fixtures for supported stacks.
- Capability schema validation tests.
- Compatibility engine tests.
- Integration tests in isolated environments.
- Security tests for authorization boundaries and untrusted input.
- End-to-end tests for the main user journey.
- Regression tests for existing functionality.

## 16.2 Definition of done for a feature

A feature is not complete until:
1. Acceptance criteria are documented.
2. Implementation is present.
3. Relevant tests pass.
4. Regression tests pass.
5. Security implications are reviewed.
6. Logs and failure states are handled.
7. Documentation is updated.
8. API/CLI contracts are updated where relevant.
9. Evidence is attached to the PR or completion report.
10. Known limitations are stated.
11. No existing functionality was silently removed.
12. Any required approval is obtained.

## 16.3 Evidence standard

Reports should distinguish:
- Implemented.
- Tested and passed.
- Tested and failed.
- Not tested.
- Partially implemented.
- Inferred.
- Planned.
- Blocked.

Do not use “complete” as a substitute for test evidence.

---

# 17. Risks and explicit mitigations

| Risk | Mitigation |
|---|---|
| Scope explosion | Build vertical slices; enforce phase gates; keep a prioritized backlog. |
| Low-quality source code pollutes catalog | Curated intake, maturity levels, quality gates, quarantine. |
| License infringement | License detection, provenance, policy gates, preserve notices. |
| Incompatible components | Formal contracts, compatibility engine, integration lab. |
| AI hallucinated repository analysis | Evidence-linked facts, confidence, static tools, human review for critical claims. |
| Stale knowledge | Commit pinning, freshness metadata, incremental re-analysis. |
| Excessive token use | Deterministic analysis, caching, local routing, task budgets. |
| Local hardware limitations | One shared inference service, benchmarks, remote escalation. |
| Agent overreach | Scoped API/MCP tools, backend authorization, audit, approval gates. |
| Untrusted code execution | Ephemeral sandbox, restricted network, no host socket, quotas. |
| False “verified” claims | Maturity evidence requirements and explicit status taxonomy. |
| Memory reinforces bad fixes | Store failures and evidence; require successful tests and review before promotion. |
| Composition creates fragile systems | Prefer proven subsystems, contract tests, integration gates, rollback. |
| Cloud costs grow unexpectedly | Quotas, spend alerts, approval for billable resources, local-first where sensible. |
| Platform complexity exceeds value | Benchmark against conventional AI coding workflow and remove low-value complexity. |

---

# 18. Required documentation to maintain in the repository

Create or update a clear documentation structure consistent with existing conventions. Suggested layout:

```text
AGENTS.md
README.md

docs/
  product/
    PRODUCT_VISION.md
    PRODUCT_SCOPE.md
    ROADMAP.md
    GLOSSARY.md
  architecture/
    SYSTEM_ARCHITECTURE.md
    API_FIRST_ARCHITECTURE.md
    CLI_ARCHITECTURE.md
    SOFTWARE_INTELLIGENCE.md
    SOFTWARE_DNA_SCHEMA.md
    CAPABILITY_CATALOG.md
    COMPATIBILITY_ENGINE.md
    COMPOSITION_ENGINE.md
    ENGINEERING_MEMORY.md
    POC_LAB_EXECUTION.md
    AGENT_INTEGRATION.md
    SECURITY_AND_GOVERNANCE.md
  operations/
    DEVELOPMENT_WORKFLOW.md
    TESTING_AND_EVIDENCE.md
    MODEL_ROUTING_AND_COSTS.md
    REPOSITORY_INGESTION_POLICY.md
  decisions/
    ADR-*.md
  handoffs/
    CURRENT_AGENT_HANDOFF.md
```

Do not create duplicate documents if equivalent authoritative documents already exist. Consolidate or link them.

Use Architecture Decision Records (ADRs) for material choices such as:
- API framework and versioning.
- CLI implementation and API client generation.
- Persistence/search strategy.
- Queue/job architecture.
- Software DNA schema.
- Capability contract and maturity.
- Sandbox isolation model.
- Model gateway/provider abstraction.
- MCP integration.
- License policy.

The current handoff should be referenced from `AGENTS.md`, and `AGENTS.md` should tell future agents to read the current product/architecture documents before making major changes.

---

# 19. First implementation assignment for Antigravity

After the initial audit, complete the following assignment before beginning broad feature development.

## Assignment A — Establish the actual baseline

Deliver:
1. Repository map.
2. Current architecture diagram based on code, not intended design.
3. Current CLI/API status.
4. Existing POC Lab/execution status.
5. Existing tests and exact results.
6. Security and infrastructure status.
7. Existing repository/AI/model integrations.
8. Duplicate, shadow, fake, or obsolete implementation findings.
9. Existing PR/history context and unfinished work.
10. Gap analysis against this handoff.

## Assignment B — Durable direction and agent memory

Update or create:
- `AGENTS.md` with concise permanent operating instructions.
- `docs/product/PRODUCT_VISION.md`.
- `docs/architecture/SYSTEM_ARCHITECTURE.md`.
- `docs/architecture/API_FIRST_ARCHITECTURE.md`.
- `docs/architecture/SOFTWARE_INTELLIGENCE.md`.
- `docs/architecture/SOFTWARE_DNA_SCHEMA.md`.
- `docs/architecture/CAPABILITY_CATALOG.md`.
- `docs/architecture/ENGINEERING_MEMORY.md`.
- `docs/architecture/POC_LAB_EXECUTION.md`.
- `docs/operations/TESTING_AND_EVIDENCE.md`.
- `docs/roadmap/ROADMAP.md` or the existing roadmap equivalent.
- ADRs for decisions that are not already settled.

These documents must describe the real current state separately from the target state. Do not write future capabilities as if implemented.

## Assignment C — Propose the first vertical slice

Recommended first vertical slice:

**Register one repository → analyze it → produce evidence-linked Software DNA → store it → retrieve it through API → inspect it through CLI.**

Why this slice:
- It establishes the API-first contract.
- It validates repository ingestion.
- It introduces Software DNA without attempting the entire foundry.
- It creates a reusable foundation for capability extraction.
- It can be tested on a small curated repository.
- It avoids premature mass ingestion and code composition.

Acceptance criteria:
1. A repository can be registered with an immutable source reference.
2. Static preflight identifies its stack and basic metadata.
3. An analysis job can be started and observed.
4. A structured Software DNA record is persisted.
5. Important claims include evidence references and confidence/status.
6. The result can be retrieved through the API.
7. The same result can be inspected through the CLI.
8. Re-running on an unchanged commit does not needlessly repeat unchanged analysis.
9. Failures are visible and resumable/retriable according to defined rules.
10. Tests cover success, malformed input, unsupported stack, interrupted analysis, and authorization boundaries.

Do not implement this vertical slice until the audit confirms it does not already exist. If it exists, validate it and identify the next missing slice.

## Assignment D — PR and completion discipline

Use small PRs with:
- Problem statement.
- Scope and non-goals.
- Architecture impact.
- Security impact.
- Acceptance criteria.
- Tests run and exact outcomes.
- Screenshots/logs/artifacts when useful.
- Migration/rollback notes.
- Known limitations.

Do not combine repository ingestion, capability catalog, compatibility engine, composition engine, and model orchestration into one giant PR.

---

# 20. Product decisions to preserve

Unless the user explicitly changes them, preserve these decisions:

1. Envior is CLI + API-first.
2. The API is authoritative; CLI, dashboard, MCP, and external clients use it.
3. The POC Lab remains a core subsystem, not the whole product identity.
4. Software Intelligence and the reusable capability library are central product pillars.
5. Software DNA describes entire repositories and their internal relationships.
6. Catalog assets exist at component, subsystem, and blueprint levels.
7. Capabilities require provenance, license, contract, maturity, and evidence.
8. Prefer proven subsystem reuse when appropriate, but never force reuse.
9. Engineering memory stores verified outcomes and preserves uncertainty.
10. Avoid repeated model inference through indexing, deterministic logic, caching, and appropriate local models.
11. Use remote reasoning when justified; do not sacrifice quality to avoid all token usage.
12. Antigravity operates through scoped Envior interfaces; Envior retains execution authority.
13. The POC Lab executes untrusted code only in isolated environments.
14. Start with a curated seed corpus and expand based on measured value.
15. Every successful project may contribute validated capabilities back to the library.
16. The system must prove improvements through controlled baseline comparisons.
17. Existing working functionality must be preserved unless an evidence-based migration is approved.
18. Do not incur paid infrastructure costs or perform destructive operations without authorization.

---

# 21. Glossary

**Software DNA:** Structured, evidence-linked representation of a repository's architecture, technology, components, interfaces, data, workflows, dependencies, quality, deployment, and limitations.

**Capability:** A reusable unit of software or engineering knowledge with a defined purpose, interface, dependencies, provenance, and evidence.

**Component:** A focused reusable capability.

**Subsystem:** A group of integrated components delivering a meaningful function.

**Blueprint:** A reusable architecture or application foundation.

**Capability contract:** Machine-readable description of a capability's interfaces, requirements, dependencies, permissions, data, and validation.

**Maturity level:** Evidence-backed state describing how well a capability has been analyzed, contracted, verified, and reused.

**Compatibility engine:** Evaluates whether selected capabilities can coexist and what adapters or changes are required.

**Composition engine:** Plans and assembles an application from reusable capabilities and newly generated code.

**Engineering memory:** Structured record of architecture decisions, executions, failures, fixes, evidence, and lessons.

**POC Lab:** Isolated execution and experimentation environment for builds, tests, scans, integrations, and deployment prototypes.

**Provenance:** Traceable origin, version, license, modifications, and evidence for code or other assets.

**Verified:** A scoped claim supported by recorded tests or other defined evidence—not a general guarantee of correctness or production readiness.

---

# 22. Final direction

Build Envior as a system that compounds engineering knowledge.

The intended long-term loop is:

```text
DISCOVER SOFTWARE
       |
       v
REVERSE-ENGINEER REPOSITORIES
       |
       v
CREATE SOFTWARE DNA
       |
       v
EXTRACT COMPONENTS / SUBSYSTEMS / BLUEPRINTS
       |
       v
EVALUATE QUALITY, LICENSE, SECURITY, COMPATIBILITY
       |
       v
STORE EVIDENCE-BACKED CAPABILITIES
       |
       v
UNDERSTAND A NEW PROJECT REQUEST
       |
       v
PLAN USING EXISTING ENGINEERING KNOWLEDGE
       |
       v
COMPOSE REUSABLE + NEW FUNCTIONALITY
       |
       v
BUILD / TEST / SCAN IN THE POC LAB
       |
       v
DELIVER WITH PROVENANCE AND EVIDENCE
       |
       v
PROMOTE VALIDATED KNOWLEDGE BACK INTO THE LIBRARY
       |
       +---------------------> REPEAT
```

The long-term ambition is not that Envior magically builds every application without effort or inference. It is that Envior increasingly avoids repeated discovery, repeated setup, repeated implementation, and repeated debugging by retaining structured, reusable, validated engineering knowledge.

**The success condition is compounding capability:** each analyzed repository improves understanding; each validated capability improves the catalog; each completed project improves the available blueprints and engineering memory; and each new project can reuse more of that accumulated knowledge.

Start with the repository audit. Establish the real baseline. Update durable agent instructions and architecture documentation. Then build the smallest vertical slice that proves the direction.

Do not attempt to build the entire vision at once.
