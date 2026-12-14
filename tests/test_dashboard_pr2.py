"""PR 2.0 — Dashboard UI/UX Functional Audit & Repair unit tests."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DASHBOARD_SRC = ROOT / "apps" / "dashboard" / "src"


def test_audit_report_exists_and_has_required_sections():
    report = ROOT / "docs" / "reports" / "ENVIOR_UI_FUNCTIONAL_AUDIT.md"
    assert report.exists(), "ENVIOR_UI_FUNCTIONAL_AUDIT.md must exist"
    text = report.read_text(encoding="utf-8")
    assert "Route & Component Inventory" in text
    assert "Interaction & Defect Repair Summary" in text
    assert "Known Limitations" in text


def test_api_client_has_timeout_and_error_classification():
    client_ts = (DASHBOARD_SRC / "api" / "client.ts").read_text(encoding="utf-8")
    assert "class ApiError" in client_ts
    assert "AbortController" in client_ts
    assert "classifyHttpStatus" in client_ts
    assert "classifyApiError" in client_ts
    assert "permission_denied" in client_ts
    assert "service_unavailable" in client_ts
    assert "timeout" in client_ts
    assert "offline" in client_ts


def test_app_has_hash_deep_linking_and_connection_state():
    app_tsx = (DASHBOARD_SRC / "App.tsx").read_text(encoding="utf-8")
    assert "parseSectionFromHash" in app_tsx
    assert "hashchange" in app_tsx
    assert "connectionState" in app_tsx
    assert 'setConnectionState("connected")' in app_tsx
    assert 'setConnectionState("offline")' in app_tsx


def test_assistant_drawer_accessibility_and_escape_handling():
    drawer_tsx = (DASHBOARD_SRC / "components" / "AssistantDrawer.tsx").read_text(encoding="utf-8")
    assert 'role="dialog"' in drawer_tsx
    assert 'aria-modal="true"' in drawer_tsx
    assert 'e.key === "Escape"' in drawer_tsx
    assert "previousFocusRef" in drawer_tsx
