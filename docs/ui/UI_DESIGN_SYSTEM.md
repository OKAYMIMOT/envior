# ENVIOR UI Design System (`UI-03`)

**Authoritative Registry:** `packages/foundry_ui/ux_design_tokens.py`  
**Pydantic Models:** `packages/common_models/ux_design_tokens.py`  
**Control Plane API:** `/api/v1/ux/design-tokens` (`apps/control-plane/app/ux_design_tokens_routes.py`)  
**Dashboard CSS Tokens:** `apps/dashboard/src/styles/tokens.css` (imported by `apps/dashboard/src/index.css`)  
**Shared UI Primitives:** `apps/dashboard/src/components/ui/` (`StatusBadge.tsx`, `StatePanel.tsx`, `index.ts`)

---

## 1. Visual Direction

ENVIOR is a focused engineering workstation and spatial intelligence environment. Design tokens enforce:
- Dark-first operational palette (`[data-theme="dark"]`) with full light theme parity (`[data-theme="light"]`).
- Semantic tokens instead of hard-coded hex values in components.
- Color paired with explicit text labels and icons (never color alone).
- WCAG 2.2 AA `:focus-visible` outlines and `@media (prefers-reduced-motion: reduce)` support.

## 2. Token Categories

| Category | CSS Variables | Purpose |
|---|---|---|
| **Surface** | `--bg-canvas`, `--bg-sidebar`, `--bg-surface`, `--bg-surface-hover`, `--bg-elevated` | Layered workstation depth |
| **Text** | `--text-primary`, `--text-secondary`, `--text-muted` | Readable hierarchy |
| **Border** | `--border-subtle`, `--border-strong` | Hairline dividers and active outlines |
| **Accent** | `--accent`, `--accent-hover`, `--accent-soft`, `--accent-border` | Brand Forest Slate (`#315c4b`) |
| **Semantic Status** | `--status-success`, `--status-warning`, `--status-danger`, `--status-info`, `--status-neutral` (+ `-soft`) | Standard operational feedback |
| **Evidence Status** | `--evidence-verified`, `--evidence-unverified`, `--evidence-stale`, `--evidence-simulated` (+ `-soft`), `--evidence-blocked`, `--evidence-failed` | Truthful verification & demo isolation |
| **Focus** | `--focus-ring`, `--focus-ring-width`, `--focus-ring-offset` | Keyboard accessibility |
| **Spacing** | `--space-1` (4px) .. `--space-8` (32px) | Consistent 4px base rhythm |
| **Typography** | `--font-sans`, `--font-mono`, `--text-xs` .. `--text-xl`, `--leading-tight/normal/relaxed` | Sans UI + JetBrains Mono data/code |
| **Radius** | `--radius-sm` (6px), `--radius-md` (8px), `--radius-lg` (10px), `--radius-xl` (14px), `--radius-pill` (999px) | Consistent geometry |
| **Elevation** | `--shadow-sm`, `--shadow-md`, `--shadow-lg` | Overlays, drawers, modals |
| **Motion** | `--duration-fast` (120ms), `--duration-normal` (200ms), `--duration-slow` (320ms), `--ease-standard` | Purposeful transitions |
| **Layering** | `--z-base` (0), `--z-sticky` (20), `--z-dropdown` (30), `--z-drawer` (40), `--z-modal` (50), `--z-toast` (60), `--z-tooltip` (70) | Predictable stacking context |

## 3. Canonical Status Language

All 10 statuses are defined in `StatusKind` and rendered via `StatusBadge` with text + icon:
1. `verified` — **Verified** (`check-circle`)
2. `unverified` — **Unverified** (`shield-alert`)
3. `simulated` — **Simulated** (`flask-conical`)
4. `stale` — **Stale** (`clock-alert`)
5. `in_progress` — **In progress** (`loader`)
6. `waiting_for_approval` — **Waiting for approval** (`user-check`)
7. `blocked` — **Blocked** (`ban`)
8. `failed` — **Failed** (`x-circle`)
9. `not_run` — **Not run** (`circle-dashed`)
10. `unknown` — **Unknown** (`help-circle`)

## 4. Responsive Breakpoints

- **Mobile (`0–767px`):** Single-column task-focused views; collapsible drawer navigation.
- **Tablet (`768–1023px`):** Single primary workspace with drawers for inspector and activity.
- **Laptop (`1024–1439px`):** Collapsible navigation rail and inspector alongside adaptable workspace.
- **Wide Desktop (`1440px+`):** Full navigation rail, central workspace, optional inspector and activity panel.

## 5. API Endpoints

- `GET /api/v1/ux/design-tokens` — Full canonical token, status, and breakpoint spec (supports `?category=`).
- `GET /api/v1/ux/design-tokens/css` — Generated `text/css` custom properties (supports `?theme=dark|light`).
- `GET /api/v1/ux/design-tokens/statuses` — Canonical 10-status indicator catalog.
- `GET /api/v1/ux/design-tokens/statuses/{status_kind}` — Single status indicator contract.
- `GET /api/v1/ux/design-tokens/audit` — Automated UI-03 completeness and accessibility audit.
- `GET /api/v1/ux/design-tokens/capabilities/l3` — Reused L3-verified ENVIOR capabilities.
