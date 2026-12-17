# Data Retention Policy — Harborlight Big Bear Food Bank (PR QA-38)

## 1. Retention Schedule
| Policy ID | Data Category | Retention Period | Deletion Method | Contains PII | Legal Hold |
|---|---|---:|---|:---:|:---:|
| `RET-001` | Household Intake Records | 1,095 days (3 years) | Anonymize | Yes | Supported |
| `RET-002` | Distribution & Inventory Ledgers | 1,825 days (5 years) | Archive & Purge | No | Supported |
| `RET-003` | Donor & Donation Records | 2,555 days (7 years) | Anonymize | Yes | Supported |
| `RET-004` | AI Assistant Prompts & Logs | 90 days | Hard Delete | No (Redacted) | No |
| `RET-005` | Security & Access Audit Logs | 1,095 days (3 years) | Archive Immutable | No | Supported |

## 2. Deletion & Anonymization Workflow
1. Authorized staff or case managers submit a deletion/anonymization request via `POST /api/v1/security/deletion-requests`.
2. Requests default to `anonymize` to preserve aggregate food-bank reporting while removing personal identifiers.
3. An `admin`, `security_officer`, or `compliance_officer` reviews legal-hold status and approves execution via `POST /api/v1/security/deletion-requests/{request_id}/approve`.
4. Every submission and approval is permanently recorded in the hash-chained security audit log.
