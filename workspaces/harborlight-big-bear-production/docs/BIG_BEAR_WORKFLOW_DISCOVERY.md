# Big Bear Food Pantry — Workflow Discovery & Phase 0 Baseline (PR 1.26)

**Status:** Active discovery baseline  
**Policy:** Pantry-dependent operational decisions are tracked as `UNRESOLVED` until answered and approved by Big Bear pantry leadership. No real beneficiary PII is used in local development, fixtures, or tests.

## 1. Workflow-to-Implementation Mapping

| Workflow ID | Workflow | UI Route | API Route | Service Module | Permission Role | Test File | Status |
|---|---|---|---|---|---|---|---|
| `wf-ci-security` | CI Pipeline & Security Gate | `/ui/security` | `/api/v1/security/status` | `app.ci_security` | `operator` | `tests/test_pr1_1_ci_security.py` | `verified` |
| `wf-household-intake` | Household Identity & Intake | `/` | `/api/v1/households` | `app.routes` | `staff` | `tests/test_household_intake_pr1_4.py` | `verified` |
| `wf-case-lifecycle` | Assessment, Assignment & Case Lifecycle | `/ui/cases` | `/api/v1/cases` | `app.case_lifecycle` | `case_manager` | `tests/test_case_lifecycle.py` | `verified` |
| `wf-inventory-ledger` | Inventory Ledger & Transactions | `/ui/inventory` | `/api/v1/inventory` | `app.inventory_ledger` | `inventory_clerk` | `tests/test_inventory_ledger_pr1_6.py` | `verified` |
| `wf-food-safety` | Lots, Expiration, Quarantine & Recalls | `/ui/food-safety` | `/api/v1/food-safety` | `app.food_safety` | `food_safety_lead` | `tests/test_food_safety_pr1_7.py` | `verified` |
| `wf-donations-purchasing` | Donations Receiving & Purchasing | `/ui/donations` | `/api/v1/donations` | `app.donations_purchasing` | `receiving_staff` | `tests/test_donations_purchasing_pr1_8.py` | `verified` |
| `wf-distribution` | Distribution Sessions & Fulfillment | `/ui/distribution` | `/api/v1/distribution` | `app.distribution` | `distribution_staff` | `tests/test_distribution_fulfillment_pr1_9.py` | `verified` |
| `wf-volunteers` | Volunteer Scheduling & Attendance | `/ui/volunteers` | `/api/v1/volunteers` | `app.volunteers` | `volunteer_coordinator` | `tests/test_volunteers_pr1_10.py` | `verified` |
| `wf-referrals` | Partner Directory & Referral Tracking | `/ui/referrals` | `/api/v1/referrals` | `app.referrals` | `case_manager` | `tests/test_referrals_pr1_11.py` | `verified` |
| `wf-ai-assistant` | Advisory AI Assistant | `/ui/ai-assistant` | `/api/v1/ai-assistant` | `app.ai_assistant` | `staff` | `tests/test_ai_assistant_pr1_13.py` | `verified` |
| `wf-backup-dr` | Backup, Restore & Disaster Recovery | `/ui/backup-dr` | `/api/v1/backup-dr` | `app.backup_dr` | `admin` | `tests/test_backup_dr_pr1_21.py` | `verified` |
| `wf-postgres-rls` | PostgreSQL RLS & Concurrency Verification | `/ui/phase0-discovery` | `/api/v1/phase0/test-layers` | `app.phase0_discovery` | `admin` | `tests/test_phase0_discovery_pr1_26.py` | `partial` |

## 2. Unresolved Pantry Leadership Questions

| ID | Domain | Question | Owner | Status |
|---|---|---|---|---|
| `dq-01` | `distribution` | Does Big Bear operate appointment-only, walk-in, or hybrid distribution sessions? | Big Bear Pantry Director | `unresolved` |
| `dq-02` | `intake` | Which household/person fields are required vs prohibited under Big Bear privacy policy? | Big Bear Pantry Director | `unresolved` |
| `dq-03` | `delivery` | Are home delivery and food rescue pickup workflows required for initial launch? | Big Bear Operations Lead | `unresolved` |
| `dq-04` | `purchasing` | Does the pantry need supplier purchase orders and restocking workflows in Phase 2? | Big Bear Inventory Coordinator | `unresolved` |
| `dq-05` | `privacy` | What are the approved data retention, deletion, and export timelines for household records? | Big Bear Pantry Director | `unresolved` |

## 3. Test Architecture & CI Commands

- **Unit:** `pytest -q tests/test_phase0_discovery_pr1_26.py tests/test_pr1_1_ci_security.py`
- **Service:** `pytest -q tests/test_inventory_ledger_pr1_6.py tests/test_case_lifecycle.py`
- **API Integration:** `pytest -q`
- **DB Persistence / RLS:** `pytest -q -m db`
- **Browser E2E:** `playwright test`
- **Security Gate:** `ruff check app tests && bandit -r app -ll`


## 4. Live Inventory & Evidence-Gated Discovery API (PR 1.27 / PR 00)

- **UI Dashboard:** `GET /ui/discovery`
- **Live Route Introspection:** `GET /api/v1/discovery/inventory` (enumerates mounted FastAPI API and UI routes at runtime)
- **Workflow Status & Evidence Gate:** `GET /api/v1/discovery/workflows`, `POST /api/v1/discovery/workflows/{workflow_id}/status` (rejects `verified` without concrete test/CI evidence)
- **Leadership Decision Register:** `GET /api/v1/discovery/questions`, `POST /api/v1/discovery/questions`, `POST /api/v1/discovery/questions/{question_id}/answer` (rejects `approved` without explicit `approved_by` approver)
- **Verification Command:** `pytest -q tests/test_workflow_discovery_pr1_27.py`
