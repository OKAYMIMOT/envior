# Harborlight Big Bear — Production Go-Live Report (PR 1.24)

> **Status:** Pre-Authorization Gate Template — Real production operations must NOT be authorized until every mandatory gate below is verified with evidence and Pantry Leadership provides written sign-off.

## Release Certification Metadata
- **Release Commit SHA:** _Record exact tested release commit SHA before go-live_
- **Target Environment:** `production`
- **Rollback Owner:** _Assign named owner_
- **Incident Owner:** _Assign named owner_
- **Recovery Owner:** _Assign named owner_
- **Leadership Approver:** _Pending written pantry leadership sign-off_

## Mandatory Go-Live Gates
1. `workflow_discovery_signoff` — Pantry leadership signs off on workflow discovery and operating policies.
2. `e2e_critical_workflows` — All critical agreed workflows pass end-to-end tests.
3. `ci_green` — Current default branch and release-candidate CI are green.
4. `security_findings_clear` — No unresolved critical/high security finding remains.
5. `privacy_security_review` — Independent privacy/security review is complete.
6. `roles_tenant_audit` — Roles, tenant boundaries, and audit behavior pass.
7. `backup_restore_drill` — Backup/restore succeeds and recovery owners are assigned.
8. `monitoring_runbooks` — Monitoring, incident response, support, and operator runbooks are ready.
9. `training_data_migration` — Staff training and data migration are accepted.
10. `release_record_rollback` — Exact release commit, environment, known limitations, and rollback plan are recorded.
11. `leadership_go_live_approval` — Pantry leadership explicitly approves go-live.

## Live Certification Endpoints
- Readiness API: `GET /api/v1/go-live/readiness`
- Markdown Report Export: `GET /api/v1/go-live/report.md`
- Certification UI: `GET /ui/go-live`
