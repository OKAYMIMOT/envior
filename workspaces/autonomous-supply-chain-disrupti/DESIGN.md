# DESIGN.md — Autonomous Supply Chain Disruption Workbench

Design system specification for Google Stitch Canvas and the embeddable dark-mode Workbench UI (`/` and `/ui`).

## Color Tokens

| Token | Value | Usage |
| --- | --- | --- |
| `--bg-canvas` | `#0b0f17` | Page background canvas |
| `--bg-surface` | `#121826` | Header, metric cards, and primary panels |
| `--bg-elevated` | `#1a2234` | Inputs, secondary buttons, discrepancy cards |
| `--border-subtle` | `#253047` | 1px borders and dividers |
| `--text-primary` | `#f1f5f9` | Primary headings, labels, and body copy |
| `--text-secondary` | `#94a3b8` | Metadata, helper text, uppercase metric labels |
| `--accent-primary` | `#38bdf8` | Primary CTA buttons and status highlights |
| `--accent-hover` | `#0ea5e9` | Primary CTA hover state |
| `--status-critical` | `#ef4444` | Critical severity badge |
| `--status-high` | `#f97316` | High severity badge |
| `--status-medium` | `#eab308` | Medium severity badge |
| `--status-low` | `#22c55e` | Low severity badge |

## Typography

- **UI Sans (`--font-sans`)**: `"Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif`
- **Monospace (`--font-mono`)**: `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace`
- **Scale**:
  - Page title (`header h1`): `1.125rem` / `600` weight, `-0.01em` tracking
  - Panel heading (`h2`): `1rem` / `600` weight
  - Metric value: `1.75rem` / `700` weight (monospace)
  - Metric label: `0.75rem` uppercase, `0.06em` tracking
  - Metadata & badges: `0.72rem`–`0.8rem` (monospace)

## Spacing & Radii

- **Spacing Scale**: `--space-xs: 4px`, `--space-sm: 8px`, `--space-md: 16px`, `--space-lg: 24px`
- **Border Radii**: `--radius-sm: 6px` (inputs, buttons), `--radius-md: 10px` (metric & discrepancy cards), `--radius-lg: 14px` (main panels), `999px` (severity pills)

## Layout Structure

- **Top Header Bar**: Brand title + service version on the left; tenant selector input + Refresh action on the right.
- **Live Metrics Strip**: 4-column responsive CSS grid (`repeat(auto-fit, minmax(200px, 1fr))`) displaying Service Status, Ingested Signals, Open Discrepancies, and Wired L3 Capabilities.
- **Two-Column Workbench Grid**: Left column (`300px–380px`) hosts the Signal Ingestion form (`POST /api/v1/signals/ingest`, `POST /api/v1/discrepancies/analyze`); right column (`1fr`) hosts the Discrepancy Queue with one-click triage actions (`POST /api/v1/discrepancies/{id}/triage`). Stacks to 1 column below `900px`.
- **Embeddability**: Served at `/` and `/ui` with `Content-Security-Policy: frame-ancestors *`, `Access-Control-Allow-Private-Network: true`, and permissive CORS headers for ENVIOR Product Viewer iframe embedding.
