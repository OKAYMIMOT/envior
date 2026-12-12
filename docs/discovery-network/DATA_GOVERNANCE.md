# Discovery Network — Data Governance & Social Research Ethics Specification (PR 0.5)

## 1. Data Classification (`GOV-DATA-001`)

All ingested, retained, indexed, exported, and inferred data must be tagged with one of five canonical classifications (`DataClassification` in `packages/discovery_contracts/governance.py`):

| Classification | Description | Model Inference | Default Export |
| --- | --- | --- | --- |
| `public` | Openly available public datasets and literature | Allowed if connector permits | Allowed if connector permits |
| `licensed_restricted` | Commercial or license-bound sources | Prohibited | Denied unless explicitly approved |
| `internal` | Internal research notes and synthetic artifacts | Allowed if connector permits | Denied by default |
| `confidential` | Partner or restricted operational data | Allowed only with explicit policy | Denied by default |
| `personal_sensitive` | PII, health, beneficiary, or protected demographic data | Strictly prohibited | Denied by default |

## 2. Connector Permissions, Retention & Deletion

Every connector must declare a `ConnectorPermissionPolicy` specifying:
- `allowed_classifications`
- `allow_ingest`, `allow_retain`, `allow_index`, `allow_export`, `allow_model_inference`
- `retention_days` (1–3650 days, default 90)
- `deletion_workflow_required` (default `true`)

Restrictions are enforced in code via `ConnectorPermissionPolicy.check_action(classification, operation)`.

## 3. Social & Operational Research Ethics (`GOV-ETHICS-001`)

For **HUMANITY ATLAS** and **GHOST**, all requests must pass `validate_social_research_request`:
- **Aggregation & minimization:** Group size must meet or exceed the minimum aggregation threshold (default `>= 5`) unless individual tracking is explicitly authorized.
- **No deanonymization:** `attempt_deanonymization` is strictly prohibited.
- **No individual service-access ranking:** `rank_individuals_for_services` is strictly prohibited.
- **Consent & opt-out:** Sensitive or confidential data requires documented consent/agreements and an opt-out/correction pathway.
- **Representativeness:** Missing populations and coverage limitations must be documented.
