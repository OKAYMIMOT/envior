# PR 0.4 — Operational Configuration Audit

- **Status:** Accepted
- **Date:** 2026-12-13
- **PR:** PR 0.4 — Operational configuration audit
- **Related:** `docs/discovery-network/ADR-002-ARCHITECTURE-AND-CONTRACT-RECONCILIATION.md`, `packages/dscvrysrch/config.py`

---

## 1. Environment Variables Inventory

### ENVIOR Control Plane & Workers
| Variable | Default (Local/Test) | Purpose | Source |
|---|---|---|---|
| `DATABASE_URL` | `sqlite:///./local.db` (local fallback) | Primary relational DB connection | `apps/control-plane`, `alembic/env.py` |
| `ENVIOR_AUTH_MODE` | `dev` | Auth mode (`dev` vs `token` / `oidc`) | `apps/control-plane` (`auth.py`, `main.py`) |
| `ENVIOR_API_TOKEN` | `""` (empty) | Bearer token for API auth | `apps/control-plane` (`auth.py`), `packages/envior_cli` |
| `ENVIOR_API_TOKEN_ROLE` | `platform_admin` | Default role for token auth | `apps/control-plane` (`auth.py`) |
| `ENVIOR_JWT_SECRET` | `""` (empty) | HS256 JWT signing secret | `apps/control-plane` (`auth.py`) |
| `ENVIOR_OIDC_ISSUER` / `ENVIOR_OIDC_AUDIENCE` | `""` (empty) | OIDC issuer & audience validation | `apps/control-plane` (`auth.py`) |
| `ENVIOR_BUILDER_DRY_RUN` | `true` | Dry-run mode for builder routes | `apps/control-plane` (`builder_routes.py`) |
| `ENVIOR_BUILDER_BACKEND` | local/dry-run | Set to `ecs` for AWS ECS builder | `apps/control-plane` (`builder_routes.py`) |
| `ENVIOR_JOBS_QUEUE_URL` | `""` (empty) | AWS SQS queue URL for async jobs | `apps/control-plane` (`jobs_routes.py`) |
| `AWS_REGION` | `us-west-2` | AWS region for SQS/ECS | `apps/control-plane` (`jobs_routes.py`) |
| `ENVIOR_SANDBOX_REQUIRE_CONTAINER` | `0` | Require container isolation (`1` in prod) | `apps/control-plane` (`main.py`) |
| `ENVIOR_DISABLE_REAL_EXEC` | unset (`1` in sandboxed tests) | Disable real subprocess execution | `real_engine.py` |
| `ENVIOR_RATE_LIMIT_PER_MINUTE` | `0` (disabled) | API rate limiting | `apps/control-plane` (`main.py`) |
| `ENVIOR_ORCHESTRATOR_MODEL` | `qwen2.5:14b` | Default local orchestrator model | `app.py` |

### Discovery Network (`packages/dscvrysrch/config.py`)
| Variable | Default | Purpose |
|---|---|---|
| `DISCOVERY_ENVIRONMENT` | `local` | Environment (`local`, `dev`, `staging`, `prod`, `test`) |
| `DISCOVERY_HOST` | `127.0.0.1` | Bind host |
| `DISCOVERY_PORT` | `8090` | Bind port |
| `DISCOVERY_LOG_LEVEL` | `INFO` | Logging verbosity |
| `DISCOVERY_TRACING_ENABLED` | `true` | Enable tracing |
| `DISCOVERY_ENVIOR_CONTROL_PLANE_URL` | `https://enviorlab.app` | ENVIOR Control Plane endpoint |

---

## 2. Secrets Handling
- **No secret values are committed** to the repository. `.env` is gitignored.
- Runtime secrets (`ENVIOR_API_TOKEN`, `ENVIOR_JWT_SECRET`, AWS credentials) are injected via environment variables or secret managers in deployment.
- Local/test runs operate with empty secrets when `ENVIOR_AUTH_MODE=dev`.

---

## 3. Storage, External Services & Model Providers
- **Storage:** Local/test uses SQLite (`local.db`) and local filesystem workspaces. Production uses PostgreSQL (`DATABASE_URL`) and cloud object/queue storage.
- **Model Providers:** Governed by `workers/intelligence/model_routing.py`:
  - Planning/Architecture: `gemini-neon-low`
  - Execution/Coding/Repair: `gemini-hydrogen-low`
  - Local Intelligence: Local Ollama models (e.g., `qwen2.5:14b`, `qwen2.5-coder:7b`)
  - No other remote models are permitted.

---

## 4. Local/Test vs. Production Separation
- **Local / Sandbox Path:** Uses `DISCOVERY_ENVIRONMENT=local` (or `test`), `ENVIOR_AUTH_MODE=dev`, `ENVIOR_BUILDER_DRY_RUN=true`, SQLite `local.db`, and local Ollama. **Does not require any unapproved paid services.**
- **Production Path:** Uses `DISCOVERY_ENVIRONMENT=prod`, `ENVIOR_AUTH_MODE=token`/`oidc`, `ENVIOR_SANDBOX_REQUIRE_CONTAINER=1`, PostgreSQL `DATABASE_URL`, and `ENVIOR_BUILDER_BACKEND=ecs` with SQS (`ENVIOR_JOBS_QUEUE_URL`).

---

## 5. Unavailable or Paid Dependencies
| Dependency | Purpose | Local/Sandbox Status |
|---|---|---|
| AWS ECS / SQS / S3 | Remote container builds & async job queues | **Optional / Disabled** (`ENVIOR_BUILDER_DRY_RUN=true`) |
| Stripe (`stripe-python-api-subsystem`) | Billing / subscriptions | **Not required** in local/sandbox |
| Resend (`resend-python-container-blueprint`) | Transactional email | **Not required** in local/sandbox |
| Qdrant Cloud (`qdrant-client-data-models`) | Managed vector DB | **Optional** (local in-memory/file fallback) |
| Unleash (`unleash-client-python-container-blueprint`) | Feature flags | **Optional** (local defaults) |
| OpenAI / Anthropic | External LLM APIs | **Disallowed** by ENVIOR model policy |
