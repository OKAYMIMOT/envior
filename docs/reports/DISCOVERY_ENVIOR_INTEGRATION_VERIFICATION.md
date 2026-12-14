# Discovery ↔ ENVIOR Integration Verification (PR 3.0)

## 1. Integration Path Traced
1. **Contract & Validation** (`packages/envior_integration/request_contract.py`):
   - Versioned `EngineeringRequest` (`CONTRACT_SCHEMA_VERSION = "1.0.0"`) with `request_id`, `correlation_id`, `investigation_id`, `problem_id`, `project_id`, `evidence_references`, `confidence`, `risk_class`, `data_classification`, `allowed_tools`, `budget`, `approval`, and `requester_id`.
   - Versioned `EngineeringResult` with `request_id`, `correlation_id`, `project_id`, `job_id`, `status`, `source_revision`, `plan_references`, `build_test_references`, `artifacts`, `security_references`, `verification_results`, `errors`, `warnings`, `retryable`, and `completed_at`.
2. **Adapter** (`packages/envior_integration/adapter.py`):
   - `EnviorIntegrationAdapter` enforces `PermissionScope`, injects `Authorization`, `X-Service-Id`, `X-Tenant-Id`, `X-Correlation-Id`, and `Idempotency-Key` headers, and applies bounded retries with backoff.
   - Added `submit_engineering_request()`, `get_engineering_result()`, `liveness_check()`, and `readiness_check()`.
3. **Control Plane Intake & Persistence** (`apps/control-plane/app/discovery_routes.py`):
   - Added durable SQLite-backed persistence (`ENVIOR_DISCOVERY_DB_PATH`) for `engineering_requests` and `engineering_results`.
   - Added `POST /api/v1/discovery/engineering-requests` with idempotency and cross-tenant isolation (`403 Forbidden`).
   - Added `GET /api/v1/discovery/engineering-requests/{request_id}` with cross-tenant isolation.
   - Separated `GET /api/v1/discovery/health/live` and `GET /api/v1/discovery/health/ready`.
4. **Status Consistency** (`packages/dscvrysrch/app.py`):
   - Replaced conflicting hardcoded `C:\Users\miles\ENVIOR\project-inbox` and relative `project-inbox` paths with a single `_resolve_project_inbox_dir()` helper (`ENVIOR_PROJECT_INBOX_DIR` override or repo-relative `project-inbox`).

## 2. Verification Results
Ran `.venv/Scripts/pytest.exe tests/unit/test_pr3_discovery_envior_integration.py tests/unit/test_envior_integration_adapter.py tests/unit/test_discovery_contracts.py -v`:
- **13 passed, 0 failed** (0.99s).
