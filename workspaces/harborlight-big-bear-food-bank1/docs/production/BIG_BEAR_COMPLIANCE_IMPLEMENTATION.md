# Big Bear Food Bank — Compliance Implementation (PR QA-29)

> **Status:** Implemented (PR QA-29 — USDA, TEFAP and Compliance Support)  
> **Important Notice:** Harborlight software features support operational recordkeeping and audit readiness. Presence of a software capability does **not** by itself constitute legal or regulatory compliance. Final compliance determination rests with Big Bear Food Bank leadership and governing agencies.

## 1. Program Applicability Determination (from PR QA-23)

| Program | Governing Body | Current Determination | Agreement / Basis | Notes |
|---|---|---|---|---|
| **TEFAP** (`tefap`) | USDA FNS / CDSS / CAPSBC | `pending_org_confirmation` | Pending CAPSBC Sub-Recipient Agreement confirmation | Regional partnership documented in QA-23; site enrollment must be confirmed before enabling production gates. |
| **USDA Commodity** (`usda_commodity`) | USDA FNS / CDSS | `pending_org_confirmation` | Pending organization confirmation | Applies if USDA commodity lots are received via CAPSBC or state agency. |
| **CSFP / Senior Box** (`csfp`) | USDA FNS / CDSS | `not_applicable` | None | Explicitly marked `not_applicable` based on QA-23; operational recording is blocked unless updated by organization. |
| **CalFood** (`calfood`) | CDSS / CA Association of Food Banks | `pending_org_confirmation` | Pending organization confirmation | State-funded procurement; requires site confirmation. |
| **Private Donations** (`private_donation`) | Federal Good Samaritan Act / CA AB 1219 | `applicable` | Good-faith donation handling policy | Baseline community food rescue and local pantry distributions. |

## 2. Requirement-to-Feature Mapping & Verification Methods

| Req ID | Program | Governing Reference | Implemented Feature / Endpoint | Verification Method |
|---|---|---|---|---|
| `COMP-01` | `tefap` | 7 CFR Part 251 / CDSS TEFAP Manual | `GET /api/v1/compliance/programs`, `PUT /api/v1/compliance/programs/{program_code}` | `pytest` verifies program status updates and blocking of `not_applicable` programs (`csfp`). |
| `COMP-02` | `tefap` | 7 CFR § 251.5(b) — Income Self-Attestation | `POST /api/v1/compliance/household-docs`, `GET /api/v1/compliance/household-docs` | `pytest` verifies `proof_of_income_required=True` is rejected (HTTP 400) for TEFAP. |
| `COMP-03` | `tefap` | 7 CFR § 251.10(a) — Distribution & Reporting | `POST /api/v1/compliance/distributions`, `GET /api/v1/compliance/reports/monthly` | `pytest` verifies pseudonymous household counts, new vs. returning breakdown, individuals served, and pounds distributed. |
| `COMP-04` | `tefap` | USDA FNS Instruction 113-1 — Civil Rights & Notices | `GET /api/v1/compliance/notices`, `POST /api/v1/compliance/notices/{id}/verify`, `POST/GET /api/v1/compliance/training` | `pytest` verifies "And Justice For All" (EN/ES) notice verification and active civil rights training date filtering. |
| `COMP-05` | `usda_commodity` | 7 CFR § 251.4 — Separate Commodity Identification | `POST/GET /api/v1/compliance/inventory-tags` | `pytest` verifies tagging lots with USDA material codes, commodity lot refs, and storage locations. |
| `COMP-06` | `tefap` | 7 CFR § 251.10(a)(4) — Record Retention & Audit Export | `GET /api/v1/compliance/retention`, `GET /api/v1/compliance/audit-export?format=json|csv` | `pytest` verifies 3-year + current year retention policy output, JSON/CSV audit export schemas, and legal disclaimer inclusion. |

## 3. Record Retention & Privacy Controls

- **Retention Baseline:** Minimum 3 federal fiscal years plus current year for USDA/TEFAP records (configurable per program via `PUT /api/v1/compliance/programs/{program_code}`).
- **PII Minimization:** Distribution records and audit exports use pseudonymous `household_code` identifiers rather than raw names, SSNs, or income documents.
- **UI Access:** Staff can review program determinations, requirement mappings, required notices, and trigger JSON/CSV audit exports at `/compliance`.
