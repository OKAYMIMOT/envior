# Harborlight — Big Bear Food Bank: Intake Guide

**Applies to:** Intake Volunteers & Check-In Staff  
**UI Route:** `/intake` (`/ui/intake`)  
**API Endpoints:** `/api/v1/intake`, `/api/v1/households`  
**PR Reference:** PR QA-41 — Training, Documentation and Onboarding

---

## 1. Intake Training Overview

The Intake station is the first point of contact for Big Bear Food Bank neighbors. Your goals are to:
- Welcome every household with dignity and privacy.
- Quickly look up returning households or register new walk-in households.
- Record accurate household size and dietary/accessibility notes so packing teams assemble the right package.

---

## 2. Step-by-Step Check-In Workflow

### A. Returning Household Lookup
1. Open `/intake` (`/ui/intake`).
2. Search for the household by name, phone number, or household ID using `/api/v1/households`.
3. Confirm household size (adults, children, seniors) and any updated dietary restrictions.
4. Create a new visit/check-in record for today's distribution session via `/api/v1/intake`.
5. Confirm the household appears in the active distribution queue.

### B. New Walk-In Household Registration
1. Open `/intake` (`/ui/intake`) and select **New Household**.
2. Enter minimal required fields:
   - Primary contact name (or anonymized intake alias if requested per privacy policy)
   - Household size breakdown (total members, children, seniors)
   - Service area / ZIP code (for CAPSBC/TEFAP aggregate reporting)
   - Dietary needs or allergies (optional)
3. Save the household profile and immediately create today's visit check-in.

### C. Frequency Exceptions & Overrides
- If the system flags that a household has already visited within the configured frequency window:
  1. Do **not** turn the household away without consulting the Distribution Coordinator / Shift Lead.
  2. The Shift Lead may approve an emergency exception by entering an authenticated override and reason code.

---

## 3. Privacy & Dignity Standards

- Conduct intake conversations in a semi-private area whenever possible.
- Never read personal information aloud across the waiting area.
- Intake volunteers do **not** have bulk export access; if a household requests their data or a correction, escalate to the Pantry Director.

---

## 4. Common Intake Issues

- **Duplicate Household Found:** Do not create a third record. Check in the primary record and notify the Shift Lead to merge duplicates.
- **Slow or Offline Network:** Switch to the paper intake tally sheet (see `docs/user/EMERGENCY_PROCEDURES.md`) and enter records once connectivity returns.
