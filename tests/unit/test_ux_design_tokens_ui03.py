"""Unit & API tests for UI-03 — Design Tokens & Shared Component Foundation."""

from __future__ import annotations

from pathlib import Path

from app.ux_design_tokens_routes import reset_ux_design_token_registry
from fastapi.testclient import TestClient

from app.main import app as control_plane_app
from packages.common_models.ux_design_tokens import (
    StatusKind,
    ThemeMode,
    TokenCategory,
)
from packages.foundry_ui.ux_design_tokens import (
    L3_VERIFIED_CAPABILITIES,
    UXDesignTokenRegistry,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
TOKENS_CSS = REPO_ROOT / "apps" / "dashboard" / "src" / "styles" / "tokens.css"
INDEX_CSS = REPO_ROOT / "apps" / "dashboard" / "src" / "index.css"
UI_COMPONENTS_DIR = REPO_ROOT / "apps" / "dashboard" / "src" / "components" / "ui"
DESIGN_MD = REPO_ROOT / "DESIGN.md"
UI_DESIGN_SYSTEM_MD = REPO_ROOT / "docs" / "ui" / "UI_DESIGN_SYSTEM.md"

EXPECTED_L3_CAPABILITIES = {
    "instructor-container-blueprint",
    "instructor-data-models",
    "instructor-api-subsystem",
    "resend-python-container-blueprint",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
    "unleash-client-python-container-blueprint",
    "stripe-python-api-subsystem",
}


def test_registry_covers_all_token_categories_and_statuses() -> None:
    registry = UXDesignTokenRegistry()
    spec = registry.get_design_system()
    audit = registry.get_audit()

    assert audit.passed is True
    assert audit.missing_categories == []
    assert audit.missing_statuses == []
    assert audit.non_color_only_statuses is True
    assert audit.reduced_motion_supported is True
    assert audit.token_count >= 50
    assert audit.status_count == len(StatusKind)
    assert audit.breakpoint_count == 4
    assert spec.default_theme == ThemeMode.DARK
    assert set(spec.supported_themes) == {ThemeMode.DARK, ThemeMode.LIGHT}


def test_registry_css_emission_supports_light_and_dark_themes() -> None:
    registry = UXDesignTokenRegistry()
    css_all = registry.to_css()
    css_dark = registry.to_css(theme=ThemeMode.DARK)
    css_light = registry.to_css(theme=ThemeMode.LIGHT)

    assert '[data-theme="light"]' in css_all
    assert '[data-theme="dark"]' in css_all
    assert '[data-theme="dark"]' in css_dark
    assert '[data-theme="light"]' not in css_dark
    assert '[data-theme="light"]' in css_light
    assert '[data-theme="dark"]' not in css_light
    assert "--bg-canvas: #0b0c0e;" in css_dark
    assert "--bg-canvas: #f4f4f5;" in css_light
    assert "--focus-ring:" in css_all


def test_l3_verified_capabilities_reused() -> None:
    assert EXPECTED_L3_CAPABILITIES.issubset(set(L3_VERIFIED_CAPABILITIES.keys()))
    for cap_id in EXPECTED_L3_CAPABILITIES:
        assert L3_VERIFIED_CAPABILITIES[cap_id]["maturity"] == "L3"


def test_dashboard_tokens_css_parity_and_accessibility() -> None:
    assert TOKENS_CSS.exists(), "apps/dashboard/src/styles/tokens.css must exist"
    tokens_text = TOKENS_CSS.read_text(encoding="utf-8")
    index_text = INDEX_CSS.read_text(encoding="utf-8")

    assert '@import "./styles/tokens.css";' in index_text
    assert ":focus-visible" in tokens_text
    assert "@media (prefers-reduced-motion: reduce)" in tokens_text

    registry = UXDesignTokenRegistry()
    for token in registry.list_tokens():
        assert f"{token.css_var}:" in tokens_text, (
            f"Canonical token {token.css_var} missing from tokens.css"
        )

    for status_spec in registry.list_statuses():
        assert f".status-badge--{status_spec.status.value}" in tokens_text


def test_shared_ui_primitives_and_docs_exist() -> None:
    assert (UI_COMPONENTS_DIR / "StatusBadge.tsx").exists()
    assert (UI_COMPONENTS_DIR / "StatePanel.tsx").exists()
    assert (UI_COMPONENTS_DIR / "index.ts").exists()

    badge_src = (UI_COMPONENTS_DIR / "StatusBadge.tsx").read_text(encoding="utf-8")
    for status_kind in StatusKind:
        assert f"{status_kind.value}:" in badge_src
    assert 'role="status"' in badge_src

    assert DESIGN_MD.exists()
    assert "UI-03" in DESIGN_MD.read_text(encoding="utf-8")
    assert UI_DESIGN_SYSTEM_MD.exists()
    assert "Canonical Status Language" in UI_DESIGN_SYSTEM_MD.read_text(encoding="utf-8")


def test_design_tokens_api_endpoints() -> None:
    reset_ux_design_token_registry()
    client = TestClient(control_plane_app)

    resp = client.get("/api/v1/ux/design-tokens")
    assert resp.status_code == 200
    body = resp.json()
    assert body["version"] == "ui-03.v1"
    assert len(body["statuses"]) == len(StatusKind)
    assert len(body["breakpoints"]) == 4

    filtered = client.get(
        "/api/v1/ux/design-tokens",
        params={"category": TokenCategory.EVIDENCE_STATUS.value},
    )
    assert filtered.status_code == 200
    assert filtered.json()["category"] == "evidence_status"
    assert len(filtered.json()["tokens"]) >= 6

    css_resp = client.get("/api/v1/ux/design-tokens/css", params={"theme": "dark"})
    assert css_resp.status_code == 200
    assert "text/css" in css_resp.headers["content-type"]
    assert "--accent: #315c4b;" in css_resp.text

    statuses_resp = client.get("/api/v1/ux/design-tokens/statuses")
    assert statuses_resp.status_code == 200
    assert len(statuses_resp.json()) == len(StatusKind)

    one_status = client.get("/api/v1/ux/design-tokens/statuses/simulated")
    assert one_status.status_code == 200
    assert one_status.json()["label"] == "Simulated"

    audit_resp = client.get("/api/v1/ux/design-tokens/audit")
    assert audit_resp.status_code == 200
    assert audit_resp.json()["passed"] is True

    caps_resp = client.get("/api/v1/ux/design-tokens/capabilities/l3")
    assert caps_resp.status_code == 200
    assert EXPECTED_L3_CAPABILITIES.issubset(set(caps_resp.json().keys()))
