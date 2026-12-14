# DESIGN.md — Autonomous Multi-Repo Security Vulnerability Triage Workbench

> Design System Specification for Google Stitch Canvas (`autonomous-multi-repo-security-v`, PR 3.1).

## 1. Visual Identity & Theme
- **Mode:** Dark-first operational security workbench (`data-theme="dark"`).
- **Surface Hierarchy:** Deep slate canvas (`#0b0f17`) with elevated card surfaces (`#121826`, `#1a2234`) and subtle 1px hairline borders (`#253047`).
- **Embeddability:** Self-contained single-document UI served at `/` and `/ui` with `Content-Security-Policy: frame-ancestors` and `Access-Control-Allow-Private-Network: true` for ENVIOR Product Viewer iframe hosting.

## 2. Color Tokens
| Token | Hex / Value | Usage |
|---|---|---|
| `--bg-canvas` | `#0b0f17` | Page background canvas |
| `--bg-surface` | `#121826` | Primary panels, topbar, KPI cards, capability footer |
| `--bg-elevated` | `#1a2234` | Discrepancy queue cards, buttons, status banners, capability pills |
| `--bg-input` | `#0e1420` | Form inputs, selects, textareas |
| `--border-subtle` | `#253047` | Default 1px borders and dashed empty-state outlines |
| `--border-strong` | `#344463` | Interactive button borders |
| `--text-primary` | `#f1f5f9` | Headings, KPI figures, primary body text |
| `--text-secondary` | `#94a3b8` | Labels, metadata, root-cause/remediation details |
| `--text-muted` | `#64748b` | Empty-state helper copy |
| `--accent-primary` | `#38bdf8` | Primary CTA buttons, hover focus ring |
| `--accent-primary-hover` | `#0ea5e9` | Primary CTA hover state |
| `--accent-secondary` | `#818cf8` | Triage status pills |
| `--status-ok` | `#22c55e` | Live health status indicator dot |
| `--sev-critical` | `#ef4444` | Critical severity badge |
| `--sev-high` | `#f97316` | High severity badge |
| `--sev-medium` | `#eab308` | Medium severity badge |
| `--sev-low` | `#38bdf8` | Low severity badge |
| `--sev-info` | `#94a3b8` | Info severity badge |

## 3. Typography
- **Sans-Serif (`--font-sans`):** `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif`
- **Monospace (`--font-mono`):** `"JetBrains Mono", "Fira Code", Consolas, monospace` (used for KPI counters, tenant IDs, severity/status badges, discrepancy IDs, and L3 capability pills).
- **Scale:**
  - App Title (`h1`): `1.1rem` / `600` weight, `-0.01em` tracking
  - Panel Title (`h2`): `0.98rem` / `600` weight
  - KPI Value: `1.75rem` / `700` weight (mono)
  - KPI / Footer Label: `0.75rem–0.76rem`, uppercase, `0.06em` tracking
  - Body / Form Controls: `0.84rem–0.92rem`, `1.5` line-height
  - Badges / Pills: `0.72rem–0.74rem` (mono)

## 4. Spacing & Radii
- **Container:** `.shell` max-width `1360px`, centered, padding `20px 24px 40px`.
- **Grid Gaps:** `20px` between major sections and main columns; `14px` between KPI cards; `12px` between discrepancy queue cards; `8px–10px` between form controls and action buttons.
- **Border Radii:**
  - `--radius-sm`: `6px` (inputs, buttons, capability pills, status banners)
  - `--radius-md`: `10px` (KPI cards, discrepancy cards, capability footer)
  - `--radius-lg`: `14px` (topbar, main panels)
  - Pill badges: `999px`

## 5. Layout Structure & Component Patterns
1. **Topbar (`.topbar`):** Flex row with live green health dot, service name/slug/version metadata, tenant switcher input (`default`), and Refresh button.
2. **KPI Strip (`.kpi-grid`):** 4-column responsive auto-fit grid (`minmax(200px, 1fr)`) displaying Ingested Signals, Discrepancies, Critical/High count, and Wired L3 Capabilities.
3. **Two-Column Workbench (`.main-grid`):** `380px 1fr` desktop split (collapses to `1fr` below `960px`):
   - **Left Panel — Signal Ingestion:** Connector source & severity selectors, repo/pipeline inputs, title/description fields, primary `Ingest Signal` CTA, `Load Synthetic Batch`, and `Analyze Queue` triggers, plus live status banner.
   - **Right Panel — Discrepancy Queue & One-Click Triage:** Severity & status filter dropdowns, scrollable list of `.disc-card` items with severity/status badges, confidence score, root cause, recommended action, and one-click `Triage`, `Remediate`, and `Dismiss` buttons.
4. **Capability Footer (`.cap-footer`):** Horizontal wrap of monospace pills listing reused ENVIOR L3-verified capabilities.
