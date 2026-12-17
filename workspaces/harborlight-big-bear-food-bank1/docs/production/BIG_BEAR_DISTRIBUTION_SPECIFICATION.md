# Big Bear Food Bank — Distribution Specification (PR QA-23)

> **Status:** Operational Discovery Baseline (Phase B — PR QA-23)

## 1. Known Distribution Patterns

| Dimension | Findings | Verification Status | Source |
|---|---|---|---|
| Primary Weekly Windows | Wednesday (11:00 AM sign-up / 12:00 PM distribution) and Thursday (9:00 AM sign-up / 10:00 AM–3:00 PM distribution), plus Sunday short window (12:00 PM–12:30 PM) across Big Bear Valley sites | `[PUBLICLY DOCUMENTED]` | `sbcounty.gov`, `thejourneychurchbigbear.com`, `bvchd.com` |
| Mobile / Pop-Up Distributions | CAPSBC periodically runs mobile food pantry drops in Big Bear mountain communities | `[PUBLICLY DOCUMENTED]` | `capsbc.org`, `finalsite.net` |
| Weather & Holiday Adjustments | Schedules shift during severe mountain winter storms or holidays | `[PUBLICLY DOCUMENTED]` | `thejourneychurchbigbear.com` |
| Distribution Model (Pre-Packed vs. Client Choice vs. Drive-Thru) | Exact physical flow per site not publicly specified | `[UNVERIFIED — REQUIRES ORG CONFIRMATION]` | External dependency |

## 2. Package-Building & Fulfillment Requirements (Inputs to PR QA-28)

1. **Distribution Events & Sessions:** Each distribution day/site is a configurable session with start/end time, location, status (`scheduled`, `open`, `paused`, `closed`, `reconciled`), and weather-cancellation support.
2. **Household-Sized Packages:** Support configurable package templates tiered by household size (e.g., 1–2, 3–4, 5+ members) without hardcoding Big Bear rules.
3. **Inventory Availability & FEFO:** Check eligible (non-expired, non-quarantined, non-recalled) stock before allocating; prioritize earliest-expiring lots.
4. **Shortages, Substitutions & Partial Fulfillment:** When an item is short, allow staff to substitute an approved category equivalent or record partial fulfillment with audit trail.
5. **Deduction & Reconciliation:** Deduct allocated quantities atomically on completion; support cancellations (returning undamaged stock) and end-of-day reconciliation against physical counts.

## 3. Open Questions for Organization Confirmation

1. Are distributions drive-thru, walk-up pre-packed boxes, or client-choice shopping?
2. What is the typical number of households served per distribution session (average and winter/holiday peak)?
3. Are TEFAP commodities packed separately from general donated food, or combined with separate line-item tracking?
