# Harborlight Big Bear — Test Architecture & Regression Suite (PR 1.29 / PR 02)

## Test Layers & Stable Commands

| Layer | Stable Command | CI Job | Isolation Strategy | PostgreSQL Required |
| --- | --- | --- | --- | --- |
| `unit` | `pytest -m unit -q` | `unit-and-service-tests` | Pure function / isolated in-memory state | No |
| `service` | `pytest -m service -q` | `unit-and-service-tests` | Fresh service instances with deterministic fictional seed | No |
| `api` | `pytest -m api -q` | `api-and-regression-tests` | Fresh `create_app()` per test via `TestClient` | No |
| `db` | `pytest -m db -q` | `db-postgres-rls-tests` | Transactional rollback / isolated schema; PostgreSQL 16 for concurrency & RLS | **Yes** |
| `e2e` | `pytest -m e2e -q` | `browser-e2e-tests` | Isolated app instance covering full UI + API workflows | No |
| `security` | `pytest -m security -q` | `lint-and-security` | Isolated app verifying headers, RBAC, PII minimization | No |
| `regression` | `pytest -m regression -q` | `api-and-regression-tests` | Deterministic seed + isolated app for verified capabilities & fixed defects | No |

## Deterministic Fictional Pantry Fixtures

All test fixtures are generated deterministically via `app.test_architecture.generate_deterministic_pantry_seed(seed=42)` and exposed via `tests/conftest.py` (`pantry_seed` fixture) and `GET /api/v1/test-architecture/seed`.

- Zero real household PII.
- Identical output for identical seeds across runs and CI workers.

## API & UI Endpoints

- `GET /api/v1/test-architecture/layers`
- `GET /api/v1/test-architecture/seed?seed=42`
- `GET /api/v1/test-architecture/regressions`
- `POST /api/v1/test-architecture/regressions`
- `GET /api/v1/test-architecture/evidence`
- `GET /ui/test-architecture`
