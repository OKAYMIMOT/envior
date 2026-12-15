# ENVIOR — Operational SLOs, Backup & Disaster Recovery Runbook (P9-07)

**Version:** `1.0.0`  
**Authoritative Control Plane Endpoints:** `/api/v1/ops/slo-dr/*`  
**Core Engine:** `workers/provisioning/operational_slo_dr.py` (reusing `workers/provisioning/ops_readiness.py`)

---

## 1. Critical Workflow SLO Targets & Alerting

| Workflow ID | Availability Target | p95 Latency Target | p99 Latency Target | Window | Critical |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `control_plane_api` | `99.5%` | `250 ms` | `600 ms` | `60 min` | Yes |
| `job_execution` | `99.0%` | `5,000 ms` | `15,000 ms` | `60 min` | Yes |
| `repository_ingestion` | `99.0%` | `8,000 ms` | `20,000 ms` | `60 min` | Yes |
| `composition_pipeline` | `98.5%` | `12,000 ms` | `30,000 ms` | `60 min` | Yes |
| `backup_restore` | `99.9%` | `3,000 ms` | `10,000 ms` | `24 h` | Yes |

- **Truthful Reporting:** Workflows with zero recorded samples report `insufficient_data` (never fabricated green metrics).
- **Alerting:** Any critical workflow SLO breach, backup RPO violation, restore drill failure, or critical capacity threshold automatically raises an `OperationalAlert` (`firing` → `acknowledged` → `resolved`).

---

## 2. Backup Schedule & Retention Policy

1. Register a backup schedule via `POST /api/v1/ops/slo-dr/backups/schedules` specifying `source_db_path`, `backup_dir`, `interval_minutes`, `retention_count`, `retention_days`, `rpo_target_seconds`, and `rto_target_seconds`.
2. Execute a consistent, SHA-256 checksummed online SQLite backup via `POST /api/v1/ops/slo-dr/backups/schedules/{schedule_id}/run` (backed by `ops_readiness.backup_sqlite_db`).
3. Enforce retention via `POST /api/v1/ops/slo-dr/backups/schedules/{schedule_id}/enforce-retention`. Retention always preserves at least the newest valid backup to prevent total data loss.

---

## 3. Restore Drill Procedure & RTO/RPO Verification

1. Trigger a restore drill via `POST /api/v1/ops/slo-dr/restore-drills` with `backup_id`, `target_restore_path`, `operator_id`, and `expected_tables`.
2. The drill reuses `ops_readiness.restore_and_verify_sqlite_db` to:
   - Verify SHA-256 checksum against the immutable `BackupRecord`.
   - Execute `PRAGMA integrity_check` on the restored database.
   - Verify all `expected_tables` exist in `sqlite_master`.
   - Measure `measured_rto_seconds` (wall-clock restore + verify duration) and `measured_rpo_seconds` (age of backup at drill time).
3. Any checksum mismatch, integrity failure, missing table, or RTO/RPO target exceedance fails closed (`passed=false`) and emits a `CRITICAL` alert.

---

## 4. Disaster Recovery Scenarios

| Scenario ID | Severity | Target RTO | Target RPO | Primary Action |
| :--- | :---: | :---: | :---: | :--- |
| `database_corruption` | `SEV1` | `300s` | `3600s` | Freeze writes, verify latest backup checksum, run restore drill into staging, swap verified DB |
| `control_plane_outage` | `SEV1` | `300s` | `300s` | Inspect ECS/ALB events, roll back to last known healthy immutable digest, verify `/health` & SLOs |
| `worker_queue_stall` | `SEV2` | `600s` | `900s` | Run `cleanup_expired_workspaces`, recycle worker tasks, verify queue drain |
| `credential_compromise` | `SEV1` | `600s` | `0s` | Revoke & rotate secrets in AWS Secrets Manager, verify 401 on old tokens, audit access logs |
| `region_failover` | `SEV1` | `1800s` | `3600s` | Provision standby stack from S3 Terraform state, execute restore drill, cut over DNS |

Full machine-readable steps are available via `GET /api/v1/ops/slo-dr/runbook`.

---

## 5. Incident Timeline & Blameless Postmortem Workflow

1. Open an incident (`POST /api/v1/ops/slo-dr/incidents`) with severity, affected workflows, and summary.
2. Record chronological events (`POST /api/v1/ops/slo-dr/incidents/{incident_id}/events`) through `investigating`, `mitigated`, and `resolved`; MTTR is automatically calculated from `detected_at` to `resolved_at`.
3. Attach a blameless postmortem (`POST /api/v1/ops/slo-dr/incidents/{incident_id}/postmortem`) capturing root cause, customer impact, contributing factors, what went well, and owned action items.

---

## 6. Capacity & Cost Planning

Submit real utilization and spend snapshots via `POST /api/v1/ops/slo-dr/capacity/observations` to forecast storage saturation, monthly cost growth, headroom status (`healthy` / `warning` / `critical`), and automated remediation recommendations.
