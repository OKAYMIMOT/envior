# Data Flow Map — Harborlight Big Bear Food Bank (PR QA-38)

## 1. High-Level System Data Flows
```
[Browser / Staff UI]
        │  HTTPS (TLS 1.2+) + RBAC Role Headers / Auth Token
        ▼
[FastAPI Control Plane — app/main.py]
  ├── /api/v1/intake         ──► Household Intake Store (PII minimized)
  ├── /api/v1/inventory      ──► FEFO Lot & Movement Ledger (Non-PII)
  ├── /api/v1/distributions  ──► Household Package & Event Reconciliation
  ├── /api/v1/donations      ──► Isolated Donor & Donation Registry
  ├── /api/v1/referrals      ──► Partner Referrals (Consent-gated)
  ├── /api/v1/communications ──► Internal / SMS / Email (Test-mode default)
  ├── /api/v1/ai             ──► PII Redaction ──► Read-only Queries / Human-Approval Proposals
  ├── /api/v1/compliance     ──► Program Applicability & Audit Exports
  └── /api/v1/security       ──► Findings, Scans, Redaction, Deletion, Hash-Chained Audit
```

## 2. Trust Boundaries
1. **External Client Boundary:** Untrusted HTTP requests validated via strict Pydantic schemas.
2. **RBAC Boundary:** Every service method validates actor role before mutating or exporting sensitive records.
3. **External Provider Boundary:** SMS/email and partner integrations are gated by explicit approval and consent flags.
4. **AI Processing Boundary:** Free-text inputs pass through PII redaction before external/local model invocation; AI cannot execute mutations directly.
