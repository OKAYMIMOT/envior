# END_TO_END_TEST_CATALOG.md — Harborlight Big Bear Production

| Scenario # | Workflow | Layer | Status | Command | Notes |
| :---: | :--- | :--- | :--- | :--- | :--- |
| 1 | Public intake and anti-enumeration | API / Security | `missing` | `pytest tests/test_intake_pr04.py` | Scheduled for PR 04 |
| 2 | Staff intake and duplicate warning | API / Service | `missing` | `pytest tests/test_households_pr03.py` | Scheduled for PR 03 |
| 5 | Stock ledger reconciliation | DB / Service | `missing` | `pytest tests/test_inventory_pr06.py` | Scheduled for PR 06 |
| 7 | Expiry, quarantine, and recall block | API / Service | `missing` | `pytest tests/test_lots_pr07.py` | Scheduled for PR 07 |
| 20 | Evidence-backed capability audit enforcement | Unit / API | `verified` | `pytest tests/test_capability_audit_pr1_2.py` | Verifies evidence gating and audit endpoints (PR 1.2) |
