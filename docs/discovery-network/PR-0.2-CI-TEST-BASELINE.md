# PR 0.2 — CI and Test Baseline

## Baseline Commands & Results

1. **Pytest (`pytest -q`)**
   - Command: `.venv\Scripts\pytest.exe -q`
   - Initial audit run (prior baseline, commit `7a209a5`):
     - `525 passed, 2 skipped, 1 failed` → fixed `tests/unit/test_lab_operations.py` to assert `"Envior — Control Plane API" in docs.text` → `531 passed, 2 skipped`.
   - Current baseline audit run (after Projects 1–22 additions):
     - Initial run: `1 failed, 1041 passed, 2 skipped, 5 warnings in 51.56s`.
     - Failure classified: `tests/test_pr12_5_pr_roadmap_generator.py::test_generate_pr_roadmap_from_project_inbox` asserted exact single-file equality against the live `project-inbox/prs/` and `project-inbox/roadmap/` directories, which broke once additional project specs (`lack-of-autonomy-in-social-media_prs.md`) were added to `project-inbox/`.
     - Fix applied: Updated `tests/test_pr12_5_pr_roadmap_generator.py` to assert membership (`"DISCOVERY_NETWORK_ENVIOR_PR_BACKLOG.md" in roadmap["pr_sources"]`) and presence of the master roadmap rather than single-file exclusivity.
   - Classified skipped tests (2 total, neither hidden nor silent):
     - `tests/unit/test_foundry_composition_security.py` (line 188): skipped on non-elevated Windows hosts where OS symlink creation requires Developer Mode / Administrator privileges.
     - `tests/unit/test_isolated_sandbox.py` (line 127): skipped on non-elevated Windows hosts for the same symlink-privilege reason.
   - Added baseline guardrail tests: `tests/unit/test_ci_baseline.py` (4 tests verifying `.github/workflows/ci.yml`, `pyproject.toml`, Python 3.11 AST compatibility of `workers/foundry/assembler.py`, and this baseline record).
   - Verified post-fix run: **`1049 passed, 2 skipped, 5 warnings in 42.81s`** (exit code `0`).

2. **Ruff (`ruff check .`)**
   - Command: `.venv\Scripts\ruff.exe check . --statistics`
   - Syntax check command: `.venv\Scripts\ruff.exe check . --select E9,F63,F7,F82`
   - Failure classified: `workers/foundry/assembler.py` had 9 Python 3.11 `invalid-syntax` errors (f-string backslashes and outer-quote reuse introduced in Python 3.12, breaking the CI target `python-version: "3.11"`).
   - Fix applied: Extracted the conditional HTML snippets in `_render_web_ui_html()` into local variables so `ruff check . --select E9,F63,F7,F82` exits `0` with 0 syntax errors.
   - Remaining pre-existing lint debt: `1433` style/upgrade diagnostics across existing modules (primarily `E501`, `UP045`, `UP017`, `UP006`, `UP042`); left untouched in PR 0.2 to avoid unrelated churn.

3. **Mypy (`mypy packages`)**
   - Command: `.venv\Scripts\mypy.exe packages`
   - Result: Pre-existing strict-mode type errors across `packages/` (classified as pre-existing type debt; left untouched in PR 0.2).

4. **Coverage Reporting**
   - Standard command (once `pytest-cov` is installed in the environment):
     `pytest --cov=packages --cov=workers --cov-report=term-missing`
   - Fallback using Python's built-in `trace` or `coverage` when `pytest-cov` is not installed.

## CI Workflow
- `.github/workflows/ci.yml` defines:
  - `python-checks` (Python 3.11: `ruff check .`, `ruff format --check .`, `mypy packages`, `pytest`)
  - `builder-preview-e2e` (`pytest tests/unit/test_builder.py -q` in dry-run mode)
  - `secret-scan` (`gitleaks/gitleaks-action@v2`)
  - `trivy-scan` (`aquasecurity/trivy-action@master`, `CRITICAL,HIGH`)
