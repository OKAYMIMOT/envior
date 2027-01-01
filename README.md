# ENVIOR — Software Intelligence Foundry & POC Lab

An **API + CLI-first AI Software Foundry** that analyzes repositories into evidence-linked Software DNA, curates a provenance-verified Capability Catalog, plans and assembles runnable applications with CycloneDX SBOMs, and validates them in isolated POC environments.

- **Live Control Plane:** `https://enviorlab.app`
- **Identity Constitution (People · Process · Technology):** [docs/product/ENVIOR_IDENTITY_PEOPLE_PROCESS_TECHNOLOGY.md](docs/product/ENVIOR_IDENTITY_PEOPLE_PROCESS_TECHNOLOGY.md)
- **ENVIOR v3 Roadmap & PRs:** [docs/plans/ENVIOR_V3_INTELLIGENCE_AUTONOMY_ROADMAP.md](docs/plans/ENVIOR_V3_INTELLIGENCE_AUTONOMY_ROADMAP.md) | [docs/plans/ENVIOR_V3_INTELLIGENCE_AUTONOMY_PRS.md](docs/plans/ENVIOR_V3_INTELLIGENCE_AUTONOMY_PRS.md)
- **Product Vision:** [docs/product/PRODUCT_VISION.md](docs/product/PRODUCT_VISION.md)
- **System Architecture:** [docs/architecture/SYSTEM_ARCHITECTURE.md](docs/architecture/SYSTEM_ARCHITECTURE.md)
- **Design System:** [DESIGN.md](DESIGN.md)
- **Engineering Log:** [LOG.md](LOG.md)
- **Baseline & Release Sign-Off:** [docs/BASELINE_RECONCILIATION_PR0.md](docs/BASELINE_RECONCILIATION_PR0.md) | [docs/RELEASE_SIGNOFF_PR0_PR17.md](docs/RELEASE_SIGNOFF_PR0_PR17.md)
- **Operator Runbook:** [docs/operations/RUNBOOK.md](docs/operations/RUNBOOK.md)
- **Agent Instructions:** [AGENTS.md](AGENTS.md)

## ENVIOR v3 Core Capabilities (`https://enviorlab.app` + Local AI Bridge `:8787`)

- **Unified Autonomous Brain (`GET /api/v1/inbox/brain-status`, `GET /brain/status`):** Unifies Control Plane, Local AI Bridge (`scripts/envior_local_bridge.py`), and Autonomous Runner on one SQLite WAL `CONTEXT → BUILD_REPAIR → VERIFY → DECISION → LEARN_PROMOTE` pipeline.
- **Real Command Intent Router & Live GitHub Feature Harvester (`POST /api/v1/inbox/harvest-github`, `POST /api/v1/inbox/command`):** Routes plain-English commands (e.g., `"go online on github and get a bunch of features"`) to live GitHub Search API harvesting (enforcing permissive-license gates), 7-specialist live Discovery (`POST /api/v1/discovery/specialists/investigate`), L3-composed domain scaffolding, or `$0` local Ollama surgical code editing.
- **Fast `$0` Local Ollama + Tier-4 Gemini Fallback:** Uses structured JSON schema surgical `search`/`replace` patches (`qwen3:8b`, `think: false`), bounded 3× self-healing repair with loop-breaker, Rule 001 UI integrity gate, anti-truncation & zero-noop guardrails, and automatic fallback to allowlisted `gemini-neon-low` / `gemini-hydrogen-low` with secret redaction & strict budgets.
- **Durable RDS Subsystem Persistence (`GET /api/v1/system/durability-status`):** Persists Verification Center, Autonomy Approval, Agent Observatory, and Discovery snapshots in PostgreSQL/SQLite with SHA-256 checksum verification.

## Primary Entry Point (`MDS` Command)

One command starts and supervises the autonomous Discovery → ENVIOR ecosystem:

```powershell
# Start / bootstrap the complete autonomous cycle (recovers interrupted jobs automatically)
MDS

# Explicit subcommands
MDS doctor               # Verify DB, storage, queue, and approved model-routing policy
MDS status               # Show system readiness and active project progress
MDS start                # Start or resume the Discovery -> ENVIOR cycle
MDS pause                # Pause active cycle without losing SQLite state
MDS resume               # Resume paused or recovered cycle
MDS stop                 # Gracefully stop active cycle
MDS history              # View persisted project/job history
MDS project <project-id> # Inspect a specific project's state and next action
```

**End-to-End Autonomous Flow:**
1. Discovery (`DscvrySrch` + 7 specialists) finds and validates a real problem (`OpportunityValidator`).
2. Discovery generates the 12-document engineering specification package (`EngineeringSpecGenerator`).
3. ENVIOR receives the versioned `DiscoveryHandoffContract` and executes the implementation plan (`ProjectAwareEnviorBuilder`).
4. ENVIOR builds, tests, repairs (`AutonomousRepairLoop`), and independently verifies all 14 quality gates (`IndependentProductVerifier`).
5. `Load Built` automatically opens the finished runnable application (`ProductCompletionPublisher`).
6. The system emits `PRODUCT_COMPLETION_REPORT.md`, records Discovery & Engineering lessons (`PersistentLearningFlywheel`), and evolves the portfolio (`PortfolioEvolutionEngine`).

## Quickstart (`envior` CLI)

```powershell
# 1. Configure CLI against live https://enviorlab.app
python -m packages.envior_cli.cli auth configure --url https://enviorlab.app --token <API_TOKEN>

# 2. Verify health & run live E2E smoke suite
python -m packages.envior_cli.cli health
python -m scripts.smoke_live

# 3. Register, analyze, and extract capabilities from a repository
python -m packages.envior_cli.cli repo add my-repo "" --source-url https://github.com/OKAYMIMOT/envior
python -m packages.envior_cli.cli repo analyze <REPO_ID>
python -m packages.envior_cli.cli repo extract <REPO_ID>

# 4. Run Requirements Intake & Composition Planner
python -m packages.envior_cli.cli intake inventory-ops "Build an inventory platform with RBAC"
python -m packages.envior_cli.cli plan inventory-ops "Multi-tenant inventory API"
```

## MCP Server (for Antigravity / AI Agents)

```powershell
python -m packages.envior_mcp.server
```

## Local Development & Testing

```powershell
ruff format --check apps workers packages tests scripts
ruff check apps workers packages tests scripts
mypy packages
pytest -q
```
