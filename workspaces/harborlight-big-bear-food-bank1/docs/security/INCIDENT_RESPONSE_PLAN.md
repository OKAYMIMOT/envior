# Incident Response Plan — Harborlight Big Bear Food Bank (PR QA-38)

## 1. Severity Classification
- **Critical (P0):** Active unauthorized access to household/donor PII, credential compromise, audit log tampering, or ransomware/service outage during distribution.
- **High (P1):** Exploitable vulnerability in authentication/RBAC, unintended external notification leak, or failed backup integrity.
- **Medium (P2):** Non-exploited misconfiguration, elevated error rates, or single-component degradation.
- **Low (P3):** Informational security hardening opportunity.

## 2. Response Phases
1. **Detection & Triage (0–15 min):** Log the incident as a security finding (`POST /api/v1/security/findings`), verify audit chain integrity (`GET /api/v1/security/audit`), and notify the on-call `security_officer` and Food Bank Director.
2. **Containment (15–60 min):** Revoke compromised credentials/sessions, disable external communication providers (`test_mode=True`), and isolate affected services.
3. **Eradication & Recovery:** Patch root cause, rotate secrets, validate clean dependency and static security scans (`POST /api/v1/security/scans`), and restore from verified backups if required.
4. **Notification & Post-Incident Review:** Notify affected individuals and regulatory/partner contacts per applicable California privacy law if PII was exposed; document resolution notes and update controls.
