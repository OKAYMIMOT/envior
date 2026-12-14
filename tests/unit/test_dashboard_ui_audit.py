"""PR 2: ENVIOR Dashboard UI/UX Contract & Control Integrity Audit.

Verifies:
1. Every /api/... endpoint referenced in apps/dashboard/src exists in either the
   ENVIOR control-plane FastAPI app or the DscvrySrch FastAPI app.
2. Every <button> in apps/dashboard/src/**/*.tsx has an onClick handler or
   type="submit" (no dead buttons).
3. Every <a> tag in apps/dashboard/src/**/*.tsx has a valid non-'#' href.
4. Every NAV_ITEMS section in App.tsx has a corresponding rendered view.
"""

from __future__ import annotations

import re
from pathlib import Path

from app.main import app as control_plane_app
from packages.dscvrysrch.app import create_app as create_discovery_app

REPO_ROOT = Path(__file__).resolve().parents[2]
DASHBOARD_SRC = REPO_ROOT / "apps" / "dashboard" / "src"


def _route_matches(frontend_path: str, backend_paths: set[str]) -> bool:
    if frontend_path in backend_paths:
        return True
    normalized = frontend_path.replace("{param}", "sample-id")
    for bp in backend_paths:
        bp_regex = "^" + re.sub(r"\{[^}]+\}", "[^/]+", bp) + "$"
        if re.match(bp_regex, normalized):
            return True
    return False


def test_dashboard_api_endpoints_exist_in_backend_openapi() -> None:
    """Every /api/... endpoint called by the dashboard must be registered on the backend."""
    cp_paths = set(control_plane_app.openapi().get("paths", {}).keys())
    ds_paths = set(create_discovery_app().openapi().get("paths", {}).keys())
    all_backend_paths = cp_paths | ds_paths

    found: list[tuple[str, str]] = []
    for path in sorted(DASHBOARD_SRC.rglob("*.ts*")):
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r"""["'`](/api/[^"'`?\s]+)""", text):
            raw = match.group(1).rstrip("/")
            normalized = re.sub(r"\$\{[^}]+\}", "{param}", raw)
            found.append((normalized, str(path.relative_to(DASHBOARD_SRC))))

    assert len(found) >= 15, "Expected dashboard to reference at least 15 API endpoints"
    missing = sorted({(p, f) for p, f in found if not _route_matches(p, all_backend_paths)})
    assert not missing, f"Dashboard calls unregistered API endpoints: {missing}"


def test_dashboard_has_no_dead_buttons_or_broken_links() -> None:
    """Every <button> must have onClick or type='submit'; every <a> must have a non-'#' href."""
    dead_buttons: list[str] = []
    broken_links: list[str] = []

    for path in sorted(DASHBOARD_SRC.rglob("*.tsx")):
        text = path.read_text(encoding="utf-8")
        rel = str(path.relative_to(DASHBOARD_SRC))

        for match in re.finditer(r"<button\b([^>]*)>", text, re.DOTALL):
            attrs = match.group(1)
            has_onclick = "onClick" in attrs
            is_submit = bool(re.search(r"""type\s*=\s*["']submit["']""", attrs))
            if not has_onclick and not is_submit:
                line_no = text[: match.start()].count("\n") + 1
                dead_buttons.append(f"{rel}:{line_no}")

        for match in re.finditer(r"<a\b([^>]*)>", text, re.DOTALL):
            attrs = match.group(1)
            href_match = re.search(r"""href\s*=\s*(?:["']([^"']*)["']|\{([^}]+)\})""", attrs)
            if not href_match:
                line_no = text[: match.start()].count("\n") + 1
                broken_links.append(f"{rel}:{line_no} (missing href)")
            else:
                static_href = (href_match.group(1) or "").strip()
                dynamic_href = (href_match.group(2) or "").strip()
                if not dynamic_href and (not static_href or static_href == "#"):
                    line_no = text[: match.start()].count("\n") + 1
                    broken_links.append(f"{rel}:{line_no} (href='{static_href}')")

    assert not dead_buttons, f"Dead buttons without onClick or type='submit': {dead_buttons}"
    assert not broken_links, f"Broken <a> links: {broken_links}"


def test_dashboard_every_nav_section_is_wired() -> None:
    """Every section in NAV_ITEMS in App.tsx must have a rendered view branch."""
    app_tsx = (DASHBOARD_SRC / "App.tsx").read_text(encoding="utf-8")
    nav_ids = re.findall(r"""\{\s*id:\s*"([a-z0-9-]+)",\s*num:""", app_tsx)
    assert len(nav_ids) >= 10, f"Expected >= 10 NAV_ITEMS, found {len(nav_ids)}"

    unwired = [sec for sec in nav_ids if f'section === "{sec}"' not in app_tsx]
    assert not unwired, f"NAV_ITEMS sections without a rendered view in App.tsx: {unwired}"
