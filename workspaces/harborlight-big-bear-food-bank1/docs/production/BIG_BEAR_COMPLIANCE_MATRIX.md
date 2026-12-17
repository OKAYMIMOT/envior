# Big Bear Food Bank — Compliance Matrix (PR QA-23)

> **Status:** Operational Discovery Baseline (Phase B — PR QA-23)  
> **Rule:** Applicable programs must be confirmed by the organization before enforcing program-specific gates in production.

## 1. Regulatory & Program Applicability Matrix

| Program / Regulation | Governing Body | Applicability to Big Bear Food Bank | Key Operational Requirements | Verification Status | Source |
|---|---|---|---|---|---|
| **TEFAP (The Emergency Food Assistance Program)** | USDA / CDSS / CAPSBC | Likely applicable if operating as a CAPSBC partner site; must be confirmed per site | Income self-attestation (no proof of income required), San Bernardino County residency, civil rights "And Justice For All" posting, monthly household/individual aggregate reporting, separate commodity tracking | `[PUBLICLY DOCUMENTED]` (regional program via CAPSBC) / `[UNVERIFIED — REQUIRES ORG CONFIRMATION]` (site sub-recipient status) | `capsbc.org`, `ca.gov` |
| **California Retail Food Code (CalCode) / Food Safety** | San Bernardino County Dept. of Public Health — Environmental Health Services (EHS) | Applicable to food storage and distribution facilities handling perishable food | Safe cold-holding temperatures (refrigeration <= 41°F, freezer <= 0°F), temperature logs, pest/sanitation checklists, quarantine of recalled/damaged goods | `[PUBLICLY DOCUMENTED]` (CA/County standard) / `[UNVERIFIED — REQUIRES ORG CONFIRMATION]` (site permit class) | `sbcounty.gov`, CA Health & Safety Code |
| **Good Samaritan Food Donation Act (Federal & CA AB 1219)** | Federal / State of California | Applicable to donated food rescue and distribution | Good-faith donation handling, food safety inspection at receiving, recall responsiveness | `[PUBLICLY DOCUMENTED]` | Federal / CA statutory framework |
| **Data Privacy & PII Minimization (CA Privacy Principles)** | California Law / Harborlight Policy | Applicable to all household intake and staff records | Minimize PII collected, role-based access control, no public exposure of recipient data, encrypted storage, audit logs for exports | `[PUBLICLY DOCUMENTED]` (policy baseline) / `[UNVERIFIED — REQUIRES ORG CONFIRMATION]` (retention period) | Harborlight Security Baseline |
| **Non-Discrimination & Civil Rights** | USDA FNS / State of California | Mandatory if receiving federal/state food commodities | Non-discrimination notice, language access (English/Spanish), complaint routing | `[PUBLICLY DOCUMENTED]` (if TEFAP applies) / `[UNVERIFIED — REQUIRES ORG CONFIRMATION]` | USDA FNS / `capsbc.org` |

## 2. Audit & Reporting Artifacts Required (Inputs to PR QA-29)

- Monthly CAPSBC / TEFAP aggregate distribution report (households served, individuals served, new vs. returning, pounds distributed — no unnecessary raw PII).
- Temperature monitoring and corrective-action log export for San Bernardino County EHS inspection.
- Recall and quarantine disposition audit log.

## 3. Open Questions for Organization Confirmation

1. Which exact programs apply to this deployment (TEFAP, CSFP/Senior Box, CalFood, private donations only)?
2. What is the required record retention period for intake sign-in sheets and temperature logs (typically 3 years + current year for TEFAP)?
3. Does the site hold a San Bernardino County Environmental Health food facility permit or exemption?
