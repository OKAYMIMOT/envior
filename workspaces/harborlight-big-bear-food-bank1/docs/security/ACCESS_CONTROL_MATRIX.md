# Access Control Matrix — Harborlight Big Bear Food Bank (PR QA-38)

## 1. Role Definitions
- **`admin`**: Full operational and security governance administration.
- **`security_officer`**: Security findings resolution, scan recording, deletion approval, independent review signoffs.
- **`compliance_officer`**: Compliance exports, retention policy oversight, security governance administration.
- **`staff` / `case_manager`**: Day-to-day intake, distribution, referral, finding submission, deletion request submission, redaction utility.
- **`volunteer`**: Scoped operational tasks (no security governance or bulk PII export access).
- **`readonly`**: Read-only visibility into governance readiness, policies, findings, and audit logs.

## 2. Security & Privacy Governance Permission Matrix (`/api/v1/security`)
| Capability / Endpoint | `admin` | `security_officer` | `compliance_officer` | `staff` / `case_manager` | `readonly` | `volunteer` |
|---|:---:|:---:|:---:|:---:|:---:|:---:|
| View release readiness (`GET /readiness`) | Allow | Allow | Allow | Allow | Allow | Deny |
| List findings, policies, scans, reviews, audit | Allow | Allow | Allow | Allow | Allow | Deny |
| Submit security finding (`POST /findings`) | Allow | Allow | Allow | Allow | Deny | Deny |
| Resolve security finding (`POST /findings/{id}/resolve`) | Allow | Allow | Allow | Deny | Deny | Deny |
| Submit deletion request (`POST /deletion-requests`) | Allow | Allow | Allow | Allow | Deny | Deny |
| Approve deletion request (`POST /deletion-requests/{id}/approve`) | Allow | Allow | Allow | Deny | Deny | Deny |
| Run sensitive-data redaction (`POST /redact`) | Allow | Allow | Allow | Allow | Deny | Deny |
| Record security scan (`POST /scans`) | Allow | Allow | Allow | Deny | Deny | Deny |
| Record independent review (`POST /reviews`) | Allow | Allow | Allow | Deny | Deny | Deny |
