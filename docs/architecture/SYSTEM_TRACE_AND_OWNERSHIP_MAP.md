# P0-04 — End-to-End System Trace & Architecture Ownership Map

**Status:** Verified against repository implementation  
**Machine-verifiable source:** [workers/intelligence/system_trace.py](../../workers/intelligence/system_trace.py)  
**Verification tests:** [tests/test_p0_04_system_trace.py](../../tests/test_p0_04_system_trace.py)

---

## 1. End-to-End Pipeline Trace

```text
user_input -> project_state -> requirements -> discovery -> catalog_retrieval
  -> architecture -> composition -> build -> tests -> independent_verification
  -> preview -> delivery -> memory_update
```

| # | Stage | Next Stage | Owner Module | Input Contract | Output Contract | State Transition | Failure Behavior |
|---|---|---|---|---|---|---|---|
| 1 | `user_input` | `project_state` | `apps/control-plane/app/command_routes.py` | `POST /api/v1/command` or CLI prompt payload | Validated `CommandRequest` / `ProjectCreate` | `NONE -> REQUEST_RECEIVED` | Return HTTP 400/422 with validation errors; no mutation. |
| 2 | `project_state` | `requirements` | `apps/control-plane/app/models.py` | Validated `ProjectCreate` / `CommandRequest` | Persisted `Project` & `Run` rows (`apps/control-plane/app/db.py`) | `REQUEST_RECEIVED -> PROJECT_INITIALIZED` | Rollback SQLAlchemy transaction; return HTTP 500/409. |
| 3 | `requirements` | `discovery` | `workers/foundry/intake.py` | Raw user prompt + project metadata | Structured requirements spec (`workers/foundry/spec_generator.py`) | `PROJECT_INITIALIZED -> REQUIREMENTS_DEFINED` | Emit structured intake error and halt before architecture/discovery. |
| 4 | `discovery` | `catalog_retrieval` | `apps/control-plane/app/discovery_routes.py` | Structured requirements + domain signals | Discovery evidence bundle & validated problem records | `REQUIREMENTS_DEFINED -> DISCOVERY_COMPLETED` | Log failure; degrade to explicit unverified-discovery flag. |
| 5 | `catalog_retrieval` | `architecture` | `workers/intelligence/capability_search.py` | Capability queries + compatibility constraints | Ranked L0–L5 capability candidates | `DISCOVERY_COMPLETED -> CAPABILITIES_RETRIEVED` | Return empty candidate set with `gap_discovery` trigger. |
| 6 | `architecture` | `composition` | `workers/foundry/planner_v2.py` | Requirements + capabilities + compatibility matrix | `ApplicationBlueprint` & `ArchitectureGraph` | `CAPABILITIES_RETRIEVED -> ARCHITECTURE_PLANNED` | Reject invalid dependency graph in `planning_verification`. |
| 7 | `composition` | `build` | `workers/foundry/reuse_first_assembly.py` | `ApplicationBlueprint` + verified capabilities | Assembled backend/frontend workspace & PR roadmap | `ARCHITECTURE_PLANNED -> WORKSPACE_COMPOSED` | Quarantine partial assembly; report missing capabilities. |
| 8 | `build` | `tests` | `workers/foundry/project_aware_builder.py` | Composed workspace + build env spec | Built artifacts & dependency install result | `WORKSPACE_COMPOSED -> BUILD_SUCCEEDED` | Mark `BUILD_FAILED`; trigger `bounded_repair` or fail fast. |
| 9 | `tests` | `independent_verification` | `workers/testing/runner.py` | Built workspace + test suites | Structured pytest/lint/integration report | `BUILD_SUCCEEDED -> TESTS_PASSED` | Route failures to `failure_diagnosis` / `autonomous_repair_loop`. |
| 10 | `independent_verification` | `preview` | `workers/testing/independent_product_verifier.py` | Built workspace + test reports + security/policy gates | 14-gate independent verification verdict | `TESTS_PASSED -> VERIFIED` | Block promotion/delivery; persist gate failure evidence. |
| 11 | `preview` | `delivery` | `apps/control-plane/app/lab_routes.py` | Verified workspace + environment profile | Live preview URL + health check status | `VERIFIED -> PREVIEW_READY` | Tear down unhealthy preview and report `PREVIEW_FAILED`. |
| 12 | `delivery` | `memory_update` | `workers/foundry/product_packaging.py` | Verified workspace + completion report | Packaged bundle & promotion record (`workers/foundry/promotion.py`) | `PREVIEW_READY -> DELIVERED` | Abort promotion; retain last verified artifact. |
| 13 | `memory_update` | `None` | `workers/intelligence/durable_memory.py` | Delivery outcome + reuse & verification evidence | Updated engineering memory & `learning_loop` records | `DELIVERED -> MEMORY_UPDATED` | Log non-fatal persistence error; do not revoke delivery. |

---

## 2. Duplicate / Parallel State Stores & Undocumented Handoffs

| Store | Location | Kind | Canonical? | Audit Notes |
|---|---|---|---|---|
| Control Plane Primary DB | `apps/control-plane/app/db.py` (`DATABASE_URL`) | PostgreSQL / SQLite | **Yes** | Authoritative relational store for projects, runs, jobs, capabilities. |
| Root SQLite DB | `envior_app.db` | SQLite | No (Duplicate) | Duplicates `apps/control-plane/envior_app.db` when run from repo root. |
| Control Plane SQLite DB | `apps/control-plane/envior_app.db` | SQLite | No (Duplicate) | Local SQLite DB inside control-plane directory; diverges from root DB. |
| Legacy Prototype DB | `local.db` | SQLite | No (Parallel) | Used by root `app/db.py` prototype outside `apps/control-plane/`. |
| Discovery / MDS DBs | `data/mds_state.db`, `data/audit_dscvrysrch.db` | SQLite | No (Parallel) | Separate Discovery/MDS databases not unified with Alembic migrations. |
| Catalog Memory JSON | `catalog_memory.json`, `workspaces/*/catalog_memory.json` | JSON | No (Parallel) | Duplicated at repo root and per workspace. |
| Autonomous Runner Inbox | `project-inbox/runner_status.json`, `project-inbox/builder_state/` | JSON | No (Undocumented Handoff) | File-based handoff between `scripts/envior_autonomous_runner.py` and control plane. |

---

## 3. Local SQLite vs Production RDS/SQS Ownership & Synchronization

- **Local Development Store:** SQLite (`envior_app.db`) when `DATABASE_URL` is configured with `sqlite:///...` in `apps/control-plane/app/db.py`.
- **Production Relational Store:** Amazon RDS PostgreSQL via `DATABASE_URL` (`postgresql+psycopg://...`), managed by Alembic migrations in `apps/control-plane/alembic/`.
- **Production Async Job Queue:** Amazon SQS polled by `workers/jobs/sqs_worker.py` under bounded `ExecutionQuota` (CPU/memory/timeout/egress), with structured outputs archived to S3 (`jobs/{job_id}/result.json`).
- **In-Process Event Bus:** `apps/control-plane/app/events/bus.py` (`EventBus`) provides in-memory pub/sub with `idempotency_key` deduplication, retries, and an in-memory DLQ. It is **not** persisted across restarts and is **not** bridged to SQS.
- **Synchronization Policy:** Environments are strictly isolated. There is **no** bidirectional SQLite ↔ RDS synchronization; local SQLite is for dev/test only, while RDS is the sole production source of truth.

---

## 4. API & Event Contracts and Versioning

| Contract | Transport | Version | Owner Module | Schema Summary |
|---|---|---|---|---|
| Control Plane REST API | HTTP/JSON | `v1` (`/api/v1`) | `apps/control-plane/app/main.py` | Pydantic v2 models in `apps/control-plane/app/schemas.py`. |
| In-Process EventBus | In-memory pub/sub | `unversioned-v0` | `apps/control-plane/app/events/bus.py` | `Event(topic, payload, event_id, idempotency_key, timestamp, attempts, status)`. |
| SQS Job Message | AWS SQS JSON + S3 | `unversioned-v0` | `workers/jobs/sqs_worker.py` | `{job_type: "repo_analyze"\|"security_gate"\|"integration_test", target: str}`. |

---

## 5. Flagged Disconnected UI Controls & Simulated Features

1. **Simulated Fallbacks (`apps/control-plane/app/real_engine.py`):** Some builder/preview flows fall back to local/synthetic stubs when live AWS or sandbox credentials are not configured.
2. **Simulation Workers (`workers/simulation`):** Simulation utilities exist alongside real execution paths and must remain explicitly gated from production verification verdicts.
3. **Dashboard UI Integrity (`apps/dashboard`):** Thin-client UI views must bind strictly to `/api/v1` endpoints; disconnected buttons and links are audited by `tests/test_ui_button_and_link_integrity.py`.
