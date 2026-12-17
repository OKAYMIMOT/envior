# Privacy Review — Harborlight Big Bear Food Bank (PR QA-38)

## 1. Privacy Principles
Harborlight Big Bear Food Bank collects only the minimum personal information required to deliver food assistance, comply with USDA/TEFAP and grant reporting, coordinate referrals with explicit client consent, and manage donors and volunteers.

## 2. Sensitive Data Categories
- **Household Intake & Client Records:** Household ID, size, dietary/accessibility needs, optional contact details (strictly separated from donor records).
- **Referral Records:** External partner sharing requires explicit client consent (`consent_obtained=True`).
- **Donor & Donation Records:** Isolated from household intake records; includes explicit non-tax-advice operational notice.
- **Staff & Volunteer Training Records:** UI and operational endpoints minimize personal contact exposure (`email`, `phone`, `emergency_contact` omitted from directory views).
- **AI Operations Assistant:** Automatic PII redaction runs prior to model processing and audit logging.

## 3. Privacy Rights & Controls
- **Data Minimization:** Enforced across UI views and API responses.
- **Sensitive-Data Redaction:** `/api/v1/security/redact` strips SSNs, emails, phone numbers, API tokens, and card numbers from free-text logs and notes.
- **Data Deletion / Anonymization:** Controlled workflow via `/api/v1/security/deletion-requests` requiring `admin` or `security_officer` approval and logged in the hash-chained audit trail.
- **Data Export:** Scoped to authorized roles (`admin`, `compliance_officer`, `staff`) with audit logging.
