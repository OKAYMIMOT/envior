# Big Bear Food Bank — Role Matrix (PR QA-23)

> **Status:** Operational Discovery Baseline (Phase B — PR QA-23)  
> **Note:** Role assignments below distinguish standard food pantry operational roles from organization-confirmed staffing (`[UNVERIFIED — REQUIRES ORG CONFIRMATION]`).

## 1. Operational Roles & Responsibilities

| Role | Primary Responsibilities | System Permissions (Proposed) | Verification Status |
|---|---|---|---|
| **Organization Administrator / Pantry Director** | Manage org profile, sites, schedules, compliance exports, staff roles, policy overrides | Full tenant admin, configuration, audit log read, compliance export | `[UNVERIFIED — REQUIRES ORG CONFIRMATION]` |
| **Distribution Coordinator / Shift Lead** | Open/close distribution sessions, manage waitlist, approve substitutions/overrides, reconcile daily totals | Session management, intake review, package override, daily reconciliation | `[UNVERIFIED — REQUIRES ORG CONFIRMATION]` |
| **Intake Volunteer / Check-In Staff** | Greet households, perform walk-in sign-up (~9:00 AM–11:00 AM windows), look up returning households, record household size | Create/lookup household (minimal PII), create visit/request, no bulk export | `[PUBLICLY DOCUMENTED]` (sign-up windows exist) / `[UNVERIFIED — REQUIRES ORG CONFIRMATION]` (exact permissions) |
| **Inventory & Receiving Specialist** | Receive CAPSBC deliveries and local donations, weigh/categorize items, record lot/expiration dates, execute FEFO pulls | Inventory receive, adjust, transfer, quarantine flag, stock count | `[UNVERIFIED — REQUIRES ORG CONFIRMATION]` |
| **Food Safety Lead** | Log refrigerator/freezer temperatures, perform receiving/storage inspections, manage recalls & quarantine | Temperature logs, corrective actions, quarantine/recall release | `[UNVERIFIED — REQUIRES ORG CONFIRMATION]` |
| **Packing & Distribution Volunteer** | Assemble household packages, mark distributions complete, record substitutions | Read assigned distribution queue, mark fulfilled, no PII export | `[UNVERIFIED — REQUIRES ORG CONFIRMATION]` |
| **Compliance / Reporting Auditor (Read-Only)** | Review TEFAP/CAPSBC monthly summaries, temperature logs, and audit trails | Read-only access to aggregate reports and audit logs (no raw PII unless authorized) | `[UNVERIFIED — REQUIRES ORG CONFIRMATION]` |

## 2. Separation of Duties & Privacy Controls

- **Least Privilege:** Volunteers at check-in and packing stations must not have access to bulk household exports, system configuration, or administrative audit overrides (`[UNVERIFIED — REQUIRES ORG CONFIRMATION]` — recommended security baseline).
- **Auditability:** All manual overrides (e.g., frequency exceptions, quarantine release, inventory adjustments) require an authenticated user ID, timestamp, and reason code.

## 3. Open Questions for Organization Confirmation

1. How many paid staff vs. rotating volunteers operate on peak distribution days (e.g., Thursdays and Wednesdays)?
2. Do volunteers share a kiosk tablet at check-in, or does each volunteer have an individual login?
3. Who is authorized to sign off on CAPSBC/TEFAP monthly compliance reports?
