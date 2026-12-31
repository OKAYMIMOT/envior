# Repository Ingestion Report — `aquasecurity/trivy`

- **Ingested At:** `2026-12-14T21:10:26.005284+00:00`
- **Repository URL:** `https://github.com/aquasecurity/trivy`
- **Immutable Commit SHA:** `c022cf9513159bda7ac6774d6b58a67a65c253b6`
- **Snapshot ID:** `snap_b08fd5b875a2c154ba61ac9c`
- **Files Analyzed / Excluded:** `3359` / `27`
- **Primary License:** `Apache-2.0`
- **Reuse Assessment:** PERMISSIVE_REUSE_ELIGIBLE (Apache-2.0)

## Focus Areas
- Dependency Scanning
- Container Scanning
- IaC Security

## Software DNA & Coverage
- **Modules Parsed:** `1950` (`full=4`, `partial=1946`, `unsupported=1409`, `parse_error=0`)
- **Dependency Edges:** `10857`
- **Entrypoints:** `0`
- **Routes / Models / Migrations:** `4` / `1160` / `0`
- **Config Requirements:** `7`

## Workflow & Permission Analysis
- **State Transitions Observed:** `0`
- **Events & Background Jobs Observed:** `0`
- **Auth Boundaries Observed:** `0`
- **Ownership Rules Inferred:** `0`

## Extracted Capability Candidates
- `.github` (`component`, 34 files, 0 models, 10 interfaces, license=`Apache-2.0`)
- `cmd` (`component`, 1 files, 0 models, 2 interfaces, license=`Apache-2.0`)
- `e2e` (`component`, 1 files, 0 models, 4 interfaces, license=`Apache-2.0`)
- `examples` (`component`, 2 files, 1 models, 10 interfaces, license=`Apache-2.0`)
- `helm` (`component`, 11 files, 0 models, 10 interfaces, license=`Apache-2.0`)
- `integration` (`component`, 64 files, 0 models, 10 interfaces, license=`Apache-2.0`)
- `internal` (`component`, 18 files, 7 models, 10 interfaces, license=`Apache-2.0`)
- `magefiles` (`component`, 10 files, 9 models, 10 interfaces, license=`Apache-2.0`)
- `pkg` (`subsystem`, 1792 files, 1085 models, 4 interfaces, license=`Apache-2.0`)
- `rpc` (`component`, 5 files, 58 models, 10 interfaces, license=`Apache-2.0`)

## License & Provenance Report
- `LICENSE`: `Apache-2.0`
- `NOTICE`: `detected`
- `docs/guide/scanner/license.md`: `AGPL-3.0`
- `integration/testdata/license-cyclonedx.json.golden`: `MIT`
- `integration/testdata/fixtures/sbom/license-cyclonedx.json`: `MIT`
- `pkg/dependency/parser/java/jar/testdata/license-from-jenkins-plugin.jar`: `detected`
- `pkg/dependency/parser/ruby/gemspec/testdata/license.gemspec`: `detected`
- `pkg/fanal/analyzer/language/nodejs/license/license.go`: `detected`
- `pkg/fanal/analyzer/language/nodejs/license/license_test.go`: `GPL-3.0`
- `pkg/fanal/analyzer/language/python/packaging/testdata/license-file-dist/typing_extensions-4.4.0.dist-info/LICENSE.txt`: `GPL-3.0`
- `pkg/fanal/analyzer/licensing/license.go`: `detected`
- `pkg/fanal/analyzer/licensing/license_test.go`: `AGPL-3.0`
- `pkg/fanal/analyzer/licensing/testdata/licensed.c`: `AGPL-3.0`
- `pkg/fanal/analyzer/pkg/dpkg/testdata/license-pattern-and-classifier-copyright`: `detected`
- `pkg/fanal/types/license.go`: `detected`
- `pkg/flag/license_flags.go`: `detected`
- `pkg/licensing/expression/licenses.json`: `AGPL-3.0`
- `pkg/licensing/testdata/LICENSE_apache2`: `Apache-2.0`
- `pkg/licensing/testdata/LICENSE_creativecommons`: `detected`
- `pkg/licensing/testdata/licensed.c`: `AGPL-3.0`

## Test & Runtime Report
- **Frameworks Detected:** `none`
- **Runtime Requirements:** `docker`
- **Tests Discovered:** `1`
- **Tests Executed:** `False` (`unrun_reason=execution_not_requested`)
- **Evidence-Backed Maturity Cap:** `L2`
