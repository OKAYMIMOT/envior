# Envior — Operational Readiness, Installation & Recovery Guide

## 1. Clean Installation
```bash
git clone https://github.com/OKAYMIMOT/envior.git
cd envior
python -m venv .venv
.venv/Scripts/activate  # or: source .venv/bin/activate
pip install -e ".[dev]"
pytest -q
```

## 2. Security & Secret Management
- Configure `ENVIOR_AUTH_MODE=token` (or `jwt`/`oidc`) in production.
- Store `ENVIOR_API_TOKEN`, `ENVIOR_JWT_SECRET`, and `DATABASE_URL` in AWS Secrets Manager — never commit `.env` files.
- Configure `ENVIOR_APPROVED_WORKSPACE_ROOTS` to confine Foundry workspace writes.
- Set `ENVIOR_SANDBOX_REQUIRE_CONTAINER=1` in production workers so untrusted code fails closed if Docker is unavailable.
- Configure `ENVIOR_RATE_LIMIT_PER_MINUTE` and `ENVIOR_MAX_REQUEST_BYTES` for API quotas.

## 3. Backup, Restore & Data Retention
- Use `workers.provisioning.ops_readiness.backup_sqlite_db` and `restore_and_verify_sqlite_db` to back up and verify persistent engineering memory and local catalog SQLite databases (`PRAGMA integrity_check` + SHA-256 verification).
- Use `cleanup_expired_workspaces` (and `.github/workflows/reap-previews.yml`) to reap expired temporary workspaces and preview environments.
- See [DISASTER_RECOVERY_RUNBOOK.md](DISASTER_RECOVERY_RUNBOOK.md) and `/api/v1/ops/slo-dr/*` for operational SLO targets, automated backup schedules/retention, measurable RTO/RPO restore drills, incident timelines/postmortems, and capacity planning.

## 4. Known Limitations
- Full `SecurityGate` enforcement requires pinned scanner binaries (`gitleaks`, `semgrep`, `trivy`, `syft`, `nuclei`); missing scanners are reported as `missing` and block mandatory gates.
- Symlink-escape unit tests require elevated privileges on Windows and execute automatically on Linux CI.
