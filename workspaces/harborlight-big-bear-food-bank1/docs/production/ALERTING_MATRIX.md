# Operational Alerting Matrix — Harborlight Big Bear Food Bank (PR QA-36)

All alerts are routed to **System Administrators** via the Operational Monitoring API (`/api/v1/monitoring/alerts`) and UI (`/monitoring`). Sensitive beneficiary information is strictly redacted prior to alert creation.

| Domain | Condition / Trigger | Severity | Initial Action | Escalation |
|---|---|---|---|---|
| `database` | Database probe fails or unreachable | `critical` | Verify DB service & disk space immediately | On-call engineer / Operations Director |
| `database` | Storage unwritable or degraded probe | `warning` | Inspect filesystem permissions & locks | System Administrator |
| `api_errors` | Any `5xx` server error recorded | `critical` | Inspect stack trace / error ID (PII-free) | Engineering Lead |
| `background_tasks` | Task status = `failed` | `critical` | Check job logs and retry/requeue safely | System Administrator |
| `background_tasks` | Task status = `stalled` | `warning` | Verify worker liveness & queue depth | System Administrator |
| `auth_failures` | Burst >= 5 authentication failures | `warning` | Review masked source IPs & lockouts | Security / Admin Lead |
| `backups` | Backup status = `failed` or `overdue` | `critical` | Trigger manual backup & verify storage | Operations Director |
| `backups` | Backup succeeded but `verified=false` | `warning` | Run integrity checksum verification | System Administrator |
| `resources` | CPU, Memory, or Disk >= 95% | `critical` | Free capacity / restart runaway process | On-call engineer |
| `resources` | CPU, Memory, or Disk >= 85% | `warning` | Inspect resource trends & plan scaling | System Administrator |
| `integrations` | External integration = `failed` | `critical` | Enable fallback / notify partner admin | System Administrator |
| `integrations` | External integration = `degraded` | `warning` | Monitor latency & retry queue | System Administrator |
| `latency` | Request duration >= 3000 ms | `critical` | Investigate slow query or resource saturation | Engineering Lead |
| `latency` | Request duration >= 1000 ms | `warning` | Track endpoint p95 trend | System Administrator |

## Alert Lifecycle
1. **OPEN:** Automatically created when a threshold is breached or manually raised by an administrator.
2. **ACKNOWLEDGED:** Claimed by an administrator (`POST /api/v1/monitoring/alerts/{alert_id}/acknowledge`).
3. **RESOLVED:** Closed with a PII-sanitized resolution note (`POST /api/v1/monitoring/alerts/{alert_id}/resolve`).
