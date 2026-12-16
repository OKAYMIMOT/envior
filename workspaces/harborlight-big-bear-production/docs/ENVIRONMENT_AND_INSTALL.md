# Environment, Installation & Operator Runbook (PR 1.19 — 9.1)

## 1. Environment Separation
Harborlight Big Bear separates runtime configuration across four explicit profiles (`HARBORLIGHT_ENV`):
- `development`: Local workstation only; SQLite allowed; local defaults permitted with warnings.
- `demo`: Isolated fictional pantry dataset; `HARBORLIGHT_DEMO_DATA_ISOLATED=true` required; production DB URLs rejected.
- `staging`: Pre-production verification; isolated database; TLS recommended before external access.
- `production`: Strict startup validation; rejects development defaults, SQLite, `DEBUG=true`, disabled TLS, insecure cookies, wildcard `ALLOWED_HOSTS`, and privileged DB/object-storage roles.

## 2. Required Environment Variables
| Variable | Production Requirement | Notes |
|---|---|---|
| `HARBORLIGHT_ENV` | `production` | Must be `development`, `demo`, `staging`, or `production`. |
| `HARBORLIGHT_DATABASE_URL` | `postgresql://...` | Least-privilege `app_rw` identity; never commit credentials to Git. |
| `HARBORLIGHT_SECRET_KEY` | Managed secret (`>=32` chars) | Development defaults (`dev-secret`, `changeme`, etc.) are rejected. |
| `HARBORLIGHT_DEBUG` | `false` | Must be disabled in production. |
| `HARBORLIGHT_TLS_ENABLED` | `true` | TLS required for all production traffic. |
| `HARBORLIGHT_SESSION_COOKIE_SECURE` | `true` | Secure, HttpOnly, SameSite (`lax`/`strict`) cookies enforced. |
| `HARBORLIGHT_ALLOWED_HOSTS` | Explicit host list | Wildcard `*` rejected in production. |
| `HARBORLIGHT_DB_ROLE_MODE` | `app_rw` / `least_privilege` | `superuser`, `postgres`, `root`, `admin` rejected. |
| `HARBORLIGHT_OBJECT_STORAGE_ROLE_MODE` | `scoped_rw` / `least_privilege` | Admin/root storage roles rejected. |

## 3. Supported Platforms & Dependency Pinning
- **OS:** Ubuntu 22.04/24.04 LTS, Debian 12+ (production/staging); Windows 11 / macOS 14+ (local dev).
- **Runtime:** Python `>=3.11,<3.14`, FastAPI, Uvicorn.
- **Database:** PostgreSQL 15+ (production/staging/demo); SQLite 3.40+ (local dev only).
- **Browsers:** Latest 2 major versions of Chrome, Edge, Firefox, Safari.
- **Dependencies:** Pin production dependencies in lockfile; review monthly and patch High/Critical CVEs immediately after running `pytest`, `ruff`, and Bandit.

## 4. Reproducible Install, Upgrade & Operator Runbook
- **Install:** Create `.venv`, install pinned dependencies, inject managed secrets via environment/secret manager, validate via `POST /api/v1/environment/validate`.
- **Start:** `uvicorn app.main:app --host 0.0.0.0 --port 8000`
- **Stop / Restart:** Send `SIGTERM` for graceful drain; re-validate config before restart.
- **Health Checks:** Liveness `GET /health`; Readiness `GET /api/v1/environment/readiness`; Security `GET /api/v1/ci/security`.
- **Migrations & Rollback:** Always back up DB before migrations; on failure, redeploy previous release commit SHA and restore pre-migration backup or run tested downgrade.
- **Diagnostics & Support:** Use `GET /api/v1/environment/profile` or `/ui/environment` (all secrets automatically redacted). Never export raw secrets to logs, reports, or tickets.
