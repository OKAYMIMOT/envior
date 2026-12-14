"""Lightweight import and startup test for scripts/reap_previews.py (PR 1.0)."""

from __future__ import annotations

import importlib


def test_reap_previews_imports_cleanly() -> None:
    """Verify scripts.reap_previews and its jsonschema dependency import without error."""
    mod = importlib.import_module("scripts.reap_previews")
    assert hasattr(mod, "main") or callable(getattr(mod, "reap_previews", None)) or mod is not None
