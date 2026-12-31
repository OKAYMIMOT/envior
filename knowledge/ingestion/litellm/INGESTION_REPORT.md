# Repository Ingestion Report — `BerriAI/litellm`

- **Ingested At:** `2026-12-14T21:04:47.374274+00:00`
- **Repository URL:** `https://github.com/BerriAI/litellm`
- **Immutable Commit SHA:** `2c912245a15881e3a1bb5ccf7dc0643a11459747`
- **Snapshot ID:** `snap_5fbd66dced9f5f1ef2899853`
- **Files Analyzed / Excluded:** `17713` / `7`
- **Primary License:** `MIT`
- **Reuse Assessment:** PERMISSIVE_REUSE_ELIGIBLE (MIT)

## Focus Areas
- Unified Model Gateway
- Routing & Fallbacks
- Budget Tracking

## Software DNA & Coverage
- **Modules Parsed:** `16169` (`full=10316`, `partial=5853`, `unsupported=1544`, `parse_error=0`)
- **Dependency Edges:** `142429`
- **Entrypoints:** `335`
- **Routes / Models / Migrations:** `1204` / `9730` / `396`
- **Config Requirements:** `1465`

## Workflow & Permission Analysis
- **State Transitions Observed:** `1419`
- **Events & Background Jobs Observed:** `870`
- **Auth Boundaries Observed:** `1426`
- **Ownership Rules Inferred:** `3432`

## Extracted Capability Candidates
- `.github` (`component`, 85 files, 0 models, 10 interfaces, license=`MIT`)
- `litellm` (`subsystem`, 9543 files, 8008 models, 1110 interfaces, license=`MIT`)
- `litellm-blueprint` (`blueprint`, 390 files, 9730 models, 1204 interfaces, license=`MIT`)

## License & Provenance Report
- `LICENSE`: `MIT`
- `litellm/deploy/terraform/provider/LICENSE`: `Apache-2.0`
- `litellm/enterprise/LICENSE.md`: `detected`
- `litellm/proxy-extras/LICENSE`: `MIT`
- `litellm/rust/crates/gateway/src/license.rs`: `detected`
- `litellm/rust/crates/license/src/license.rs`: `detected`
- `litellm/ui/litellm-dashboard/src/components/chat/moyai/LICENSE.txt`: `MIT`
- `litellm/ui/litellm-dashboard/src/utils/licenseUtils.test.ts`: `detected`
- `litellm/ui/litellm-dashboard/src/utils/licenseUtils.ts`: `detected`
- `litellm/vscode-extension/LICENSE`: `MIT`
- `tests/code_coverage_tests/license_cache.json`: `AGPL-3.0`
- `tests/e2e/ui/tests/proxy-admin/license.spec.ts`: `detected`

## Test & Runtime Report
- **Frameworks Detected:** `pytest`
- **Runtime Requirements:** `python`
- **Tests Discovered:** `5365`
- **Tests Executed:** `False` (`unrun_reason=execution_not_requested`)
- **Evidence-Backed Maturity Cap:** `L2`
