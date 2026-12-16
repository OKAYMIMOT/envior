# KNOWN_LIMITATIONS.md — Harborlight Big Bear Production

1. **LIM-001 — Real Beneficiary Data Prohibited (High):**
   No real beneficiary data may be stored or processed in this workspace until independent privacy/security review and written Big Bear pantry leadership approval are completed. All fixtures and tests use fabricated data.
2. **LIM-002 — Pantry-Dependent Decisions Not Invented (High):**
   Local eligibility criteria, required household fields, appointment vs. walk-in distribution rules, and retention schedules await explicit Big Bear pantry leadership confirmation (`docs/BIG_BEAR_WORKFLOW_DISCOVERY.md`).
3. **LIM-003 — Operational Modules Pending Implementation (Medium):**
   Intake, inventory ledger, lots/recalls, donations, distributions, volunteers, referrals, communications, and director reporting are honestly marked `missing` in `docs/CAPABILITY_MATRIX.md` until implemented and verified with automated tests.
4. **LIM-004 — Persistence Layer (Medium):**
   The PR 1.2 capability audit registry currently uses a deterministic in-memory seeded store; PostgreSQL migrations and RLS policies will be introduced in subsequent database-backed PRs.
