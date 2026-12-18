"""Root pytest configuration: isolate root `app` vs `apps/control-plane/app` namespaces."""

from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path

import pytest

# Default to local SQLite during pytest runs so control-plane imports never
# attempt to connect to an unconfigured local PostgreSQL instance.
os.environ.setdefault("DATABASE_URL", "sqlite:///./envior_app.db")

_REPO_ROOT = Path(__file__).resolve().parents[1]
_CONTROL_PLANE_DIR = str(_REPO_ROOT / "apps" / "control-plane")
_ROOT_APP_TESTS = {
    "test_pr1_1_models_db.py",
    "test_pr1_2_api_crud.py",
    "test_pr2_1_security_rbac.py",
    "test_pr2_2_semantic_search.py",
    "test_pr3_1_remediation_audit.py",
    "test_pr3_2_ui_flags_billing.py",
    "test_pr4_1_load_chaos.py",
    "test_pr5_0_command_center.py",
}


def _switch_app_namespace(*, use_root_app: bool) -> None:
    """Ensure `import app` resolves to either repo-root `app/` or `apps/control-plane/app/`."""
    repo_str = str(_REPO_ROOT)
    for mod_name in list(sys.modules):
        if mod_name == "app" or mod_name.startswith("app."):
            del sys.modules[mod_name]

    if use_root_app:
        while _CONTROL_PLANE_DIR in sys.path:
            sys.path.remove(_CONTROL_PLANE_DIR)
        if repo_str in sys.path:
            sys.path.remove(repo_str)
        sys.path.insert(0, repo_str)
    else:
        if _CONTROL_PLANE_DIR in sys.path:
            sys.path.remove(_CONTROL_PLANE_DIR)
        sys.path.insert(0, _CONTROL_PLANE_DIR)
    importlib.invalidate_caches()


class _AppNamespaceModule(pytest.Module):
    def collect(self):  # type: ignore[no-untyped-def]
        name = self.path.name
        if name in _ROOT_APP_TESTS:
            _switch_app_namespace(use_root_app=True)
        elif "app" in sys.modules:
            mod_file = getattr(sys.modules["app"], "__file__", "") or ""
            if str(_REPO_ROOT / "app").lower() in mod_file.lower():
                _switch_app_namespace(use_root_app=False)
        return super().collect()


def pytest_pycollect_makemodule(module_path: Path, parent: pytest.Collector) -> pytest.Module:
    """Use _AppNamespaceModule so `app` namespace switches immediately before import."""
    return _AppNamespaceModule.from_parent(parent, path=module_path)


def pytest_runtest_setup(item: pytest.Item) -> None:
    """Keep `app` namespace aligned when switching between root-app and control-plane tests."""
    name = item.path.name
    current_file = getattr(sys.modules.get("app"), "__file__", "") or ""
    root_app_prefix = str(_REPO_ROOT / "app").lower()
    if name in _ROOT_APP_TESTS:
        if root_app_prefix not in current_file.lower():
            _switch_app_namespace(use_root_app=True)
    else:
        if current_file and root_app_prefix in current_file.lower():
            _switch_app_namespace(use_root_app=False)
        elif _CONTROL_PLANE_DIR not in sys.path:
            sys.path.insert(0, _CONTROL_PLANE_DIR)
