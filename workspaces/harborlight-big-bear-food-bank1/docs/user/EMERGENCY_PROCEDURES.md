# Harborlight — Big Bear Food Bank: Emergency Procedures

**Applies to:** All Staff, Volunteers, Shift Leads, and Administrators  
**UI Routes:** `/disaster-recovery` (`/ui/disaster-recovery`), `/monitoring`, `/communications`, `/security`  
**API Endpoints:** `/api/v1/disaster-recovery`, `/api/v1/food-safety`, `/api/v1/communications`, `/api/v1/security`  
**PR Reference:** PR QA-41 — Training, Documentation and Onboarding

---

## 1. Incident Escalation Matrix

| Severity | Examples | Immediate Action | Primary Owner | Escalation Target |
|---|---|---|---|---|
| **SEV-1 (Critical)** | Food recall affecting distributed items, severe cold-chain failure, active security breach, complete system outage during distribution | Stop affected action immediately; activate fallback or quarantine | Shift Lead / Food Safety Lead | Pantry Director + CAPSBC / Authorities |
| **SEV-2 (High)** | Partial UI/API outage, printer/tablet failure, single cooler temperature excursion | Switch affected station to backup device or paper tally | Shift Lead | Organization Administrator |
| **SEV-3 (Moderate)** | Non-blocking UI bug, delayed report export, duplicate household record | Log issue and continue service | Staff Member | Administrator (end of shift) |

---

## 2. Food Safety Recall or Cold-Chain Emergency

1. **Halt Distribution Immediately** of any suspected or recalled lot.
2. **Flag & Quarantine** the lot in `/api/v1/inventory` and `/api/v1/food-safety`.
3. **Physically Isolate** all affected units in the **DO NOT DISTRIBUTE — QUARANTINE** area.
4. **Notify Leadership:** Alert the Food Safety Lead and Pantry Director immediately.
5. **Client Notification (if already distributed):** Use `/communications` (`/ui/communications`) to issue an urgent recall notice to affected households per CAPSBC/TEFAP guidelines.

---

## 3. System Outage & Paper Fallback Procedure

If Harborlight is unavailable for more than 5 minutes during an active distribution:

1. **Do Not Stop Serving Neighbors.** Switch immediately to the pre-printed **Paper Intake & Distribution Tally Sheets** stored at the check-in desk.
2. Record minimal required details on paper: Household Name/ID, Household Size, ZIP code, and Package Fulfilled checkmark.
3. Keep paper sheets locked in the Shift Lead binder to protect neighbor privacy.
4. Administrator checks `/monitoring` and `/disaster-recovery` (`/ui/disaster-recovery`) to verify backup status and restore service per `docs/production/DISASTER_RECOVERY_PLAN.md` and `docs/production/BUSINESS_CONTINUITY_PLAN.md`.
5. Once Harborlight is restored, transcribe paper tally entries into `/intake` and `/distributions`, then shred or securely archive paper sheets per retention policy.

---

## 4. Security or Privacy Incident

If an unauthorized login, lost/stolen device, or accidental data exposure occurs:
1. Report immediately to the **Organization Administrator / Pantry Director**.
2. Revoke the affected account or session in `/security` (`/ui/security` / `/api/v1/security`).
3. Preserve audit logs and document the incident timeline before making further changes.
