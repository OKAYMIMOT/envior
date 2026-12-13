# PR 0.5 — Durable Job-Runtime Assessment

- **Status:** Accepted
- **Date:** 2026-12-13
- **PR:** PR 0.5 — Durable job-runtime assessment
- **Related:** `docs/discovery-network/PR-0.1-BASELINE-AUDIT.md`, `docs/discovery-network/PR-0.4-OPERATIONAL-CONFIGURATION-AUDIT.md`, `apps/control-plane/app/jobs_routes.py`, `workers/jobs/sqs_worker.py`

---

## 1. Objective
Audit all background job execution paths in ENVIOR and Discovery Network to determine whether jobs persist state and support retries, cancellation, idempotency, and resumability across process restarts and duplicate message deliveries. Implement only the missing runtime safeguards identified by the audit.

---

## 2. Current-State Audit Matrix

| Runtime / Endpoint | Persistence | Retries | Cancellation | Idempotency | Resumability | Status |
|---|---|---|---|---|---|---|
| **Control Plane Persistent Jobs** (`apps/control-plane/app/jobs_routes.py`, `JobRecord`) | PostgreSQL / SQLite (`jobs` table) | `attempt_count` / `max_attempts` | `POST /api/v1/jobs/{id}/cancel` | Unique `idempotency_key` on `POST /api/v1/jobs` | `checkpoint_json` + `POST /api/v1/jobs/{id}/resume` | **Verified** (duplicate `resume_job` route removed) |
| **SQS Durable Worker** (`workers/jobs/sqs_worker.py`) | SQLAlchemy `jobs` table + S3 archive | Re-queues `QUEUED` until `max_attempts` | Preserves `CANCELLED` if cancelled mid-run | Skips `SUCCEEDED`, `CANCELLED`, `FAILED`, `RUNNING`; atomic `QUEUED -> RUNNING` claim | Startup `recover_interrupted_jobs(db_url)` + checkpoint pass-through | **Hardened in PR 0.5** |
| **Discovery Workflow Engine** (`packages/network_orchestration/workflow_engine.py`) | File-backed JSON state | Per-step `max_retries` | `WorkflowStatus.CANCELLED` | `completed_idempotency_keys` per step | Resumable DAG execution | **Already satisfied** |
| **Environment Worker Dispatch** (`apps/control-plane/app/main.py:dispatch_environment_job`) | Audit event only (`BackgroundTasks`) | None | None | None | None (in-process only) | **Tracked gap** (migrate to `JobRecord` for long-running env jobs) |
| **Async Repo Analysis** (`apps/control-plane/app/intelligence_routes.py:analyze_repository_async`) | `RepositoryRecord.status = ANALYZING` (`BackgroundTasks`) | None | None | None | None (in-process only) | **Tracked gap** (migrate to `JobRecord` + `process_durable_job`) |

---

## 3. Gaps Identified & Implemented in PR 0.5

1. **Atomic Claim & Duplicate-Delivery Guard (`workers/jobs/sqs_worker.py:process_durable_job`):**
   - Previously only skipped `SUCCEEDED` and `CANCELLED`. Duplicate delivery of an in-flight `RUNNING` job or an exhausted `FAILED` job could re-execute consequential work.
   - Now skips `SUCCEEDED`, `CANCELLED`, `FAILED`, and `RUNNING`, checks `attempt_count >= max_attempts`, and claims the job atomically via `UPDATE jobs SET status = 'RUNNING', attempt_count = :attempt, updated_at = :now WHERE id = :job_id AND status = 'QUEUED'`.
2. **Cancellation-Safe Completion (`workers/jobs/sqs_worker.py:process_durable_job`):**
   - Final status update is guarded with `WHERE id = :job_id AND status = 'RUNNING'` so a concurrent `POST /api/v1/jobs/{id}/cancel` is never overwritten by worker completion.
3. **Retry-Preserving SQS Polling & Crash Recovery (`workers/jobs/sqs_worker.py:poll_once`, `run_worker_daemon`):**
   - `poll_once` retains SQS messages (does not delete) when `outcome["status"] == "QUEUED"` so retryable failures redeliver after visibility timeout.
   - `run_worker_daemon` invokes `recover_interrupted_jobs(db_url)` on startup and routes SQS messages through `process_durable_job` whenever `DATABASE_URL` is configured.
4. **Duplicate Route Cleanup (`apps/control-plane/app/jobs_routes.py`):**
   - Removed duplicate `@router.post("/{job_id}/resume")` handler definition.

---

## 4. L3 Capability Reuse
This PR reuses existing ENVIOR modules (`apps/control-plane/app/jobs_routes.py`, `workers/jobs/sqs_worker.py`, `packages/network_orchestration/workflow_engine.py`) without rebuilding any L3-verified ENVIOR capabilities (`instructor-container-blueprint`, `instructor-data-models`, `instructor-api-subsystem`, `resend-python-container-blueprint`, `openai-swarm-data-models`, `qdrant-client-data-models`, `unleash-client-python-container-blueprint`, `stripe-python-api-subsystem`).

---

## 5. Acceptance Verification
- **Long-running jobs cannot silently disappear on process restart:** Verified by `recover_interrupted_jobs(db_url)` on daemon startup and unit tests (`test_recover_interrupted_jobs_and_resume_endpoint`).
- **Duplicate delivery does not create duplicate consequential work:** Verified by `idempotency_key` deduplication, atomic `QUEUED -> RUNNING` claim, terminal/in-flight skip guards, and unit tests in `tests/unit/test_durable_job_runtime.py`.
