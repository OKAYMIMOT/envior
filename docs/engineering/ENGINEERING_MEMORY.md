# ENVIOR Durable Engineering Memory — Permanent Quality & Verification Rules

## Rule 001: Mandatory UI Button & Link Integrity Verification (POC Lab Gate)
- **Category:** Recurring UI / Integration Defect (High Priority)
- **Pattern Observed:** Across multiple Antigravity-built projects, rendered UIs occasionally shipped with unwired `<button>` elements, undefined `onclick` JS handlers, broken `<a href>` destinations, or `fetch()` calls targeting missing/404/405 backend endpoints.
- **Permanent Mitigation:**
  1. Every ENVIOR project MUST include and pass a **UI Button & Link Integrity** verification test (`tests/test_ui_button_and_link_integrity.py`) inside the **POC Lab** before receiving `APPROVED` status.
  2. The gate parses every rendered UI page, verifies every `<button>` has a live, defined handler, verifies every `<a href>` resolves cleanly (never `404`/`500`/`#`), and verifies every internal `fetch("/api/...")` endpoint exists on the backend.
  3. If the gate fails, ENVIOR's autonomous runner automatically triggers the 3× self-healing Bug-Fixer loop to wire and verify every failing control before completion.
