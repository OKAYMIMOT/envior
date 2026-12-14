# ENVIOR UI Functional Audit & Repair (PR 2.0)

**Date:** 2026-12-13  
**Scope:** `apps/dashboard/src/` (React 18 + Vite 5 + TypeScript)

---

## 1. Route & Component Inventory

| # | Section / Hash Route | Page Component | Primary Data Sources / API Calls | Visible Actions |
|---|----------------------|----------------|----------------------------------|-----------------|
| 01 | `#/overview` | `BentoOverview` | `fetchProjects`, `fetchEnvironments`, `fetchTestRuns`, `fetchSecurityFindings`, `fetchReports` | Navigate to sections, select project, inspect KPIs |
| 02 | `#/projects` | Inline in `App.tsx` | `fetchProjects`, `createProject` | Create project form, select active project |
| 03 | `#/environments` | Inline in `App.tsx` + `EnvironmentTopology` | `fetchEnvironments`, `createEnvironment`, `transitionEnvironmentState`, `provisionEnvironmentAll`, `runEnvironmentLifecycle` | Create environment, advance state, provision, lifecycle |
| 04 | `#/tests` | `TestRunsView` | `fetchTestRuns` | Filter/inspect test runs and logs |
| 05 | `#/simulations` | `SimulationsView` | `fetchSimulations` | Inspect chaos/simulation runs |
| 06 | `#/security` | `SecurityView` | `fetchSecurityFindings` | Inspect findings and remediation |
| 07 | `#/observability` | `ObservabilityView` | `fetchAuditEvents` | Inspect audit events & telemetry |
| 08 | `#/reports` | `ReportsView` | `fetchReports` | Inspect validation reports |
| 09 | `#/settings` | `SettingsView` | `getApiToken`, `setApiToken` | Configure API token |
| 10 | `#/previews` | `PreviewsView` | Preview endpoints | Inspect & open previews |
| 11 | `#/product-viewer` | `ProductViewerView` | Preview proxy / iframe `renderIntoIframe` | Select app, load preview URL, reload |
| 12 | `#/project-inbox` | `ProjectInboxView` | Project Inbox API | Submit/inspect inbox items |
| 13 | `#/software-galaxy` | `SoftwareGalaxyView` | Software Intelligence API | Explore capability galaxy |
| 14 | `#/intelligence-library` | `IntelligenceLibraryView` | Capability catalog API | Browse/search capabilities |
| 15 | `#/assembly-floor` | `AssemblyFloorView` | Assembly/Composition API | Inspect composition & builds |
| 16 | `#/evolution-timeline` | `EvolutionTimelineView` | Evolution API | Inspect evolution history |
| 17 | `#/agent-observatory` | `AgentObservatoryView` | Agent Observatory API | Monitor active agents |

Global overlays:
- `AssistantDrawer` (`apps/dashboard/src/components/AssistantDrawer.tsx`)
- `CommandPalette` (`apps/dashboard/src/components/CommandPalette.tsx`)

---

## 2. Interaction & Defect Repair Summary

1. **Deep-linking & Refresh Persistence (`App.tsx`)**
   - *Before:* `section` state defaulted to `"overview"` with no URL hash synchronization; refreshing or sharing a link lost the active view.
   - *Fix:* Added `parseSectionFromHash()`, `hashchange` listener, and `window.history.replaceState` on section change (`#/<section>`).

2. **Request Timeouts & Error Classification (`api/client.ts`)**
   - *Before:* `req<T>` used raw `fetch()` without `AbortController` timeout or structured error classification.
   - *Fix:* Added `DEFAULT_TIMEOUT_MS` (15,000 ms) with `AbortController`, `ApiError` class, `classifyHttpStatus()`, and `classifyApiError()` covering `timeout`, `offline`, `permission_denied` (401/403), `validation_error` (400/422), `not_found` (404), and `service_unavailable` (502/503/504).

3. **Live Connection State (`App.tsx`)**
   - *Before:* No explicit `connectionState` derived from `loadAll()`.
   - *Fix:* Added `connectionState` (`connecting` | `connected` | `degraded` | `offline`) updated from real `Promise.all` results in `loadAll()`.

4. **Dialog Accessibility & Keyboard Support (`AssistantDrawer.tsx`)**
   - *Before:* Drawer lacked `role="dialog"`, `aria-modal="true"`, `Escape` key handler, and focus restoration.
   - *Fix:* Added `role="dialog"`, `aria-modal="true"`, `aria-label="AI Lab Assistant"`, `Escape` key listener, and focus restoration via `previousFocusRef`.

---

## 3. Verification

- `npm run build` (`tsc && vite build`) in `apps/dashboard`: **PASS** (0 TypeScript errors, bundle built).
- `pytest tests/test_dashboard_pr2.py`: **PASS**.

## 4. Known Limitations

- Playwright browser E2E tests are not yet configured in `apps/dashboard/package.json`; UI behavior is verified via TypeScript compilation, Vite production build, and structural pytest assertions.
