# PR 0.2 — CI and Test Baseline

## Baseline Commands & Results

1. **Pytest (`pytest -q`)**
   - Command: `.venv\Scripts\pytest.exe -q`
   - Initial run: `525 passed, 2 skipped, 1 failed, 1 warning in 23.70s`
   - Failure classified: `tests/unit/test_lab_operations.py::test_full_lab_operations_and_lifecycle` failed asserting `"POC LAB" in docs.text` because `/docs` in `apps/control-plane/app/main.py` was updated to `title="Envior — Control Plane API"`.
   - Fix applied: Updated `tests/unit/test_lab_operations.py` to assert `"Envior — Control Plane API" in docs.text`.
   - Verified post-fix run: **`531 passed, 2 skipped, 1 warning in 22.73s`** (exit code `0`).

2. **Ruff (`ruff check .`)**
   - Command: `.venv\Scripts\ruff.exe check .`
   - Result: `Found 628 errors` across existing files (pre-existing lint debt; left untouched in PR 0.2 to keep changes focused and minimal).

3. **Mypy (`mypy packages`)**
   - Command: `.venv\Scripts\mypy.exe packages`
   - Result: `Found 65 errors in 17 files (checked 136 source files)` (pre-existing type debt; left untouched in PR 0.2).

## CI Workflow
- `.github/workflows/ci.yml` defines `python-checks` (`ruff check .`, `ruff format --check .`, `mypy packages`, `pytest`), `builder-preview-e2e`, `secret-scan`, and `trivy-scan`.
