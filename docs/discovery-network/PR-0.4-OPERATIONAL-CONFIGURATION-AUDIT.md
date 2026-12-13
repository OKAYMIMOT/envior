# PR 0.4 — Operational Configuration Audit

- **Status:** Accepted
- **Date:** 2026-12-13
- **PR:** PR 0.4 — Operational configuration audit
- **Related:** `docs/discovery-network/ADR-002-ARCHITECTURE-AND-CONTRACT-RECONCILIATION.md`, `packages/dscvrysrch/config.py`, `workers/deployment/environment_profiles.py`, `workers/intelligence/model_routing.py`

---

## 1. Environment Variables Inventory

### ENVIOR Control Plane, CLI & Workers
| Variable | Default (Local/Test) | Purpose | Source |
|---|---|---|---|
| `DATABASE_URL` | `sqlite:///./local.db` (local fallback) | Primary relational DB connection | `apps/control-plane`, `alembic/env.py` |
| `ENVIOR_AUTH_MODE` | `dev` | Auth mode (`dev` vs `token` / `oidc`) | `apps/control-plane` (`auth.py`, `main.py`) |
| `ENVIOR_API_TOKEN` | `""` (empty) | Bearer token for API auth | `apps/control-plane` (`auth.py`), `packages/envior_cli` |
| `ENVIOR_API_TOKEN_ROLE` | `platform_admin` | Default role for token auth | `apps/control-plane` (`auth.py`) |
| `ENVIOR_API_URL` | `https://enviorlab.app` | CLI target control-plane URL | `packages/envior_cli` (`cli.py`) |
| `ENVIOR_USER_ROLE` | `platform_admin` | CLI user role header | `packages/envior_cli` (`cli.py`) |
| `ENVIOR_JWT_SECRET` | `""` (empty) | HS256 JWT signing secret | `apps/control-plane` (`auth.py`) |
| `ENVIOR_OIDC_ISSUER` / `ENVIOR_OIDC_AUDIENCE` | `""` (empty) | OIDC issuer & audience validation | `apps/control-plane` (`auth.py`) |
| `ENVIOR_BUILDER_DRY_RUN` | `true` | Dry-run mode for builder routes | `apps/control-plane` (`builder_routes.py`) |
| `ENVIOR_BUILDER_BACKEND` | local/dry-run | Set to `ecs` for AWS ECS builder | `apps/control-plane` (`builder_routes.py`) |
| `ENVIOR_JOBS_QUEUE_URL` | `""` (empty) | AWS SQS queue URL for async jobs | `apps/control-plane` (`jobs_routes.py`) |
| `AWS_REGION` | `us-west-2` | AWS region for SQS/ECS | `apps/control-plane` (`jobs_routes.py`) |
| `ENVIOR_ECS_CLUSTER` / `ENVIOR_PREVIEW_ECR_URL` | `envior-prod` / `""` | ECS cluster & preview ECR repository | `workers/provisioning/` |
| `ENVIOR_ARTIFACTS_BUCKET` | `""` (empty) | S3 bucket for build/POC artifacts | `apps/control-plane`, `workers/provisioning/` |
| `ENVIOR_GITHUB_PAT` / `ENVIOR_GITHUB_REPO` | `""` / `OKAYMIMOT/envior` | GitHub PAT & repo for preview workflows | `workers/provisioning/` |
| `ENVIOR_SANDBOX_REQUIRE_CONTAINER` | `0` | Require container isolation (`1` in prod) | `apps/control-plane` (`main.py`) |
| `ENVIOR_DISABLE_REAL_EXEC` | unset (`1` in sandboxed tests) | Disable real subprocess execution | `real_engine.py` |
| `ENVIOR_APPROVED_WORKSPACE_ROOTS` | `""` (empty) | Allowlisted workspace root directories | `apps/control-plane` |
| `ENVIOR_RATE_LIMIT_PER_MINUTE` | `0` (disabled) | API rate limiting | `apps/control-plane` (`main.py`) |
| `ENVIOR_MAX_REQUEST_BYTES` | built-in default | Max HTTP request payload size | `apps/control-plane` (`main.py`) |
| `ENVIOR_ORCHESTRATOR_MODEL` | `qwen2.5:14b` | Default local orchestrator model | `app.py` |
| `OLLAMA_HOST` | `http://localhost:11434` | Local Ollama inference endpoint | `workers/intelligence/model_gateway.py` |
| `ENVIOR_LOCAL_MODEL` | `qwen2.5-coder:7b` | Local Ollama coding model | `workers/intelligence/model_gateway.py` |
| `ENVIOR_DISABLE_LOCAL` | unset (`1` disables local) | Disable local Ollama provider | `workers/intelligence/model_gateway.py` |
| `GEMINI_API_KEY` | `""` (empty) | Remote Gemini API key (optional locally) | `workers/intelligence/model_gateway.py` |
| `ENVIOR_GEMINI_MODEL` | `gemini-2.5-flash` (see note below) | Remote Gemini model override | `workers/intelligence/model_gateway.py` |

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
- **No secret values are committed** to the repository. `.gitignore` explicitly excludes `.env`, `.env.*` (except `!.env.example`), `*.pem`, `*.key`, `*.tfstate`, and `*.tfvars` (except `!.tfvars.example`).
- Runtime secrets (`ENVIOR_API_TOKEN`, `ENVIOR_JWT_SECRET`, `GEMINI_API_KEY`, `ENVIOR_GITHUB_PAT`, AWS credentials) are injected via environment variables or secret managers in deployment.
- Local/test runs operate with empty secrets when `ENVIOR_AUTH_MODE=dev`.
- Outbound prompts and logs are scrubbed for secret patterns (`sk-*`, `ghp_*`, `AKIA*`, bearer tokens, key/password assignments) via `workers/intelligence/model_routing.py` (`redact_secrets`).

---

## 3. Storage, External Services, Model Providers & Deployment Assumptions
- **Storage:** Local/test uses SQLite (`local.db` / `:memory:`) and local filesystem workspaces. Production uses PostgreSQL (`DATABASE_URL`) and cloud object/queue storage (S3/SQS).
- **Model Providers:** Governed by `workers/intelligence/model_routing.py` (`select_allowed_model`, `validate_remote_model`):
  - Planning/Architecture: `gemini-neon-low`
  - Execution/Coding/Repair: `gemini-hydrogen-low`
  - Local Intelligence: Local Ollama models (e.g., `qwen2.5:14b`, `qwen2.5-coder:7b`) via `OLLAMA_HOST`
  - No other remote models are permitted.
  - **Audit finding:** `workers/intelligence/model_gateway.py` still falls back to `ENVIOR_GEMINI_MODEL="gemini-2.5-flash"` when `GEMINI_API_KEY` is set without an explicit override; production deployments must enforce `validate_remote_model` and set `ENVIOR_GEMINI_MODEL` to an allowlisted model.
- **Deployment Assumptions:** Control Plane (`apps/control-plane`) and Discovery (`packages/dscvrysrch`) are stateless ASGI services backed by relational storage; ECS/Fargate, ECR, SQS, and S3 are production-only assumptions and disabled by default in local/test runs.

---

## 4. Local/Test vs. Production Separation
- **Local / Sandbox Path:** Uses `DISCOVERY_ENVIRONMENT=local` (or `test`), `ENVIOR_AUTH_MODE=dev`, `ENVIOR_BUILDER_DRY_RUN=true`, SQLite `local.db`, and local Ollama. **Does not require any unapproved paid services.**
- **Production Path:** Uses `DISCOVERY_ENVIRONMENT=prod`, `ENVIOR_AUTH_MODE=token`/`oidc`, `ENVIOR_SANDBOX_REQUIRE_CONTAINER=1`, PostgreSQL `DATABASE_URL`, and `ENVIOR_BUILDER_BACKEND=ecs` with SQS (`ENVIOR_JOBS_QUEUE_URL`).
- **Enforced Profile Separation (`workers/deployment/environment_profiles.py`):** `get_environment_profile()` provides explicit defaults for `local`, `test`, and `sandbox`, while `production` cannot infer from development defaults and raises `ProfileValidationError` if `database_url`, `secret_provider`, or `allowed_origins` are missing or use local/dev values (`sqlite://`, `dotenv`, `debug=True`, `auth_required=False`).

---

## 5. Reused L3-Verified ENVIOR Capabilities & Unavailable/Paid Dependencies
| Capability / Dependency | Purpose | Local/Sandbox Status |
|---|---|---|
| `instructor-container-blueprint` | Structured LLM output container blueprint | **Local-ready** (container blueprint only; no paid service required) |
| `instructor-data-models` | Structured output Pydantic data models | **Local-ready** (pure Python data models; zero external dependency) |
| `instructor-api-subsystem` | Structured output API subsystem | **Local-ready** (uses local Ollama or dry-run in local/sandbox) |
| `openai-swarm-data-models` | Agent handoff/swarm data models | **Local-ready** (data models only; OpenAI API calls disallowed by policy) |
| `qdrant-client-data-models` | Vector storage data models / Qdrant Cloud | **Optional** (local in-memory/file fallback; Qdrant Cloud not required) |
| `unleash-client-python-container-blueprint` | Feature flags | **Optional** (local defaults; hosted Unleash not required) |
| `resend-python-container-blueprint` | Transactional email | **Not required** in local/sandbox (paid external service) |
| `stripe-python-api-subsystem` | Billing / subscriptions | **Not required** in local/sandbox (paid external service) |
| AWS ECS / SQS / S3 | Remote container builds & async job queues | **Optional / Disabled** (`ENVIOR_BUILDER_DRY_RUN=true`) |
| OpenAI / Anthropic APIs | External LLM APIs | **Disallowed** by ENVIOR model policy (`model_routing.py`) |
