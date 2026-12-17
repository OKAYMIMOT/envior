# Production Deployment Guide — Harborlight Big Bear Food Bank (PR QA-39)

## 1. Deployment Architecture
Harborlight runs as a containerized FastAPI service (`uvicorn app.main:app`) behind a TLS-terminating reverse proxy.

- **Container Image:** Built from `Dockerfile` (Python 3.13 slim, non-root `harborlight` UID `10001`, read-only root filesystem).
- **Orchestration:** `docker-compose.prod.yml` for single-node or small-cluster deployments, with healthcheck against `GET /health`.
- **Control Plane Endpoints:** `/api/v1/deployment/*` and `/ui/deployment` provide environment configuration, release tracking, secret metadata/rotation tracking, pre-flight readiness verification, and rollback management.

## 2. Environments
| Environment | Default URL | Replicas | TLS Enforced | KMS Provider |
| --- | --- | --- | --- | --- |
| `staging` | `https://staging.harborlight-bigbear.org` | 1 | Yes | `aws-kms` |
| `production` | `https://app.harborlight-bigbear.org` | 2 | Yes | `aws-kms` |

## 3. Secrets & Key Management
Raw secrets are never stored in the repository or returned by API endpoints. Only key metadata (`key_name`, `provider`, `rotation_days`, `last_rotated_at`, `is_configured`) is tracked in the deployment control plane.

Required production secret keys:
- `DATABASE_URL`
- `SESSION_SIGNING_KEY`
- `KMS_BACKUP_KEY_ID`
- `SMTP_CREDENTIALS`

## 4. Rollout & Rollback Procedure
1. Run `GET /api/v1/deployment/preflight?environment=production` and confirm `ready: true`.
2. Deploy the target release via `POST /api/v1/deployment/releases`.
3. Verify `GET /health` and `/api/v1/monitoring/health` report healthy status.
4. If an issue is detected, execute `POST /api/v1/deployment/releases/rollback` to restore the previous known-good version and log the incident in the deployment audit trail.
