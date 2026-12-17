# DESIGN.md — Harborlight Big Bear Food Bank

## 1. Overview
Operational web UI for **Harborlight Big Bear Food Bank**, starting with **PR QA-26 — Advanced Food Inventory and Traceability** (`/`, `/ui`).

## 2. Design Tokens

### Color Palette (Dark Operational Theme)
| Token | Value | Usage |
|---|---|---|
| `--bg` | `#0f172a` | Page canvas and input backgrounds |
| `--surface` | `#1e293b` | Header bar and section cards |
| `--surface-alt` | `#334155` | Secondary buttons and subtle highlights |
| `--border` | `#475569` | Card outlines, table dividers, input borders |
| `--text` | `#f8fafc` | Primary foreground text |
| `--muted` | `#94a3b8` | Labels, table headers, secondary metadata |
| `--primary` | `#38bdf8` | Primary CTAs, section headings |
| `--success` | `#22c55e` | Available status badges, success confirmations |
| `--warning` | `#f59e0b` | Quarantined status badges |
| `--danger` | `#ef4444` | Recalled status badges, error alerts |

### Typography & Spacing
- **Font Family:** `Inter, system-ui, -apple-system, sans-serif`
- **Base Scale:** `1.25rem` header title, `1rem` card headings, `0.875rem` form controls, `0.85rem` data tables, `0.75rem` status badges.
- **Border Radius:** `10px` cards, `6px` inputs/buttons, `999px` pill badges.
- **Container Max Width:** `1280px` centered with `1.5rem` vertical section rhythm.

## 3. Layout & Components
- **Top Header Bar:** Brand title, active PR/module subtitle, and manual `Refresh Data` action.
- **Status Banner:** Accessible `role="status"` live feedback line for API actions and validation errors.
- **Action Grid (`grid-2`):** Side-by-side operational cards for **Receive Inventory Lot** and **FEFO Allocation**.
- **Active Inventory Lots Table:** Displays SKU, item name, category, lot number, storage location, expiration date, on-hand/available quantities, and color-coded status badge in FEFO order.
- **Movement & Traceability Ledger Table:** Reverse-chronological immutable audit trail of all stock movements (receive, adjust, damage, transfer, reserve, allocate, reconcile, quarantine, recall).
