# Repository Ingestion Report — `semgrep/semgrep`

- **Ingested At:** `2026-12-14T21:27:47.815196+00:00`
- **Repository URL:** `https://github.com/semgrep/semgrep`
- **Immutable Commit SHA:** `b4c8eefe0266a513f5e159ea8bd9ab8a9e7f8fef`
- **Snapshot ID:** `snap_377b40a1b0fe18ac7bd7187b`
- **Files Analyzed / Excluded:** `13249` / `2`
- **Primary License:** `GPL-3.0`
- **Reuse Assessment:** BLOCKED_FOR_DIRECT_SOURCE_REUSE (GPL-3.0 copyleft boundary — use for architectural pattern reference or clean-room reimplementation only)

## Focus Areas
- Static Code Analysis
- Custom Rules
- Security Checks

## Software DNA & Coverage
- **Modules Parsed:** `3127` (`full=944`, `partial=2183`, `unsupported=10098`, `parse_error=24`)
- **Dependency Edges:** `3283`
- **Entrypoints:** `27`
- **Routes / Models / Migrations:** `12` / `422` / `0`
- **Config Requirements:** `139`

## Workflow & Permission Analysis
- **State Transitions Observed:** `29`
- **Events & Background Jobs Observed:** `24`
- **Auth Boundaries Observed:** `0`
- **Ownership Rules Inferred:** `11`

## Extracted Capability Candidates
- `.github` (`component`, 16 files, 3 models, 10 interfaces, license=`GPL-3.0`)
- `cli` (`component`, 790 files, 228 models, 10 interfaces, license=`GPL-3.0`)
- `languages` (`component`, 77 files, 0 models, 10 interfaces, license=`GPL-3.0`)
- `libs` (`component`, 252 files, 53 models, 10 interfaces, license=`GPL-3.0`)
- `perf` (`component`, 32 files, 0 models, 10 interfaces, license=`GPL-3.0`)
- `r-blueprint` (`blueprint`, 182 files, 422 models, 12 interfaces, license=`GPL-3.0`)

## License & Provenance Report
- `LICENSE`: `GPL-3.0`
- `cli/LICENSE`: `detected`
- `cli/src/semdep/external/packaging/LICENSE`: `detected`
- `cli/src/semdep/external/packaging/LICENSE.APACHE`: `Apache-2.0`
- `cli/src/semdep/external/packaging/LICENSE.BSD`: `BSD-3-Clause`
- `cli/src/semdep/external/parsy/LICENSE`: `MIT`
- `cli/src/semgrep/semgrep_interfaces/LICENSE`: `GPL-3.0`
- `cli/src/semgrep/semgrep_interfaces/NOTICE`: `detected`
- `languages/bash/tree-sitter/semgrep-bash/fyi/semgrep-grammars/src/tree-sitter-bash/LICENSE`: `MIT`
- `languages/cairo/tree-sitter/semgrep-cairo/fyi/semgrep-grammars/src/tree-sitter-cairo/LICENSE`: `MIT`
- `languages/circom/tree-sitter/semgrep-circom/fyi/semgrep-grammars/src/tree-sitter-circom/LICENSE`: `MIT`
- `languages/cpp/menhir/license.txt`: `GPL-3.0`
- `languages/cpp/tree-sitter/semgrep-cpp/fyi/semgrep-grammars/src/tree-sitter-c/LICENSE`: `MIT`
- `languages/cpp/tree-sitter/semgrep-cpp/fyi/semgrep-grammars/src/tree-sitter-cpp/LICENSE`: `MIT`
- `languages/csharp/tree-sitter/semgrep-c-sharp/fyi/semgrep-grammars/src/tree-sitter-c-sharp/LICENSE`: `MIT`
- `languages/dart/tree-sitter/semgrep-dart/fyi/semgrep-grammars/src/tree-sitter-dart/LICENSE`: `MIT`
- `languages/dockerfile/tree-sitter/semgrep-dockerfile/fyi/semgrep-grammars/src/tree-sitter-dockerfile/LICENSE`: `MIT`
- `languages/fga/tree-sitter/semgrep-fga/fyi/semgrep-grammars/src/tree-sitter-fga/LICENSE`: `MIT`
- `languages/go/tree-sitter/semgrep-go/fyi/semgrep-grammars/src/tree-sitter-go/LICENSE`: `MIT`
- `languages/hack/tree-sitter/semgrep-hack/fyi/semgrep-grammars/src/tree-sitter-hack/LICENSE`: `MIT`

## Test & Runtime Report
- **Frameworks Detected:** `pytest`
- **Runtime Requirements:** `docker, python`
- **Tests Discovered:** `152`
- **Tests Executed:** `False` (`unrun_reason=execution_not_requested`)
- **Evidence-Backed Maturity Cap:** `L2`
