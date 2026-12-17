# Operational Monitoring Plan — Harborlight Big Bear Food Bank (PR QA-36)

**Objective:** Detect application, database, background job, security, backup, resource, integration, and latency failures before they disrupt pantry operations.

## 1. Monitored Domains & Endpoints

| Domain | API Endpoint | What Is Monitored |
|---|---|---|
| Application Health | `GET /api/v1/monitoring/health`, `GET /health` | Process liveness, uptime, aggregated subsystem status (`healthy` / `degraded` / `critical`) |
| Database Health | `GET /api/v1/monitoring/health/database` | Lightweight SQLite/DB query probe (`SELECT 1`), probe latency, storage writability |
| API Errors | `POST/GET /api/v1/monitoring/api-errors` | 4xx/5xx API failures, error types, affected endpoints |
| Background Tasks | `POST/GET /api/v1/monitoring/background-tasks` | Scheduled/async job execution (`running`, `succeeded`, `failed`, `stalled`) |
| Authentication Failures | `POST/GET /api/v1/monitoring/auth-failures` | Failed logins, masked source IPs, burst detection (>= 5 failures) |
| Backup Monitoring | `POST/GET /api/v1/monitoring/backups` | Backup completion, size, integrity verification, overdue detection |
| Resource Utilization | `POST/GET /api/v1/monitoring/resources` | CPU %, Memory %, Disk %, active connections |
| Integration Failures | `POST/GET /api/v1/monitoring/integrations` | External service checks (`healthy`, `degraded`, `failed`) and latency |
| Application Latency | `POST/GET /api/v1/monitoring/latency` | Request duration samples, `avg_ms`, `p95_ms`, `max_ms`, slow request count |
| Administrative Alerts | `GET/POST /api/v1/monitoring/alerts`, `.../acknowledge`, `.../resolve` | PII-sanitized alert feed, acknowledgment, and resolution workflow |

## 2. Operational Dashboard
- **Web UI:** `/monitoring` and `/ui/monitoring`
- Displays overall system health, open/critical alert counts, p95 latency, all 9 subsystem health probes, and interactive alert acknowledgment/resolution controls.

## 3. Privacy & Beneficiary Data Protection
- **Zero PII in Alerts:** All alert titles, messages, and metadata pass through `sanitize_text()` and `sanitize_metadata()` in `app/monitoring_service.py`.
- Automatically redacts emails (`[REDACTED_EMAIL]`), phone numbers (`[REDACTED_PHONE]`), SSNs (`[REDACTED_SSN]`), IP last octets (`xxx`), and sensitive beneficiary fields (`client_name`, `beneficiary_name`, `household_name`, `dob`, `address`, `income`, `medical_notes`, `password`, `token`, `secret`).
