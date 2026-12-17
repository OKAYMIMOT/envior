# Big Bear Food Bank — Inventory Specification (PR QA-23)

> **Status:** Operational Discovery Baseline (Phase B — PR QA-23)

## 1. Supply Sources & Donation Channels

| Source Type | Details | Verification Status | Source |
|---|---|---|---|
| Regional Food Bank (CAPSBC) | USDA TEFAP commodities and regional rescued/purchased food deliveries to San Bernardino County partner agencies | `[PUBLICLY DOCUMENTED]` | `capsbc.org`, `cafoodbanks.org` |
| Local Grocery Retail Rescue | Supermarkets and local grocers in Big Bear Lake / Big Bear City (e.g., produce, bakery, dairy rescue) | `[UNVERIFIED — REQUIRES ORG CONFIRMATION]` | Common mountain pantry practice |
| Community & Church Food Drives | Non-perishable canned/dry goods donated by local residents, churches, and seasonal visitors | `[UNVERIFIED — REQUIRES ORG CONFIRMATION]` | External dependency |
| Direct Purchasing | Wholesale purchases to fill staple gaps (protein, produce, milk) | `[UNVERIFIED — REQUIRES ORG CONFIRMATION]` | External dependency |

## 2. Inventory Data Model & Traceability Requirements (Inputs to PR QA-26 & QA-27)

1. **Item Categories (Configurable):** Produce, Dairy/Eggs, Frozen Protein, Shelf-Stable Dry Goods, Canned Goods, Bakery/Bread, Baby/Infant, Hygiene/Non-Food, TEFAP Commodity.
2. **Units of Measure:** Pounds (`lb`), Cases (`case`), Units/Items (`each`), Boxes (`box`), Pallets (`pallet`).
3. **Lot & Expiration Traceability:**
   - Receiving date, supplier/donor source, lot/batch ID (when available), expiration/best-by date, storage location (Dry Pantry, Walk-In Cooler, Chest Freezer, Staging), item condition (`good`, `damaged`, `quarantined`, `recalled`, `expired`).
4. **FEFO (First-Expired, First-Out):**
   - Automatically prioritize earliest-expiring eligible stock during package allocation.
   - Hard-block expired, recalled, and quarantined lots from normal distribution allocation.
   - Require authorized override + audit reason for any approved past-best-by extension (e.g., shelf-stable canned goods under food bank guidelines).
5. **Food Safety & Cold Chain:**
   - Track refrigeration and freezer units, scheduled temperature readings, out-of-range alerts, corrective actions, and quarantine/recall workflows.

## 3. Open Questions for Organization Confirmation

1. Does the pantry track inventory primarily by weight (pounds), unit count, or both?
2. Which specific refrigeration and freezer units are on-site, and what are their target temperature ranges?
3. What food-bank shelf-life extension guidelines (e.g., Feeding America / CAPSBC) are approved for past-best-by shelf-stable items?
