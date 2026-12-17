# Big Bear Food Bank — Operational Requirements (PR QA-23)

> **Status:** Operational Discovery Baseline (Phase B — PR QA-23)  
> **Verification Rule:** Every statement is tagged as `[PUBLICLY DOCUMENTED]` with a source or `[UNVERIFIED — REQUIRES ORG CONFIRMATION]`. No organization-specific assumption is implemented as fact.

## 1. Organization Identity & Operating Structure

| Field | Value | Verification Status | Source |
|---|---|---|---|
| Target Service Area | Big Bear Valley (Big Bear Lake, Big Bear City, Moonridge, Sugarloaf, Fawnskin), San Bernardino County, CA | `[PUBLICLY DOCUMENTED]` | San Bernardino County (`sbcounty.gov`), BVCHD (`bvchd.com`) |
| Regional Food Bank Partner | Community Action Partnership of San Bernardino County (CAPSBC), 696 S. Tippecanoe Ave., San Bernardino, CA 92408 | `[PUBLICLY DOCUMENTED]` | `capsbc.org`, `ca.gov`, `cafoodbanks.org` |
| Official Legal Name & EIN | Pending direct confirmation from operating organization | `[UNVERIFIED — REQUIRES ORG CONFIRMATION]` | External dependency — Org Leadership |
| Operating Structure (501(c)(3) / Church-Sponsored / Municipal Partner) | Multiple local pantries operate in Big Bear Valley (e.g., Believer's Chapel Food Pantry, The Journey Church Big Bear, Big Bear Foursquare Church) alongside CAPSBC mobile distributions | `[PUBLICLY DOCUMENTED]` (ecosystem) / `[UNVERIFIED — REQUIRES ORG CONFIRMATION]` (primary Harborlight tenant entity) | `sbcounty.gov`, `thejourneychurchbigbear.com`, `serve.love` |
| Time Zone | America/Los_Angeles (Pacific Time) | `[PUBLICLY DOCUMENTED]` | San Bernardino County, CA |

## 2. Known Distribution Locations & Schedules

| Site Name | Address | Schedule | Verification Status | Source |
|---|---|---|---|---|
| Big Bear Believer's Chapel Food Pantry | 42180 Moonridge Rd., Big Bear Lake, CA 92315 | Thursdays 10:00 AM–3:00 PM (sign-ups ~9:00 AM); Sundays 12:00 PM–12:30 PM | `[PUBLICLY DOCUMENTED]` | `sbcounty.gov`, `bvchd.com` |
| The Journey Church Big Bear | 800 Greenspot Blvd., Big Bear City, CA 92314 | Wednesdays: sign-ups 11:00 AM, distribution 12:00 PM | `[PUBLICLY DOCUMENTED]` | `thejourneychurchbigbear.com` |
| Big Bear Foursquare Church Food Pantry | 515 W. Big Bear Blvd., Big Bear Lake, CA 92315 | Wednesdays (mid-morning; verify seasonally) | `[PUBLICLY DOCUMENTED]` | `serve.love` |
| Big Bear Valley Community Resource Center | 40946 Big Bear Blvd., Big Bear Lake, CA 92315 | Resource linkage & navigation (hours to be confirmed) | `[PUBLICLY DOCUMENTED]` | `cgu.edu` |
| Big Bear Valley Senior Center | 42651 Big Bear Blvd., Big Bear, CA | Senior-specific nutrition support (schedule to be confirmed) | `[PUBLICLY DOCUMENTED]` | `sbcounty.gov` |
| CAPSBC Mobile Food Pantry Drops | Periodic mountain community sites (Big Bear Blvd / VFW posts) | Monthly/periodic per CAPSBC calendar | `[PUBLICLY DOCUMENTED]` | `capsbc.org`, `finalsite.net` |

## 3. Existing Software, Recordkeeping & Pain Points

- **Current Software / Recordkeeping:** `[UNVERIFIED — REQUIRES ORG CONFIRMATION]` — Suspected mix of paper sign-in sheets, spreadsheets, and CAPSBC monthly reporting templates; requires direct audit with pantry coordinator.
- **Mountain-Specific Operational Constraints:**
  - Winter weather / snowstorm road closures on Hwy 18, Hwy 38, and Hwy 330 can delay CAPSBC supply trucks and shift distribution schedules (`[PUBLICLY DOCUMENTED]` — `thejourneychurchbigbear.com` notes weather-related schedule shifts).
  - Limited local cold-storage capacity and high seasonal/tourist-economy employment volatility (`[UNVERIFIED — REQUIRES ORG CONFIRMATION]`).
  - Connectivity resilience (offline-tolerant check-in / paper fallback during power or internet outages in mountain storms) (`[UNVERIFIED — REQUIRES ORG CONFIRMATION]`).

## 4. Implementation Gap Analysis (Current Workspace vs. Operational Needs)

| Capability Area | Current Harborlight Workspace State | Target Requirement (PR QA-24 to QA-35) | Gap Severity | Blocking Dependency |
|---|---|---|---|---|
| Organization Configuration (QA-24) | Not yet configured in workspace | Dynamic org profile, sites, schedules, categories, policies | High | Org confirmation of primary tenant entity & hours |
| Walk-In & Household Intake (QA-25) | Not yet implemented in workspace | Fast walk-in sign-up, household size, duplicate check, minimal PII | High | Org confirmation of residency/ID policy |
| Inventory & FEFO Traceability (QA-26) | Not yet implemented in workspace | Lot/expiration tracking, FEFO allocation, donations, adjustments | High | Org confirmation of storage locations & categories |
| Food Safety & Cold Chain (QA-27) | Not yet implemented in workspace | Fridge/freezer temp logs, out-of-range alerts, quarantine/recalls | High | Org confirmation of refrigeration units & thresholds |
| Distribution Package Builder (QA-28) | Not yet implemented in workspace | Household-sized packages, substitutions, reconciliation | Medium | Org confirmation of package rules & visit frequency |
| TEFAP & County Compliance (QA-29) | Not yet implemented in workspace | CAPSBC/TEFAP self-attestation, civil rights notice, monthly exports | High | Org confirmation of TEFAP sub-recipient agreement |

## 5. Open Questions & External Blockers

1. **Q-01 (Blocker for QA-24):** What is the exact legal entity name, EIN, primary contact, and authoritative list of distribution sites managed by this Harborlight deployment?
2. **Q-02 (Blocker for QA-25):** Are photo ID or proof of Big Bear Valley residency required, optional, or prohibited (e.g., under TEFAP self-attestation rules)?
3. **Q-03 (Blocker for QA-26/QA-27):** What refrigeration, freezer, and dry-storage units exist on-site, and what temperature monitoring cadence is required by San Bernardino County Environmental Health?
4. **Q-04 (Blocker for QA-28):** How are household package quantities determined (flat box, tiered by household size, or client-choice pantry)?
5. **Q-05 (Blocker for QA-29):** Does the organization hold an active TEFAP sub-recipient agreement with CAPSBC, and which monthly report formats are required?
