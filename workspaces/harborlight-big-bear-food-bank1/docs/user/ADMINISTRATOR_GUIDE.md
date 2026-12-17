# Harborlight — Big Bear Food Bank: Administrator Guide

**Applies to:** Organization Administrator / Pantry Director  
**PR Reference:** PR QA-41 — Training, Documentation and Onboarding

---

## 1. Administrator Onboarding

Before opening Harborlight for daily food bank operations, the Organization Administrator completes initial tenant setup and verifies system health.

### Initial Verification Checklist
1. Confirm the platform is online by opening `/health` (returns `{"status": "ok"}`) and reviewing `/monitoring` (`/ui/monitoring`).
2. Open the main operations hub at `/` (or `/ui`) and verify navigation links for Intake, Inventory, Distribution, Donations, Referrals, Training, Compliance, Reporting, Monitoring, Security, and Disaster Recovery.
3. Review organization configuration via `/api/v1/organization` (sites, operating hours, distribution schedules, and service area).
4. Confirm backup and disaster recovery readiness in `/disaster-recovery` (`/ui/disaster-recovery`).

---

## 2. Organization & Site Configuration

Use `/api/v1/organization` to maintain authoritative Big Bear Food Bank settings:
- **Organization Profile:** Legal name, contact email/phone, and CAPSBC/TEFAP partner identifiers.
- **Sites & Locations:** Primary pantry site, storage areas (ambient, refrigerated, frozen), and check-in stations.
- **Distribution Schedules:** Standard walk-in sign-up windows (e.g., 9:00 AM–11:00 AM) and weekly distribution days.

---

## 3. Staff Account Onboarding & Role Assignment

Harborlight enforces **least-privilege role-based access control (RBAC)** aligned with `docs/production/BIG_BEAR_ROLE_MATRIX.md`.

### Operational Roles
| Role | Primary Access | Restricted Actions |
|---|---|---|
| **Organization Administrator / Pantry Director** | Full configuration, role management, compliance exports, audit logs, security | Must log reason codes for policy overrides |
| **Distribution Coordinator / Shift Lead** | `/distributions`, `/intake`, session open/close, substitutions, daily reconciliation | Cannot alter global security/tenant config |
| **Intake Volunteer / Check-In Staff** | `/intake` (`/ui/intake`), household lookup & check-in | No bulk PII export, no admin config |
| **Inventory & Receiving Specialist** | `/api/v1/inventory`, `/donations`, receiving, lot/expiration tracking, FEFO pulls | No household PII export |
| **Food Safety Lead** | `/api/v1/food-safety`, temperature logs, quarantine & recall management | No tenant admin config |
| **Packing & Distribution Volunteer** | `/distributions` (`/ui/distributions`), assigned package fulfillment | No PII export, no session overrides |
| **Compliance / Reporting Auditor (Read-Only)** | `/compliance`, `/reporting` (`/ui/reporting`), aggregate reports & audit trails | Read-only; no mutations |

### Role Assignment Procedure
1. Verify the staff member or volunteer has completed required onboarding modules in `/training` (`/ui/training`).
2. Assign the minimum role required for their shift duties via `/security` (`/ui/security` / `/api/v1/security`).
3. Confirm separation of duties: check-in and packing volunteers must never be granted bulk household export or administrative override permissions.
4. Deactivate or downgrade accounts immediately when a volunteer or staff member rotates off duty.

---

## 4. Compliance, Reporting & Security Oversight

- **Compliance (`/compliance`, `/api/v1/compliance`):** Track TEFAP/CAPSBC requirements, documentation completeness, and audit readiness.
- **Reporting (`/reporting`, `/ui/reporting`, `/api/v1/reports`):** Generate monthly aggregate household, poundage, and distribution summaries without exposing raw PII.
- **Security (`/security`, `/ui/security`, `/api/v1/security`):** Review access logs, failed login attempts, and policy override audit trails.
- **Communications (`/communications`, `/ui/communications`):** Publish operational announcements and emergency schedule changes.

---

## 5. Escalation & Emergency Readiness

Administrators are the primary escalation point for:
- Security or unauthorized access incidents.
- Food safety recalls or cold-chain failures (see `docs/user/EMERGENCY_PROCEDURES.md`).
- System outages requiring paper fallback and disaster recovery activation (`/disaster-recovery`).
