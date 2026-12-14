# DESIGN.md — Autonomous Clinical Trial Protocol Deviation Workbench

Design system specification for Google Stitch Canvas and the embeddable dark-mode Workbench UI served at `/` and `/ui` (`app/ui.py`).

## 1. Color Tokens (Dark Mode)

| Token | Hex / Value | Usage |
| --- | --- | --- |
| `--bg-canvas` | `#0b0f17` | Page background canvas |
| `--bg-surface` | `#111827` | Header, metric cards, primary panels |
| `--bg-elevated` | `#1a2234` | Inputs, secondary buttons, discrepancy cards |
| `--border-subtle` | `#263248` | Hairline 1px borders and dashed empty-state frames |
| `--text-primary` | `#f1f5f9` | Primary headings, metric values, body text |
| `--text-secondary` | `#94a3b8` | Labels, metadata, helper copy, status messages |
| `--accent-primary` | `#38bdf8` | Primary CTA buttons, capability badges, focus accents |
| `--accent-hover` | `#0ea5e9` | Primary button hover state |
| `--sev-critical` | `#ef4444` | Critical protocol deviation severity pill |
| `--sev-high` | `#f97316` | High severity pill |
| `--sev-medium` | `#eab308` | Medium severity pill |
| `--sev-low` | `#22c55e` | Low severity pill |

## 2. Typography

- **Sans (`--font-sans`)**: `"Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif`
- **Monospace (`--font-mono`)**: `"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace`
- **Scale**:
  - Brand heading (`h1`): `1.05rem`, `600` weight, `-0.01em` tracking
  - Panel heading (`h2`): `0.95rem`, `600` weight
  - Metric value: `1.65rem`, `700` weight, monospace
  - Metric label: `0.75rem`, uppercase, `0.04em` tracking
  - Body / inputs: `0.85rem`, `1.5` line-height
  - Metadata / badges: `0.72rem`–`0.78rem`

## 3. Spacing, Radii & Layout

- **Max container width**: `1280px` centered (`padding: 20px 24px 40px`)
- **Grid gap**: `20px` between major sections; `14px` between KPI metric cards; `10px` between discrepancy queue cards
- **Border radii**: `--radius-md: 10px` (panels, metric cards), `--radius-sm: 6px` (inputs, buttons, queue items), `999px` (pills/badges)
- **Responsive breakpoints**:
  - Desktop (`> 900px`): 2-column workspace grid (`minmax(290px, 360px) 1fr`) with Signal Ingestion form on the left and Discrepancy Queue on the right.
  - Compact / embedded iframe (`<= 900px`): Single-column stacked layout; KPI strip auto-fits (`repeat(auto-fit, minmax(190px, 1fr))`).

## 4. Embeddability & Security Contract

- Routes: `GET /` and `GET /ui` return `200 OK` `text/html; charset=utf-8`.
- Headers:
  - `Content-Security-Policy: frame-ancestors * 'self' http://localhost:* https://*.enviorlab.app`
  - `Access-Control-Allow-Private-Network: true`
  - `Access-Control-Allow-Origin: *` (via `CORSMiddleware`)
