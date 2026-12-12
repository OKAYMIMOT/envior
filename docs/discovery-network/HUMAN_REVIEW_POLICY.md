# Discovery Network — Human Review & Approval Policy (PR 0.5)

## 1. Human Approval Matrix (`GOV-APPROVAL-001`)

Enforced in backend code via `evaluate_human_approval(action, has_explicit_approval)` in `packages/discovery_contracts/governance.py`. Approval gates cannot be bypassed by prompts or alternate API routes.

### High Autonomy Allowed (No Pre-Approval Required)
- `public_source_research`
- `non_destructive_analysis`
- `synthetic_data_experiment`
- `isolated_code_execution`
- `bounded_simulation`
- `draft_report_generation`

### Explicit Human Approval Required
- `contact_people_or_orgs`
- `collect_human_subject_data`
- `ingest_private_or_beneficiary_data`
- `publish_findings_or_media`
- `spend_or_billable_infra`
- `deploy_or_change_live_system`
- `physical_world_intervention`
- `export_restricted_data`

### Strictly Prohibited Autonomously
- `high_impact_individual_decision` — Decisions affecting access to services, employment, credit, health, housing, or legal status must never be made autonomously by the system.
