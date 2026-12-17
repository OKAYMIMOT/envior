# Disaster Recovery Plan — Harborlight (Big Bear Food Bank)

**PR Reference:** PR QA-37 — Disaster Recovery and Operational Continuity
**Status:** Technical Procedures Verified in Isolated Environment; Organizational RTO/RPO Approval Pending

## 1. Proposed Recovery Objectives
| Metric | Proposed Target | Organizational Approval Status |
|---|---|---|
| **RTO (Recovery Time Objective)** | 60 minutes | `pending_org_approval` (Requires Big Bear Food Bank sign-off) |
| **RPO (Recovery Point Objective)** | 15 minutes | `pending_org_approval` (Requires Big Bear Food Bank sign-off) |
| **Encrypted Backup Retention** | 30 days minimum | `pending_org_approval` |

> **Governance Note:** Proposed targets are configurable via `/api/v1/disaster-recovery/targets` and formally recorded via `/api/v1/disaster-recovery/targets/approval`. Harborlight does not simulate organizational approval.

## 2. Backup Architecture & Verification
- **Encryption:** All backups are encrypted at rest using authenticated Encrypt-then-MAC (`PBKDF2-HMAC-SHA256` key derivation + `SHA-256` CTR stream + `HMAC-SHA256` authentication tag).
- **Integrity Checks:** Every backup records both ciphertext and plaintext SHA-256 checksums. Integrity verification (`/api/v1/disaster-recovery/backups/{id}/verify`) validates checksums, HMAC authenticity, and JSON schema decryption, immediately flagging tampered or corrupted artifacts.
- **Retention Enforcement:** Automated retention checks (`/api/v1/disaster-recovery/retention/verify`) identify and optionally prune expired backup artifacts while ensuring active compliant backups remain available.

## 3. Database & Application Recovery Procedure
1. **Isolate & Triage:** Confirm incident scope and activate Incident Escalation Matrix.
2. **Select Verified Backup:** Identify the most recent `verified` encrypted backup artifact.
3. **Run Integrity Check:** Re-verify ciphertext checksum, HMAC tag, and decryption before restoration.
4. **Database Recovery:** Restore decrypted operational tables into a clean target database instance and assert record count parity.
5. **Application Recovery:** Start Harborlight FastAPI service against the restored database and verify `/health` and core operational endpoints.
6. **Emergency Break-Glass Access:** If primary identity/admin access is unavailable, issue a time-bound, audited break-glass session (`/api/v1/disaster-recovery/emergency-access`), complete recovery actions, and immediately revoke the session.

## 4. Incident Escalation Matrix
| Level | Role | Response SLA | Channel | Trigger |
|---|---|---|---|---|
| **L1** | On-Duty Pantry Coordinator | 10 min | Operations Phone / Internal Alert | Service health failure or local outage during distribution hours |
| **L2** | Harborlight Technical Administrator | 20 min | Admin On-Call Pager / SMS | Database corruption, failed backup integrity, or >10m downtime |
| **L3** | Big Bear Food Bank Executive Director | 60 min | Executive Emergency Phone Tree | Confirmed data loss, security incident, or fallback exceeding 2 hours |
