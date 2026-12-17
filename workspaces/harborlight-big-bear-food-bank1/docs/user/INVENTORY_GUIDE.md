# Harborlight — Big Bear Food Bank: Inventory Guide

**Applies to:** Inventory & Receiving Specialists, Food Safety Lead  
**UI Routes:** `/donations`  
**API Endpoints:** `/api/v1/inventory`, `/api/v1/donations`, `/api/v1/food-safety`  
**PR Reference:** PR QA-41 — Training, Documentation and Onboarding

---

## 1. Inventory Training Overview

Accurate inventory tracking ensures Big Bear Food Bank maximizes food freshness, complies with CAPSBC/TEFAP requirements, and prevents expired or recalled food from reaching households.

---

## 2. Receiving Deliveries & Donations

1. **Inspect Before Accepting:** Check packaging integrity, pest signs, and cold-chain temperatures for refrigerated/frozen items.
2. **Weigh & Categorize:** Weigh incoming pallets or boxes by category (produce, protein, dairy, shelf-stable, pantry staples).
3. **Log Source:**
   - For local/community donations, record the donor and weight in `/donations` (`/api/v1/donations`).
   - For CAPSBC/TEFAP deliveries, record the lot/source provenance in `/api/v1/inventory`.
4. **Record Expiration & Lot Dates:** Always enter the expiration/best-by date and storage zone (ambient, cooler, freezer).

---

## 3. FEFO (First-Expired, First-Out) Rotation

1. Before each distribution session, query `/api/v1/inventory` for items approaching expiration.
2. Pull earliest-expiring usable lots first for packing stations.
3. Place newly received stock behind existing stock on shelves and in coolers.

---

## 4. Food Safety, Temperature Logs & Quarantine

- **Daily Temperature Logs:** Record cooler and freezer temperatures at opening and closing via `/api/v1/food-safety`.
- **Quarantine Procedure:** If any lot is damaged, out of temperature range, or subject to a recall:
  1. Immediately flag the lot as **Quarantined** in `/api/v1/inventory` and `/api/v1/food-safety`.
  2. Physically move the items to the labeled **DO NOT DISTRIBUTE — QUARANTINE** zone.
  3. Notify the Food Safety Lead and Pantry Director immediately.
  4. Only the Food Safety Lead or Administrator may release or dispose of quarantined stock with a logged reason code.

---

## 5. Cycle Counts & Adjustments

- Perform weekly cycle counts on high-turnover staples.
- All manual inventory adjustments (spoilage, shrinkage, recount corrections) require an authenticated user ID and reason code for auditability.
