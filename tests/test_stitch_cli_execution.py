"""PR-S1 Verification: Real Stitch CLI execution and catalog presence."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ENVIOR_ROOT = Path(__file__).resolve().parents[1]


def test_stitch_cli_version_and_design_flow_status():
    stitch_bin = shutil.which("stitch")
    if not stitch_bin:
        pytest.skip("stitch CLI not installed in PATH")

    ver = subprocess.run(
        [stitch_bin, "--version"], capture_output=True, text=True, timeout=15, check=False
    )
    assert ver.returncode == 0
    assert ver.stdout.strip().startswith("0.")

    status = subprocess.run(
        [stitch_bin, "status", "--flow=design", "--json"],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert status.returncode == 0
    payload = json.loads(status.stdout)
    assert payload.get("success") is True
    assert payload.get("data", {}).get("flow") == "design"


def test_stitch_catalog_capabilities_ingested():
    caps_path = ENVIOR_ROOT / "knowledge" / "ingestion" / "google-stitch" / "capabilities.json"
    assert caps_path.exists()
    data = json.loads(caps_path.read_text(encoding="utf-8"))
    assert len(data.get("capabilities", [])) >= 10
