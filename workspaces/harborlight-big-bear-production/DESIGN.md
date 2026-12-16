# DESIGN.md — Harborlight Big Bear Food Pantry

## Visual Identity & Design Tokens
- **Theme:** Calm, high-legibility civic pantry interface designed for low-connectivity and mixed staff/community devices.
- **Colors:**
  - `--bg`: `#f6f7f5` (soft neutral canvas)
  - `--surface`: `#ffffff` (card surface)
  - `--border`: `#d8dfd6` (subtle sage border)
  - `--text`: `#1c241e` (primary ink)
  - `--muted`: `#526157` (secondary labels)
  - `--accent`: `#1f5c3a` (Big Bear pine green primary action & header)
  - `--accent-soft`: `#e6f2eb` (privacy notice callout fill)
  - `--warn`: `#9a5b00` / `--warn-soft`: `#fff5e5` (duplicate-household warning banner)
- **Typography:** System sans-serif stack (`system-ui, -apple-system, Segoe UI, Roboto, sans-serif`), `1.5` line height, `1.25rem` header title, `1.1rem` card headings.
- **Radii & Spacing:** `10px` card radius, `6px` input/button/callout radius, `1.25rem` grid gap.

## Layout & Component Patterns (PR 1.4 — 6.1 Household & Intake)
- **Header Bar:** Displays pantry title and active capability scope (`PR 1.4 · 6.1 Household Identity & Intake`).
- **Responsive 3-Card Operational Grid (`/`, `/ui`):**
  1. **Public Assistance Request Card:** Shows the versioned Privacy Notice callout, minimal intake fields, hidden honeypot anti-spam field, and non-enumerating receipt output.
  2. **Staff Household Registry & Duplicate Check Card:** Registers privacy-minimized household records and surfaces an amber duplicate-warning banner without silently merging records.
  3. **Staff Intake Queue & Audit Card:** Loads active drafts, missing-information requests, and staff intake queue state.

## Food Safety, Lots & Recall View (PR 1.7 — 6.4 `/ui/food-safety`)
- **KPI Summary Strip:** 5-column responsive metric grid showing Allocatable Lots (`--accent`), Held/Quarantined, Expired, Recalled, and Temperature Excursions (`--warn`).
- **Lot Inventory & Food Safety Table:** Displays lot ID, item/SKU, batch code (explicitly labeled `Unknown (not fabricated)` when absent), expiry/best-by date, effective state badge (`--accent-soft` for allocatable, `--warn-soft` for blocked), available/on-hand units, and storage location.
- **Recall Traceability Register:** Lists active recalls with impacted lot counts, active reservations, and past distributions.

## Inventory Ledger View (PR 1.6 — 6.3 Inventory Ledger)
- **Route:** `/ui/inventory` (backed by `/api/v1/inventory/*`).
- **Layout:** Single-column stacked operational cards reusing the civic pantry tokens (`--bg`, `--surface`, `--border`, `--accent`, `--accent-soft`, `--warn`, `--warn-soft`):
  1. **Ledger Reconciliation Banner Card:** Displays total checked items and a pine-green `Reconciled (0 discrepancies)` badge (or amber warning badge if any discrepancy exists).
  2. **Canonical Stock Balances Table:** Lists SKU, Item, Category, Location, On Hand, Reserved, Available, Min Threshold, and `Healthy` / `Low Stock` status badges.
  3. **Recent Stock Movement History Table:** Shows attributed ledger movements (`receive`, `adjust`, `reserve`, `release`, `transfer_out`, `transfer_in`, `distribute`, `write_off`, `correction`) with deltas, reason codes, and staff actor IDs.
