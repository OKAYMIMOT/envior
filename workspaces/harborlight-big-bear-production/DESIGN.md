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

## Daily Operations Brief & Exception Queue View (PR 1.15 — 7.3 `/ui/daily-ops`)
- **Route:** `/ui/daily-ops` (accepts optional `?brief_date=YYYY-MM-DD&include_ai_summary=true|false`, backed by `/api/v1/daily-ops/*`).
- **Header Bar:** Big Bear pine green (`--accent`) header displaying `PR 1.15 · 7.3 Daily Operations Brief & Exception Queue` and the active brief date.
- **Deterministic KPI Strip:** 7-column responsive metric grid showing Scheduled Distributions, Urgent/Unassigned Requests, Low Stock Items, Expiry/Hold Lots, Volunteer Gaps, Overdue Follow-ups, and Failed Communications (highlighted in `--warn` when non-zero).
- **Advisory AI Summary Callout:** Optional `--accent-soft` callout explicitly labeled as advisory-only and guaranteed never to replace deterministic counts or hide source links.
- **Scheduled Distributions & Exception Queue Tables:** Lists scheduled distribution sessions with direct manifest links and open exceptions with Severity badge (`--warn-soft` for critical/high), Category, Owner, Age, Status, Next Action, and clickable authorized Source Link.

## Advisory AI Assistant View (PR 1.13 — 7.1 `/ui/ai-assistant`)
- **Route:** `/ui/ai-assistant` (backed by `/api/v1/ai/*`, accepts optional `?tenant_id=big-bear`).
- **Header Bar:** Big Bear pine green (`--accent`) header displaying `PR 1.13 · 7.1 Advisory AI Assistant`.
- **Advisory-Only Policy Banner:** Amber (`--warn` / `--warn-soft`) notice affirming that AI cannot autonomously determine eligibility, deny service, mutate stock, or send external communications.
- **2-Card Status & Brief Grid:**
  1. **AI Runtime & Privacy Guardrails Card:** Displays AI mode badge (`Advisory AI Enabled` vs `AI-Off Mode (Deterministic Fallback)`) and external-AI privacy gate status.
  2. **Operational Brief Draft Card:** Displays the deterministic, source-grounded operational brief summary with mode and source count metadata.
- **Stacked Operational Tables:** Authorized Grounding Sources table (Record ID, Type, Label, Excerpt), Human Confirmation Queue table (Proposal ID, Action, Status, Advisory Summary), and Recent AI Audit Log table.

## Communications & Consent View (PR 1.12 — 6.9 `/ui/communications`)
- **Route:** `/ui/communications` (backed by `/api/v1/communications/*`).
- **Header Bar:** Big Bear pine green (`--accent`) header displaying `PR 1.12 · 6.9 Communications, Consent & Delivery Governance`.
- **Policy Callout:** `--accent-soft` banner summarizing consent, approved-template, human-authorization, and opt-out enforcement rules.
- **KPI Summary Strip:** 5-card responsive metric grid showing Active Consents, Revocations / Opt-Outs (`--warn`), Approved Templates, Pending Authorization, and Failed / Bounced deliveries (`--warn`).
- **Operational Tables:**
  1. **Consent Register:** Lists recipient ID, channel, purpose, `granted`/`revoked` badge, source, and recording staff member.
  2. **Message Templates:** Lists template ID, name, channel, purpose, and `approved`/`pending_approval` status badge.
  3. **Outbound Delivery & Exception Queue:** Privacy-masks recipient destinations for general UI viewing and shows environment (`test`/`production`), delivery state, attempt count vs. retry limit, and provider error details.

## Referrals & Partner Coordination View (PR 1.11 — 6.8 `/ui/referrals`)
- **Route:** `/ui/referrals` (backed by `/api/v1/referrals/*`).
- **Layout:** Civic pantry layout reusing the shared tokens (`--bg`, `--surface`, `--border`, `--accent`, `--accent-soft`, `--warn`, `--warn-soft`):
  1. **Reporting Boundary Callout:** Explicitly states that only confirmed `service_received` referrals count as delivered service (excluding `sent`, `follow_up_scheduled`, and `closed_unconfirmed`).
  2. **KPI Summary Strip:** 4-column responsive metric grid showing Total Referrals, Referrals Sent, Confirmed Service Received (`--accent`), and Stale Directory Reminders (`--warn`).
  3. **Partner Directory & Verification Table:** Lists partner name, service area, services, hours, contact details, and verification status badge (`Verified` vs `Verification Overdue`).
  4. **Referral Lifecycle & Follow-Up Queue:** Lists referral ID, household ID, partner, requested service, lifecycle status badge, and consent state.


## Director Dashboard & Reconciled Reports View (PR 1.14 — 7.2 `/ui/director`)
- **Route:** `/ui/director` (accepts optional `?start_date=YYYY-MM-DD&end_date=YYYY-MM-DD&timezone=America/Los_Angeles`, backed by `/api/v1/director/*`).
- **Header Bar:** Big Bear pine green (`--accent`) header displaying `PR 1.14 · 7.2 Director Dashboard & Reconciled Reports` alongside a live reconciliation status badge (`Reconciled (0 discrepancies)` in `--accent-soft`).
- **Boundary & Privacy Banners:** Displays the report date window, timezone, privacy-minimized aggregate notice (`--accent-soft`), and an amber (`--warn` / `--warn-soft`) Finance & Accounting Boundary notice stating that accounting/tax reporting is out of scope.
- **Entity Distinction Strip:** 5-card KPI grid explicitly distinguishing `Households Served`, `People Served (Recorded)` (with missing-size count surfaced rather than fabricated), `Assistance Requests`, `Pantry Visits` (appointment vs. walk-in), and `Distributions`.
- **Operational Domain Grid & Reconciliation Tables:** 2-column cards for Fulfillment & Unmet Demand, Inventory/Food Safety/Write-Offs, Donations & Volunteers, and Referrals & Communication Exceptions, followed by Source-Record Reconciliation and Metric Semantics & Definitions tables.

## Multi-Location Operations View (PR 1.18 — 8.3 `/ui/locations`)
- **Route:** `/ui/locations` (backed by `/api/v1/locations/*`).
- **Header Bar:** Big Bear pine green (`--accent`) header displaying `PR 1.18 · 8.3 Multi-Location Inventory, Transfers & Permissions` alongside a live reconciliation status badge (`Reconciled (0 discrepancies)` in `--accent-soft`).
- **Single-Organization Pilot Policy Callout:** `--accent-soft` banner documenting that Big Bear operates in single-organization multi-location mode (supporting multiple storage rooms, distribution sites, and future branches without multi-organization complexity).
- **KPI Summary Strip:** 5-card responsive metric grid showing Active Locations, Total On-Hand Units, Total Available Units, Low-Stock Alerts (`--warn` when non-zero), and In-Transit Transfers (`--warn` when non-zero).
- **Operational Tables:**
  1. **Locations Directory & Stock Summary:** Lists location code, name, type, status badge, SKU count, on-hand, reserved, available, and low-stock alert count.
  2. **Inter-Location Transfer Log:** Displays transfer ID, route (`from -> to`), item/SKU, quantity, status badge (`completed` vs `in_transit`/`cancelled`), and requesting staff member.
  3. **Location-Scoped Permissions:** Lists staff actor ID, role, authorized locations (`Organization-wide` for directors/admins or explicit location list for staff), and assigning director.

## Low-Connectivity & Safe Retries View (PR 1.17 — 8.2 `/ui/connectivity`)
- **Route:** `/ui/connectivity` (backed by `/api/v1/connectivity/*`).
- **Header Bar:** Big Bear pine green (`--accent`) header displaying `PR 1.17 · 8.2 Low-Connectivity Behavior & Safe Retries`.
- **Server-Authoritative Policy Banner:** Amber (`--warn` / `--warn-soft`) notice confirming that inventory-changing operations remain strictly server-authoritative, offline mutation queues are disabled, and submissions only display `SAVED` after server commit.
- **KPI Summary Strip:** 4-card responsive grid showing Connectivity Status (`Online · Authoritative`), Saved (Server Committed), Pending / Failed Retries, and Active Safe Drafts.
- **Operational Tables:**
  1. **Idempotent Submissions Table:** Displays Idempotency Key, Operation, State badge (`--accent-soft` for `SAVED`, `--warn-soft` for `PENDING`/`FAILED`), Server Committed status, Attempt count, and retry guidance.
  2. **Safe Local Drafts Table:** Lists active non-sensitive form drafts alongside any stripped sensitive field names.

## UX, Navigation & Accessibility Standards (PR 1.16 — 8.1 `/ui/ux-accessibility`)
- **Route:** `/ui/ux-accessibility` (backed by `/api/v1/ux/*`: `/navigation`, `/contrast`, `/states`, `/audit-html`).
- **Keyboard & Focus Accessibility:**
  - Skip-to-main-content link (`.skip-link`) targeting `#main-content`.
  - High-contrast 3px keyboard focus outline (`--focus: #0b57d0`, `outline-offset: 2px`) on all interactive controls (`a`, `button`, `input`, `select`, `textarea`).
  - Semantic landmarks (`<header>`, `<nav aria-label="Pantry operations navigation">`, `<main id="main-content">`, `<footer>`) and single `<h1>` per view.
- **WCAG 2.1 AA Color Contrast:** All core token pairs (`--text` on `--bg`/`--surface`, `--muted` on `--surface`, `#ffffff` on `--accent`, `--accent` on `--accent-soft`, `--warn` `#8a4f00` on `--warn-soft` `#fff5e5`, and `--focus` on `--surface`) are programmatically verified to meet WCAG 2.1 AA thresholds (`>= 4.5:1` for text, `>= 3.0:1` for UI focus indicators).
- **Canonical UI States & Form-State Preservation:** Supports `loading`, `empty`, `validation_error`, `success`, `permission_denied`, and `failure` states with `role="status"` / `role="alert"` and `aria-live` regions; preserves user form input on recoverable validation or network errors.
- **Responsive Breakpoints:** Tested for mobile staff (`375x812`), tablet check-in (`768x1024`), and desktop desk (`1280x800`) viewports with `@media (max-width: 640px)` spacing adjustments and horizontally scrollable `.table-wrap` containers.

### Environment & Installation View (`/ui/environment` — PR 1.19)
- **Purpose:** Operator-facing view displaying active environment profile, readiness badge (`READY` / `NOT READY`), secret-redacted configuration diagnostics, supported platform/runtime matrix, and step-by-step operator runbook.
- **Security Posture:** Never renders raw secrets (`SECRET_KEY`, DB credentials, or API tokens); uses `***REDACTED***` placeholders and semantic HTML tables with `.table-wrap` overflow handling.

## Security & Privacy Approval View (PR 1.20 — 9.2 `/ui/security-privacy`)
- **Route:** `/ui/security-privacy` (backed by `/api/v1/security-privacy/*`).
- **Header Bar:** Big Bear pine green (`--accent`) header displaying `PR 1.20 · 9.2 Security & Privacy Approval Governance`.
- **Live-Data Readiness Gate Banner:** Renders `--warn-soft` (`LIVE RECORDS BLOCKED`) with explicit blocker list until all external data flows (AI, email, SMS, hosting), encryption checks, MFA rules, independent security/privacy review, and written organizational leadership approval are satisfied, at which point it transitions to `--accent-soft` (`APPROVED FOR LIVE RECORDS`).
- **Governance Tables:** Displays Data Flows & Vendor/Subprocessor Review, Least-Privilege Roles & MFA Matrix, Encryption in Transit & At Rest posture, Threat Model Register, and Privacy Notice & Written Approvals register.


## Backup, Restore & Disaster Recovery View (PR 1.21 — 9.3 `/ui/backup-dr`)
- **Route:** `/ui/backup-dr` (backed by `/api/v1/backup-dr/*`).
- **Header Bar:** Big Bear pine green (`--accent`) header displaying `PR 1.21 · 9.3 Backup, Restore & Disaster Recovery` alongside a live backup health badge (`All Backups Healthy` in `--accent-soft` or active alert count in `--warn-soft`).
- **Environment Isolation Policy Banner:** Amber (`--warn` / `--warn-soft`) notice enforcing that real production backups are encrypted at rest and must never be copied or restored into `demo` or `development` environments.
- **KPI Summary Strip:** 5-card responsive grid showing Encrypted Backups, Verified Integrity, Failed / Corrupted, Restore Drills Passed, and Target RPO / RTO.
- **Operational Cards & Tables:**
  1. **Disaster Recovery Policy & Ownership Card:** Documents RPO, RTO, Restore Owner, Backup Schedule, Retention & Versioning policy, and Escalation Contacts.
  2. **Encrypted Backup Snapshots Table:** Lists backup ID, environment, encryption algorithm, least-privilege credential scope, retention/versioning, and verification badge.
  3. **Isolated Restore Drills Table:** Displays repeatable restore drill runs into `isolated_restore_drill`, elapsed time vs. RTO target, and pass/fail status.

## Monitoring, Alerts & Incident Response View (PR 1.22 — 9.4 `/ui/monitoring`)
- **Route:** `/ui/monitoring` (backed by `/api/v1/monitoring/*`).
- **Header Bar:** Big Bear pine green (`--accent`) header displaying `PR 1.22 · 9.4 Monitoring, Alerts & Incident Response` alongside a live Readiness status badge (`Ready (All Critical Healthy)` in `--accent-soft` or `Not Ready (Critical Failure)` in `--warn-soft`).
- **Redaction & Safe Error Callout:** `--accent-soft` callout documenting PII/credential redaction and `X-Correlation-ID` propagation on all requests.
- **KPI Summary Strip:** 5-card responsive metric grid showing Liveness, Healthy Dependencies, Open Alerts (`--warn` when non-zero), Active Incidents (`--warn` when non-zero), and Redacted Logs.
- **Operational Ownership & Support Process Card:** Displays named Primary and Backup Operational Owners, Security Escalation contact, support channel/hours, SLA response targets, and support intake steps.
- **Operational Tables:** Dependency Health, Operational Alerts (covering app failure, database exhaustion, backup failure, unusual auth activity, and delivery failures), Incident Runbooks (incident response, credential rotation, breach escalation, service recovery), Active & Recent Incidents, and Recent Redacted Structured Logs.

## Go-Live Gates & Release Certification View (PR 1.24 — `/ui/go-live`)
- **Route:** `/ui/go-live` (backed by `/api/v1/go-live/*` and `/api/v1/go-live/report.md`).
- **Header Bar:** Big Bear pine green (`--accent`) header displaying `PR 1.24 Go-Live Gates & Release Certification` alongside a live status badge (`GO-LIVE AUTHORIZED` in `--accent-soft` or `BLOCKED — DO NOT AUTHORIZE` in `--warn-soft`).
- **Open Release Blockers Banner:** Amber (`--warn` / `--warn-soft`) alert banner enumerating every unmet gate, unresolved critical/high security finding, missing owner, or missing leadership sign-off.
- **KPI Summary Strip:** 4-card responsive grid showing Gates Passed (`X / 11`), Open Blockers, Release Commit SHA, and Leadership Sign-Off status.
- **Release Certification & Mandatory Gates Table:** Displays environment, rollback/incident/recovery owners, rollback plan, known limitations, and the 11-gate evidence checklist.


## Migration & Onboarding View (PR 1.23 — 9.5 `/ui/migration-onboarding`)
- **Route:** `/ui/migration-onboarding` (backed by `/api/v1/migration-onboarding/*`).
- **Header Bar:** Big Bear pine green (`--accent`) header displaying `PR 1.23 · 9.5 Migration & Onboarding`.
- **Data Minimization & Preservation Policy Callout:** `--accent-soft` banner stating that only necessary historical personal information is imported, prohibited excess PII columns are blocked from mapping, and original records + SHA-256 checksums are preserved immutably for rollback and export.
- **KPI Summary Strip:** 4-card responsive grid showing Field Mappings, Migration Batches, Active Staff Accounts, and Admin Handover completion.
- **Operational Tables:** Field Mappings & PII Guardrails, Migration Batches (Sample Test, Approval & Rollback), Staff Accounts / Roles / Training / Offboarding, and Admin Handover Checklist.

## Mandatory Execution Rules & PR Governance View (PR 1.25 — `/ui/execution-rules`)
- **Route:** `/ui/execution-rules` (backed by `/api/v1/execution-rules/*`).
- **Header Bar:** Big Bear pine green (`--accent`) header displaying `PR 1.25 Mandatory Execution Rules`.
- **KPI Summary Strip:** 4-card responsive grid showing Canonical Rules (`10`), Evaluations Recorded, Compliant PRs, and Blocked PRs (`--warn` when non-zero).
- **Operational Tables:**
  1. **Mandatory Execution Rules Registry (Rules 1–10):** Lists rule number, canonical rule ID, title, category, and requirement text.
  2. **Recorded PR Compliance Evaluations:** Displays evaluation ID, PR code, branch name, score (`X/10`), status badge (`COMPLIANT` in `--accent-soft` vs `BLOCKED` in `--warn-soft`), and readiness label.


### Phase 0 Baseline, Discovery & CI View (`/ui/phase0-discovery`, PR 1.26)
- **Purpose:** Surfaces the Phase 0 baseline readiness summary (CI & Security Gate status, verified workflow counts, unresolved pantry leadership discovery questions), the Big Bear workflow-to-implementation mapping table, the pantry leadership discovery Q&A table, and the 6-layer test architecture & CI command catalog.
- **API Endpoints:** `/api/v1/phase0/summary`, `/api/v1/phase0/workflows`, `/api/v1/phase0/questions`, `/api/v1/phase0/test-layers`, `/api/v1/phase0/fixtures/fictional-seed`.

---

## Current-State Inventory & Big Bear Workflow Discovery (PR 1.27 / PR 00)

- **Route:** `GET /ui/discovery`
- **API Backing:** `/api/v1/discovery/summary`, `/api/v1/discovery/inventory`, `/api/v1/discovery/workflows`, `/api/v1/discovery/questions`
- **Purpose:** Displays live FastAPI route/UI inventory, the evidence-gated workflow-to-stack mapping (`verified`, `partial`, `broken`, `missing`, `not_applicable`), and Big Bear pantry leadership discovery questions with explicit approval tracking (no invented pantry decisions).
- **Layout & Tokens:** Uses the Harborlight neutral surface (`#f9fafb`), white summary cards (`#ffffff`, `1px solid #e5e7eb`, `8px` radius), and high-contrast tabular views (`#111827` text, `#f3f4f6` table headers) for scannable auditability.


## CI Recovery & Security Gate View (PR 1.28 — PR 01 `/ui/ci-recovery`)
- **Route:** `/ui/ci-recovery` (backed by `/api/v1/ci-recovery/*`).
- **Header & Status Badges:** Displays overall CI gate status (`PASS` / `DEGRADED` / `FAIL`), live Bandit B310 static scan status (`CLEAN` / `VIOLATION`), and static finding count using the civic pantry palette (`#F8FAF9` canvas, `#1B5E4A` pine badge, `#14231F` ink, `#D6E0DC` border).
- **Operational Tables:**
  1. **CI Pipeline Stages Table:** Lists all 7 required CI stages (`dependency_audit`, `bandit_security_scan`, `static_analysis_ruff`, `unit_integration_tests`, `postgres_migration_tests`, `docker_build`, `browser_e2e_tests`) with command, status, and commit SHA.
  2. **Recorded Findings & Root-Cause Dispositions Table:** Lists finding ID, rule ID, title, disposition (`fixed` / `narrowly_documented`), and evidence reference.


## Test Architecture & Regression Suite View (PR 1.29 — PR 02 `/ui/test-architecture`)
- **Route:** `GET /ui/test-architecture` (backed by `/api/v1/test-architecture/*`).
- **Purpose:** Displays all 7 test layers (`unit`, `service`, `api`, `db`, `e2e`, `security`, `regression`) with their stable `pytest -m <layer>` commands, CI job separation, PostgreSQL concurrency/RLS requirements, deterministic fictional pantry seed summary (zero real PII), critical workflow API/DB/Browser E2E evidence matrix, and registered regression suite entries.
- **Layout & Tokens:** Clean tabular layout using neutral slate surfaces (`#f3f4f6` headers, `#d1d5db` borders, `#1f2937` ink) with monospace command badges for rapid operator verification.


## Phase 1 — Identity, Intake & Case Management View (`/ui/phase1`, PR 1.30)

- **Route:** `GET /ui/phase1`
- **Purpose:** Unified governance and operational readiness view covering PR 03 (household identity, privacy-minimized fields, no-silent-merge, retention), PR 04 (staff/public intake completion and enumeration prevention), and PR 05 (case lifecycle, queues, and advisory-only AI enforcement).
- **Tokens & Accessibility:** Uses Deep Harbor Slate (`#1B365D`) header banner, Warm Sand (`#F7F5F0`) canvas background, white bordered cards (`#FFFFFF` / `#E2E8F0`), high-contrast status pills (`#DCFCE7`/`#166534` pass, `#E0F2FE`/`#075985` approved fields, `#FEE2E2`/`#991B1B` prohibited PII), and semantic HTML tables/landmarks.

## Household Identity, Privacy-Minimized Records & Duplicate Handling View (PR 1.31 — PR 03 `/ui/household-identity`)
- **Route:** `/ui/household-identity` (backed by `/api/v1/household-identity/*`).
- **Layout:** Responsive 3-card operational grid reusing the civic pantry tokens (`--bg`, `--surface`, `--border`, `--accent`, `--accent-soft`, `--warn`, `--warn-soft`):
  1. **Privacy-Minimized Data Policy Card:** Displays policy version, 365-day retention window, pine-green chips for approved pantry fields, and amber warning chips for prohibited sensitive fields rejected by the API.
  2. **Duplicate Warnings & Reviewed Merge Card:** Surfaces the amber `No Silent Merge` guarantee banner and lists the two-step merge proposal, coordinator review, and audited correction endpoints.
  3. **Retention, Export & Access Controls Card:** Summarizes strict role/tenant isolation and lists tenant-scoped search, privacy-minimized JSON export, retention anonymization/deletion, and immutable identity audit endpoints.

## Assessment, Assignment & Case Lifecycle View (PR 1.33 / PR 05 `/ui/cases`)
- **Route:** `/ui/cases` (accepts optional `?queue=unassigned|urgent|overdue|waiting`, backed by `/api/v1/cases/*`).
- **Header & Policy Banner:** Displays `Assessment & Case Lifecycle` (`PR 1.33 / PR 05 · Case Lifecycle`) with a persistent Human-in-the-Loop Policy banner confirming that AI recommendations are strictly advisory.
- **Interactive Queue Filter Cards:** 4-column responsive KPI strip (`Unassigned`, `Urgent`, `Overdue`, `Waiting (Info Needed)`) linking directly to filtered queue views with a `Show All Cases` reset control.
- **Active Cases Table:** Displays Case ID, privacy-minimized Household Ref, Status badge, Priority badge, Eligibility decision, Assigned To, and AI Advisory count badge.


## Inventory Ledger & Transaction Integrity View (PR 1.35 — PR 06 `/ui/inventory/integrity`)
- **Route:** `/ui/inventory/integrity` (backed by `/api/v1/inventory/integrity/*` and linked to `/ui/inventory`).
- **Header Bar:** Big Bear pine green (`--accent`) header displaying `PR 1.35 · PR 06 Inventory Ledger & Transaction Integrity` with a direct link to `/ui/inventory`.
- **Transaction Integrity Summary:** 4-card KPI grid (Tracked Items, Ledger Movements, Idempotency Keys, Reconciliation Discrepancies) alongside an `INTEGRITY PASS` (`--accent-soft`) or `INTEGRITY VIOLATION` (`--warn-soft`) badge.
- **ACID & Ledger Invariant Checks Table:** Verifies non-negative / no over-reservation balances, 100% actor attribution, manual movement documentation, transfer symmetry, and full ledger reconciliation.
- **Low-Stock Threshold Alerts & Canonical Taxonomy:** Displays items at or below `min_threshold` and lists all canonical movement types and reason codes.


### Intake Workflow Completion View (`/ui/intake-workflow` — PR 1.32 / PR 04)
- **Public Privacy Notice Banner:** Displays versioned privacy notice (`2026-04-v1`) with high-contrast left border accent (`#1d4ed8` on `#eff6ff`) and mandatory acknowledgement checkbox.
- **Public Intake Form:** Privacy-minimized fields (`primary_name`, `household_size`, `phone`, `email`, `category`, `urgency`) plus hidden anti-spam honeypot (`website_url`) and enumeration-safe confirmation receipts.
- **Staff Intake & Review Reference:** Lists staff draft/submit, missing-information request, and household linking endpoints with role and tenant isolation.


## Phase 2 — Inventory, Food Safety & Donations View (PR 1.34 `/ui/phase2-inventory-safety-donations`)
- **Route:** `GET /ui/phase2-inventory-safety-donations` (backed by `/api/v1/phase2/*`).
- **Purpose:** Unified operational governance view covering PR 06 (canonical on-hand/reserved/available ledger & reconciliation), PR 07 (lots, expiry, quarantine, FEFO picking, and recall traceability), and PR 08 (idempotent donation receiving, rejected stock isolation, and non-accounting monetary donation logs).
- **Layout & Tokens:** Responsive summary KPI cards (`Ledger Status`, `Active Lots`, `Donations Logged`, `Reservations`, `Monetary Logs`) over `#f8fafc` canvas with `#ffffff` bordered cards (`#e2e8f0`) and semantic HTML tables for Phase 2 governance controls and canonical SKU reconciliation.


## PR 1.36 (PR 07) — Lots, Expiration, Quarantine & Recalls UI (`/ui/food-safety`)
- **View:** `/ui/food-safety` (`app/ui_food_safety.py`)
- **Updates:** Added the **Expiring Soon (7-Day FEFO Watch)** card ordered by earliest expiry, surfacing days remaining and separately counting allocatable lots with unknown expiry dates without fabricating dates. Preserves the forest-green (`#1f5c3a`) and amber-warning (`#9a5b00`) badge system for held/quarantined, expired, and recalled lots.


## PR 1.37 (PR 08) — Donation Receiving & Inventory Posting UI (`/ui/donation-receiving`)
- **Route:** `GET /ui/donation-receiving` (backed by `/api/v1/donation-receiving/*` and `InventoryLedger`).
- **Purpose:** Operational dashboard for in-kind donation receiving, acceptance/rejection/partial acceptance tracking, exactly-once inventory posting reconciliation, and explicit non-accounting monetary donation boundary notice.
- **Layout & Tokens:** Neutral slate canvas (`#f8fafc`), bordered white cards (`#ffffff` / `#cbd5e1`), amber finance-boundary notice banner (`#fef3c7` / `#f59e0b`), and semantic HTML receipts table displaying receipt ID, donor/source, date, receiver, lifecycle status, accepted/received quantities, and rejected quantities.


## PR 1.38 (PR 09) — Purchasing, Suppliers & Restocking (Conditional) UI (`/ui/purchasing`)
- **Route:** `GET /ui/purchasing` (backed by `/api/v1/purchasing/*`).
- **Header Bar:** Big Bear pine green (`--accent`: `#1f5c3a`) header displaying `PR 1.38 · PR 09 Purchasing, Suppliers & Restocking (Conditional)` alongside the live discovery-confirmation gate badge.
- **Finance Boundary & Authorization Banner:** Amber (`--warn` / `--warn-soft`) callout explicitly documenting the operational-only finance boundary (excluding accounting/AP/tax) and enforcing that automatic purchasing is disabled.
- **KPI Strip & Operational Tables:** 5-card KPI grid (Active Suppliers, Open POs, Pending Approval, One-Time Stock Postings, Advisory Reorder Alerts) followed by Advisory Reorder Suggestions, Supplier Directory, and Traceable Purchase & Receiving History tables.


### Phase 3 — Distribution & Fulfillment Dashboard (`/ui/phase3-distribution-fulfillment`, PR 1.39)
- **Purpose:** Unified staff operations and governance view for PR 10 (sessions, appointment capacity, waitlist, walk-ins, and reservation release), PR 11 (reusable package templates, staff-approved allocations, and atomic stock reservations), PR 12 (idempotent full/partial fulfillment, unmet need follow-up, and printable manifests), and conditional PR 13 (role-scoped delivery tasks and food rescue stock posting).
- **Layout & Tokens:** Neutral slate canvas (`#f8fafc`), bordered white metric cards (`#ffffff` / `#cbd5e1`), responsive auto-fit summary grid (inventory reconciliation status, sessions, appointments, allocations, fulfillments, deliveries, food rescues), and semantic HTML tables for Phase 3 governance controls and distribution stock reconciliation.

## Distribution Sessions, Appointment Capacity & Walk-Ins View (PR 1.40 — PR 10 `/ui/distribution`)
- **Route:** `GET /ui/distribution` (backed by `/api/v1/distribution/dashboard`, `/api/v1/distribution/sessions`, `/api/v1/distribution/sessions/{id}/waitlist`, and `/api/v1/distribution/reservations/audit`).
- **Header Bar:** Big Bear pine green (`--accent`) header displaying `PR 1.40 · Distribution Sessions, Capacity & Walk-Ins`.
- **Staff Operational Dashboard Card:** Displays Open Sessions, Booked / Capacity, Walk-Ins, Checked-In, Waitlist Waiting, and live Reservation Integrity (`Clean (0 orphans)` vs `Discrepancy Detected`).
- **Sessions & Capacity Table:** Shows session name, date, time window, service model (`hybrid`, `appointments_only`, `walk_in_only`), booked/capacity with walk-in and waitlist counts, and printable manifest link.
