# Harborlight — Big Bear Food Bank: Staff Guide

**Applies to:** All Big Bear Food Bank Staff & Shift Leads  
**PR Reference:** PR QA-41 — Training, Documentation and Onboarding

---

## 1. Staff Account Onboarding

Every new staff member must complete these steps before operating Harborlight during a live distribution:

1. **Account Activation:** Obtain your individual Harborlight account from the Organization Administrator. Do not share credentials between staff members.
2. **Role Verification:** Confirm your assigned role matches your operational duties (e.g., Distribution Coordinator, Intake Staff, Inventory Specialist, Food Safety Lead).
3. **Training Completion:** Open `/training` (`/ui/training`) and complete your assigned onboarding and food safety modules.
4. **Onboarding Hub:** Review your role checklist at `/onboarding` (`/ui/onboarding`).

---

## 2. Navigating the Harborlight Interface

| Module | UI Route | API Prefix | Purpose |
|---|---|---|---|
| **Operations Home** | `/` or `/ui` | `/health` | Central hub and quick navigation |
| **Intake & Check-In** | `/intake` (`/ui/intake`) | `/api/v1/intake`, `/api/v1/households` | Household registration and visit check-in |
| **Inventory & Receiving** | `/donations` | `/api/v1/inventory`, `/api/v1/donations` | Receiving, lot tracking, FEFO, donor logs |
| **Distributions** | `/distributions` (`/ui/distributions`) | `/api/v1/distributions` | Session management, package fulfillment |
| **Referrals** | `/referrals` | `/api/v1/referrals`, `/api/v1/partners` | Partner referrals and warm handoffs |
| **Training & Onboarding** | `/training` (`/ui/training`), `/onboarding` | `/api/v1/training`, `/api/v1/onboarding` | Staff/volunteer training and user guides |
| **Compliance & Reporting** | `/compliance`, `/reporting` | `/api/v1/compliance`, `/api/v1/reports` | CAPSBC/TEFAP compliance and summaries |
| **Monitoring & DR** | `/monitoring`, `/disaster-recovery` | `/api/v1/monitoring`, `/api/v1/disaster-recovery` | System health, alerts, and recovery |

---

## 3. Daily Shift Workflow

### Pre-Opening (30 Minutes Before Service)
1. Check `/health` and `/monitoring` to confirm Harborlight is healthy.
2. Verify refrigerator and freezer temperature logs are recorded via `/api/v1/food-safety`.
3. Confirm available inventory and FEFO pull lists in `/api/v1/inventory`.
4. Open the day's distribution session in `/distributions` (`/ui/distributions`).

### During Service
1. Check in arriving households in `/intake` (`/ui/intake`).
2. Assemble and fulfill household packages in `/distributions` (`/ui/distributions`).
3. Log any substitutions or frequency exceptions with a required reason code.
4. Record partner referrals in `/referrals` when households need wrap-around services.

### End-of-Day Reconciliation
1. Close the active distribution session in `/distributions`.
2. Reconcile distributed package counts against remaining inventory.
3. Review daily summary metrics in `/reporting` (`/ui/reporting`).
4. Report any discrepancies or equipment issues to the Pantry Director.

---

## 4. Privacy & Data Handling

- Collect only the minimum household information required for service and CAPSBC/TEFAP reporting.
- Never photograph, export, or write down household personal data on unsecured personal devices.
- Lock your workstation or sign out whenever stepping away from the check-in desk.
