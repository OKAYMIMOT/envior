# CAPABILITY_MATRIX.md — Harborlight Big Bear Production

> **Rule:** No capability is marked `verified` based solely on a model, route, README, or agent claim. Every `verified` status must cite concrete test, CI, or manual verification evidence.

| ID | Capability | Domain | Phase | Status | Screen | Route | Service / Model | Permission | Evidence | Failure Behavior |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `CAP-001` | Evidence-Backed Capability Audit & Matrix | Governance & Audit | Phase 1 (5.2) | `verified` | `/ui/audit` | `/api/v1/audit/capabilities` | `CapabilityAuditService` / `CapabilityEntry` | `staff:audit:read` | `tests/test_capability_audit_pr1_2.py` | Rejects `verified` status without concrete evidence (HTTP 422). |
| `CAP-002` | Household Identity & Duplicate Warning | Intake & Case Management | Phase 2 (6.1) | `missing` | `/ui/households` | `/api/v1/households` | Pending PR 03 | `staff:households:read` | None | Not implemented; awaits pantry-approved field list. |
| `CAP-003` | Public & Staff Intake Workflow | Intake & Case Management | Phase 2 (6.1) | `missing` | `/ui/intake` | `/api/v1/intake` | Pending PR 04 | `public:intake:create` | None | Not implemented; must prevent household enumeration. |
| `CAP-004` | Inventory Ledger & Transaction Integrity | Inventory & Food Safety | Phase 2 (6.3) | `missing` | `/ui/inventory` | `/api/v1/inventory/ledger` | Pending PR 06 | `staff:inventory:write` | None | Not implemented; must prevent negative or over-reserved stock. |
| `CAP-005` | Lots, Expiration, Quarantine & Recall Block | Inventory & Food Safety | Phase 2 (6.4) | `missing` | `/ui/inventory/lots` | `/api/v1/inventory/lots` | Pending PR 07 | `staff:inventory:safety` | None | Not implemented; blocked stock cannot be allocated. |
| `CAP-006` | Donation Receiving & One-Time Stock Posting | Inventory & Food Safety | Phase 2 (6.5) | `missing` | `/ui/donations` | `/api/v1/donations` | Pending PR 08 | `staff:donations:receive` | None | Not implemented; rejected stock must never enter available stock. |
| `CAP-007` | Distribution Sessions & Capacity | Distribution & Fulfillment | Phase 2 (6.6) | `missing` | `/ui/distributions` | `/api/v1/distributions/sessions` | Pending PR 10 | `staff:distribution:manage` | None | Not implemented; awaits Big Bear appointment vs walk-in confirmation. |
| `CAP-008` | Consent-Gated Communications & Opt-Out | Communications & AI | Phase 2 (6.9) | `missing` | `/ui/communications` | `/api/v1/communications` | Pending PR 16 | `staff:comms:send` | None | Not implemented; no send without valid consent. |
| `CAP-009` | Advisory AI Assistant with Fallback | Communications & AI | Phase 3 (7.1) | `missing` | `/ui/assistant` | `/api/v1/ai/assist` | Pending PR 17 | `staff:ai:use` | None | Core operations must work with AI disabled. |
| `CAP-010` | Director Dashboard & Reconciled Reports | Reporting & Management | Phase 3 (7.2) | `missing` | `/ui/reports` | `/api/v1/reports/director` | Pending PR 18 | `director:reports:read` | None | Not implemented; metrics must reconcile to source records. |
