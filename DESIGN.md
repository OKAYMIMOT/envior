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
  - **Sidebar (`.sidebar`)**: Sticky `248px` rail with brand header (`28x28` rounded `8px` logo badge), 17 numbered navigation items (`01 Overview` through `17 Agent Observatory`), theme toggle, and assistant drawer trigger.
  - **Main Viewport**: Hash-routed (`#/<section>`) active view with top connection status banner (`connecting` / `connected` / `degraded` / `offline`), global search, project switcher, and contextual action bar.

## 4. Navigation Views (17 Sections)

1. `overview` — Bento KPI overview & live activity
2. `projects` — Project registry & creation form
3. `environments` — Environment lifecycle, topology, and provisioning
4. `tests` — Test runs & pass/fail logs
5. `simulations` — Chaos & fault-injection runs
6. `security` — Security findings & remediation
7. `observability` — Audit events & telemetry
8. `reports` — Validation reports & evidence
9. `settings` — API token & team configuration
10. `previews` — Live ECS/local preview deployments
11. `product-viewer` — Embedded local/remote product iframe viewer with port detection
12. `project-inbox` — Autonomous builder inbox & PR queue
13. `software-galaxy` — Capability & dependency graph
14. `intelligence-library` — Reusable L3 capability catalog
15. `assembly-floor` — Foundry assembly pipeline
16. `evolution-timeline` — Iteration & repair history
17. `agent-observatory` — Multi-agent run & bridge monitor

## 5. UI Integrity Gate

All interactive controls are enforced by automated tests:
- `tests/unit/test_dashboard_ui_audit.py`: Verifies every `/api/...` call matches a live OpenAPI route, zero dead `<button>` elements, zero broken `<a>` links, and all 17 `NAV_ITEMS` sections are wired.
- `tests/test_ui_button_and_link_integrity.py`: Verifies every server-rendered button, link, and `fetch("/api/...")` on DscvrySrch (`/`, `/ui`) and Control Plane (`/`).
