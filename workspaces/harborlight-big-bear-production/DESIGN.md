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

## Layout & Component Patterns (PR 1.10 — 6.7 Volunteers & Daily Roster)
- **Route:** `/ui/volunteers` (accepts optional `?roster_date=YYYY-MM-DD`).
- **Header Bar:** Big Bear pine green (`--accent`) header displaying `PR 1.10 · 6.7 Volunteer Scheduling, Roster & Attendance`.
- **Summary Metric Cards:** Responsive 4-card grid showing Active Volunteers, Shifts for selected date, Understaffed Warnings, and Total Hours Logged.
- **Understaffed Shift Warning Banner:** Amber (`--warn` / `--warn-soft`) alert banner rendered when any scheduled shift has fewer assigned volunteers than `min_volunteers`.
- **Daily Shift Roster & Privacy-Minimized Directory Tables:** Displays shift staffing ratios, badges (`--accent-soft` / `--warn-soft`), and redacts volunteer personal contact details in general UI views.

## Layout & Component Patterns (PR 1.8 — 6.5 Donation Receiving & Purchasing)
- **Route (`/ui/donations`):** Uses the same Big Bear pine green (`#1f5c3a`) header bar, `--bg`/`--surface` card grid, `--accent-soft` informational callouts, and `--warn-soft` boundary/approval banners.
- **3-Card Operational Grid:**
  1. **In-Kind Donation Receiving Card:** Tracks receipts, donor types, lifecycle state (`announced` → `received` → `inspected` → `accepted`/`partially_accepted`/`rejected` → `posted` → `acknowledged`), and guarantees rejected stock never enters available inventory.
  2. **Purchasing & Supplier Restocking Card:** Displays purchase orders, explicit human director approval status, invoice references, and advisory-only reorder suggestion counts.
  3. **Monetary Log & Inventory Reconciliation Card:** Surfaces the operational finance boundary notice (distinct from accounting-grade bookkeeping) alongside live ledger reconciliation metrics.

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


## Distribution & Fulfillment View (PR 1.9 — 6.6 `/ui/distribution`)
- **Routes:** `/ui/distribution` and `/ui/distribution/sessions/{session_id}/manifest` (backed by `/api/v1/distribution/*`).
- **Layout:** Responsive 3-card operational grid reusing the civic pantry tokens (`--bg`, `--surface`, `--border`, `--accent`, `--accent-soft`):
  1. **Distribution Sessions & Capacity Card:** Lists active sessions, appointment windows, booked vs. capacity counts, and direct links to printable paper-fallback manifests.
  2. **Available Stock & Reservations Card:** Displays canonical `on_hand`, `reserved`, and `available` quantities for distribution items.
  3. **Approved Package Templates Card:** Lists approved household-size package templates with staff-controlled editing and substitution guidance.
- **Printable Manifest (`/ui/distribution/sessions/{session_id}/manifest`):** Print-friendly roster table with household size, appointment window, scheduled/walk-in badge, allocated items, status, and staff initials column for paper fallback.

## Referrals & Partner Coordination View (PR 1.11 — 6.8 `/ui/referrals`)
- **Route:** `/ui/referrals` (backed by `/api/v1/referrals/*`).
- **Layout:** Civic pantry layout reusing the shared tokens (`--bg`, `--surface`, `--border`, `--accent`, `--accent-soft`, `--warn`, `--warn-soft`):
  1. **Reporting Boundary Callout:** Explicitly states that only confirmed `service_received` referrals count as delivered service (excluding `sent`, `follow_up_scheduled`, and `closed_unconfirmed`).
  2. **KPI Summary Strip:** 4-column responsive metric grid showing Total Referrals, Referrals Sent, Confirmed Service Received (`--accent`), and Stale Directory Reminders (`--warn`).
  3. **Partner Directory & Verification Table:** Lists partner name, service area, services, hours, contact details, and verification status badge (`Verified` vs `Verification Overdue`).
  4. **Referral Lifecycle & Follow-Up Queue:** Lists referral ID, household ID, partner, requested service, lifecycle status badge, and consent state.
