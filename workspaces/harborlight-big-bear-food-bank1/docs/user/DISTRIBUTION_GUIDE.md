# Harborlight — Big Bear Food Bank: Distribution Guide

**Applies to:** Distribution Coordinators / Shift Leads & Packing Volunteers  
**UI Route:** `/distributions` (`/ui/distributions`)  
**API Endpoint:** `/api/v1/distributions`  
**PR Reference:** PR QA-41 — Training, Documentation and Onboarding

---

## 1. Distribution Training Overview

The Distribution module coordinates active food distribution sessions from opening to end-of-day reconciliation, ensuring every checked-in household receives an accurate, food-safe package.

---

## 2. Opening a Distribution Session (Shift Lead)

1. Open `/distributions` (`/ui/distributions`).
2. Confirm pre-opening food safety temperature checks are logged (`/api/v1/food-safety`).
3. Create or open today's distribution session via `/api/v1/distributions`.
4. Verify standard package templates and available FEFO inventory quantities.

---

## 3. Fulfilling Household Packages (Packing Volunteers)

1. View the active distribution queue in `/distributions` (`/ui/distributions`).
2. Select the next checked-in household from the queue.
3. Review household size and any dietary/allergy flags noted during intake.
4. Assemble the food package from FEFO-staged items.
5. **Substitutions:** If an item is out of stock or restricted by dietary need, substitute an equivalent item and log the substitution note.
6. Mark the household distribution as **Fulfilled / Completed**.

---

## 4. Waitlist & Overrides (Shift Lead Only)

- If demand exceeds pre-staged packages, move arriving households to the waitlist queue and coordinate with Inventory to pull additional FEFO stock.
- Any policy override (e.g., extra package allocation or frequency exception) must be approved by the Shift Lead with a recorded reason code.

---

## 5. Closing & Daily Reconciliation

1. Confirm all checked-in households are marked either **Fulfilled**, **Waitlisted**, or **No-Show**.
2. Close the distribution session in `/distributions` (`/api/v1/distributions`).
3. Reconcile total distributed packages and estimated poundage against inventory decrements.
4. Review the daily summary in `/reporting` (`/ui/reporting`) before ending the shift.
