# ENVIOR Dashboard & Discovery UI — Design System (`DESIGN.md`)

## 1. Visual Direction & Themes

ENVIOR uses a high-density, operational dark-first interface with a full light theme toggle (`[data-theme="dark"]` / `[data-theme="light"]`).

### Color Tokens (`apps/dashboard/src/index.css`)

| Token | Dark Theme | Light Theme | Usage |
|---|---|---|---|
| `--bg-canvas` | `#0b0c0e` | `#f4f4f5` | Page canvas background |
| `--bg-sidebar` | `#101215` | `#ffffff` | Fixed 248px left navigation rail |
| `--bg-surface` | `#14161a` | `#ffffff` | Cards, tables, panels |
| `--bg-surface-hover` | `#1c1f24` | `#f4f4f5` | Interactive row/button hover |
| `--bg-elevated` | `#22262e` | `#e4e4e7` | Nested controls, pills, inputs |
| `--border-subtle` | `#262a32` | `#e5e5e5` | Hairline dividers & card borders |
| `--border-strong` | `#363c48` | `#d4d4d8` | Focused borders & active outlines |
| `--text-primary` | `#f1f3f5` | `#0d0d0d` | Headings & primary copy |
| `--text-secondary` | `#a1a8b3` | `#52525b` | Labels & metadata |
| `--text-muted` | `#6b7280` | `#71717a` | Timestamps & secondary hints |
| `--accent` | `#315c4b` | `#315c4b` | Primary brand accent (Forest Slate) |
| `--accent-hover` | `#3d725d` | `#3d725d` | Accent hover state |
| `--emerald` / `--verified-emerald` | `#10b981` | `#4e2f1a` | Verified / healthy / passed states |
| `--amber` | `#d97706` | `#8b5a2b` | Degraded / warning / pending states |
| `--rose` / `--blocked-rose` | `#f43f5e` | `#111111` | Blocked / error / failed states |
| `--sky` / `--intel-cyan` | `#06b6d4` | `#524d47` | Intelligence & telemetry highlights |

## 2. Typography

- **UI Sans**: `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif`
- **Monospace**: `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` (IDs, hashes, logs, terminal output, API paths)
- **Brand Title**: `14px`, weight `700`, letter-spacing `0.04em`

## 3. Layout Architecture

- **App Shell (`.app-shell`)**: Two-column flex layout (`min-height: 100vh`)
  - **Sidebar (`.sidebar`)**: Sticky `248px` rail with brand header (`28x28` rounded `8px` logo badge) and **8 tightened core hub sections** grouped cleanly across **Workspace**, **AI Factory**, and **Operations**.
  - **Main Viewport**: Hash-routed (`#/<section>`) active view with project switcher, global Command Palette (`Ctrl+K`), Inspector, Activity Drawer, AI Lab Assistant, and the 1-click green **Run Autonomous Build** button in the top-right header.

## 4. Navigation Views (8 Core Hub Sections)

1. `overview` — **Home Portfolio**: Canonical projects, active telemetry, quick-launch actions
2. `projects` — **Projects & Studio**: Harborlight-grade New Project Wizard, `$0` Local AI Prompt-to-Edit Studio, Brief Studio, Requirements, Blueprint, Preview, History
3. `project-inbox` — **Project Inbox**: Drop/generate fresh Roadmaps & PRs, inspect specs, launch autonomous builds
4. `product-viewer` — **Product Viewer**: Same-origin `/api/v1/preview/{slug}` live workspace viewer & server-side `/health` / `/capabilities/wired` tester
5. `self-build` — **Self-Build Loop**: Live DscvrySrch → Think (`qwen3:8b`) → Fresh Roadmap & PR → Code Edit (`qwen2.5-coder:14b`) → Diff → Approve & Push / Reject & Revert → Knowledge Library (+1 L3 Capability)
6. `intelligence-library` — **Knowledge Library**: Unified tabs for Capabilities Catalog, Software Galaxy, Assembly Floor, and Model Observatory
7. `environments` — **PoC Lab & Verification**: Unified tabs for Environments & Tests, Live Previews, Simulations, Verification Gates, Reports & Security, Agent Observatory, and Live Terminal
8. `settings` — **Settings & Local AI**: Unified tabs for Auth/RBAC, Local AI Bridge (`$0` Ollama), Observability, and Advanced Governance Labs (17)
10. `previews` — Live ECS/local preview deployments
11. `product-viewer` — Embedded local/remote product iframe viewer with port detection
12. `project-inbox` — Autonomous builder inbox & PR queue
13. `software-galaxy` — Capability & dependency graph
14. `intelligence-library` — Reusable L3 capability catalog
15. `assembly-floor` — Foundry assembly pipeline
16. `evolution-timeline` — Iteration & repair history
17. `agent-observatory` — Multi-agent run & bridge monitor
18. `model-observatory` — Specialized local Qwen Model Observatory (LM-14: Model Registry, Specialist Profiles, Benchmarks, Active Sessions, Hardware Monitor, Routing Inspector, Agent Assignments, Execution History, Learning Experiments, Runtime Health with explicit `qualified`/`healthy`/`empty`/`degraded`/`stale`/`experimental`/`error` states backed by `/api/v1/model-observatory/snapshot`)

## 5. UI Integrity Gate

All interactive controls are enforced by automated tests:
- `tests/unit/test_dashboard_ui_audit.py`: Verifies every `/api/...` call matches a live OpenAPI route, zero dead `<button>` elements, zero broken `<a>` links, and all 17 `NAV_ITEMS` sections are wired.
- `tests/test_ui_button_and_link_integrity.py`: Verifies every server-rendered button, link, and `fetch("/api/...")` on DscvrySrch (`/`, `/ui`) and Control Plane (`/`).

## 6. Multi-Architecture Factory UI Systems (P3-06)

Each generated workspace authors its own root `DESIGN.md` for Google Stitch Canvas using distinct architecture-specific tokens (`canvas padding: 24px`, `grid gap: 16px`, `card padding: 18px`, `card radius: 12px`, `control radius: 8px`):

| Architecture Class | Canvas (`--bg`) | Surface (`--surface`) | Accent (`--accent`) | Typography | Layout |
|---|---|---|---|---|---|
| `data_centric_ops` | `#0f172a` | `#1e293b` | `#10b981` | `Inter, system-ui, sans-serif` | Header + RBAC Role Switcher & Work Order Bar + KPI & Audit Chain Panel |
| `ai_knowledge` | `#faf8f5` | `#ffffff` | `#4f46e5` | `Georgia, Cambria, serif` | Workbench Header + Model-Tier Grounded Query Bar + Citations/Eval Telemetry Panel |
| `event_workflow` | `#09090b` | `#18181b` | `#06b6d4` | `ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` | Console Header + Topic/Idempotency Enqueue Bar + Queue Observability & DLQ Panel |

## 7. Foundry Home & Project Command Center (`/ui/foundry-home`, P6-03)

Server-rendered command center route (`/ui/foundry-home`) backed strictly by canonical project events (`/api/v1/foundry-home/...`), preserving ENVIOR dark-first tokens and zero fake live progress:

- **Color Tokens**: `--bg-canvas: #0b0c0e`, `--bg-surface: #14161a`, `--bg-elevated: #22262e`, `--border-subtle: #262a32`, `--border-strong: #363c48`, `--text-primary: #f1f3f5`, `--text-secondary: #a1a8b3`, `--text-muted: #6b7280`, `--accent: #315c4b`, `--accent-hover: #3d725d`, `--emerald: #10b981`, `--amber: #d97706`, `--rose: #f43f5e`, `--sky: #06b6d4`.
- **Typography**: UI Sans `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif`; Monospace `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` (`12px`) for event counts, hash-chain status, progress provenance, and budget telemetry.
- **Spacing & Radii**: Topbar `58px` height (`padding: 0 24px`), viewport container `max-width: 1280px` (`padding: 24px`, vertical stack `gap: 18px`), responsive 2-column command grid (`minmax(300px, 1fr)`, `gap: 16px`), cards `padding: 18px` / `border-radius: 12px`, nested item rows `padding: 10px 12px` / `border-radius: 8px`, status pills `border-radius: 999px`.
- **Layout & Truthfulness Rules**:
  1. **Command Hero Bar**: Canonical project selector, lifecycle & health status pill, hash-chain event counter, explicit Refresh and Pause Project actions.
  2. **Next Recommended Action Banner**: Single highest-priority action computed deterministically from unrecovered failures, pending approvals, blockers, budget, and remaining requirements.
  3. **Four-Card Command Grid**: Active & Queued Work (with pause/resume/cancel only where supported, and `unreported` progress when no milestone event exists), Blockers & Approvals (why blocked + resolution steps), Last Verified Milestone & Remaining Requirements, and Cost/Time Budget & Recent Failures with recovery state.

## 7. Experience Mode Switcher — Guided, Builder, and Expert Modes (P6-02)

ENVIOR serves non-technical users and advanced engineers within one unified shell using a 3-segment mode switcher (`.mode-switcher`) pinned beneath the sidebar brand header:

- **Color Tokens**: Container `--bg-elevated` (`#22262e` dark / `#e4e4e7` light) with `1px solid var(--border-subtle)`; inactive pill `--text-secondary` hovering to `--bg-surface-hover`; active pill `--accent` (`#315c4b`) with `#ffffff` label.
- **Typography**: `Inter`, `11px`, weight `600`, title-cased mode labels (`Guided`, `Builder`, `Expert`).
- **Spacing & Radii**: 3-column equal grid (`gap: 4px`, `padding: 4px`, `margin: 0 10px 12px`, `border-radius: 8px`); pills `padding: 5px 6px`, `border-radius: 6px`.
- **Progressive Disclosure & State Integrity**:
  - **Guided**: Reveals 4 core surfaces (`overview`, `projects`, `previews`, `reports`), plain-language intake, recommended defaults, and at most 3 consequential choices.
  - **Builder**: Reveals 11 engineering surfaces (requirements, architecture, capability catalog, tasks, previews, and verification evidence).
  - **Expert**: Reveals all 17 surfaces including raw audit logs, distributed traces, model routing, runtime configuration, OpenAPI details, and advanced controls.
  - Switching modes preserves all form inputs, active project selection, RBAC permissions, and canonical project state via `/api/v1/ux/modes/sessions/{project_id}/switch`, and never exposes disconnected backend features as available.

## 7. UX Information Architecture & User Journeys (P6-01)

To eliminate redundant navigation and duplicate status surfaces prior to adding new Phase 6 screens, ENVIOR consolidates its product surface into **5 navigation domains**, **11 task-mapped screens**, and **10 canonical user journeys** served via `/api/v1/ux/information-architecture`.

### Consolidated Navigation Groups & Canonical Status Surfaces

| Nav Group | Screens | Canonical Status Surface (1 per screen) |
|---|---|---|
| `home` | `overview` (Command Center) | `workspace_command_status` |
| `build` | `projects`, `assembly-floor`, `agent-observatory` | `project_contract_status`, `architecture_approval_status`, `autonomous_build_status` |
| `discover` | `intelligence-library`, `software-galaxy` | `catalog_maturity_status`, `provenance_graph_status` |
| `verify` | `tests` (Verification Center), `reports` (Evidence & Release Dossier) | `verification_gate_status`, `release_dossier_status` |
| `operate` | `previews`, `evolution-timeline`, `settings` | `delivery_preview_status`, `evolution_pipeline_status`, `workspace_settings_status` |

### Progressive Disclosure & Spacing Tokens (Google Stitch Canvas)

- **Disclosure Tiers**:
  - `primary` (Guided mode default): Plain-language summary + single primary action CTA (`--accent` `#315c4b`).
  - `secondary` (Builder mode): Expands requirements, compatibility warnings, and gate evidence inside `--bg-surface` (`#14161a` / `#ffffff`) collapsible drawers.
  - `expert` (Expert mode): Expands raw commit SHAs, traces, OpenAPI payloads, and routing policies in `JetBrains Mono` (`12px`, `--bg-elevated` `#22262e` / `#e4e4e7`).
- **Spacing & Layout Rhythm**: `248px` sidebar rail, `24px` canvas padding, `16px` bento grid gap, `18px` card padding, `12px` card radius, `8px` primary CTA radius.
- **10 Canonical User Journeys**: `first-time-user`, `create-new-project`, `analyze-existing-repository`, `explore-catalog-capabilities`, `approve-architecture`, `monitor-autonomous-build`, `review-failed-verification`, `inspect-source-provenance`, `export-deliver-project`, `improve-envior-itself`.

## 8. Architecture Sandbox & Assembly Floor (P6-05)

The Architecture Sandbox & Assembly Floor (`/api/v1/ux/architecture-sandbox/sessions/{sandbox_id}/ui`) presents how a proposed system will be constructed from structured architecture alternatives, live dependency/data-flow diagrams, compatibility warnings, and component-to-file assembly links.

### Semantic Color Tokens (Google Stitch Canvas)

| Surface / Semantic State | Token | Dark Value | Light Value | Usage |
|---|---|---|---|---|
| Canvas & Panels | `--bg-canvas` / `--bg-surface` | `#0b0c0e` / `#14161a` | `#f4f4f5` / `#ffffff` | Sandbox canvas, diagram card, and assembly table |
| Active Alternative Outline | `--accent` | `#315c4b` | `#315c4b` | Selected architecture alternative card border |
| Reused L3 Capability Badge | `--emerald` | `#10b981` | `#4e2f1a` | Components sourced directly from L3-verified ENVIOR capabilities |
| Adapted Code Badge / Warning | `--amber` | `#d97706` | `#8b5a2b` | Adapted components and partial/unverified compatibility warnings |
| Generated Code Badge | `--sky` | `#06b6d4` | `#524d47` | Custom generated workspace modules |
| Incompatible / Boundary Error | `--rose` | `#f43f5e` | `#111111` | Blocking compatibility errors, cycles, and plaintext boundary crossings |

### Typography, Spacing & Layout

- **Typography**: `Inter` for section headers, alternative cards, and status summaries; `JetBrains Mono` (`12px`) for component IDs, plan revision badges (`r1`, `r2`), Mermaid diagram source, and source/generated file paths.
- **Spacing**: `24px` outer canvas padding, `16px` bento grid gap, `18px` card padding, `12px` card border-radius, `8px` nested alternative card radius, `6px` origin badge radius.
- **Layout**: Header bar (project name, plan revision, active alternative) -> Two-column responsive top grid (`minmax(320px, 1fr)`: Architecture Alternatives selector + Reuse/Adapted/Generated Breakdown & Compatibility Warnings) -> Full-width Structured Component & Data-Flow Diagram (Mermaid) card -> Full-width Assembly Floor File Links table (`Component | Origin | Source Files | Generated Files`).


## 8. Software Galaxy & DNA Explorer UI (P6-04)

The Software Galaxy & DNA Explorer (`apps/dashboard/src/components/SoftwareGalaxyView.tsx`, backed by `/api/v1/galaxy/*`) makes the real repository and capability catalog explorable, filterable, and auditable.

### Verification & Overlay Color Tokens

| Visual State / Overlay | Color Token | Hex | Stroke / Fill Treatment |
|---|---|---|---|
| Verified Node (`L3+` / validated) | `--verified-emerald` | `#10b981` | Solid kind fill + `1.4px` solid `#10b981` ring |
| Unverified Node (`L0–L2`) | `--amber` | `#d97706` | Hollow `#0b0c0e` center + `2px` dashed (`3 2`) `#d97706` ring |
| Quarantined Node | `--blocked-rose` | `#f43f5e` | Hollow `#0b0c0e` center + `2px` dashed (`3 2`) `#f43f5e` ring |
| Dependency Overlay (`depends_on`) | `--dep-blue` | `#3b82f6` | Solid `1.2px` directed line |
| Compatibility Overlay (`compatible_with`) | `--compat-green` | `#22c55e` | Dashed (`4 3`) `1.2px` line |
| Impact Visualization Highlight | `--impact-orange` | `#f97316` | Highlighted `2.2px` edge + downstream node halo |

### Typography, Spacing & Layout (Google Stitch Canvas)

- **Canvas**: `#050608` deep constellation stage (`border: 1px solid #1e222b`, `border-radius: 14px`), two-column grid (`1fr 340px`, `14px` gap, `min-height: 68vh`).
- **Top Filter & Overlay Bar**: Card (`padding: 14px 18px`), inline search + 5 facet selects (`language`, `framework`, `maturity`, `license`, `validated`) + 3 overlay mode toggles (`all`, `dependency`, `compatibility`) + `Impact` blast-radius toggle.
- **Right Investigation Sidebar**: Compact Catalog Summary card (`verified_count` vs `unverified_count`) stacked above the scrollable Node & Evidence Inspector (`JetBrains Mono` for `catalog_record_id`, `commit_sha`, `evidence_refs`, and edge `provenance.derivation`, plus inline Impact Score card and Compare With Node panel).

## 9. UX Accessibility & Usability Benchmark (`/api/v1/ux/accessibility-benchmark/ui`, P6-08)

The UX Accessibility & Usability Benchmark dashboard enforces WCAG 2.1 AA compliance, keyboard-only operation, screen-reader semantics, responsive viewports, representative user task benchmarks, error comprehension clarity, and CI UX regression gating.

### Accessibility Color & Focus Tokens (WCAG 2.1 AA Verified)

| Token / Pair | Foreground | Background | Ratio | Usage |
|---|---|---|---|---|
| `--text-primary` on `--bg-canvas` (Dark) | `#f1f3f5` | `#0b0c0e` | `17.6:1` | Primary headings and body copy |
| `--text-secondary` on `--bg-surface` (Dark) | `#a1a8b3` | `#14161a` | `7.6:1` | Labels, metadata, and secondary copy |
| Primary CTA (`--accent`) | `#ffffff` | `#315c4b` | `7.6:1` | Primary action buttons and skip-link banner |
| Focus Indicator (`--focus-ring`) | `#06b6d4` | `#14161a` | `7.7:1` | `3px solid #06b6d4` (`outline-offset: 2px`) on `:focus-visible` |
| Status Tokens (`--emerald`, `--amber`, `--rose`) | `#10b981` / `#d97706` / `#f43f5e` | `#14161a` | `>= 4.8:1` | Passed, pending/warning, and failed/alert states |
| Light Theme Primary & Secondary | `#0d0d0d` / `#52525b` | `#f4f4f5` / `#ffffff` | `>= 7.6:1` | Light mode canvas and card copy |

### Typography, Spacing, Motion & Responsive Layout (Google Stitch Canvas)

- **Typography**: UI Sans `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif` (`line-height: 1.5`); Monospace `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` (`12px`) for violation counts, CI gate badges, and error alerts.
- **Spacing & Touch Targets**: Outer container `max-width: 1280px` (`padding: 24px`, `gap: 16px`), card `padding: 18px` / `border-radius: 12px`, all interactive buttons and links enforce `min-height: 44px; min-width: 44px` (`border-radius: 8px`) for accessible touch and pointer targeting.
- **Keyboard, Screen Reader & Reduced Motion**:
  - Skip-to-main-content link (`.skip-link` -> `#main-content`) revealed on `:focus-visible`.
  - Semantic landmarks (`<header>`, `<nav aria-label="...">`, `<main id="main-content">`), single `<h1>`, `role="status" aria-live="polite"` for benchmark status, and `role="alert" aria-live="assertive"` for error comprehension announcements.
  - `@media (prefers-reduced-motion: reduce)` disables non-essential animations and transitions (`0.01ms`, `scroll-behavior: auto`).
- **Responsive Breakpoints**: Verified across `mobile (375x812)`, `tablet (768x1024)`, and `desktop (1440x900)` with `@media (max-width: 768px)` single-column collapse and `overflow-x: hidden`.


## 9. Agent Observatory & Workflow Timeline (`/ui/agent-observatory`, P6-06)

Server-rendered Agent Observatory & Workflow Timeline (`/ui/agent-observatory`, backed by `/api/v1/agent-observatory/*`) makes autonomous work legible and controllable using real, redacted workflow telemetry only:

- **Color Tokens**: `--bg-canvas: #0b0c0e`, `--bg-surface: #14161a`, `--bg-elevated: #22262e`, `--border-subtle: #262a32`, `--border-strong: #363c48`, `--text-primary: #f1f3f5`, `--text-secondary: #a1a8b3`, `--text-muted: #6b7280`, `--accent: #315c4b`, `--accent-hover: #3d725d`, `--emerald: #10b981` (`active`), `--amber: #d97706` (`paused`, `retrying`, `blocked`, `pending`), `--rose: #f43f5e` (`failed`, `cancelled`, `rejected`, danger cancel control), `--sky: #06b6d4` (`completed`, `approved`).
- **Typography**: UI Sans `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif` (`14px` body, `15px` card headers, `11px` uppercase KPI labels); Monospace `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` (`12px`) for sequence IDs, dependencies, tool/model attribution, retry counts, token/USD budget metrics, and timestamps.
- **Spacing & Radii**: Topbar `58px` height (`padding: 0 24px`), container `max-width: 1280px` (`padding: 24px`, vertical stack `gap: 18px`), KPI strip (`repeat(auto-fit, minmax(170px, 1fr))`, `gap: 12px`), split inspector grid (`1.35fr 1fr`, `gap: 16px`), cards `padding: 18px` / `border-radius: 12px`, nested rows `padding: 12px` / `border-radius: 8px`, control buttons `padding: 6px 12px` / `border-radius: 8px`, status pills `border-radius: 999px`.
- **Layout & Truthfulness Rules**:
  1. **Telemetry Header**: Displays `real_workflow_telemetry · redacted` provenance badge and Refresh Telemetry button.
  2. **Six-Card KPI Strip**: Assignments, Active/Retrying, Pending Approvals, Tool Calls, Budget Consumed (USD + elapsed seconds), and Evidence Items — zero fabricated data when empty.
  3. **Split Workspace**: Left panel lists agent/task ownership, dependencies, tool/model used, retry/failure state, approval status, and Pause/Resume/Cancel buttons rendered strictly where `supports_pause`/`supports_cancel` is true; right panel provides the "Why Agent Acted" causal inspector (`/api/v1/agent-observatory/assignments/{id}/why`).
  4. **Chronological Workflow Timeline**: Full-width ordered event log with sequence numbers, event types, redacted summaries, and `why_acted` explanations.




## 9. Verification Center (`/ui/verification-center`, P6-07)

The Verification Center (`/ui/verification-center`, backed by `/api/v1/verification-center/*`) makes product quality understandable at a glance using strictly independent verifier records (P4-01) and release decision dossiers (P4-06).

### Semantic Color Tokens (Google Stitch Canvas)

| Verification State / Severity | Token | Dark Value | Treatment |
|---|---|---|---|
| `passed` / `verified_ready` | `--emerald` | `#10b981` | `rgba(16, 185, 129, 0.16)` pill fill + `4px` inset left banner stripe |
| `failed` / `critical_failure` / `critical` defect | `--rose` | `#f43f5e` | `rgba(244, 63, 94, 0.16)` pill fill + `4px` inset left banner stripe; suppresses aggregate pass-rate badge |
| `not_run` | `--text-muted` / `--text-secondary` | `#6b7280` / `#a1a8b3` | `rgba(107, 114, 128, 0.20)` neutral pill |
| `waived` / `high` defect / `pending_approval` | `--amber` | `#d97706` | `rgba(217, 119, 6, 0.18)` pill fill + `4px` inset left banner stripe |
| `medium` / `low` defect & artifact kind tag | `--sky` | `#06b6d4` | `rgba(6, 182, 212, 0.16)` pill fill; remediation links `#06b6d4` |

### Typography, Spacing & Layout

- **Typography**: UI Sans `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif` (`18px` header title, `14px` card headings, `13px` matrix table); Monospace `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` (`11px–12px`) for requirement IDs, gate badges, SHA-256 hashes, evidence previews, and remediation links.
- **Spacing & Radii**: Outer shell `max-width: 1320px`, `padding: 24px`, `gap: 18px`; header & cards `padding: 18px`, `border-radius: 12px`; two-column evidence/defect grid (`minmax(280px, 1fr)`, `gap: 16px`); evidence detail drawer `padding: 14px`, `border-radius: 10px`; buttons `border-radius: 8px`; status/severity pills `border-radius: 999px`.
- **Layout**:
  1. **Header Bar**: Project slug, release version, session ID, explicit `passed / failed / not_run / waived` gate counts, and Refresh action.
  2. **Release Readiness Banner**: Plain-language verdict that suppresses aggregate percentage scores whenever critical or mandatory gate failures exist.
  3. **Requirement-to-Gate Matrix**: Full-width traceability table mapping each requirement to its independent gate states and rationale.
  4. **Evidence Viewer & Defects Split Grid**: Filterable evidence list (`All`, `Screenshots`, `Traces`, `Logs`, `Reports`) with inline evidence drawer (`/evidence/{artifact_id}`) alongside severity-sorted defects with actionable remediation links.


## 10. End-to-End Cost & Performance Telemetry Dashboard (`/ui/cost-telemetry`, P7-06)

Server-rendered Cost & Performance Telemetry Dashboard (`/ui/cost-telemetry`, backed by `/api/v1/cost-telemetry/dashboard`) measures cost per verified outcome across model, API, compute, sandbox, storage, and human review costs using strictly redacted, zero-fabricated-data telemetry:

- **Color Tokens**: `--bg-canvas: #0b0c0e`, `--bg-surface: #14161a`, `--bg-elevated: #22262e`, `--border-subtle: #262a32`, `--border-strong: #363c48`, `--text-primary: #f1f3f5`, `--text-secondary: #a1a8b3`, `--text-muted: #6b7280`, `--accent: #315c4b`, `--accent-hover: #3d725d`, `--emerald: #10b981` (`OK` budget state), `--amber: #d97706` (warning threshold / throttle), `--rose: #f43f5e` (`EXCEEDED` budget overrun / safe stop), `--sky: #06b6d4` (redacted provenance badge).
- **Typography**: UI Sans `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif` (`20px` page title, `14px` card headings, `12.5px` table cells, `11px` uppercase KPI labels); Monospace `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` (`24px` KPI values, `12px` USD amounts, latency percentiles, retry counts, and budget ratios).
- **Spacing & Radii**: Sticky topbar `58px` height (`padding: 0 24px`), outer container `max-width: 1280px` (`padding: 24px`, vertical stack `gap: 18px`), six-card KPI grid (`repeat(auto-fit, minmax(190px, 1fr))`, `gap: 12px`), two-column split grid (`repeat(auto-fit, minmax(360px, 1fr))`, `gap: 16px`), cards `padding: 18px` / `border-radius: 12px`, buttons `padding: 6px 12px` / `border-radius: 8px`, provenance pill `border-radius: 999px`.
- **Layout**:
  1. **Telemetry Topbar**: Brand mark, `redacted · zero fabricated data` pill, Refresh action, Raw JSON link, and Foundry Overview return link.
  2. **Six-Card KPI Strip**: Total Spend, Cost per Verified Outcome, Estimate vs Actual Variance, P95 Latency, Retries, and Average Quality / Rework Rate.
  3. **Category & Budget Split Grid**: Left panel breaks down spend, share, average latency, and retries across all 6 cost categories; right panel shows active per-project/per-task/global budget policies, utilization, and overrun actions.
  4. **Project & Workflow Attribution Table**: Full-width attribution matrix per project and workflow showing events, actual spend, verified outcomes, cost per verified outcome, and P95 latency.

## 11. Canonical Design Tokens & Shared Component Foundation (UI-03)

ENVIOR consolidates all semantic CSS custom properties into `apps/dashboard/src/styles/tokens.css` (imported by `apps/dashboard/src/index.css`) backed by the authoritative FastAPI Control Plane contract at `/api/v1/ux/design-tokens` (`packages/foundry_ui/ux_design_tokens.py`).

### Semantic Token Categories (Google Stitch Canvas)

| Category | Tokens | Dark / Light Treatment |
|---|---|---|
| **Surfaces** | `--bg-canvas`, `--bg-sidebar`, `--bg-surface`, `--bg-surface-hover`, `--bg-elevated` | `#0b0c0e`→`#22262e` (dark) / `#f4f4f5`→`#e4e4e7` (light) |
| **Text** | `--text-primary`, `--text-secondary`, `--text-muted` | `#f1f3f5`, `#a1a8b3`, `#6b7280` (dark) / `#0d0d0d`, `#52525b`, `#71717a` (light) |
| **Borders & Accent** | `--border-subtle`, `--border-strong`, `--accent`, `--accent-hover`, `--accent-soft`, `--accent-border` | Primary Forest Slate `#315c4b` (`#3d725d` hover) |
| **Semantic Status** | `--status-success`, `--status-warning`, `--status-danger`, `--status-info`, `--status-neutral` (+ `-soft`) | High-contrast accessible foregrounds + translucent fills |
| **Evidence States** | `--evidence-verified`, `--evidence-unverified`, `--evidence-stale`, `--evidence-simulated`, `--evidence-blocked`, `--evidence-failed` | Dedicated visual tokens; `simulated` uses isolated purple `#a855f7` / `#7e22ce` |
| **Focus Ring** | `--focus-ring` (`#06b6d4` / `#0369a1`), `--focus-ring-width` (`2px`), `--focus-ring-offset` (`2px`) | Applied globally via `:focus-visible` (WCAG 2.2 AA) |
| **Spacing Rhythm** | `--space-1` (`4px`) through `--space-8` (`32px`) | 4px base grid (`24px` canvas, `16px` grid gap, `20px` card) |
| **Typography** | `--font-sans` (`Inter`), `--font-mono` (`JetBrains Mono`), `--text-xs` (`11px`) through `--text-xl` (`24px`), `--leading-tight/normal/relaxed` | Operational workstation hierarchy |
| **Radius & Elevation** | `--radius-sm` (`6px`) to `--radius-pill` (`999px`); `--shadow-sm`, `--shadow-md`, `--shadow-lg` | Consistent panel & overlay depth |
| **Motion & Layering** | `--duration-fast` (`120ms`), `--duration-normal` (`200ms`), `--duration-slow` (`320ms`), `--ease-standard`; `--z-base` (`0`) to `--z-tooltip` (`70`) | Global `@media (prefers-reduced-motion: reduce)` override |

### Canonical Status Language (Never Color-Only)

Every status badge (`apps/dashboard/src/components/ui/StatusBadge.tsx`) pairs an explicit text label with an icon and `role="status"`: `Verified`, `Unverified`, `Simulated`, `Stale`, `In progress`, `Waiting for approval`, `Blocked`, `Failed`, `Not run`, `Unknown`.

### Shared Foundation Primitives & Responsive Breakpoints

- **Primitives**: `StatusBadge` and `StatePanel` (`loading`, `empty`, `error`, `stale`, `permission` with correlation ID and recovery action) exported from `apps/dashboard/src/components/ui/index.ts`.
- **Breakpoints**: `mobile` (`0–767px`), `tablet` (`768–1023px`), `laptop` (`1024–1439px`), `wide_desktop` (`1440px+`).
- **Full Documentation**: See [docs/ui/UI_DESIGN_SYSTEM.md](docs/ui/UI_DESIGN_SYSTEM.md).

## 11. Target Information Architecture & Route Map (`UI-02`)

`UI-02` establishes the authoritative 5-destination navigation hierarchy and non-breaking route map (`/api/v1/ux/information-architecture/route-map`, documented in `docs/ui/UI_INFORMATION_ARCHITECTURE.md`) mapping all 17 SPA hash routes and 6 server-rendered `/ui` routes for Google Stitch Canvas alignment:

- **Five Primary Destinations**: `Home` (`#/overview`, `/ui/foundry-home`), `Build` (`#/projects`, `#/assembly-floor`, `#/tests`, `#/reports`, `#/previews`, `/ui/verification-center`), `Intelligence` (`#/software-galaxy`, `#/intelligence-library`), `Observatory` (`#/agent-observatory`, `/ui/agent-observatory`, `/ui/cost-telemetry`), and `Evolution` (`#/evolution-timeline`, `/api/v1/ux/accessibility-benchmark/ui`).
- **Non-Competing Utility Rail**: `Settings & Team` (`#/settings`), account, and help reside in a bottom-anchored utility rail separated by `1px solid var(--border-subtle)` rather than competing with the 5 primary destinations.
- **Navigation & Context Tokens**: Active destination uses `--accent` (`#315c4b`) left indicator (`3px`) + `--bg-elevated` (`#22262e` dark / `#e4e4e7` light) fill; breadcrumbs use `Inter` `12px` `--text-secondary` with `--text-primary` terminal segment; deep-link parameters and route IDs render in `JetBrains Mono` `12px`.
- **Layout Rhythm**: `248px` sticky left rail (`padding: 16px 12px`, `gap: 4px`), `56px` persistent project-selector + breadcrumb header, `24px` workspace canvas padding, and collapsible right contextual inspector (`340px` desktop, drawer on `< 1024px`).

## 11. UI-01 Current-State Audit & Token Baseline (`UI-01`)

The `UI-01` repository reconnaissance (`docs/ui/UI_CURRENT_STATE_AUDIT.md`) established the live baseline across all 17 React SPA hash views (`apps/dashboard/src/App.tsx`), 1 wired overlay (`AssistantDrawer`), 2 unwired orphan components (`CommandPalette`, `AgyTerminalView`), and 8 server-rendered FastAPI Control Plane HTML routes before any redesign begins.

### Audited Token & Layout Findings (Google Stitch Canvas)

- **Canonical CSS Tokens (`apps/dashboard/src/index.css`)**:
  - **Dark (`[data-theme="dark"]`)**: `--bg-canvas: #0b0c0e`, `--bg-sidebar: #101215`, `--bg-surface: #14161a`, `--bg-surface-hover: #1c1f24`, `--bg-elevated: #22262e`, `--border-subtle: #262a32`, `--border-strong: #363c48`, `--text-primary: #f1f3f5`, `--text-secondary: #a1a8b3`, `--text-muted: #6b7280`, `--accent: #315c4b`, `--emerald: #10b981`, `--amber: #d97706`, `--rose: #f43f5e`, `--sky: #06b6d4`.
  - **Light (`[data-theme="light"]`)**: `--bg-canvas: #f4f4f5`, `--bg-sidebar: #ffffff`, `--bg-surface: #ffffff`, `--bg-elevated: #e4e4e7`, `--border-subtle: #e5e5e5`, `--text-primary: #0d0d0d`, `--text-secondary: #52525b`, `--accent: #315c4b`.
- **Typography**: UI Sans `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif`; Monospace `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace`.
- **Spacing & Shell Rhythm**: Sticky `248px` `.sidebar`, `56px` `.topbar`, `.content` `max-width: 1360px` (`padding: 24px 28px 48px`), `.card` `border-radius: 10px` (`padding: 18px 20px`), `.kpi-grid` `gap: 14px`, `.grid-2` `gap: 16px`.
- **Identified Token & Styling Debt for `UI-03`**:
  1. Multiple views (`BentoOverview.tsx`, `AssemblyFloorView.tsx`, `AgentObservatoryView.tsx`, `ProjectInboxView.tsx`) bypass CSS tokens with hardcoded dark hex colors (`#090b12`, `#161412`, `#0d1017`), breaking light-theme parity.
  2. Light-theme semantic colors (`--emerald: #4e2f1a`, `--rose: #111111`) do not match standard semantic green/red expectations and need token alignment in `UI-03`.
  3. Server-rendered Control Plane `/ui/*` pages duplicate SPA views with a separate topbar shell (`58px` height, `max-width: 1280px`) and should be consolidated incrementally under the persistent workspace shell (`UI-04`+).

## 12. Persistent Workspace Shell (`UI-04`)

`UI-04` implements the 4-region persistent workspace shell across the ENVIOR dashboard (`apps/dashboard/src/App.tsx`, `apps/dashboard/src/components/WorkspaceShellPanels.tsx`) backed by the FastAPI Control Plane API at `/api/v1/ux/workspace-shell/*` (`apps/control-plane/app/workspace_shell_routes.py`, `packages/foundry_ui/workspace_shell.py`, `packages/common_models/workspace_shell.py`).

### Shell Color Tokens & Surfaces (Google Stitch Canvas)

| Shell Region | Surface Token | Border Token | Dark / Light Value |
|---|---|---|---|
| **Left Navigation Rail** (`.sidebar` / `.sidebar.collapsed`) | `--bg-sidebar` | `--border-subtle` | `#101215` / `#ffffff` |
| **Topbar & Breadcrumb** (`.topbar`, `.shell-breadcrumb`) | `--bg-sidebar` | `--border-subtle` | `#101215` / `#ffffff` |
| **Central Workspace** (`.workspace-body > .content`) | `--bg-canvas` | — | `#0b0c0e` / `#f4f4f5` |
| **Right Context Inspector** (`.context-inspector`) | `--bg-sidebar` + `.inspector-card` (`--bg-surface`) | `--border-subtle` | `#101215` + `#14161a` / `#ffffff` |
| **Bottom Activity Drawer** (`.bottom-activity-drawer`) | `--bg-sidebar` + `.activity-row` (`--bg-surface`) | `--border-subtle` | `#101215` + `#14161a` / `#ffffff` |
| **Active Tab & Panel Toggles** (`.activity-tab.active`, `.btn-primary`) | `--accent-soft` / `--accent` | `--accent` | `#315c4b` (Forest Slate) |
| **Evidence & Connection States** | `--emerald`, `--amber`, `--rose`, `--sky` | Semantic pill tones | `VERIFIED` (`#10b981`), `NOT_RUN` / `STALE` (`#d97706`), `FAILED` (`#f43f5e`) |

### Typography, Spacing & 4-Region Layout Rhythm

- **Typography**: UI Sans `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif` (`13px` inspector headings & nav labels, `12px` breadcrumbs & activity rows, `10.5px` uppercase inspector section labels); Monospace `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` (`11px–12px`) for timestamps, project slugs, resource IDs, and counts.
- **Dimensions & Spacing**:
  - Left rail: `248px` expanded (`padding: 16px 12px`), `68px` collapsed (`.sidebar.collapsed`, `padding: 16px 8px`), persisted via `localStorage` and `/api/v1/ux/workspace-shell/state`.
  - Topbar: `56px` sticky header (`padding: 0 24px`, `gap: 12px`) containing persistent project selector, live breadcrumb (`Project / Section`), `CommandPalette` (`Ctrl+K`), Inspector toggle, Activity toggle, AI Lab Assistant, Refresh, and Theme toggle.
  - Right Context Inspector: `340px` sticky side panel (`top: 56px`, `max-height: calc(100vh - 56px)`, `padding: 14px`, card `padding: 12px`, `border-radius: 9px`), rendering typed views (`architecture_node`, `capability`, `requirement`, `agent_task`, `failed_test`, `project`, `environment`) with explicit `VERIFIED` / `NOT_RUN` / `FAILED` evidence badges.
  - Bottom Activity Drawer: Sticky bottom bar (`min-height: 40px`, expandable body `max-height: 220px`, `padding: 8px 16px 12px`) with 5 real-data tabs (`Activity`, `Tasks`, `Logs`, `Changes`, `Notifications`), explicit stale/offline reconnect control, and zero fabricated activity.
- **Responsive Collapse (`@media (max-width: 1024px)`)**: `.workspace-body` stacks vertically, `.context-inspector` expands to `100%` width below main content, and `.shell-breadcrumb` collapses to preserve topbar controls.

## 13. Project Brief Studio (`UI-07`)

`UI-07` replaces blank technical project creation with a guided, progressive **Project Brief Studio** (`apps/dashboard/src/components/ProjectBriefStudioView.tsx`, integrated inside `#/projects`) backed by the FastAPI Control Plane API at `/api/v1/ux/brief-studio/*` (`apps/control-plane/app/project_brief_studio_routes.py`, `packages/foundry_ui/project_brief_studio.py`, `packages/common_models/project_brief_studio.py`).

### Color Tokens & Semantic States (Google Stitch Canvas)

| Surface / State | Token | Dark Value | Light Value | Usage |
|---|---|---|---|---|
| **Studio Canvas & Cards** | `--bg-canvas` / `--bg-surface` | `#0b0c0e` / `#14161a` | `#f4f4f5` / `#ffffff` | Studio backdrop, brief form cards, diagnostics & requirements panels |
| **Nested Rows & Inputs** | `--bg-elevated` | `#22262e` | `#e4e4e7` | Diagnostic items, inferred assumptions, requirement rows, version snapshots |
| **Borders** | `--border-subtle` / `--border-strong` | `#262a32` / `#363c48` | `#e5e5e5` / `#d4d4d8` | Card & row boundaries, focused textarea outlines |
| **Primary Action CTA** | `--accent` / `--accent-hover` | `#315c4b` / `#3d725d` | `#315c4b` / `#3d725d` | New Brief Draft, Extract Requirements, Accept, unlocked lifecycle actions |
| **Saved / Accepted / Verified** | `--emerald` | `#10b981` | `#4e2f1a` | Draft `Saved · vN` pill, accepted assumptions/requirements, verified evidence |
| **Proposed / Inferred / Warning** | `--amber` | `#d97706` | `#8b5a2b` | Saving/unsaved draft status, `proposed` requirements, `inferred` assumptions, warning diagnostics |
| **Blocking / Rejected / Error** | `--rose` | `#f43f5e` | `#111111` | Blocking contradictions, rejected items, failed auto-save |
| **Info / Metadata Accent** | `--sky` | `#06b6d4` | `#524d47` | Informational diagnostics and provenance hints |

### Typography, Spacing & Layout Rhythm

- **Typography**: UI Sans `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif` (`18px` studio heading, `13.5px` card headers, `12px–12.5px` form guidance & diagnostic copy); Monospace `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` (`11px`) for requirement IDs (`req-...`), draft version tags (`v1`, `v2`), and ISO save timestamps.
- **Spacing & Radii**: Vertical stack `gap: 18px`; two-column workspace grid (`.grid-2`, `gap: 16px`, inner column `gap: 14px`); cards `padding: 18px 20px` / `border-radius: 10px`; nested diagnostic/assumption/requirement rows `padding: 8px 10px` / `border-radius: 8px`; version history rows `padding: 6px 8px` / `border-radius: 6px`; status badges `border-radius: 999px`.
- **Layout Structure**:
  1. **Studio Header**: Title, visible auto-save draft status pill (`Saved · vN` / `Saving draft...` / `Unsaved changes` / `Save error`), and Draft Version History toggle.
  2. **Guided Brief Creation & Switcher Card**: Required-core-only intake (`title` + `problem_and_outcome`) plus quick-switch pills for existing briefs.
  3. **Prerequisite-Gated Action Bar**: `Research`, `Create Blueprint`, and `Start Build` controls enabled strictly when backend prerequisite and contradiction checks pass (disabled with explicit blocking rationale otherwise).
  4. **Two-Column Workspace**: Left column houses Progressive Brief Inputs (Required Core + collapsible Optional Enrichment), Free-Form Intake -> Proposed Requirements extractor, and Editable Project Summary; right column houses Diagnostics (Ambiguities, Contradictions, Missing Constraints, Risks), Inferred Assumptions review (`Accept`/`Reject`), and Structured Requirements with strict evidence-gated `verified` status.

## 13. Home / Portfolio (`UI-05`) & Project Workspace Shell (`UI-06`)

`UI-05` and `UI-06` deliver the canonical Home / Portfolio overview and the 8-tab Project Workspace Shell (`apps/dashboard/src/components/HomePortfolioWorkspace.tsx`, `apps/control-plane/app/home_portfolio_workspace_routes.py`, `packages/foundry_ui/home_portfolio_workspace.py`, `packages/common_models/home_portfolio_workspace.py`).

### Color Tokens & Evidence Status Pills (Google Stitch Canvas)

| Surface / Element | Token | Dark / Light Value | Usage |
|---|---|---|---|
| **Portfolio & Workspace Cards** | `--bg-surface` / `--border-subtle` | `#14161a` / `#ffffff` | KPI summary tiles, project portfolio cards, workspace shell header |
| **Next-Action Callout & Inactive Tabs** | `--bg-elevated` | `#22262e` / `#e4e4e7` | Deterministic recommended action banner, inactive workspace tab pills |
| **Active Workspace Tab & Primary CTA** | `--accent` | `#315c4b` (Forest Slate) | Active tab indicator (`Overview`..`Settings`), `Open Workspace` CTA |
| **Verification `PASS` Badge** | `--emerald` | `#10b981` | Only when `passed > 0`, `failed == 0`, `not_run == 0`, `unverified == 0` |
| **Verification `NOT_RUN` / `PARTIAL` Badge** | `--amber` | `#d97706` | Unrun or partially verified checks (`NOT_RUN` is never reported as `PASS`) |
| **Verification `FAIL` & Blocker Alerts** | `--rose` | `#f43f5e` | Failed verification gates, open blockers, error banners |
| **Active Runs Counter** | `--sky` | `#06b6d4` | Live queued/running work count from canonical project events |

### Typography, Spacing & Layout Rhythm

- **Typography**: UI Sans `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif` (`18px` section headings, `16px` active project title, `14px` card titles, `12px` metadata & tabs); Monospace `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` (`12px` version strings & progress formulas, `22px` KPI counters).
- **Spacing & Radii**:
  - Portfolio KPI strip: `repeat(auto-fit, minmax(160px, 1fr))`, `gap: 12px`, tile `padding: 14px`, `border-radius: 10px`.
  - Project portfolio grid: `repeat(auto-fit, minmax(280px, 1fr))`, `gap: 14px`, card `padding: 16px`, `border-radius: 12px`.
  - Project Workspace Shell header: `padding: 16px`, `border-radius: 12px`, vertical `gap: 12px`, wrapping 8-tab navigation bar (`Overview`, `Requirements`, `Blueprint`, `Workshop`, `Preview`, `Verification`, `History`, `Settings`) with `gap: 6px`, tab pill `padding: 6px 12px`, `border-radius: 8px`.
- **Truthfulness Guarantees**: Progress percentage is `null` (`unreported`) whenever `total_units == 0` and always displays `formula_explanation`; `has_simulated_data` is `false`; switching tabs via `PATCH /api/v1/ux/projects/{project_id}/workspace-shell/tab` syncs `active_project_id` into the persistent `UI-04` Workspace Shell.


## 13. Requirements & Traceability Workspace (`UI-08`)

`UI-08` delivers the searchable/filterable Requirements & Traceability workspace (`apps/dashboard/src/components/RequirementsTraceabilityView.tsx`) backed by authoritative Control Plane routes at `/api/v1/ux/requirements/*` (`apps/control-plane/app/requirements_traceability_routes.py`, `packages/foundry_ui/requirements_traceability.py`, `packages/common_models/requirements_traceability.py`).

### Color Tokens & Evidence Status Mapping (Google Stitch Canvas)

| Surface / Element | Token | Dark / Light Value | Usage |
|---|---|---|---|
| **Workspace Cards & Matrix Table** | `--bg-surface` | `#14161a` / `#ffffff` | KPI summary strip, requirement rows, detail inspector, traceability matrix |
| **Selected Requirement & Impact Callout** | `--bg-elevated` + `--accent` border | `#22262e` / `#e4e4e7` + `#315c4b` | Active requirement selection, verification blocker panel, change-impact report |
| **Hairline Dividers & Controls** | `--border-subtle` | `#262a32` / `#e5e5e5` | Row outlines, toolbar controls, table cells |
| **Verified (Evidence-Backed)** | `--emerald` (`StatusBadge` `verified`) | `#10b981` | Only shown when acceptance criteria pass and independent evidence is linked |
| **Unverified / Implemented** | `--amber` (`StatusBadge` `unverified`) | `#d97706` | Code generated without passing evidence — never promoted to `verified` |
| **Blocked / Failed Criteria** | `--rose` (`StatusBadge` `blocked` / `failed`) | `#f43f5e` | Explicit blocker reason banner and failing acceptance criteria |

### Typography, Spacing & Layout Rhythm

- **Typography**: UI Sans `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif` (`14px` requirement titles weight `600`, `12px` rationale, acceptance criteria, and change history); Monospace `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` (`12px`) for stable requirement IDs, revision numbers, blueprint/code/test/evidence references, and traceability counts.
- **Layout & Spacing**:
  - Vertical workspace stack (`gap: 16px`), 5-card responsive KPI summary strip (`minmax(150px, 1fr)`, `gap: 12px`).
  - Filter & view-mode toolbar (`gap: 10px`) with full-text search, category/status selects, `Unverified only` and `Blocked only` toggles, and segmented view switch (`Requirements & Inspector` vs `Traceability Matrix`).
  - Two-column master-detail split (`minmax(320px, 1.2fr) minmax(320px, 1fr)`, `gap: 16px`, row `padding: 12px`, `border-radius: 8px`) pairing the filterable requirement list with the detail inspector (rationale, verification readiness blockers, acceptance criteria, traceability chain, deterministic Change-Impact analyzer, and revision change history).

## 14. Workshop (`UI-10`)

`UI-10` delivers the implementation coordination **Workshop** backed by authoritative Control Plane routes at `/api/v1/ux/workshop/*` (`apps/control-plane/app/workshop_routes.py`, `packages/foundry_ui/workshop.py`, `packages/common_models/workshop.py`), with a Stitch-ready server-rendered view at `/api/v1/ux/workshop/projects/{project_id}/ui`.

### Color Tokens & Distinct Execution Statuses (Google Stitch Canvas)

| Surface / Execution State | Token | Dark Value | Usage |
|---|---|---|---|
| **Workshop Canvas & Cards** | `--bg-canvas` / `--bg-surface` | `#0b0c0e` / `#14161a` | Workshop shell backdrop, task cards, approval queue, and build/test run panels |
| **Nested Rows & Status Pills** | `--bg-elevated` / `--border-subtle` | `#22262e` / `#262a32` | Approval queue rows, build/test run records, pill containers |
| **Primary Brand Accent** | `--accent` | `#315c4b` | Active mode highlights and primary execution actions |
| **`queued`** | `--sky` | `#06b6d4` | Ready or dependency-waiting task in the dependency-ordered board |
| **`running` / `completed`** | `--emerald` | `#10b981` | Active backend run (`is_backend_active=true`) or completed task |
| **`waiting_for_approval` / `paused`** | `--amber` | `#d97706` | Tasks awaiting human approval decision or explicitly paused |
| **`failed`** | `--rose` | `#f43f5e` | Failed execution or rejected approval with recorded blocker rationale |
| **`cancelled`** | `--text-muted` | `#6b7280` | Explicitly cancelled task with cleared backend run binding |

### Typography, Spacing & Layout Rhythm

- **Typography**: UI Sans `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif` for task titles, descriptions, agent roles, and approval headers; Monospace `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` (`12px`) for task/requirement IDs, dependency chains, affected file paths, supported control names, build/test commands, and USD budget telemetry.
- **Spacing & Radii**: Outer canvas `padding: 24px`, centered shell `max-width: 1280px` (`gap: 16px`), responsive auto-fit grid (`repeat(auto-fit, minmax(320px, 1fr))`, `gap: 16px`), cards `padding: 18px` / `border-radius: 12px`, nested queue/run rows `padding: 10px 12px` / `border-radius: 8px`, status pills `padding: 2px 10px` / `border-radius: 999px`.
- **Layout & Truthfulness Guarantees**:
  1. **Workshop Header**: Project identity, active experience mode (`guided` / `builder` / `expert`), truthful active-agent count (only counts agents whose backend run is actually `running`), and budget spend/limit meter (`OVER BUDGET` flagged explicitly).
  2. **Dependency-Ordered Task Board**: Topologically ordered tasks showing distinct status pills (text + color, never color-only), agent role/model/active indicator, upstream dependencies, affected files/diff availability, and only legally supported backend controls (`start`, `pause`, `resume`, `cancel`, `rerun`).
  3. **Human Approval Queue & Build/Test Runs**: Two-column bottom grid pairing explicit approve/reject decisions with recorded build/test runs (`NOT_RUN` is never collapsed into `PASS`).


## 14. Interactive Architecture Blueprint (`UI-09`)

`UI-09` delivers the interactive, evidence-backed Project Blueprint workspace (`apps/dashboard/src/components/BlueprintView.tsx` and server-rendered `/api/v1/ux/blueprint/{project_id}/ui`) backed by FastAPI Control Plane routes at `/api/v1/ux/blueprint/*` (`apps/control-plane/app/ux_blueprint_routes.py`, `packages/foundry_ui/ux_blueprint.py`, `packages/common_models/ux_blueprint.py`), reusing all 8 L3-verified ENVIOR capabilities with pinned provenance.

### Color Tokens & Overlay Semantics (Google Stitch Canvas)

| Surface / Overlay State | Token | Dark / Light Value | Usage |
|---|---|---|---|
| **Blueprint Stage & Minimap** | `--bg-canvas` / `--bg-surface` | `#0b0c0e` / `#14161a` (dark), `#f4f4f5` / `#ffffff` (light) | Interactive SVG graph canvas, minimap inset (`136x84px`), accessible table |
| **Node Cards & Inspector Rows** | `--bg-surface` / `--bg-elevated` | `#14161a` / `#22262e` (dark), `#ffffff` / `#e4e4e7` (light) | Typed architecture nodes (`190x76px`, `rx: 10px`) and contextual inspector key-value cards |
| **Active View Mode & Subsystem Pill** | `--accent` | `#315c4b` (Forest Slate) | Active Graph/Table toggle, expanded subsystem outline, primary action CTA |
| **Selected Node & Dependency Edge** | `--sky` | `#06b6d4` | Focused node stroke (`2.2px`), highlighted upstream/downstream connecting edges |
| **Verified / Reused L3 Provenance** | `--emerald` | `#10b981` | `PASS` verification badge, pinned L3 capability provenance, connected dependency nodes |
| **Not Run / Warning / Uncovered** | `--amber` | `#d97706` | `NOT_RUN`, `STALE`, `WAIVED`, unmapped requirements, sensitive data-flow edges |
| **Critical Security / Failed / Blocked** | `--rose` | `#f43f5e` | `FAIL`, `BLOCKED`, `confidential-secrets` / `pci-sensitive` security boundary alerts |

### Typography, Spacing & Layout Rhythm

- **Typography**: UI Sans `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif` (`16px` Blueprint header, `14px` inspector title, `11.5px–12.5px` node labels and table cells); Monospace `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` (`11px–12px`) for stable node/edge IDs, revision tags (`rev N`), pinned commits/versions, protocols, and exported Mermaid/C4/JSON payloads.
- **Spacing & Layout**:
  - Top toolbar (`padding: 14px 24px`, `gap: 10px`) with full-text search, 4 overlay selectors (`security_boundary`, `requirement_coverage`, `capability_provenance`, `risk_verification`), Graph vs Accessible Table mode toggle, Zoom/Pan/Fit controls, and Mermaid/C4/JSON export triggers.
  - Subsystem expand/collapse pill bar (`gap: 8px`) grouping nodes across all 10 architecture domains without discarding underlying state.
  - Two-column master-inspector layout (`minmax(0, 1fr) 340px`, `gap: 16px`, collapsing to 1 column at `<= 980px`) pairing the interactive SVG graph (with pan/zoom/fit and corner minimap) or full-parity Accessible Table against the right Contextual Inspector (rendering unknown metadata explicitly as `unknown`).

## 15. Verification Center (`UI-12`)

`UI-12` upgrades the Verification Center (`apps/dashboard/src/components/VerificationCenterView.tsx`, `/ui/projects/{project_id}/verification`, `/ui/verification-center`) backed by authoritative Control Plane routes at `/api/v1/projects/{project_id}/verification-center` and `/api/v1/verification-center/*` (`apps/control-plane/app/verification_center_routes.py`, `packages/foundry_ui/verification_center.py`, `packages/common_models/verification_center.py`), reusing all 8 L3-verified ENVIOR capabilities and existing P6-07 / P4-06 verifier modules.

### Color Tokens & Six-State Verification Semantics (Google Stitch Canvas)

Every status pill pairs an accessible icon + uppercase monospace label + semantic color (never color-only, WCAG 2.2 AA). `NOT_RUN`, `BLOCKED`, `WAIVED`, and `STALE` are never collapsed into `PASS`.

| Verification State / Surface | Token | Dark Value | Usage |
|---|---|---|---|
| **Verification Canvas & Cards** | `--bg-canvas` / `--bg-surface` | `#0b0c0e` / `#14161a` | Shell backdrop, gate matrix, evidence viewer, and waiver/risk cards |
| **Artifact Inspector Drawer** | `--bg-elevated` / `--border-strong` | `#22262e` / `#363c48` | Evidence artifact preview panel with SHA-256 provenance metadata |
| **`PASS`** | `--evidence-verified` (`--emerald`) | `#10b981` | Check ran and independent evidence satisfied its contract |
| **`FAIL`** | `--evidence-failed` (`--rose`) | `#f43f5e` | Check ran and failed contract; suppresses aggregate pass score on critical failures |
| **`NOT_RUN`** | `--text-secondary` / muted pill | `#a1a8b3` | No valid independent execution evidence exists (default baseline state) |
| **`BLOCKED`** | `--evidence-blocked` (`--rose`) | `#f43f5e` | Execution could not proceed for a recorded prerequisite or policy reason |
| **`WAIVED`** | `--amber` | `#d97706` | Authorized human explicitly accepted risk with rationale and expiry |
| **`STALE`** | `--evidence-stale` | `#eab308` | Evidence commit/build SHA no longer matches active project build |

### Typography, Spacing & Layout Rhythm

- **Typography**: UI Sans `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif` (`18px` header, `14px` section headings, `12.5px` table rows); Monospace `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` (`11px–12px`) for session IDs, commit SHAs, build IDs, canonical status pills, reproducibility CLI commands, and SHA-256 artifact hashes.
- **Spacing & Layout**:
  - Top header (`padding: 18px`, `border-radius: 12px`) displaying project identity, commit SHA, build ID, environment name, simulated-data badge (when applicable), and live refresh trigger.
  - Honest Release Readiness banner (`border-left: 4px solid` semantic accent, `role="status"`) suppressing aggregate pass rates whenever critical/mandatory failures exist.
  - Six-column filterable KPI strip (`repeat(auto-fit, minmax(130px, 1fr))`, `gap: 10px`) for `PASS`, `FAIL`, `NOT_RUN`, `BLOCKED`, `WAIVED`, and `STALE` counts.
  - Full-width Independent Quality Gates & Reproducibility table (per-gate evidence contracts proving basic health check never implies auth/persistence/accessibility/security/performance/browser passed) and Requirement-to-Gate traceability matrix.
  - Two-column bottom grid (`repeat(auto-fit, minmax(320px, 1fr))`, `gap: 16px`) pairing the categorized Evidence Artifact Viewer (`screenshot`, `trace`, `log`, `report`) with Waivers, Approvals, Unresolved Risks, and server-enforced Waiver Recording form.


## 15. Project History (`UI-13`)

`UI-13` delivers the chronological, filterable Project History workspace (`apps/dashboard/src/components/ProjectHistoryView.tsx` and server-rendered `/api/v1/ux/history/projects/{project_id}/ui`) backed by FastAPI Control Plane routes at `/api/v1/ux/history/*` (`apps/control-plane/app/project_history_routes.py`, `packages/foundry_ui/project_history.py`, `packages/common_models/project_history.py`), reusing `ProjectStateStore`, `ProjectEvolutionTimelineService`, and all 8 L3-verified ENVIOR capabilities.

### Color Tokens & Category Semantics (Google Stitch Canvas)

| Surface / State | Token | Dark / Light Value | Usage |
|---|---|---|---|
| **History Canvas & Timeline Cards** | `--bg-canvas` / `--bg-surface` | `#0b0c0e` / `#14161a` (dark), `#f4f4f5` / `#ffffff` (light) | Outer history backdrop, filter toolbar, chronological event cards, rollback preview card |
| **Filter Chips, Version & Evidence Badges** | `--bg-elevated` / `--border-subtle` | `#22262e` / `#262a32` (dark), `#e4e4e7` / `#e5e5e5` (light) | Category toggle pills, `vN` version chips, evidence tags, expanded inspector panel |
| **Active Category Filter & Blueprint Pill** | `--accent` | `#315c4b` (Forest Slate) | Active category filter pill fill (`#ffffff` label) and primary blueprint revision accent |
| **Verified Chain / Capability / PASS Evidence** | `--emerald` | `#10b981` | `Hash Chain Verified` badge, `capability_selection`, `verification_test`, and `PASS` evidence tags |
| **Object Links / Brief / Agent / Learning** | `--sky` | `#06b6d4` | Clickable linked object routes (`route_hash`), selected event outline, brief/agent/learning accents |
| **Deployments, Approvals & Rollback Preview** | `--amber` | `#d97706` | `deployment_rollback`, `approval_decision`, `NOT_RUN`/`WAIVED`/`STALE` evidence, rollback preview border |
| **Unverified Chain / Failed or Blocked Evidence** | `--rose` | `#f43f5e` | `Chain Unverified` alert, API errors, and `FAIL`/`BLOCKED` evidence badges |

### Typography, Spacing & Layout Rhythm

- **Typography**: UI Sans `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif` (`16px`–`18px` view header, `14px` event title, `12.5px` summaries and filter controls, `11px`–`11.5px` category pills); Monospace `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` (`11px`–`12px`) for `project_id`, `vN` version tags, ISO-8601 timestamps, `event_id`, evidence source references, and SHA-256 `provenance_hash` / `prev_provenance_hash` chain values.
- **Spacing & Radii**: Outer canvas `padding: 24px`, max width `1200px`, vertical stack `gap: 16px` (timeline list `gap: 10px`), header and event cards `padding: 14px 18px` / `border-radius: 12px`, filter inputs and inspector drawers `border-radius: 8px`, status and category pills `border-radius: 999px`.
- **Layout & Truthfulness Guarantees**:
  1. **History Header Bar**: Project identity, active experience mode (`guided` / `builder` / `expert`), filtered/total event counters, latest version (`vN`), SHA-256 `Hash Chain Verified` indicator, chronological sort toggle (`desc`/`asc`), and explicit Refresh trigger.
  2. **Multi-Facet Filter Toolbar**: Full-text search across titles, summaries, actors, object IDs, and evidence refs; actor and version selectors; reversible-checkpoint toggle; and 9 toggleable Section 7.7 category pills with live per-category counts.
  3. **Chronological Event Stream & Truthful Rollback Preview**: Every card links to its target object (`HistoryObjectLink`), preserves actor, timestamp, project version, and source evidence (`HistoryEvidenceRef`), expands into an inline provenance inspector, and offers a read-only rollback impact preview requiring explicit human approval without mutating state.

## 15. Project Preview (`UI-11`)

`UI-11` delivers the truthful **Project Preview** surface (`apps/dashboard/src/components/ProjectPreviewWorkspace.tsx` and Stitch-ready server-rendered route `/api/v1/ux/preview/projects/{project_id}/ui`) backed by authoritative Control Plane routes at `/api/v1/ux/preview/*` (`apps/control-plane/app/ux_preview_routes.py`, `packages/foundry_ui/ux_preview.py`, `packages/common_models/ux_preview.py`), reusing all 8 L3-verified ENVIOR capabilities.

### Color Tokens & Truthful Runtime States (Google Stitch Canvas)

| Surface / State | Token | Dark / Light Value | Usage |
|---|---|---|---|
| **Preview Canvas & Cards** | `--bg-canvas` / `--bg-surface` | `#0b0c0e` / `#14161a` (dark), `#f4f4f5` / `#ffffff` (light) | Preview workspace backdrop, metadata strip, viewport frame container, runtime error panel |
| **Metadata Tiles & Viewport Frame** | `--bg-elevated` / `--border-subtle` | `#22262e` / `#262a32` (dark), `#e4e4e7` / `#e5e5e5` (light) | Environment/build/auth/data-safety tiles, viewport frame chrome, unavailable dashed placeholder |
| **Active Viewport Preset** | `--accent` | `#315c4b` (Forest Slate) | Active Desktop / Tablet / Mobile viewport selector pill |
| **Connected / Healthy / Synthetic Guard** | `--emerald` | `#10b981` | Live `connected` badge, `healthy` runtime status, `synthetic` data protection badge |
| **Simulated / Degraded / Warning Banner** | `--amber` | `#d97706` | Explicit warning banner (`rgba(217, 119, 6, 0.14)` fill + `1px solid #d97706` border) when preview is `simulated`, `degraded`, or `unavailable` |
| **Unavailable / Unhealthy / Runtime Errors** | `--rose` | `#f43f5e` | `unavailable` / `unhealthy` badges and runtime error severity prefixes |
| **Connecting / Probe Activity** | `--sky` | `#06b6d4` | `connecting` transition indicator |

### Typography, Spacing & Layout Rhythm

- **Typography**: UI Sans `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif` (`16px–18px` header, `13px` warning banner and metadata values, `11px` uppercase tile labels); Monospace `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` (`12px`) for preview URLs, build/version identifiers, last successful build IDs, viewport dimensions (`1440x900`, `768x1024`, `390x844`), and runtime error sources.
- **Spacing & Radii**: Outer canvas `padding: 24px`, centered shell `max-width: 1280px` (`gap: 16px`), metadata grid (`repeat(auto-fit, minmax(220px, 1fr))`, `gap: 12px`), cards `padding: 18px` / `border-radius: 12px`, nested metadata & error rows `padding: 10px 12px` / `border-radius: 8px`, status badges `padding: 2px 10px` / `border-radius: 999px`.
- **Truthfulness & Sensitive-Data Guarantees**:
  1. **No Fake Live Product**: A sandboxed `<iframe>` is rendered ONLY when `is_live_iframe_eligible=true` (valid `http(s)://` URL, `simulated=false`, and `connected`/`degraded`). Simulated and unavailable previews render an explicit notice stage and warning banner instead.
  2. **Synthetic Data by Default**: Preview defaults to `data_mode="synthetic"` with `sensitive_data_guard_active=true`. Switching to `staging` or `production` is blocked server-side (`HTTP 403`) unless explicit authorization (`authorized_for_real_data=true`, `actor`, and `authorization_ticket`) is provided.
  3. **Sanitized Auth Context & Supported Actions Only**: Raw bearer tokens/API keys are rejected (`HTTP 400`); unsupported `refresh`/`restart` controls are disabled with explicit explanatory tooltips and return `HTTP 409` if invoked directly.


## 16. Intelligence Environment (`UI-14`)

`UI-14` delivers the connected **Intelligence Environment** workspace unifying Repository Explorer (`UI-15`), Capability Explorer (`UI-16`), Engineering Memory (`UI-17`), Discovery Workbench (`UI-18`), and Shared Provenance (`Section 8.5`), backed by authoritative FastAPI Control Plane routes at `/api/v1/ux/intelligence/*` (`apps/control-plane/app/intelligence_environment_routes.py`, `packages/foundry_ui/intelligence_environment.py`, `packages/common_models/intelligence_environment.py`) and Stitch-ready server-rendered HTML at `/api/v1/ux/intelligence/ui`, reusing all 8 L3-verified ENVIOR capabilities.

### Color Tokens & Truthful Intelligence States (Google Stitch Canvas)

| Surface / Semantic State | Token | Dark Value | Usage |
|---|---|---|---|
| **Canvas & Panels** | `--bg-canvas` / `--bg-surface` | `#0b0c0e` / `#14161a` | Intelligence shell backdrop, topbar, KPI cards, catalog panels, maturity evidence table |
| **Nested Rows & Tabs** | `--bg-elevated` / `--border-subtle` | `#22262e` / `#262a32` | Inactive tab buttons, catalog item rows, neutral badges |
| **Active Tab & Mode Pill** | `--accent` / `--accent-hover` | `#315c4b` / `#3d725d` | Active sub-environment tab (`aria-current="page"`), experience mode pill, skip-link |
| **Analyzed / L3+ Verified / Live** | `--emerald` | `#10b981` | `ANALYZED` repository badge, `L3–L5` evidence-backed capability badge, `LIVE` discovery research |
| **Discovered / L0–L2 / Simulated** | `--amber` | `#d97706` | `DISCOVERED` (not yet analyzed) repo, `L0–L2` capability, explicit `SIMULATED` discovery research |
| **Quarantined / Contradicted / Stale** | `--rose` | `#f43f5e` | `QUARANTINED` capability, `CONTRADICTED` or `STALE` engineering memory |
| **Verified Memory & Focus Ring** | `--sky` / `--focus-ring` | `#06b6d4` | `VERIFIED` engineering memory pill and `3px solid #06b6d4` (`outline-offset: 2px`) keyboard focus ring |

### Typography, Spacing & Layout Rhythm

- **Typography**: UI Sans `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif` (`20px` page title, `15px` catalog panel headers, `13px` row copy, `11px` uppercase KPI labels and badges); Monospace `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` (`12px`) for project IDs, pinned commit SHAs, maturity evidence counts, confidence scores, and required evidence gates.
- **Spacing & Radii**: Topbar `min-height: 58px` (`padding: 10px 24px`), tab bar (`padding: 12px 24px`, `gap: 8px`, `min-height: 44px` accessible tab targets), main container `max-width: 1280px` (`padding: 24px`, `gap: 18px`), KPI strip (`repeat(auto-fit, minmax(180px, 1fr))`, `gap: 12px`), 4-panel connected catalog grid (`repeat(auto-fit, minmax(300px, 1fr))`, `gap: 16px`, collapsing to 1 column at `<= 768px`), cards `padding: 18px` / `border-radius: 12px`, nested item rows `padding: 10px 12px` / `border-radius: 8px`, status pills `padding: 3px 10px` / `border-radius: 999px`.
- **Truthfulness & Provenance Guarantees**:
  1. **Analyzed vs Discovered Separation**: Repository cards and KPIs explicitly distinguish `ANALYZED` repositories from `DISCOVERED` ones.
  2. **Evidence-Backed Maturity (`L0`–`L5`)**: Documented maturity table lists required evidence per level (`score_alone_sufficient=false`); claiming `L3+` without `maturity_evidence` is rejected (`HTTP 400`).
  3. **Memory Uncertainty & Simulated Discovery Separation**: Memory items with contradictions automatically surface `CONTRADICTED` state; `SIMULATED` discovery research is explicitly labeled and filterable (`include_simulated=false`).
  4. **Project Context & Shared Provenance**: Preserves `active_project_id` and `experience_mode` across all tabs, attaches non-quarantined capabilities to Blueprint nodes with immutable provenance, and escapes all untrusted strings in HTML output.

## 17. Capability Explorer (`UI-16`)

`UI-16` delivers the **Capability Explorer** surface (`apps/dashboard/src/components/IntelligenceLibraryView.tsx` and Stitch-ready server-rendered route `/api/v1/ux/capability-explorer/ui`) backed by authoritative Control Plane routes at `/api/v1/ux/capability-explorer/*` (`apps/control-plane/app/capability_explorer_routes.py`, `packages/foundry_ui/capability_explorer.py`, `packages/common_models/capability_explorer.py`), reusing all 8 L3-verified ENVIOR capabilities, the P2-01 Capability Contract (`packages/common_models/capability_contract.py`), Phase 4 scorecard gates (`workers/intelligence/capability_catalog.py`), Phase 5 compatibility engine (`workers/intelligence/compatibility.py`), and UI-14 maturity definitions (`packages/foundry_ui/intelligence_environment.py`).

### Color Tokens & Truthful Capability States (Google Stitch Canvas)

| Surface / Semantic State | Token | Dark Value | Usage |
|---|---|---|---|
| **Explorer Canvas & Cards** | `--bg-canvas` / `--bg-surface` | `#0b0c0e` / `#14161a` | Explorer backdrop, topbar, KPI strip, capability cards, inspector drawer, comparison matrix, maturity legend |
| **Metadata Grids & Controls** | `--bg-elevated` / `--border-subtle` | `#22262e` / `#262a32` | Source commit / license / language / dependency metadata wells, inspector evidence tiles, inactive compare toggles |
| **Primary CTA & Active Compare** | `--accent` / `--accent-hover` | `#315c4b` / `#3d725d` | "Compare (N)" action, active card comparison selection, "Add to Blueprint" provenance submit |
| **L3–L5 Verified / Clean / Reuse Allowed** | `--emerald` | `#10b981` | `L3`/`L4`/`L5` maturity pill, `clean` security badge, `reuse_allowed` indicator |
| **L0–L2 Unverified / Policy Warning** | `--amber` | `#d97706` | `L0`–`L2` maturity pill, comparison policy warning banner, missing adapter warning |
| **Quarantined / Open Findings / Blocked** | `--rose` | `#f43f5e` | `quarantined` and `findings_open` security badges, hard-gate rejection states |
| **Project Context & Keyboard Focus** | `--sky` | `#06b6d4` | Active project context pill and `3px solid #06b6d4` (`outline-offset: 2px`) focus-visible outline |

### Typography, Spacing & Layout Rhythm

- **Typography**: UI Sans `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif` (`15px` card titles, `13px` summaries and search inputs, `12.5px` comparison tables, `11px` uppercase KPI/metadata labels and maturity pills); Monospace `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` (`12px`) for source commit SHAs, file paths, versions, evidence counts, prior project counts, and required evidence gates.
- **Spacing & Radii**: Topbar `min-height: 58px` (`padding: 10px 24px`), main container `max-width: 1280px` (`padding: 24px`, vertical `gap: 18px`), KPI strip (`repeat(auto-fit, minmax(180px, 1fr))`, `gap: 12px`), capability card grid (`repeat(auto-fit, minmax(310px, 1fr))`, `gap: 16px`), cards `padding: 18px` / `border-radius: 12px`, nested metadata wells `padding: 10px 12px` / `border-radius: 8px`, status pills `padding: 3px 10px` / `border-radius: 999px`.
- **Truthfulness & Provenance Guarantees**:
  1. **Evidence-Backed Maturity (`L0`–`L5`)**: Every capability exposes `maturity_evidence` with `score_alone_sufficient=false`, enumerating `required_evidence`, `satisfied_evidence`, and `missing_evidence` alongside the documented L0–L5 table.
  2. **Deterministic Compatibility & Missing Adapters**: Evaluates capabilities against `target_stack` (`language`, `database`, `auth`) via `workers.intelligence.compatibility.evaluate_compatibility`, surfacing explicit outcomes (`verified`, `adapter_required`, `unverified`, `incompatible`, `blocked`, `insufficient_evidence`) and missing adapters rather than a raw boolean.
  3. **Blueprint Attachment with Immutable Provenance**: Attaching a capability to a project's Blueprint records a `BlueprintCapabilityAttachment`, `ProvenanceRecord`, prior project usage entry, and `AuditEvent`, while rejecting quarantined, restricted-license, or critical-finding capabilities (`HTTP 400`).


## 16. Repository Explorer (`UI-15`)

`UI-15` delivers the **Repository Explorer** surface inside the Intelligence Environment (server-rendered Stitch-ready route `/api/v1/ux/repository-explorer/ui` backed by authoritative Control Plane routes at `/api/v1/ux/repository-explorer/*` in `apps/control-plane/app/repository_explorer_routes.py`, `packages/foundry_ui/repository_explorer.py`, and `packages/common_models/repository_explorer.py`), reusing all 8 L3-verified ENVIOR capabilities and persisted `RepositoryRecord`, `SoftwareDnaRecord`, and `CapabilityRecord` tables.

### Color Tokens & Analysis State Semantics (Google Stitch Canvas)

| Surface / State | Token | Dark / Light Value | Usage |
|---|---|---|---|
| **Explorer Canvas & Cards** | `--bg-canvas` / `--bg-surface` | `#0b0c0e` / `#14161a` (dark), `#f4f4f5` / `#ffffff` (light) | Repository Explorer backdrop, topbar, repository cards, contextual inspector panel |
| **KPI Tiles & Detail Rows** | `--bg-elevated` / `--border-subtle` | `#22262e` / `#262a32` (dark), `#e4e4e7` / `#e5e5e5` (light) | Summary counters, key-value metadata cells, snapshot/capability/finding rows |
| **Primary Filter & Inspect CTA** | `--accent` | `#315c4b` (Forest Slate) | Search filter submit button and card `Inspect` action link |
| **Analyzed Repository Badge** | `--emerald` | `#10b981` | `Analyzed` pill (`rgba(16, 185, 129, 0.16)` fill + `1px solid rgba(16, 185, 129, 0.35)`) for repos with immutable Software DNA snapshots |
| **Discovered (Not Analyzed) Badge & Warnings** | `--amber` | `#d97706` | `Discovered (Not Analyzed)` pill (`rgba(217, 119, 6, 0.16)` fill) visually distinguishing unanalyzed repos from analyzed ones; `WARNING` findings left border (`3px solid #d97706`) |
| **Analyzing / Info Findings** | `--sky` | `#06b6d4` | `Analyzing...` pill and `INFO` finding accent border |
| **Ingestion Failed / Critical Findings** | `--rose` | `#f43f5e` | `Ingestion Failed` pill and `CRITICAL` security/quarantine finding accent border (`3px solid #f43f5e`) |

### Typography, Spacing & Layout Rhythm

- **Typography**: UI Sans `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif` (`18px` explorer header, `15px` card/inspector headings, `12.5px–13px` metadata and findings); Monospace `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` (`12px`) for source hosts, pinned commit SHAs, snapshot IDs, analyzer versions, capability maturity levels (`L0`–`L5`), and file/route/model counts.
- **Spacing & Radii**: Outer canvas `padding: 24px`, centered shell `max-width: 1280px` (`gap: 16px`), two-column master-inspector grid (`minmax(0, 1.3fr) minmax(300px, 0.9fr)`, `gap: 16px`, collapsing to 1 column at `<= 960px`), cards & panels `padding: 18px` / `border-radius: 12px`, nested KPI/KV/list rows `padding: 8px 10px` to `10px 12px` / `border-radius: 8px`, status pills `padding: 2px 10px` / `border-radius: 999px`.
- **Truthfulness & Provenance Guarantees**:
  1. **Analyzed vs. Discovered Distinction**: Every repository card renders an explicit text + color state badge (`Analyzed`, `Discovered (Not Analyzed)`, `Analyzing...`, or `Ingestion Failed`) backed by real `SoftwareDnaRecord` existence.
  2. **Immutable Provenance & Re-Ingest**: Surfaces pinned SHA vs. floating ref status, full chronological snapshot history, license/compliance classification, extracted capabilities, and real re-ingestion (`POST /api/v1/ux/repository-explorer/repositories/{repo_id}/re-ingest`) plus repository/snapshot comparison (`GET /api/v1/ux/repository-explorer/compare`).
  3. **Untrusted Content Sanitization**: All repository names, URLs, commit refs, findings, and capability names are HTML-escaped before rendering.


## 17. Engineering Memory (`UI-17`)

`UI-17` delivers the **Engineering Memory** workspace inside the Intelligence Environment (Stitch-ready server-rendered route `/api/v1/ux/engineering-memory/ui` backed by authoritative FastAPI Control Plane routes at `/api/v1/ux/engineering-memory/*` in `apps/control-plane/app/engineering_memory_ui_routes.py`, `packages/foundry_ui/engineering_memory_ui.py`, and `packages/common_models/engineering_memory_ui.py`), reusing all 8 L3-verified ENVIOR capabilities plus the existing `EngineeringMemoryRecord` table and `packages/common_models/engineering_memory.py` schemas.

### Color Tokens & Epistemic Uncertainty Semantics (Google Stitch Canvas)

| Surface / State | Token | Dark / Light Value | Usage |
|---|---|---|---|
| **Memory Canvas & Cards** | `--bg-canvas` / `--bg-surface` | `#0b0c0e` / `#14161a` (dark), `#f4f4f5` / `#ffffff` (light) | Engineering Memory backdrop, topbar, KPI strip, memory cards, and contextual detail inspector |
| **Metadata Grid & Flag Chips** | `--bg-elevated` / `--border-subtle` | `#22262e` / `#262a32` (dark), `#e4e4e7` / `#e5e5e5` (light) | Key-value provenance grid (`Context`, `Source`, `Evidence`, `Outcome Impact`) and uncertainty flag chips |
| **Inspect Action CTA** | `--accent` / `--accent-hover` | `#315c4b` / `#3d725d` | Card `Inspect` link button |
| **Verified Memory Badge** | `--emerald` | `#10b981` | `Verified` pill (`rgba(16, 185, 129, 0.16)` fill + `1px solid rgba(16, 185, 129, 0.35)`) only when reviewed with linked evidence and not contradicted/stale |
| **Proposed (Unverified) & Focus Ring** | `--sky` | `#06b6d4` | `Proposed (Unverified)` pill and `2px solid #06b6d4` keyboard focus ring |
| **Stale / Expired & Epistemic Banner** | `--amber` | `#d97706` | Top epistemic caution banner (`rgba(217, 119, 6, 0.12)` fill) and `Stale / Needs Revalidation` callout (`3px solid #d97706` left border) |
| **Contradicted / Counterexample Callout** | `--rose` | `#f43f5e` | `Contradicted` badge and counterexample callout (`rgba(244, 63, 94, 0.14)` fill + `3px solid #f43f5e` left border) |
| **Archived Memory Badge** | `--text-muted` | `#6b7280` | `Archived` pill on `--bg-elevated` surface |

### Typography, Spacing & Layout Rhythm

- **Typography**: UI Sans `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif` (`18px` header, `15px` memory card titles, `13.5px` lesson statement, `12px–12.5px` caution notes and inspector lists, `11px` uppercase KPI labels and badges); Monospace `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` (`12px` for memory IDs, versions, confidence scores, source project/run IDs, evidence refs, and outcome telemetry; `20px` for KPI counters).
- **Spacing & Radii**: Outer canvas `padding: 24px`, centered shell `max-width: 1280px` (`gap: 16px`), KPI strip (`repeat(auto-fit, minmax(160px, 1fr))`, `gap: 12px`), two-column master-inspector grid (`minmax(0, 1.35fr) minmax(300px, 0.9fr)`, `gap: 16px`, collapsing to 1 column at `<= 960px`), cards & inspector `padding: 18px` / `border-radius: 12px`, nested KV grid `padding: 10px 12px` / `border-radius: 8px`, callouts `padding: 8px 10px` / `border-radius: 6px`, status pills `padding: 3px 10px` / `border-radius: 999px`.
- **Epistemic Truthfulness Guarantees**:
  1. **Never Unquestionable Truth**: Every card and inspector surfaces an explicit `caution_notice`, `uncertainty_flags`, and `known_limitations`, paired with a top-level epistemic notice banner.
  2. **Contradictions & Staleness Preserved**: Recording a counterexample (`POST /api/v1/ux/engineering-memory/entries/{memory_id}/contradictions`) preserves the memory as `CONTRADICTED` with visible counterexamples instead of deleting it; expired or un-revalidated entries automatically surface `STALE` with explicit `staleness_reason`.
  3. **Decision & Outcome Impact**: Tracks `applied_in_projects`, `changed_future_decision`, `rework_avoided_total`, and `cost_saved_usd_total` via `POST /api/v1/ux/engineering-memory/entries/{memory_id}/outcome-impact`, and HTML-escapes all untrusted fields before rendering.


## 18. Discovery Workbench (`UI-18`)

`UI-18` delivers the **Discovery Workbench** research and opportunity-validation workspace inside ENVIOR's Intelligence Environment (Stitch-ready dark-first HTML route `/api/v1/ux/discovery-workbench/ui` backed by authoritative FastAPI Control Plane routes at `/api/v1/ux/discovery-workbench/*` in `apps/control-plane/app/discovery_workbench_routes.py`, `packages/foundry_ui/discovery_workbench.py`, and `packages/common_models/discovery_workbench.py`), reusing all 8 L3-verified ENVIOR capabilities plus `packages/common_models/opportunity_validation.py`, `packages/common_models/intelligence_environment.py`, and `packages/common_models/project_brief_studio.py`.

### Color Tokens & Live vs. Simulated Semantics (Google Stitch Canvas)

| Surface / Semantic State | Token | Dark Value | Usage |
|---|---|---|---|
| **Workbench Canvas & Panels** | `--bg-canvas` / `--bg-surface` | `#0b0c0e` / `#14161a` | Workbench backdrop, topbar, KPI strip, opportunity list panel, and detail inspector |
| **Nested Cards & Metadata Grid** | `--bg-elevated` / `--border-subtle` | `#22262e` / `#262a32` | Opportunity selector cards, source/claim rows, key-value feasibility & confidence cells |
| **Active Tab & Selected Opportunity** | `--accent` / `--accent-hover` | `#315c4b` / `#3d725d` | Active `Discovery Workbench` nav pill (`aria-current="page"`) and selected opportunity outline |
| **Live Source / Corroborated Claim** | `--emerald` | `#10b981` | `LIVE` source/opportunity pill and `CORROBORATED` (2+ independent live domains) claim badge |
| **Simulated Research & Warning Banner** | `--amber` | `#d97706` | `SIMULATED` / `SIMULATED ONLY` pill and top-level warning banner (`rgba(217, 119, 6, 0.14)` fill + `1px solid #d97706`) separating simulated fixtures from live findings |
| **Contested / Contradicted Claim** | `--rose` | `#f43f5e` | `CONTESTED` and `CONTRADICTED` claim badges highlighting counter-evidence |
| **Single-Source Claim & Focus Ring** | `--sky` / `--focus-ring` | `#06b6d4` | `SINGLE SOURCE` claim badge and `3px solid #06b6d4` (`outline-offset: 2px`) keyboard focus outline |

### Typography, Spacing & Layout Rhythm

- **Typography**: UI Sans `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif` (`18px` workbench title, `16px` detail heading, `13px` problem statement and evidence copy, `11px` uppercase KPI/KV labels and status pills); Monospace `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` (`12px`) for opportunity IDs, source domains, freshness/credibility tiers, live corroboration counts, confidence scores, and linked Project Brief IDs (`22px` KPI counters).
- **Spacing & Radii**: Topbar `min-height: 58px` (`padding: 12px 24px`), sub-nav `padding: 10px 24px` (`gap: 8px`), main container `max-width: 1280px` (`padding: 24px`, `gap: 18px`), KPI strip (`repeat(auto-fit, minmax(170px, 1fr))`, `gap: 12px`), two-column master-inspector grid (`minmax(280px, 0.95fr) minmax(0, 1.45fr)`, `gap: 16px`, collapsing to 1 column at `<= 900px`), panels `padding: 18px` / `border-radius: 12px`, nested rows `padding: 10px 12px` / `border-radius: 8px`, status pills `padding: 2px 10px` / `border-radius: 999px`.
- **Truthfulness & Handoff Guarantees**:
  1. **Anti-Fabrication Guards**: Placeholder domains (`example.com`, `placeholder.local`, `fake.test`, `localhost`, etc.) and missing URLs are rejected (`HTTP 400`) for `LIVE` sources; market/technical feasibility assertions require recorded `source_id` references.
  2. **Explicit Live vs. Simulated Separation**: Simulated opportunities and sources are visibly tagged, counted separately in KPIs, filterable via `include_simulated=false`, and never produce live confidence scores.
  3. **Independent Corroboration & Contradictions**: Claims compute independent live domain counts, distinguish real-world validation from desk-only research, and surface contradicting evidence as `CONTESTED`/`CONTRADICTED`.
  4. **Real Project Brief Studio Handoff**: `POST /api/v1/ux/discovery-workbench/opportunities/{id}/handoff-brief` enforces readiness gates, creates a real brief in `ProjectBriefStudioEngine` (`UI-07`), syncs `DiscoverySummary` to `IntelligenceEnvironmentEngine` (`UI-14`), and HTML-escapes all untrusted strings in `/ui`.


## 19. Observatory — Execution & Agent Operations (`UI-19`)

`UI-19` delivers the **Observatory** operational control room for actual ENVIOR activity (Stitch-ready dark-first HTML route `/api/v1/ux/observatory/ui` backed by authoritative FastAPI Control Plane routes at `/api/v1/ux/observatory/*` in `apps/control-plane/app/observatory_routes.py`, `packages/foundry_ui/observatory.py`, and `packages/common_models/observatory.py`), directly reusing `AgentObservatoryService` (`packages/foundry_ui/agent_observatory.py`), secret redaction, RBAC authorization (`app/auth.py`), and all 8 L3-verified ENVIOR capabilities.

### Color Tokens & Operational Semantics (Google Stitch Canvas)

| Surface / Semantic State | Token | Dark Value | Usage |
|---|---|---|---|
| **Observatory Canvas & Cards** | `--bg-canvas` / `--bg-surface` | `#0b0c0e` / `#14161a` | Control-room backdrop, topbar, sub-view tabbar, KPI cards, workflow & routing panels |
| **Nested Rows & Graph Nodes** | `--bg-elevated` / `--border-subtle` / `--border-strong` | `#22262e` / `#262a32` / `#363c48` | Live activity rows, workflow DAG nodes, tabular task cells, intervention items |
| **Active Observatory Tab** | `--accent` / `--accent-hover` | `#315c4b` / `#3d725d` | Active sub-view tab (`Live Activity`, `Workflows`, `Agents`, `Model & Tool Routing`, `Intervention Queue`, `Execution Traces`) |
| **Running / Active Telemetry** | `--emerald` | `#10b981` | `running` / `active` task status pill and `real_workflow_telemetry · redacted` provenance badge |
| **Paused / Waiting / Retrying / Blocked** | `--amber` | `#d97706` | `paused`, `retrying`, `waiting`, `blocked`, and `pending` intervention pills |
| **Failed / Cancelled / Budget Alert** | `--rose` | `#f43f5e` | `failed`, `cancelled`, `rejected`, and `budget_alert` indicators |
| **Completed / Approved / Project Scope** | `--sky` | `#06b6d4` | `completed`, `approved`, and preserved `project: <project_id>` scope pill |

### Typography, Spacing & Layout Rhythm

- **Typography**: UI Sans `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif` (`14px` body, `15px` panel headings, `12.5px` tab & table copy, `11px` uppercase KPI labels and status pills); Monospace `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` (`12px` for correlation IDs, topological layers `L0..Ln`, model/tool attribution, token/USD telemetry, and retry counters; `22px` KPI counters).
- **Spacing & Radii**: Topbar `min-height: 58px` (`padding: 10px 24px`), sub-view tabbar (`padding: 12px 24px`, `gap: 8px`), main container `max-width: 1280px` (`padding: 24px`, vertical `gap: 18px`), 6-card KPI strip (`repeat(auto-fit, minmax(170px, 1fr))`, `gap: 12px`), split grid (`repeat(auto-fit, minmax(340px, 1fr))`, `gap: 16px`), cards `padding: 18px` / `border-radius: 12px`, nested rows & DAG nodes `padding: 10px 12px` / `border-radius: 8px`, status pills `padding: 2px 10px` / `border-radius: 999px`.
- **Truthfulness, Redaction & Control Guarantees**:
  1. **Zero Fabricated Activity**: Empty workspaces report `0` active workflows/tasks and `simulated_telemetry: false`.
  2. **Graph & Table Dual Workflow View**: Supports both topological dependency graph (`workflow_view=graph`, with `depends_on` and `retry_branch` edges) and tabular task view (`workflow_view=table`) with correlation IDs linking UI, API, worker, and traces.
  3. **Strict Control & Server-Enforced Interventions**: Pause/resume/cancel returns `HTTP 409` when unsupported by tasks; intervention approvals enforce backend RBAC (`require_permission`), record an immutable `audit_trail`, and redact secrets/API keys automatically while HTML-escaping all untrusted strings.



## 18. Agent/Task Detail & Intervention Queue (`UI-20`)

`UI-20` delivers the **Agent/Task Detail & Centralized Intervention Queue** surface inside Observatory (Stitch-ready server-rendered route `/api/v1/ux/agent-detail/ui` backed by authoritative FastAPI Control Plane routes at `/api/v1/ux/agent-detail/*` in `apps/control-plane/app/agent_task_detail_routes.py`, `packages/foundry_ui/agent_task_detail.py`, and `packages/common_models/agent_task_detail.py`), reusing all 8 L3-verified ENVIOR capabilities plus P6-06 `AgentObservatoryService` telemetry/redaction and `packages/common_models/rbac.py` authorization.

### Color Tokens & Operational Semantics (Google Stitch Canvas)

| Surface / State | Token | Dark / Light Value | Usage |
|---|---|---|---|
| **Workspace Canvas & Panels** | `--bg-canvas` / `--bg-surface` | `#0b0c0e` / `#14161a` (dark), `#f4f4f5` / `#ffffff` (light) | Page backdrop, sticky topbar, KPI strip, Agent/Task Detail panel, and Intervention Queue container |
| **Metadata Cells & Queue Cards** | `--bg-elevated` / `--border-subtle` | `#22262e` / `#262a32` (dark), `#e4e4e7` / `#e5e5e5` (light) | Key-value telemetry cells, execution selector pills, intervention cards, and observable trail rows |
| **Active Execution & Filter CTA** | `--accent` / `--accent-hover` | `#315c4b` / `#3d725d` | Selected execution pill and filter submit button |
| **Approved / Passed / Verified** | `--emerald` | `#10b981` | `approved`, `passed`, `completed`, `verified`, and `Server-Side RBAC Enforced` pills |
| **Pending / High Impact / Retrying** | `--amber` | `#d97706` | `pending`, `paused`, `retrying`, `deferred`, and `high` impact badges |
| **Critical / Rejected / Expired / Errors** | `--rose` | `#f43f5e` | `critical`, `rejected`, `expired`, `failed` badges and error callout (`3px solid #f43f5e` left border) |
| **Observable Trail & Telemetry Banner** | `--sky` | `#06b6d4` | `Real Workflow Telemetry` pill, trail event kind badges, and non-CoT observable evidence notice banner (`3px solid #06b6d4` left border) |

### Typography, Spacing & Layout Rhythm

- **Typography**: UI Sans `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif` (`18px` topbar heading, `16px` panel headers, `14px` body copy, `13px` uppercase subsection headers, `12.5px` metadata/rationale, `11px` uppercase KPI labels and badges); Monospace `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` (`12px` for agent IDs/versions, model names, durations, token/USD budgets, retry counters, workflow/dependency IDs, required permissions, and timestamps; `20px` for KPI counters).
- **Spacing & Radii**: Topbar `min-height: 58px` (`padding: 10px 24px`), centered shell `max-width: 1280px` (`padding: 24px`, vertical `gap: 18px`), KPI strip (`repeat(auto-fit, minmax(160px, 1fr))`, `gap: 12px`), two-column workspace grid (`minmax(0, 1.25fr) minmax(320px, 0.95fr)`, `gap: 16px`, collapsing to 1 column at `<= 960px`), panels & cards `padding: 18px` / `border-radius: 12px`, nested KV cells & list rows `padding: 8px 10px` to `10px 12px` / `border-radius: 8px`, callouts & notice banners `padding: 8px 10px` / `border-radius: 6px`, status pills `padding: 2px 10px` / `border-radius: 999px`.
- **Truthfulness, Privacy & Authorization Guarantees**:
  1. **Observable Action/Evidence Trail (No Private CoT)**: Sets `private_chain_of_thought_exposed=false` and renders only observable decisions, tool invocations, artifacts, validation checks, and interventions — with automatic secret redaction on inputs, notes, and evidence.
  2. **Centralized Intervention Queue (All 8 Categories)**: Supports `architecture_approval`, `destructive_or_external_action`, `credential_or_integration_setup`, `budget_threshold_override`, `risk_waiver`, `deployment_approval`, `sensitive_data_access`, and `requirement_ambiguity` with explicit impact, reason, evidence, options, consequences, requester, automatic expiry enforcement, and immutable audit trail.
  3. **Strict Server-Side RBAC**: Resolving an intervention verifies the caller's `Role` against `item.required_permission` via `has_permission(...)`; unauthorized attempts are rejected with `HTTP 403` and logged as `unauthorized_attempt` in the item's audit trail. All untrusted fields are HTML-escaped before rendering.

## 19. Model, Tool & Cost Inspection (`UI-21`)

`UI-21` delivers the **Model, Tool & Cost Inspection** surface inside Observatory (Stitch-ready server-rendered route `/api/v1/ux/model-tool-cost/ui` backed by authoritative FastAPI Control Plane routes at `/api/v1/ux/model-tool-cost/*` in `apps/control-plane/app/model_tool_cost_routes.py`, `packages/foundry_ui/model_tool_cost.py`, and `packages/common_models/model_tool_cost.py`), reusing all 8 L3-verified ENVIOR capabilities plus `workers/intelligence/model_registry.py`, `workers/intelligence/model_routing.py`, `workers/intelligence/cost_performance_telemetry.py`, `packages/foundry_ui/agent_observatory.py`, and `packages/common_models/rbac.py`.

### Color Tokens & Operational Semantics (Google Stitch Canvas)

| Surface / Semantic State | Token | Dark Value | Usage |
|---|---|---|---|
| **Inspection Canvas & Panels** | `--bg-canvas` / `--bg-surface` | `#0b0c0e` / `#14161a` | Page backdrop, sticky topbar, 8-card KPI strip, model/tool tables, and governance cards |
| **Nested Rows & Neutral Pills** | `--bg-elevated` / `--border-subtle` / `--border-strong` | `#22262e` / `#262a32` / `#363c48` | Fallback rows, budget alert cards, credential status pills, and caller role badge |
| **Primary Brand Accent** | `--accent` / `--accent-hover` | `#315c4b` / `#3d725d` | Primary interactive highlights and policy-compliant active controls |
| **Allowed / Healthy / Redaction Active** | `--emerald` | `#10b981` | `Redaction Active · 0 Secrets Exposed` badge, `allowed · available` models, `info` budgets, zero-failure telemetry |
| **Fallback / Warning Threshold** | `--amber` | `#d97706` | `fallback` event pills and `warning` budget threshold alerts (`>= 80%`) |
| **Restricted / Failure / Budget Exceeded** | `--rose` | `#f43f5e` | `restricted / unavailable` models, failure telemetry pills, and `critical` budget overrun alerts (`>= 100%`) |
| **Local Locality / Scope / L3 Capabilities** | `--sky` | `#06b6d4` | `local` model badges, active project scope pill, `Real Telemetry · fabricated=false` badge, and L3 capability tags |

### Typography, Spacing & Layout Rhythm

- **Typography**: UI Sans `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif` (`15px` topbar brand & panel headings, `14px` base copy, `12.5px` tables & muted descriptions, `11px` uppercase KPI labels, table headers, and status pills); Monospace `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` (`12px` for provider/model IDs, context limits, USD/1K pricing, latency avg/p95, token totals, cache hit rates, and credential status; `20px` for KPI counters).
- **Spacing & Radii**: Sticky topbar `min-height: 58px` (`padding: 10px 24px`), centered container `max-width: 1280px` (`padding: 24px`, vertical `gap: 18px`), 8-card KPI grid (`repeat(auto-fit, minmax(160px, 1fr))`, `gap: 12px`), split governance/alert grids (`repeat(auto-fit, minmax(340px, 1fr))`, `gap: 16px`), cards `padding: 18px` / `border-radius: 12px`, nested alert/fallback rows `padding: 10px 12px` / `border-radius: 8px`, pills `padding: 2px 10px` / `border-radius: 999px`.
- **Policy, Redaction & Truthfulness Guarantees**:
  1. **Zero Secret Exposure**: API keys and credentials are never returned; provider credentials report only `configured (redacted)` or `not_configured`, and all invocation summaries/errors/fallback reasons pass through dual secret redaction (`redact_secrets` + `redact_sensitive_text`).
  2. **Strict Model Policy & Server-Side RBAC**: Model selection (`PUT /api/v1/ux/model-tool-cost/selection`) enforces both `has_permission(...)` (`HTTP 403` for unauthorized roles) and `validate_remote_model(...)` (`HTTP 422` for disallowed remote models outside `gemini-neon-low`, `gemini-hydrogen-low`, or registered local Ollama models).
  3. **Measured-Only Telemetry**: Sets `fabricated_telemetry=false` and renders explicit `Not measured yet` states when zero invocations are recorded; HTML-escapes every dynamic field.



## 20. Cross-Workflow E2E, Accessibility, Responsive, Visual & Performance Hardening (`UI-23`)

`UI-23` delivers the **Hardening Control Center** (Stitch-ready WCAG 2.2 AA route `/api/v1/ux/hardening/ui` backed by authoritative FastAPI Control Plane endpoints at `/api/v1/ux/hardening/*` in `apps/control-plane/app/ui_hardening_routes.py`, `packages/foundry_ui/ui_hardening.py`, and `packages/common_models/ui_hardening.py`), reusing `audit_html_surface` and `evaluate_contrast_pairs` (`packages/foundry_ui/ux_accessibility_benchmark.py`), canonical UI-03 design tokens (`packages/foundry_ui/ux_design_tokens.py`), RBAC (`apps/control-plane/app/auth.py`), and all 8 L3-verified ENVIOR capabilities.

### Color Tokens & Hardening Status Semantics (Google Stitch Canvas)

| Surface / State | Token | Dark Value | Usage |
|---|---|---|---|
| **Hardening Canvas & Cards** | `--bg-canvas` / `--bg-surface` | `#0b0c0e` / `#14161a` | Control-center backdrop, KPI cards, E2E workflow matrix, surface audit table, and L3 capability provenance panel |
| **Topbar & Elevated Badges** | `--bg-sidebar` / `--bg-elevated` | `#101215` / `#22262e` | Sticky banner header, section nav links, status pills, and capability chips |
| **Borders & Focus Ring** | `--border-subtle` / `--border-strong` / `--sky` | `#262a32` / `#363c48` / `#06b6d4` | Hairline card/table dividers, pill borders, and `2px solid #06b6d4` `:focus-visible` keyboard focus outline |
| **Primary Nav Hover & Skip Link** | `--accent` / `--accent-hover` | `#315c4b` / `#3d725d` | Keyboard skip-to-main-content link and active navigation hover state |
| **Pass / Release Ready** | `--emerald` | `#10b981` | `✓ PASS` status pills and release-ready callout (`3px solid #10b981` left border) |
| **Warn / Degraded Budget** | `--amber` | `#d97706` | `⚠ WARN` status pills for partial token alignment |
| **Fail / Blocked / Gate Blocker** | `--rose` | `#f43f5e` | `✗ FAIL` / `⊘ BLOCKED` pills and Section 17.3 gate blocker callout (`3px solid #f43f5e` left border) |

### Typography, Spacing, Responsive Breakpoints & Hardening Guarantees

- **Typography**: UI Sans `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif` (`18px` header title, `15px` section headings, `14px` body, `12.5px` table & nav links, `11px` uppercase KPI labels, table headers, and status pills); Monospace `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` (`20px` KPI counters; `12px` workflow IDs `WF-01..WF-15`, route paths, render latencies, payload byte budgets, and L3 capability slugs).
- **Spacing & Radii**: Header `min-height: 58px` (`padding: 12px 24px`), centered main shell `max-width: 1280px` (`padding: 24px`, vertical `gap: 18px`), KPI strip (`repeat(auto-fit, minmax(170px, 1fr))`, `gap: 12px`), cards `padding: 18px` / `border-radius: 12px`, nav buttons & capability chips `border-radius: 8px`, status pills `padding: 2px 10px` / `border-radius: 999px`.
- **Responsive Breakpoints (Section 11.4)**: Tested across **Wide Desktop (`1440x900`)**, **Standard Laptop (`1280x800`)**, **Tablet (`768x1024`)**, and **Mobile (`390x844`)** with fluid `auto-fit` grids, horizontal-scroll-safe `.table-wrap` containers, and `@media (max-width: 768px)` / `@media (max-width: 480px)` collapses.
- **Truthfulness & WCAG 2.2 AA Guarantees**:
  1. **No False Completion (Section 17.3)**: All 15 mandatory E2E workflows initialize as `not_run`; `not_run` is never counted as `pass`, and the release gate fails closed until every required workflow and surface audit passes.
  2. **WCAG 2.2 AA & Reduced Motion (Section 15)**: Semantic landmarks (`<header>`, `<nav>`, `<main>`), skip-link, `:focus-visible`, `@media (prefers-reduced-motion: reduce)`, `aria-live="polite"` gate announcements, icon+text status pills (never color alone), and HTML-escaped dynamic evidence.
  3. **Measurable Performance Budgets (Section 17.4)**: Enforces configurable render latency (`<= 250 ms`) and HTML payload size (`<= 180 KB`) budgets on every audited ENVIOR route.


## 22. Evolution — Engineering Control Plane (`UI-22`)

`UI-22` delivers ENVIOR's controlled self-improvement interface — **Evolution: Engineering Control Plane** (Stitch-ready dark/light server-rendered route `/api/v1/ux/evolution/ui` backed by authoritative FastAPI Control Plane routes at `/api/v1/ux/evolution/*` in `apps/control-plane/app/evolution_control_plane_routes.py`, `packages/foundry_ui/evolution_control_plane.py`, and `packages/common_models/evolution_control_plane.py`), reusing P8-01..P8-04 self-improvement registries, P7-01 `EngineeringTaskBenchmarkRegistry`, server-side RBAC (`packages/common_models/rbac.py`), and all 8 L3-verified ENVIOR capabilities.

### Color Tokens & Operational Semantics (Google Stitch Canvas)

| Surface / State | Token | Dark / Light Value | Usage |
|---|---|---|---|
| **Control Plane Canvas & Panels** | `--bg-canvas` / `--bg-surface` | `#0b0c0e` / `#14161a` (dark), `#f4f4f5` / `#ffffff` (light) | Page canvas, topbar, sub-view tabbar, KPI cards, and section panels (`10.1`–`10.4`) |
| **Domain & Proposal Cards** | `--bg-elevated` / `--border-subtle` / `--border-strong` | `#22262e` / `#262a32` / `#363c48` (dark), `#e4e4e7` / `#e5e5e5` / `#d4d4d8` (light) | 11 monitored domain cards, lifecycle stage chips, proposal cards, and rollback boxes |
| **Active Control Plane Tab** | `--accent` / `--accent-hover` | `#315c4b` / `#3d725d` | Active tab (`Monitored Domains`, `Improvement Loop`, `Evaluation Dashboard`, `Safe Self-Modification`) |
| **Healthy / Approved / Released / Enforced** | `--emerald` | `#10b981` | `Healthy` domain badge, `approve`/`release`/`monitor` stage pills, and `Safe Self-Modification Enforced` header pill |
| **Degraded / Proposed / Pending** | `--amber` | `#d97706` | `Degraded` domain badge and `observe`/`diagnose`/`propose` stage pills |
| **Critical / Rolled Back / Failed Evidence** | `--rose` | `#f43f5e` | `Critical` domain badge and `rolled_back`/`failed_evidence`/`rejected` stage pills |
| **Experiment / Evaluate / Separation Notice** | `--sky` / `--focus-ring` | `#06b6d4` | `experiment`/`evaluate` stage pills, model-vs-product separation notice (`3px solid #06b6d4` left border), and `:focus-visible` ring |
| **Not Instrumented (Zero Fabrication)** | `--text-secondary` / `--border-strong` | `#a1a8b3` / `#363c48` | Explicit `Not instrumented` badge for domains without real telemetry |

### Typography, Spacing & Layout Rhythm

- **Typography**: UI Sans `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif` (`16px` topbar brand & panel headings, `14px` card headings & body, `13px` descriptions, `12.5px` tabs/tables/banners, `11px` uppercase KPI labels, table headers, and pills); Monospace `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` (`22px` KPI counters; `12px` proposal IDs/versions, branch names, dataset versions, pass-rate deltas, cost/latency metrics, and L3 capability slugs).
- **Spacing & Radii**: Topbar `min-height: 58px` (`padding: 10px 24px`), tabbar (`padding: 10px 24px`, `gap: 8px`), centered container `max-width: 1280px` (`padding: 24px`, vertical `gap: 18px`), 5-card KPI strip (`repeat(auto-fit, minmax(175px, 1fr))`, `gap: 12px`), domain grid (`repeat(auto-fit, minmax(260px, 1fr))`, `gap: 12px`), evaluation split grid (`repeat(auto-fit, minmax(360px, 1fr))`, `gap: 16px`), panels `padding: 18px` / `border-radius: 12px`, nested domain & proposal cards `padding: 14px` / `border-radius: 10px`, callouts `border-radius: 6px`, status pills `padding: 2px 10px` / `border-radius: 999px`.
- **Safe Self-Modification & Truthfulness Guarantees (Spec §10.1–10.4)**:
  1. **Zero Fabricated Telemetry**: All 11 monitored domains default to `Not instrumented` (`score=null`, `sample_count=0`) until real telemetry with provenance is recorded.
  2. **Immutable Approval Policy & Isolated Experiments**: Proposals targeting protected branches (`main`, `master`, `prod`, `release/*`), protected auth/policy files, production config/data, or attempting to disable safety checks are blocked server-side (`HTTP 403`) and counted in `blocked_policy_mutation_attempts`.
  3. **Verification, Human Approval, Rollback & Evidence-Gated Learning**: Promotion requires isolated execution + passing tests + independent verification + server-side RBAC (`env:deploy`) + rollback plan; failed experiments become immutable `FailedExperimentEvidence` records; learning claims are rejected (`HTTP 409`) unless a recorded evaluation proves a positive pass-rate delta.
  4. **Strict Evaluation Separation**: Model benchmarks (`model_benchmark`) and engineering product-quality runs (`engineering_product_quality`) are stored and rendered in separate tables with an explicit truthfulness banner.



## 23. Migration Completion, Legacy Route Disposition & Release Sign-Off (`UI-24`)

`UI-24` delivers the **Migration Completion, Legacy Route Disposition & Release Sign-Off** control surface (Stitch-ready WCAG 2.2 AA dark-first route `/api/v1/ux/migration-completion/ui` backed by authoritative FastAPI Control Plane endpoints at `/api/v1/ux/migration-completion/*` in `apps/control-plane/app/migration_completion_routes.py`, `packages/foundry_ui/migration_completion.py`, and `packages/common_models/migration_completion.py`), reusing `UXInformationArchitectureRegistry` (`packages/foundry_ui/ux_information_architecture.py`), server-side RBAC (`packages/common_models/rbac.py`, `apps/control-plane/app/auth.py`), and all 8 L3-verified ENVIOR capabilities.

### Color Tokens & Migration Gate Semantics (Google Stitch Canvas)

| Surface / State | Token | Dark Value | Usage |
|---|---|---|---|
| **Migration Canvas & Cards** | `--bg-canvas` / `--bg-surface` | `#0b0c0e` / `#14161a` | Page backdrop, KPI cards, Legacy Route Disposition table, DoD checklist, Capability Matrix, L3 provenance grid |
| **Header & Elevated Controls** | `--bg-sidebar` / `--bg-elevated` | `#101215` / `#22262e` | Sticky topbar, section nav pills, gate callout surface, and L3 capability chips |
| **Borders & Keyboard Focus Ring** | `--border-subtle` / `--border-strong` / `--sky` | `#262a32` / `#363c48` / `#06b6d4` | Hairline table/card dividers, disposition pills, and `2px solid #06b6d4` `:focus-visible` outline |
| **Primary Hover & Skip Link** | `--accent` / `--accent-hover` | `#315c4b` / `#3d725d` | Skip-to-main-content link and active section navigation hover state |
| **Parity Passed / Eligible / Functional** | `--emerald` | `#10b981` | `✓ PASSED` parity/DoD pills, `✓ FUNCTIONAL` matrix pills, and eligible sign-off callout (`4px solid #10b981` left border) |
| **Not Run / Partial / Simulated** | `--amber` | `#d97706` | `⚠ NOT_RUN` parity/DoD pills and `⚠ PARTIAL` capability matrix badges |
| **Failed / Blocked Sign-Off Gate** | `--rose` | `#f43f5e` | `✗ FAILED` pills and fail-closed sign-off blocker callout (`4px solid #f43f5e` left border) |

### Typography, Spacing & Layout Rhythm

- **Typography**: UI Sans `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif` (`16px` topbar brand, `15px` section headings, `14px` body copy, `12.5px` table & nav copy, `11px` uppercase KPI labels, table headers, and status pills); Monospace `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` (`22px` KPI counters; `12px` legacy/canonical routes, Unleash feature flag keys `envior.ui.route.<route_id>.canonical`, DoD IDs `DOD-01..DOD-15`, evidence refs, and L3 capability slugs).
- **Spacing & Radii**: Sticky topbar `min-height: 58px` (`padding: 12px 24px`), section nav (`padding: 10px 24px`, `gap: 8px`), centered container `max-width: 1280px` (`padding: 24px`, vertical `gap: 18px`), 4-card KPI grid (`repeat(auto-fit, minmax(175px, 1fr))`, `gap: 12px`), L3 provenance grid (`repeat(auto-fit, minmax(260px, 1fr))`, `gap: 10px`), cards `padding: 18px` / `border-radius: 12px`, gate callout `padding: 14px 16px` / `border-radius: 10px`, capability chips & nav buttons `border-radius: 8px`, status pills `padding: 2px 10px` / `border-radius: 999px`.
- **Fail-Closed Parity, Reversibility & WCAG 2.2 AA Guarantees**:
  1. **Zero Premature Retirement (Spec §18)**: All 23 legacy routes initialize with `parity_status=not_run`; transitioning to `feature_flagged_retirement` or `retired` is blocked (`HTTP 409`) until `parity_status=passed` with non-empty `parity_evidence_ref`.
  2. **Reversible Cutover & Deep-Link Compatibility**: Every route carries a per-route Unleash feature flag (`envior.ui.route.<route_id>.canonical`), deep-link resolution preserves query parameters, and submitting `rolled_back` restores retired/flagged routes to `active_legacy`/`redirect_with_compat`.
  3. **Server-Enforced RBAC & WCAG 2.2 AA**: Route retirement and final release sign-off require `platform:administer` (`HTTP 403` otherwise); UI provides semantic landmarks, skip-link, `aria-live="polite"`, `@media (prefers-reduced-motion: reduce)`, responsive `@media (max-width: 768px)`, icon+text pills, and HTML-escaped dynamic fields.



## 24. Intelligence Observatory UI Integration (`PR IA-22`)

`PR IA-22` integrates ENVIOR's intelligence operations into the existing Stitch-ready WCAG 2.2 AA dark-first UI at `/api/v1/ux/intelligence-observatory/ui`, backed by authoritative FastAPI Control Plane endpoints at `/api/v1/ux/intelligence-observatory/*` (`apps/control-plane/app/intelligence_observatory_routes.py`, `packages/foundry_ui/intelligence_observatory.py`, `packages/common_models/intelligence_observatory.py`) and reusing all 8 L3-verified ENVIOR capabilities.

### Required Views (12 Integrated Operations Surfaces)

1. **Model Registry** (`model_registry`) — `qwen_model_registry`
2. **Model Performance** (`model_performance`) — `local_model_benchmark`
3. **Agent Registry** (`agent_registry`) — `agent_contracts`
4. **Agent Activity** (`agent_activity`) — `agent_observatory`
5. **Subagent Execution** (`subagent_execution`) — `subagent_delegation`
6. **Workflow Timeline** (`workflow_timeline`) — `workflow_durability` + `agent_observatory`
7. **Hardware Monitor** (`hardware_monitor`) — `hardware_scheduler`
8. **Model Routing** (`model_routing`) — `adaptive_router`
9. **Memory Explorer** (`memory_explorer`) — `engineering_memory`
10. **Evaluation Center** (`evaluation_center`) — `agent_evaluation`
11. **Approval Queue** (`approval_queue`) — `autonomy_approval` + `agent_observatory`
12. **Runtime Health** (`runtime_health`) — `intelligence_environment` + `hardware_scheduler`

### Color Tokens & Data Truthfulness States (Google Stitch Canvas)

| Surface / State | Token | Dark Value | Usage |
|---|---|---|---|
| **Canvas & Cards** | `--bg-canvas` / `--bg-surface` | `#0b0c0e` / `#14161a` | Page backdrop, KPI summary cards, active view panel, task/model assignment table, L3 capability provenance strip |
| **Header & Elevated Controls** | `--bg-sidebar` / `--bg-elevated` | `#101215` / `#22262e` | Sticky ENVIOR navigation header, callout banners, operator control buttons (`Pause`, `Cancel`), L3 capability chips |
| **Borders & Focus Ring** | `--border-subtle` / `--border-strong` / `--sky` | `#262a32` / `#363c48` / `#06b6d4` | Table/card hairlines, `LOADING` badge/callout, and `2px solid #06b6d4` `:focus-visible` ring |
| **Active Tab & Skip Link** | `--accent` / `--accent-hover` | `#315c4b` / `#3d725d` | Active Observatory view tab and skip-to-main-content link |
| **Verified Live Telemetry** | `--emerald` | `#10b981` | `✓ VERIFIED` state pill when live backend records are fresh |
| **Stale Telemetry** | `--amber` | `#d97706` | `⚠ STALE` state pill and stale warning callout (`4px solid #d97706`) |
| **Backend Error / Cancel Action** | `--rose` | `#f43f5e` | `✗ ERROR` state pill, error alert callout (`4px solid #f43f5e`), and destructive `Cancel` control button |

### Typography, Spacing & Layout Rhythm

- **Typography**: UI Sans `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif` (`16px` topbar brand, `14px` body, `13px` nav links, `12.5px` tabs & tables, `11px` uppercase KPI labels, table headers, and state pills); Monospace `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` (`22px` KPI counters; `12px` task IDs, model IDs, source service slugs, and L3 capability chips).
- **Spacing & Radii**: Topbar `min-height: 58px` (`padding: 12px 24px`), centered container `max-width: 1280px` (`padding: 24px`, `gap: 18px`), 5-card KPI strip (`repeat(auto-fit, minmax(175px, 1fr))`, `gap: 12px`), wrapping 12-view tabbar (`gap: 8px`), cards `padding: 18px` / `border-radius: 12px`, callouts `padding: 14px 16px` / `border-radius: 8px`, state pills `padding: 2px 8px` / `border-radius: 999px`.
- **Truthfulness & Operator Control Guarantees**:
  1. **Zero Mock Telemetry**: Every view reports explicit `loading`, `empty`, `error`, `stale`, or `verified` state with `mock_telemetry_present: false`.
  2. **Task & Model Inspection + Controls**: Operators inspect task-to-agent-and-model bindings and pause/cancel eligible work via `POST /api/v1/ux/intelligence-observatory/tasks/{task_id}/control`.
  3. **Approval Controls**: Pending approvals can be approved or rejected via `POST /api/v1/ux/intelligence-observatory/approvals/{approval_id}/decide` with server-enforced RBAC.


## Stabilization Gate — Phase 1 Evidence Governance (PR 1.1)

- **Route / Nav Entry**: `stabilization-center` (`Stabilization Gate` under `Build & Verify` in `apps/dashboard/src/App.tsx`).
- **Component**: `apps/dashboard/src/components/StabilizationCenterView.tsx` consuming `GET /api/v1/stabilization/snapshot`.
- **Layout & Tokens**: Uses ENVIOR surface tokens (`--surface`, `--border`), 4-card KPI grid (`Phase 1 Exit Gate`, `Silent-Skip Violations`, `Open Critical Defects`, `Schema Violations`), explicit blocker banner when `exit_gate.ready === false`, and dual responsive panels for CI Check Suites and Repository Truth Inventory.


## PR 1.3 — Reusable Platform Architecture (`PlatformArchitectureView`)

- **Route / Nav**: `platform-architecture` (`Platform Architecture`, Observatory & Evolution group in `apps/dashboard/src/App.tsx`).
- **Live API**: Backed by `/api/v1/platform-architecture/snapshot` and `/api/v1/platform-architecture/organizations` (mounted in `apps/control-plane/app/main.py`).
- **Tokens & Layout**: Uses ENVIOR canonical `--bg-surface`, `--border-subtle`, `--text-secondary`, `--text-muted`, `.panel` (`16px` padding), `.pill`, and `.btn-primary` / `.btn-secondary` controls.
- **Capabilities Surfaced**: Zero-fork organization provisioning, global user/membership counters, versioned organization configuration status, and registered module dependency/permission cards.


## MovingOn Integration & Donation Lifecycle (`movingon-lifecycle`, PR 1.4)
- **Route / Nav**: Workspace -> `MovingOn Lifecycle` (`apps/dashboard/src/components/MovingOnLifecycleView.tsx`)
- **API Endpoints**: `/api/v1/harborlight/movingon/health`, `/gateway/credentials`, `/outbox/events`, `/inbox/events`, `/donations`, `/pickups`, `/inspections`, `/inventory`
- **Layout**: Header with org-scoped filter and signed test event CTA, 6-card KPI health grid (`170px` min-width), Donation Intake & Lifecycle list, and Converted Inventory Lineage panel.


## Resource Distribution & Nonprofit Network (`#/resource-network`, PR 1.5 — Phase 5)

The Resource Network workspace (`apps/dashboard/src/components/ResourceNetworkView.tsx`, backed by `/api/v1/resource-network/*`) provides Harborlight Phase 5 resource distribution and cross-organization nonprofit operations inside the ENVIOR dashboard:

- **Tokens**: Uses canonical CSS variables (`--surface-elevated`, `--border-subtle`, `--text-primary`, `--text-secondary`, `--accent-primary`) with semantic approval green (`#16a34a` / `#22c55e`) and error red (`#ef4444`).
- **Layout**:
  1. **Header & Refresh**: Title, Phase 5 subtitle, and live Refresh button.
  2. **Four-Card Impact & Valuation KPI Strip**: Available/Distributed inventory (lots + tracked assets), Estimated Market Value vs Recorded Contribution Value (explicitly separated from actual financial transactions), Partner Orgs Supported & Households Served, and Delivery Efficiency %.
  3. **Four Operational Tabs**: `Inventory & Assets` (PR 26), `Resource Matching` (PR 27, with explainable recommendations and explicit human-approval action), `Partner Network` (PR 28, active agreements and cross-org transfers), and `Logistics & Delivery` (PR 29, driver assignments, windows, and PoD).


## Phase 6 — Intelligence & Operational Command Center (`PR 1.6`)

- **View:** `IntelligenceCommandCenterView` (`apps/dashboard/src/components/IntelligenceCommandCenterView.tsx`), mounted under `Build & Verify -> Intelligence & UX` (`08c`).
- **Role-Aware Workspaces (PR 32):** Accessible `role="tablist"` switcher for `admin`, `operations_staff`, `volunteer`, and `external_partner`, filtering actionable queues, overdue indicators, and pending AI approvals by role.
- **AI Intelligence Workbench (PR 31):** Live interactive controls for Donation Classification and Staff Policy Q&A backed by `/api/v1/intelligence-ux/*`, displaying model provenance, confidence, and mandatory Human-in-the-Loop approval actions (`Approve` / `Reject`).
- **Accessibility & Browser Compatibility (PR 34):** WCAG 2.1 AA semantics (`aria-label`, `role="tablist"`, `aria-selected`, `aria-live="polite"`, `role="alert"`), visible `focus-visible:ring-2` keyboard focus rings, responsive 1/2/4-column grids, and explicit form labels.


### PR 1.8 — Repository Truth Engine (`RepoTruthView`)
- **Route / Section:** `repo-truth` under **Build & Verify** (`08c Repository Truth`)
- **Component:** `apps/dashboard/src/components/RepoTruthView.tsx`
- **API Backing:** `/api/v1/repo-truth/report`, `/api/v1/repo-truth/snapshot`, `/api/v1/repo-truth/audit-feature`, `/api/v1/repo-truth/evidence`, `/api/v1/repo-truth/verify-claim`
- **Layout:** 5-column KPI strip (Branch/HEAD, Working Tree status, Python/Tests, Migrations/CI, Dashboard Views) + 2-column split panel (interactive Feature Truth Auditor + Recent Authoritative Commits feed).

## PR 1.9 — Preserve Before Replacing (`preserve-before-replacing`)

- **Route / Section**: `#/preserve-before-replacing` (`apps/dashboard/src/components/PreserveBeforeReplacingView.tsx`), wired into `apps/dashboard/src/App.tsx` under Workspace nav (`15 Preserve Before Replacing`).
- **Backend Endpoints**: `/api/v1/preservation/summary`, `/api/v1/preservation/evaluate`, `/api/v1/preservation/evaluations`, `/api/v1/preservation/compatibility-layers`, `/api/v1/preservation/compatibility-layers/{layer_id}/retire`.
- **Layout & Tokens**: Uses ENVIOR surface tokens (`--surface` / `#1b1917`, `--border` / `#2e2925`, accent `#b07d56`) with a 4-card KPI grid (Pass Rate, Total Evaluations, Active Compat Layers, Blocked Rewrite Risks), interactive Refactor / Migration Proposal Evaluator form, Compatibility Layers & Migrations list with verified retirement, and Recent Preservation Evaluations audit list.


## Production Certification Center (`production-certification`, PR 1.7)

The Production Certification Center (`apps/dashboard/src/components/ProductionCertificationView.tsx`, backed by `/api/v1/production-certification/*`) surfaces Phase 7 production readiness gates (PR 35–PR 39) with accountable human sign-off governance:

- **Status Tokens**: `AUTHORIZED` (`emerald-100` / `emerald-800`), `READY_FOR_SIGNOFF` (`amber-100` / `amber-800`), `PENDING` (`neutral-100` / `neutral-800`).
- **Layout**: Header bar with live authorization status pill + 5-column gate summary strip (PR 35 Integration, PR 36 Scale, PR 37 Security, PR 38 Recovery, PR 39 Sign-Off) + 2-column action cards for Integration/Scale runs + 2-column Security Remediation & Deployment Verification panels + 5-role Accountable Human Sign-Off matrix.


## PR 1.10 — Security Correctness Gate (`SecurityCorrectnessView`)
- **Route / Nav ID:** `security-correctness` (`15b` under *Observatory & Evolution*)
- **Component:** `apps/dashboard/src/components/SecurityCorrectnessView.tsx`
- **API Backing:** `/api/v1/security-correctness/*` (`summary`, `invariants/verify`, `grants`, `tenant-access/evaluate`, `secrets/register`, `logs/scrub`, `audit`)
- **UI Patterns:** KPI posture cards, non-weakening invariant status pills (RLS, Auth, MFA, CSRF, RBAC), interactive log/bearer-token scrubber, cross-organization isolation probe, and redacted audit trail list.


## Evidence Over Optimism View (`EvidenceOverOptimismView.tsx`, PR 1.11)

Mounted in `apps/dashboard/src/App.tsx` under `Build & Verify` (`evidence-over-optimism`, backed by `/api/v1/evidence-over-optimism/*`):
- **KPI Strip**: 4-column summary cards for Total Evidence Records, Verified / Ready (`emerald-400`), Optimism Downgrades (`amber-400`), and Open Unverified Gaps (`rose-400`).
- **Two-Column Governance Workspace**: Left panel lists the 5 canonical anti-optimism rules (`unit_test_vs_e2e`, `configured_vs_delivered`, `backup_script_vs_restore`, `export_vs_immutable_replication`, `ui_control_vs_action`) with required proof and max unverified status; right panel provides an interactive claim evaluation & evidence recording form.
- **Evidence Ledger**: Full-width list showing claimed vs effective status badges, exact `what_was_tested`, `where_it_ran`, missing required proofs, and explicit `unverified_gaps`.

## Modular Monolith First Governance View (PR 1.12)

The Modular Monolith First Governance view (`#/modular-monolith`, `apps/dashboard/src/components/ModularMonolithView.tsx`, backed by `/api/v1/modular-monolith/*`) surfaces internal module boundaries, single-source-of-truth security/tenant enforcement, live boundary audits, and the microservice split gate evaluator.

- **Tokens**: Uses canonical Stitch semantic CSS custom properties (`--bg-surface`, `--bg-elevated`, `--bg-canvas`, `--border-subtle`, `--border-strong`, `--text-primary`, `--text-secondary`, `--text-muted`, `--accent`, `--emerald`, `--amber`, `--rose`).
- **Layout**:
  1. **Governance Header Card**: Policy summary and primary "Run Boundary Audit" action button (`--accent`).
  2. **Four-Card KPI Strip**: Registered Modules, Authoritative Security & Tenant Module (`platform_core`), Compliance Score (`0–100`), and Boundary Violations count.
  3. **Internal Module Boundaries Grid**: Responsive card grid (`repeat(auto-fit, minmax(260px, 1fr))`) displaying each registered module's ID, description, and allowed dependency list.
  4. **Latest Boundary Audit & Microservice Split Gate Evaluator**: Live violation list with severity badges and interactive form evaluating whether a proposed service extraction is justified (`keep_monolith` vs `justified_extraction`).


## PR 1.13 — Tenant Ownership & Forced RLS Enforcement (`15c Tenant Ownership`)

- **Route & Component**: `apps/dashboard/src/components/TenantOwnershipView.tsx` mounted in `apps/dashboard/src/App.tsx` under `Observatory & Evolution` (`section === "tenant-ownership"`), backed by `/api/v1/tenant-ownership/*`.
- **Layout & Tokens**: Uses the standard ENVIOR light/dark slate surface system (`border-slate-200` / `dark:border-slate-800`, `rounded-xl` cards), indigo primary action (`bg-indigo-600`), emerald compliant badges (`text-emerald-600` / `bg-emerald-100`), and red non-compliant/alert states (`text-red-700` / `bg-red-100`).
- **Key Regions**:
  1. **Header Bar**: PR 1.13 badge, title, Refresh button, and `Run Cross-Tenant Isolation Suite` CTA.
  2. **4-Card KPI Strip**: Forced RLS Coverage %, Runtime DB Role (`NOBYPASSRLS · Restricted`), Organizations & Owned Records count, and Cross-Tenant Denials ratio.
  3. **Cross-Tenant Isolation Verification Panel**: Live pass/fail results for allowed same-tenant access, denied cross-tenant read/write/delete, revoked membership denial, and RLS bypass denial.
  4. **PostgreSQL Forced RLS Table Policies Matrix**: Monospace table listing every tenant-owned table, `organization_id` column, `RLS Enabled`, `RLS Forced`, and compliance badge.


## PR 1.15 — Integration Design View (`IntegrationDesignView.tsx`)
- **Surface:** Dashboard section `integration-design` (`NAV_ITEMS` under `Build & Verify`) wired to `/api/v1/integration-design/*`.
- **Tokens:** Follows Envior warm-obsidian palette (`#11100f` canvas, `#1b1917` cards, `#2e2925` borders, `#b07d56` primary copper accent, `#f7f5f2` primary text, `#9c948b` muted text).
- **Workflows:** Live KPI telemetry (Processed, Duplicates Ignored, Reordered, Dead-Letter Queue, Boundary Isolation), interactive HMAC-SHA256 signed event dispatch with failure simulation, one-click DLQ manual reconciliation (`Replay` / `Mark Resolved`), and MovingOn ↔ Harborlight credential & data-store isolation verification.


---

## PR 1.14 — Database Changes Governance View (`DatabaseChangesView.tsx`)

- **Route / Nav ID:** `database-changes` (Observatory & Evolution group, item `15d`, `Database` icon)
- **Layout:** Responsive header + 4-card KPI grid (Versioned Migrations, Forced RLS Tenant Tables, Runtime DB Role, Runtime DDL Guard) followed by three structured operational panels:
  1. **Controlled Versioned Migrations Table** — displays monotonic version, rollback safety, PostgreSQL vs SQLite verification status, warnings, and one-click `Mark Postgres Verified` action.
  2. **Table Constraints & Forced RLS Inventory** — displays tenant ownership (`organization_id`), forced RLS status, FK/index/check constraint counts, and compliance violations.
  3. **Runtime DDL Guard Scanner** — interactive form backed by `POST /api/v1/database-changes/scan-runtime-ddl` to verify zero runtime DDL in request handlers.


---

## PR 1.16 — Donation & Inventory Rules View (`DonationInventoryRulesView.tsx`)

- **Route / Nav ID:** `donation-inventory-rules` (`Build & Verify` group, item `08e`, `Box` icon) wired to `/api/v1/donation-inventory-rules/*`.
- **Tokens:** Warm-obsidian palette (`#11100f` canvas, `#1b1917` cards, `#2e2925` borders, `#b07d56` copper accent, `#f7f5f2` primary text, `#9c948b` muted text).
- **Layout & Workflows:**
  1. **4-Card KPI Strip:** Submitted vs Available stock, Physically Received & Accepted counts, Rejected/Damaged/Distributed totals, and Rule Violations Blocked.
  2. **Enforced Invariants Grid:** Displays canonical blocking rules `DI-001` through `DI-005`.
  3. **Submit Donation Form:** Creates a `submitted` donation item guaranteed to start at `0` available inventory.
  4. **Tracked Donation Items Table + Immutable Item-Level History Ledger:** Side-by-side operational table and chronological audit ledger preserving partial acceptance, rejection, damage, transfer, and distribution.


## AI Safety & Reliability Console (`PR 1.17`, `ai-safety-reliability`)

- **Component**: `apps/dashboard/src/components/AiSafetyReliabilityView.tsx` (wired in `apps/dashboard/src/App.tsx` under `Build & Verify` -> `AI Safety & Reliability`).
- **Backend API**: `/api/v1/ai-safety/summary`, `/api/v1/ai-safety/evaluate`, `/api/v1/ai-safety/evaluations`, `/api/v1/ai-safety/evaluations/{id}/approve`, `/api/v1/ai-safety/provenance`.
- **Layout & Patterns**:
  1. **KPI Strip**: Total Evaluations, Pending Human Approvals, Deterministic Fallbacks, and Blocked Autonomous Decisions.
  2. **Governed Evaluation Runner**: Interactive form to run allowed AI actions (`classify`, `extract`, `summarize`, `forecast`, `recommend`) across standard or sensitive domains (`eligibility`, `acceptance`, `allocation`, `distribution`), with a toggle to simulate provider failures and verify deterministic fallback behavior.
  3. **Human Approval Queue**: Lists evaluations with inline `Approve` / `Reject` actions restricted to authorized human approver roles (`ops_manager`, `admin`, `case_supervisor`, `compliance_officer`).
  4. **Model & Provider Provenance Table**: Immutable audit log of `provenance_id`, `provider`, `model_id`, `model_version`, `prompt_hash`, validation result, and fallback status.


## 15. Envior Command Terminal — Unified 4-Mode Entrypoint (`AgyTerminalView.tsx`)

The **Envior Command Terminal** is the primary starting surface pinned at the top of **Home Portfolio (`overview`)** and also available under **Operations → Live Terminal**, connecting the dashboard, Local AI Bridge (`127.0.0.1:8787/runs`, `/exec`, `/stream`), Control Plane (`/api/v1/inbox/terminal-runs*`), and `MDS` CLI through one unified run contract:

- **Color & Status Tokens**:
  - Header badge & primary submit CTA: `--accent` (`#315c4b`, white foreground)
  - Online local Ollama model & verified stage checks: `--emerald` (`#10b981`)
  - Active running stage & elapsed clock highlight: `--sky` (`#06b6d4`)
  - Separate Production Deploy approval gate & budget warning (`>85%`): `--amber` (`#d97706`)
  - Resumable checkpoint / failed check alert & reject action: `--rose` (`#f43f5e`)
  - Streaming terminal log surface: `#0d0f12` canvas with `#e6e9ef` copy and `1px solid var(--border-subtle)` border
- **Typography**: `Inter` for controls, cards, and artifact tabs; `"JetBrains Mono", Consolas, monospace` (`12px–13px`) for prompt input, `run_id`, stage timing strip, 60-minute budget clock, streaming stage logs, `ROADMAP.md`, `DRAFT_PR.md`, and unified `git diff`.
- **Layout & Accessibility**:
  - Full-width command card (target switch, online Ollama badge, mode selector across all 5 modes including `DscvrySrch Only`, local Ollama model picker when paired with Local Bridge, project scope selector, 60m budget selector, 5 flagship prompt presets, and single prompt composer).
  - Two-column workspace grid (`minmax(0, 1fr) 290px`, `14px` gap): active run monitor (7-stage pipeline strip, live 1s-ticking 60-minute clock, resumable checkpoint banner, action/approval bar with separate Production Deploy approval gate, clickable DscvrySrch Opportunity Cards with 1-click "Build in 1 Hour" launch, and 5 artifact tabs including live SSE Terminal Stream and embedded Live Preview iframe) alongside persistent cross-mode Run History sidebar.
  - Streaming log uses `role="log" aria-live="polite"`; notices use `role="status" aria-live="polite"`; errors and checkpoints use `role="alert"`.
