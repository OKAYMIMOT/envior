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
