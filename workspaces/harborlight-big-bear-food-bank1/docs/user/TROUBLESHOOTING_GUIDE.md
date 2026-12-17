# Harborlight — Big Bear Food Bank: Troubleshooting Guide

**Applies to:** All Staff, Shift Leads, and Administrators  
**UI Routes:** `/health`, `/monitoring` (`/ui/monitoring`), `/disaster-recovery` (`/ui/disaster-recovery`)  
**API Endpoints:** `/health`, `/api/v1/monitoring`, `/api/v1/disaster-recovery`  
**PR Reference:** PR QA-41 — Training, Documentation and Onboarding

---

## 1. Quick Health Check

When Harborlight appears slow or unresponsive:
1. Open `/health` in your browser. A healthy system returns `{"status": "ok"}`.
2. Open `/monitoring` (`/ui/monitoring`) to check active alerts, service health, and recent error rates.
3. Verify your device is connected to the Big Bear Food Bank Wi-Fi or local network.

---

## 2. Common Issues & Resolution Steps

### Page Will Not Load / Connection Refused
- **Check Network:** Confirm the tablet/laptop is connected to the pantry network.
- **Refresh:** Reload the browser tab (`Ctrl+R` or `F5`).
- **Verify Service:** Have the Administrator check `/health` and `/monitoring`.
- **Fallback:** If the outage lasts more than 5 minutes during active distribution, switch to **Paper Fallback Mode** (see `docs/user/EMERGENCY_PROCEDURES.md`).

### Household Cannot Be Found in Intake (`/intake`)
- Search by partial last name, phone number, or household ID.
- Check for alternate spelling before creating a new household record.
- If a duplicate exists, check in the primary record and notify the Shift Lead.

### Permission Denied / Cannot Perform Override
- Confirm you are signed into your own account with the correct role.
- Volunteers cannot perform frequency overrides, quarantine releases, or bulk exports—request assistance from the **Distribution Coordinator / Shift Lead** or **Administrator**.

### Inventory Lot Blocked from Distribution
- A blocked lot is likely **Quarantined** or **Expired** in `/api/v1/food-safety`.
- **Do not** distribute the item. Notify the **Food Safety Lead** immediately.

### Report Totals Do Not Match Physical Count (`/reporting`)
- Confirm all active distribution sessions are closed in `/distributions`.
- Check for unlogged substitutions or pending paper-fallback entries.

---

## 3. Escalation Path

1. **Level 1 (Station Issue):** Distribution Coordinator / Shift Lead on duty.
2. **Level 2 (Account, Role, or System Alert):** Organization Administrator / Pantry Director.
3. **Level 3 (Outage, Data Loss, or Security Incident):** Follow `docs/user/EMERGENCY_PROCEDURES.md` and initiate `/disaster-recovery` (`/ui/disaster-recovery`).
