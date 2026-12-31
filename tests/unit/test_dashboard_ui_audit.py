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
    cleaned = frontend_path.rstrip("/")
    normalized_backends = {bp.rstrip("/") for bp in backend_paths}
    if cleaned in normalized_backends:
        return True
    candidates = {
        cleaned.replace("{param}", "sample-id"),
        cleaned.replace("{param}{param}", "sample-id/sample-subpath").replace(
            "{param}", "sample-id"
        ),
    }
    for bp in normalized_backends:
        bp_regex = "^" + re.sub(r"\{[^}]+\}", "[^/]+", bp) + "$"
        bp_path_regex = "^" + re.sub(r"\{[^}:]+:path\}", ".+", bp)
        bp_path_regex = re.sub(r"\{[^}]+\}", "[^/]+", bp_path_regex) + "$"
        for candidate in candidates:
            if re.match(bp_regex, candidate) or re.match(bp_path_regex, candidate):
                return True
    return False


def _collect_all_route_paths(app_obj: object) -> set[str]:
    """Collect every registered route path including nested routers & schema-hidden proxy routes."""
    paths: set[str] = set()
    openapi_fn = getattr(app_obj, "openapi", None)
    if callable(openapi_fn):
        paths.update(openapi_fn().get("paths", {}).keys())

    def _walk(routes: list[object], prefix: str = "") -> None:
        for r in routes:
            inner_router = getattr(r, "original_router", None) or getattr(r, "router", None)
            if inner_router is not None:
                include_ctx = getattr(r, "include_context", None)
                ctx_prefix = str(getattr(include_ctx, "prefix", "") or "")
                r_prefix = str(getattr(r, "prefix", "") or "")
                inner_prefix = str(getattr(inner_router, "prefix", "") or "")
                combined = prefix + (ctx_prefix or r_prefix or inner_prefix)
                _walk(list(getattr(inner_router, "routes", [])), combined)
                continue
            r_path = str(getattr(r, "path", "") or "")
            if r_path:
                full = r_path if r_path.startswith(prefix) else f"{prefix}{r_path}"
                if full.startswith("/api/"):
                    paths.add(full)

    _walk(list(getattr(app_obj, "routes", [])))
    return paths


def test_dashboard_api_endpoints_exist_in_backend_openapi() -> None:
    """Every /api/... endpoint called by the dashboard must be registered on the backend."""
    cp_paths = _collect_all_route_paths(control_plane_app)
    ds_paths = _collect_all_route_paths(create_discovery_app())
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
    assert len(nav_ids) >= 8, f"Expected >= 8 NAV_ITEMS, found {len(nav_ids)}"

    unwired = [sec for sec in nav_ids if f'section === "{sec}"' not in app_tsx]
    assert not unwired, f"NAV_ITEMS sections without a rendered view in App.tsx: {unwired}"
