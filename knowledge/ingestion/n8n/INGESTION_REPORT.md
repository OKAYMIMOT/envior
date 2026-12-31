# Repository Ingestion Report — `n8n-io/n8n`

- **Ingested At:** `2026-12-14T21:22:47.149197+00:00`
- **Repository URL:** `https://github.com/n8n-io/n8n`
- **Immutable Commit SHA:** `3e40455ee7d56fd767587339190eb5bb10a5a5f9`
- **Snapshot ID:** `snap_adbb135b54fdd7bfff995adb`
- **Files Analyzed / Excluded:** `38897` / `26`
- **Primary License:** `detected`
- **Reuse Assessment:** LEGAL_REVIEW_REQUIRED (detected)

## Focus Areas
- Visual Workflow Construction
- Integrations
- Triggers & Webhooks

## Software DNA & Coverage
- **Modules Parsed:** `29295` (`full=88`, `partial=29207`, `unsupported=9602`, `parse_error=0`)
- **Dependency Edges:** `124299`
- **Entrypoints:** `885`
- **Routes / Models / Migrations:** `62` / `36090` / `588`
- **Config Requirements:** `1368`

## Workflow & Permission Analysis
- **State Transitions Observed:** `318`
- **Events & Background Jobs Observed:** `2301`
- **Auth Boundaries Observed:** `0`
- **Ownership Rules Inferred:** `140`

## Extracted Capability Candidates
- `.agents` (`component`, 35 files, 1 models, 10 interfaces, license=`detected`)
- `.devcontainer` (`component`, 17 files, 0 models, 10 interfaces, license=`detected`)
- `.github` (`component`, 271 files, 2 models, 10 interfaces, license=`detected`)
- `docker` (`component`, 8 files, 0 models, 6 interfaces, license=`detected`)
- `packages` (`subsystem`, 28752 files, 35955 models, 62 interfaces, license=`detected`)
- `security` (`component`, 1 files, 0 models, 2 interfaces, license=`detected`)
- `r-blueprint` (`blueprint`, 1165 files, 36090 models, 62 interfaces, license=`detected`)

## License & Provenance Report
- `LICENSE.md`: `detected`
- `LICENSE_EE.md`: `detected`
- `.agents/review-rules/backend/license-enforcement.md`: `detected`
- `packages/@n8n/backend-common/src/license-state.ts`: `detected`
- `packages/@n8n/backend-common/src/__tests__/license-state.test.ts`: `detected`
- `packages/@n8n/cli/LICENSE.md`: `detected`
- `packages/@n8n/codemirror-lang-html/LICENSE`: `MIT`
- `packages/@n8n/codemirror-lang-sql/LICENSE`: `MIT`
- `packages/@n8n/config/src/configs/license.config.ts`: `detected`
- `packages/@n8n/db/src/repositories/license-metrics.repository.ts`: `detected`
- `packages/@n8n/decorators/src/controller/licensed.ts`: `detected`
- `packages/@n8n/decorators/src/controller/__tests__/license.test.ts`: `detected`
- `packages/@n8n/extension-sdk/LICENSE`: `detected`
- `packages/@n8n/json-schema-to-zod/LICENSE`: `ISC`
- `packages/@n8n/tournament/LICENSE.md`: `Apache-2.0`
- `packages/@n8n/typeorm/LICENSE`: `MIT`
- `packages/cli/src/license.ts`: `detected`
- `packages/cli/src/__tests__/license.test.ts`: `detected`
- `packages/cli/src/errors/response-errors/license-eula-required.error.ts`: `detected`
- `packages/cli/src/errors/response-errors/__tests__/license-eula-required.error.test.ts`: `detected`

## Test & Runtime Report
- **Frameworks Detected:** `npm-test, pytest`
- **Runtime Requirements:** `node, python`
- **Tests Discovered:** `10350`
- **Tests Executed:** `False` (`unrun_reason=execution_not_requested`)
- **Evidence-Backed Maturity Cap:** `L2`
