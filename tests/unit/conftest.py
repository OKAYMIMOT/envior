"""Ensure tests/unit imports ``app`` from ``apps/control-plane/app``.

Top-level ``tests/test_pr*.py`` modules import the root ``app`` package before
``tests/unit`` is collected, which leaves root ``app`` cached in ``sys.modules``.
This conftest swaps ``sys.modules["app"]`` to the control-plane package before
any ``tests/unit`` module is imported.
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

_CP_ROOT = Path(__file__).resolve().parents[2] / "apps" / "control-plane"
_CP_APP_DIR = _CP_ROOT / "app"

if str(_CP_ROOT) not in sys.path:
    sys.path.insert(0, str(_CP_ROOT))

# Evict any root ``app`` modules cached by top-level tests so ``tests/unit``
# resolves ``app.*`` against ``apps/control-plane/app``.
_current_app = sys.modules.get("app")
_current_path = getattr(_current_app, "__file__", "") or ""
if _current_app is None or "control-plane" not in _current_path:
    for _mod_name in [
        name for name in list(sys.modules) if name == "app" or name.startswith("app.")
    ]:
        sys.modules.pop(_mod_name, None)
    _cp_app = types.ModuleType("app")
    _cp_app.__path__ = [str(_CP_APP_DIR)]
    _cp_app.__file__ = str(_CP_APP_DIR / "__init__.py")
    sys.modules["app"] = _cp_app
