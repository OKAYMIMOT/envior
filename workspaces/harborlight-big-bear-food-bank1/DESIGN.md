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

## 4. Referral & Partner Management View (`/referrals` — PR QA-32)
- **Role Selector & Refresh Header:** Allows testing/operating under RBAC roles (`case_manager`, `admin`, `staff`, `intake_worker`, `readonly`, `volunteer`) with immediate permission feedback.
- **Create Referral Card:** Captures household ID, client name, partner, referral category, follow-up date, staff assignment, and explicit client consent / external sharing toggle.
- **Partner Directory Card:** Lists active external partners, supported referral categories, primary contact, and status badge.
- **Active & Closed Referrals Table:** Tracks referral ID, client/household, partner, category, lifecycle status badge, follow-up date, assigned staff, and consent state.
- **Donor & Donation Management View (`/donations`, PR QA-31):** Uses the same dark operational design tokens (`--bg`, `--surface`, `--primary`, `--success`, `--warning`). Provides side-by-side **Register Donor** (isolated donor registry separated from household intake records) and **Record Donation** (food, non-food, monetary with source tracking and explicit non-tax-advice disclaimer) cards, plus a **Donations & Inventory Reconciliation** summary and table.

## 4. Distribution Package Builder View (PR QA-28 — `/distributions`, `/ui/distributions`)
- **Theme Alignment:** Reuses the dark operational theme tokens (`--bg: #0f172a`, `--surface: #1e293b`, `--primary: #38bdf8`, `--success: #22c55e`, `--warning: #f59e0b`, `--danger: #ef4444`).
- **Action Grid (`grid-2`):** Side-by-side operational cards for **Prepare Household Package** (event, household ID/size, optional template or custom SKU, FEFO reservation) and **Event Reconciliation** (end-of-event summary report).
- **Distribution Packages Table:** Displays prepared, completed, partially completed, and cancelled household packages with shortage indicators and inline **Complete** / **Cancel** actions.
- **Compliance Support View (`/compliance`, PR QA-29):** Reuses the same dark operational design tokens (`--bg`, `--surface`, `--border`, `--primary`, `--success`, `--warning`) with an explicit non-legal-certification operational notice banner, Program Applicability & Agreements table, Requirement-to-Feature Mapping table, Required Notices verification table, and one-click JSON/CSV audit export actions.


## 4. Staff & Volunteer Training Management UI (PR QA-30)
- **Routes:** `/training`, `/ui/training`
- **Privacy Minimization:** Displays operational personnel identity (`person_id`, `display_name`, `person_type`, `role`, `active`) and training/reminder status without exposing personal contact details (`email`, `phone`, `emergency_contact`).
- **Components:**
  - **Register Staff / Volunteer Card:** Quick creation form for staff and volunteer operational profiles.
  - **Log Training Record Card:** Records training title, category (`food_safety`, `civil_rights`, `intake_privacy`, `inventory_fefo`, `safety_emergency`, `orientation`), completion date, and optional expiration date.
  - **Personnel Directory Table:** Privacy-minimized table of active/inactive staff and volunteers.
  - **Training Reminders Table:** Color-coded badges (`expired` danger, `expiring_soon` / `missing_required` warning) for operational readiness monitoring.

## 5. Operational Monitoring & Alerting View (PR QA-36 — `/monitoring`, `/ui/monitoring`)
- **Theme Alignment:** Reuses the dark operational theme tokens (`--bg: #0f172a`, `--surface: #1e293b`, `--primary: #38bdf8`, `--success: #22c55e`, `--warning: #f59e0b`, `--danger: #ef4444`).
- **Privacy Safeguard Banner:** Explicitly states that all alerts and telemetry are automatically sanitized to redact beneficiary PII.
- **System Health Overview (`grid-3`):** Displays Overall Status badge, Open/Critical alert counts, and Application Latency p95 (ms).
- **Subsystem Health Probes Table:** Live status table across all 9 monitoring domains (application, database, api_errors, background_tasks, auth_failures, backups, resources, integrations, latency).
- **Administrative Alerts Table:** Lists PII-sanitized alerts with severity/status badges and inline **Acknowledge** and **Resolve** actions.

## 5. AI Operations Assistant View (PR QA-34 — `/ai`, `/ui/ai`)
- **Theme Alignment:** Uses the dark operational design tokens (`--bg: #0f172a`, `--surface: #1e293b`, `--primary: #38bdf8`, `--success: #22c55e`, `--warning: #f59e0b`, `--danger: #ef4444`).
- **Role Selector & Safety Banner:** Header RBAC role selector (`staff`, `admin`, `case_manager`, `intake_worker`, `volunteer`, `readonly`) and persistent governance banner confirming the AI cannot independently approve assistance, distribute resources, modify inventory, or send external communications.
- **Action Grid (`grid-2`):** Side-by-side **Operational Query Assistant** (read-only inventory, distribution, staff task, and operational report queries) and **Intake Extraction & Missing Info** (with automatic PII minimization prior to model processing).
- **Human-Approval Action Proposals Table:** Lists proposed operational mutations awaiting explicit human staff/admin approval or rejection.
- **AI Operations Audit Trail Table:** Displays reverse-chronological audit records including actor, action, outcome badge, PII redaction count, and sanitized details.

## 5. Communication & Notification Center View (PR QA-33 — `/communications`, `/ui/communications`)
- **Theme Alignment:** Uses the shared dark operational design tokens (`--bg`, `--surface`, `--border`, `--primary`, `--success`, `--warning`, `--danger`).
- **Role Selector & Refresh Header:** Supports RBAC testing/operation (`admin`, `staff`, `case_manager`, `volunteer`, `readonly`).
- **Send Communication Card:** Supports `email`, `sms`, and `internal` channels with explicit `Test Mode` toggle to prevent unintended external provider calls.
- **Provider Configuration Table:** Displays channel approval, enabled status, provider name, and test mode state.
- **Communication History & Delivery Tracking Table:** Lists delivery status badges (`sent`, `delivered`, `test_sent`, `failed`, `suppressed`), attempt counts, and inline **Retry** actions for failed deliveries.

## 6. Security & Privacy Governance View (PR QA-38 — `/security`, `/ui/security`)
- **Theme Alignment:** Uses the shared dark operational design tokens (`--bg: #0f172a`, `--surface: #1e293b`, `--border: #475569`, `--primary: #38bdf8`, `--success: #22c55e`, `--warning: #f59e0b`, `--danger: #ef4444`).
- **Role Selector & Release Readiness Banner:** Supports RBAC testing/operation (`admin`, `security_officer`, `staff`, `readonly`) and surfaces live release-blocking status (`RELEASE READY` vs. `RELEASE BLOCKED` with explicit blocking reasons).
- **Action Grid (`grid-2`):** Side-by-side **Log Security / Privacy Finding** and **Sensitive-Data Redaction Tester** (SSN, email, phone, API secrets, card numbers).
- **Governance Tables:** Displays Security & Privacy Findings with severity badges, Data Retention Policies, and the Tamper-Evident Hash-Chained Security Audit Log.

## 6. Disaster Recovery & Operational Continuity View (PR QA-37 — `/disaster-recovery`, `/ui/disaster-recovery`)
- **Theme Alignment:** Reuses the shared dark operational design tokens (`--bg`, `--surface`, `--border`, `--primary`, `--success`, `--warning`, `--danger`).
- **Header Actions:** One-click **Create Encrypted Backup**, **Run Isolated Recovery Drill**, and **Refresh Data** controls with accessible `role="status"` feedback banner.
- **Recovery Objectives & Escalation Grid (`grid-2`):** Displays proposed RTO/RPO/retention targets with organizational approval badge (`pending_org_approval` vs `approved`) alongside the 3-tier Incident Escalation Matrix.
- **Encrypted Backups, Drills & Fallback Tables:** Lists encrypted backup artifacts and integrity statuses, isolated recovery drill results (actual RTO vs target), and manual operational fallback procedures.


## Reporting & Management Dashboard UI (PR QA-35 — `/ui/reporting`)

- **Route:** `/ui/reporting` (alias `/reporting`), backed by `/api/v1/reports/*`.
- **Design Tokens:** Reuses the Harborlight palette (`--primary: #0f4c81`, `--bg: #f6f8fa`, `--surface: #ffffff`, `--border: #d0d7de`, `--success: #1a7f37`, `--warning: #9a6700`, `--danger: #cf222e`).
- **Filter & Export Toolbar:** Date range filters (`start_date`, `end_date`), export scope selector (`dashboard` or individual domain reports), role selector (`X-User-Role`), and authorized **Export CSV** / **Export PDF** actions.
- **Executive KPI Grid:** Real-time reconciled cards for Households, Distributions, Assistance Requests, Inventory On Hand, Donations, Volunteers, Food Waste, and Referrals.
- **Outstanding Tasks Table:** Displays prioritized, PII-free actionable tasks across intake, distributions, referrals, inventory, and volunteer training.

## 7. Big Bear Staff Home & Accessibility Hub (PR QA-40 — `/staff`, `/ui/staff`)
- **Theme Alignment:** Reuses the high-contrast dark operational palette (`--bg: #0f172a`, `--surface: #1e293b`, `--border: #475569`, `--text: #f8fafc`, `--muted: #cbd5e1`, `--primary: #38bdf8`, `--success: #22c55e`, `--danger: #ef4444`) with `3px solid #38bdf8` `:focus-visible` outlines.
- **Simplified Role-Based Navigation:** Limits primary `<nav aria-label="Primary staff navigation">` to 4–6 plain-language destinations per role with keyboard shortcut hints (`Alt+1`–`Alt+6`).
- **Accessibility & Responsive Design:** Includes a skip-to-main-content link (`#main-content`), `lang="en"`, explicit `<label for=...>` and `aria-describedby` hints, `role="status"` (`aria-live="polite"`) and `role="alert"` banners, `aria-busy` loading states, `44px` minimum touch targets, and single-column stacking below `768px`.
- **Smart Defaults & Plain-Language Feedback:** Quick Check-In form pre-fills today's date, `Big Bear Main Pantry`, and `household_size = 1`, backed by `/api/v1/staff-ux/*` plain-language error and confirmation endpoints.


## Production Deployment Infrastructure UI (`/ui/deployment`) — PR QA-39
- **Header Banner:** Deep slate (`#1e3a5f`) banner with white typography displaying the Production Deployment Infrastructure title and Big Bear Food Bank context.
- **Environment Cards Grid:** Responsive card grid for `staging` and `production` tiers showing active version, base URL, replica count, TLS enforcement, KMS provider, and serving/maintenance mode.
- **Pre-flight Readiness Table:** Live readiness badge (`READY` / `NOT READY`) and check-by-check table verifying `Dockerfile`, `docker-compose.prod.yml`, deployment guide, TLS enforcement, KMS secrets metadata, replica redundancy, and maintenance mode.
- **Recent Releases & Secrets Metadata Tables:** Clean tabular views for release/rollback history and KMS secret rotation policies (never exposing raw secret values).

## 8. Big Bear Operational Acceptance Testing View (PR QA-42 — `/acceptance`, `/ui/acceptance`)
- **Theme Alignment:** Reuses the shared dark operational design tokens (`--bg: #0f172a`, `--surface: #1e293b`, `--border: #475569`, `--primary: #38bdf8`, `--success: #22c55e`, `--warning: #f59e0b`, `--danger: #ef4444`).
- **Header Actions & Status Banner:** One-click **Verify Mounted Workflows** and **Refresh Data** controls with an accessible `role="status"` (`aria-live="polite"`) readiness banner.
- **Acceptance Readiness Overview (`grid-4`):** Summarizes Overall Status badge (`in_progress`, `blocked`, `ready_for_signoff`, `accepted`), Workflows Passed count (`X / 14`), Open Blockers count, and Staff Feedback count.
- **14-Domain Operational Workflow Verification Table:** Tracks all 14 Big Bear Food Bank operational domains (operational requirements, org config, household intake, assistance management, inventory, food safety, distribution, volunteer operations, donor operations, referrals, communications, reporting, AI assistant permissions, administrative controls).
- **Staff Feedback, Blocker Tracker & Organizational Sign-Off:** Side-by-side forms for recording staff feedback and formal Big Bear Food Bank organizational acceptance sign-off (blocked until all 14 domains pass and zero blockers remain open), plus an Acceptance Blockers table.


### Onboarding & Documentation Portal (`/onboarding`, `/ui/onboarding`) — PR QA-41
- **User Documentation Guide Grid:** Card grid displaying all 8 role-specific Big Bear Food Bank user guides (`docs/user/*.md`) with availability badges, target audience, primary routes, and direct JSON API links (`/api/v1/onboarding/guides/{slug}`).
- **Role Onboarding Checklists:** Ordered step-by-step checklists for Administrator, Staff, Intake, Inventory, Distribution, and Volunteer onboarding.
- **Navigation Header:** Dark slate header (`#0f172a`) with quick links to Home (`/`), Intake (`/intake`), Distributions (`/distributions`), Training (`/training`), Monitoring (`/monitoring`), and Disaster Recovery (`/disaster-recovery`).


## 10. Controlled Production Pilot View (PR QA-44 — `/pilot`, `/ui/pilot`)
- **Theme Alignment:** Reuses the shared dark operational design tokens (`--bg: #0f172a`, `--surface: #1e293b`, `--border: #475569`, `--primary: #38bdf8`, `--success: #22c55e`, `--warning: #f59e0b`, `--danger: #ef4444`).
- **Parallel Pilot Safeguard Banner:** Persistent warning banner confirming Harborlight is in controlled parallel pilot mode and is NOT automatically the organization's sole system of record.
- **Pilot Governance KPI Grid (`grid-4`):** Displays Pilot Stage, Prerequisites Verified, Legacy Match Rate (%), and Management Decision (`pending`, `continue`, `expand`, `pause`).
- **Action Grid (`grid-2`):** Side-by-side **Organizational Authorization** (with Launch Controlled Pilot action) and **Management Pilot Decision** cards.
- **Operational Tables:** Displays Prerequisites status, Parallel Record Comparisons (Harborlight vs. Existing Process), and Tracked Errors & Usability Issues.


---

## Pantry-Day Simulation View (`/simulation`, `/ui/simulation`) — PR QA-43
- **Purpose:** Provides Big Bear Food Bank leadership and QA reviewers with a live, integrated 28-step Pantry-Day Simulation dashboard.
- **Layout:** Summary KPI strip (Workflow Steps, Assertions, Audit Entries, Backup & Recovery), Database/Inventory/Audit Assertions table, and 28-Step Integrated Execution Log table.
- **Tokens:** Uses the Harborlight Slate/Navy palette (`#1e3a5f`, `#0f172a`, `#f8fafc`, `#e2e8f0`) with high-contrast pass/fail status pills (`#dcfce7`/`#166534` and `#fee2e2`/`#991b1b`).


---

## PR QA-45 — Final Production Readiness Certification UI (`/ui/certification`)

- **Route:** `GET /ui/certification` (mounted via `app/certification_ui.py`)
- **API Backing:** `GET /api/v1/certification/summary`, `GET /api/v1/certification/report/markdown`
- **Layout:**
  - Header bar with Candidate Commit SHA, Deployment Environment, Final Recommendation badge (`GO`, `CONDITIONAL_GO`, `BLOCKED_PENDING_APPROVAL`, `NO_GO`), and Markdown Report download link.
  - 3-column responsive grid distinguishing **Technical Readiness**, **Operational Readiness**, and **Organizational Authorization** with independent status counts (`PASS`, `FAIL`, `BLOCKED`, `NOT VERIFIED`, `NOT APPLICABLE`).
  - Consolidated Evidence Matrix table, Outstanding Risks table, and External Approvals table.
- **Status Badges:** High-contrast pill badges (`#dcfce7/#166534` PASS, `#fee2e2/#991b1b` FAIL, `#ffedd5/#9a3412` BLOCKED, `#fef9c3/#854d0e` NOT VERIFIED, `#f1f5f9/#475569` NOT APPLICABLE).
