# Business Continuity Plan — Harborlight (Big Bear Food Bank)

**PR Reference:** PR QA-37 — Disaster Recovery and Operational Continuity

## 1. Operational Continuity Objective
Ensure Big Bear Food Bank can continue serving households safely and accurately during any Harborlight application, database, network, or power disruption, with deterministic post-outage reconciliation.

## 2. Manual Fallback Procedures
| Procedure ID | Workflow | Manual Fallback | Post-Recovery Reconciliation | Max Offline Window |
|---|---|---|---|---|
| **FB-INTAKE-01** | Household Intake & Check-In | Switch to printed Big Bear Paper Intake Log sheets stored in locked front-desk binder. | Transcribe paper sheets into Harborlight within 24 hours of restoration; lock/shred originals per privacy policy. | 8 hours |
| **FB-DIST-02** | Food Distribution & Package Checkout | Use pre-printed household tier tally cards and standard package checklists. | Perform physical end-of-day inventory count and post reconciliation adjustments in Harborlight. | 8 hours |
| **FB-SAFETY-03** | Cold-Chain & Temperature Logging | Record cooler/freezer readings on laminated clipboard logs beside each unit. | Enter all manual temperature timestamps into Food Safety module immediately upon recovery. | 24 hours |

## 3. Roles & Communications
- **On-Duty Pantry Coordinator:** Declares fallback mode for front-desk and distribution teams; ensures paper logs are secured.
- **Technical Administrator:** Executes disaster recovery procedures, tracks RTO/RPO, and signals all-clear after `/health` and data reconciliation checks pass.
- **Executive Director:** Approves extended fallback (>2 hours) and external partner/beneficiary communications if needed.

## 4. Privacy & Security During Fallback
- Never leave paper intake logs unattended in public areas.
- Never transmit beneficiary PII over unapproved personal messaging apps during an outage.
- All emergency break-glass administrative sessions are time-limited, logged in the DR audit trail, and revoked immediately after recovery.
