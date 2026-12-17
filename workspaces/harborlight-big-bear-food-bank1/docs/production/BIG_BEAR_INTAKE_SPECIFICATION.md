# Big Bear Food Bank — Intake Specification (PR QA-23)

> **Status:** Operational Discovery Baseline (Phase B — PR QA-23)  
> **Privacy Principle:** Minimize personal information collection. Do not require government ID or unnecessary documentation unless the organization confirms a legal or program requirement.

## 1. Documented vs. Unverified Intake Procedures

| Intake Element | Findings | Verification Status | Source |
|---|---|---|---|
| Walk-In Sign-Up Model | Local pantries use pre-distribution sign-up windows (e.g., ~9:00 AM before 10:00 AM Thursday distribution at Believer's Chapel; 11:00 AM before 12:00 PM Wednesday distribution at The Journey Church) | `[PUBLICLY DOCUMENTED]` | `sbcounty.gov`, `bvchd.com`, `thejourneychurchbigbear.com` |
| Service Area Residency | Some local pantries note Big Bear Lake/Valley residency; TEFAP programs generally require San Bernardino County residency via self-attestation | `[PUBLICLY DOCUMENTED]` (general) / `[UNVERIFIED — REQUIRES ORG CONFIRMATION]` (exact enforcement) | `sbcounty.gov`, `capsbc.org` |
| Identification / Documentation | Public directories advise callers to verify whether photo ID or proof of residency is required; TEFAP prohibits requiring ID if it creates a barrier to emergency food | `[UNVERIFIED — REQUIRES ORG CONFIRMATION]` | `serve.love`, USDA/TEFAP guidance |
| Household Size & Composition | Number of adults, children, and seniors in household (needed for package sizing and CAPSBC/TEFAP aggregate counts) | `[UNVERIFIED — REQUIRES ORG CONFIRMATION]` | Standard pantry & TEFAP reporting |
| Language Support | English and Spanish intake support in San Bernardino County | `[UNVERIFIED — REQUIRES ORG CONFIRMATION]` | Regional demographic baseline |

## 2. Proposed Intake Workflow (Pending Org Confirmation)

1. **Lookup Returning Household:** Search by name, phone number, or assigned household code to avoid duplicate records.
2. **New Walk-In Registration (Minimal PII):**
   - Primary contact name (or anonymous/proxy identifier if permitted)
   - Household size (total members; optional breakdown: children, adults, seniors)
   - ZIP code / community (e.g., 92315, 92314, 92386, 92333)
   - Dietary restrictions / allergies / no-cook needs (optional)
   - Consent & contact preference (SMS/phone/none)
3. **Eligibility / Program Attestation (Configurable):**
   - Configurable toggle for TEFAP income self-attestation (never hardcoded).
4. **Duplicate Detection & Record Correction:**
   - Soft warning on potential duplicate name + ZIP/phone; staff can merge or link without blocking urgent food access.
5. **Visit Queue Assignment:**
   - Assign household to active distribution session (walk-in or scheduled slot) and issue queue number.

## 3. Open Questions for Organization Confirmation

1. Does the pantry allow proxy pickup (a neighbor or family member picking up for a homebound senior)?
2. What is the allowed visit frequency (e.g., once per week, twice per month, or emergency override)?
3. Are Spanish-language intake forms and receipts required at launch?
