"""ENVIOR POC Lab Gate: Mandatory UI Button & Link Integrity Verification.

Ensures every <button> and <a href> on rendered UI pages is wired to a real,
defined handler or live destination — preventing dead buttons, missing JS
functions, or 404/405 API endpoints across all ENVIOR-built products.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import Any

from fastapi.testclient import TestClient

from packages.dscvrysrch.app import create_app


class _InteractiveElementParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.buttons: list[dict[str, str]] = []
        self.links: list[dict[str, str]] = []
        self._in_script = False
        self.scripts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k: (v or "") for k, v in attrs}
        if tag == "button":
            self.buttons.append(attr_map)
        elif tag == "a":
            self.links.append(attr_map)
        elif tag == "script":
            self._in_script = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self._in_script = False

    def handle_data(self, data: str) -> None:
        if self._in_script:
            self.scripts.append(data)


def audit_html_buttons_and_links(client: TestClient, page_path: str = "/") -> dict[str, Any]:
    """Audit every button, link, JS handler, and internal fetch() target on a UI page."""
    res = client.get(page_path)
    assert res.status_code == 200, f"{page_path} returned HTTP {res.status_code}"

    parser = _InteractiveElementParser()
    parser.feed(res.text)
    full_js = "\n".join(parser.scripts)

    defined_fns = set(re.findall(r"(?:async\s+)?function\s+([A-Za-z0-9_]+)\s*\(", full_js))

    dead_buttons: list[str] = []
    for idx, btn in enumerate(parser.buttons):
        onclick = btn.get("onclick", "").strip()
        btn_type = btn.get("type", "").strip().lower()
        btn_id = btn.get("id", "").strip()
        btn_cls = btn.get("class", "").strip()
        wired_by_id = bool(btn_id and btn_id in full_js and "addEventListener" in full_js)
        wired_by_cls = bool(
            btn_cls
            and any(f".{c}" in full_js for c in btn_cls.split() if c)
            and "addEventListener" in full_js
        )
        if not onclick and btn_type != "submit" and not wired_by_id and not wired_by_cls:
            dead_buttons.append(f"button#{idx} missing onclick/submit/addEventListener: {btn}")
            continue
        if onclick:
            m = re.match(r"([A-Za-z0-9_]+)\s*\(", onclick)
            if not m or m.group(1) not in defined_fns:
                dead_buttons.append(
                    f"button#{idx} onclick='{onclick}' references undefined JS function"
                )

    broken_links: list[str] = []
    for idx, link in enumerate(parser.links):
        href = link.get("href", "").strip()
        if not href or href == "#":
            broken_links.append(f"link#{idx} has empty or '#' href")
        elif href.startswith("/"):
            check = client.get(href)
            if check.status_code >= 400:
                broken_links.append(f"link#{idx} href='{href}' returned HTTP {check.status_code}")

    # Verify all static internal fetch("/api/...") targets are registered on the FastAPI app
    registered_paths = set(client.app.openapi().get("paths", {}).keys())
    fetch_paths = sorted(set(re.findall(r'fetch\(\s*["\'](/api/[^"\']+)["\']', full_js)))
    broken_endpoints: list[str] = []
    for path in fetch_paths:
        if path not in registered_paths:
            broken_endpoints.append(f"fetch('{path}') is not registered in OpenAPI paths")

    return {
        "page": page_path,
        "buttons_checked": len(parser.buttons),
        "links_checked": len(parser.links),
        "fetch_endpoints_checked": len(fetch_paths),
        "dead_buttons": dead_buttons,
        "broken_links": broken_links,
        "broken_endpoints": broken_endpoints,
        "passed": not (dead_buttons or broken_links or broken_endpoints),
    }


def test_dscvrysrch_ui_every_button_and_link_is_live() -> None:
    """POC Lab Gate: every button, link, and fetch endpoint on DscvrySrch UI must be wired and live."""
    app = create_app()
    client = TestClient(app)

    for page in ("/", "/ui"):
        report = audit_html_buttons_and_links(client, page)
        assert report["buttons_checked"] >= 5, f"Expected interactive buttons on {page}"
        assert not report["dead_buttons"], f"Dead buttons found on {page}: {report['dead_buttons']}"
        assert not report["broken_links"], f"Broken links found on {page}: {report['broken_links']}"
        assert not report["broken_endpoints"], (
            f"Broken API endpoints on {page}: {report['broken_endpoints']}"
        )


def test_all_ui_buttons_links_and_api_fetches_are_live() -> None:
    """PR 4.2 Gate: every button, link, and fetch('/api/...') on GET / must be live."""
    from app.main import app as control_plane_app

    for target_app in (control_plane_app, create_app()):
        client = TestClient(target_app)
        report = audit_html_buttons_and_links(client, "/")
        assert report["passed"], f"UI integrity gate failed: {report}"


def test_target_workspace_ui_every_button_and_link_is_live() -> None:
    """When ENVIOR_TARGET_WORKSPACE is set, audit the built product's `/` UI, buttons, and CORS/PNA headers."""
    import importlib
    import os
    import sys
    from pathlib import Path

    target_ws = os.environ.get("ENVIOR_TARGET_WORKSPACE", "").strip()
    if not target_ws:
        return

    ws_path = Path(target_ws)
    assert ws_path.is_dir(), f"ENVIOR_TARGET_WORKSPACE does not exist: {ws_path}"
    ws_str = str(ws_path)
    if ws_str not in sys.path:
        sys.path.insert(0, ws_str)
    for mod_name in list(sys.modules):
        if mod_name == "app" or mod_name.startswith("app."):
            mod_file = getattr(sys.modules[mod_name], "__file__", "") or ""
            if ws_str.lower() not in mod_file.lower():
                del sys.modules[mod_name]

    main_mod = importlib.import_module("app.main")
    ws_app = main_mod.create_app() if hasattr(main_mod, "create_app") else main_mod.app
    client = TestClient(ws_app)

    res = client.get("/")
    assert res.status_code == 200, f"Built product `/` returned HTTP {res.status_code} (must serve UI at `/`)"
    assert res.headers.get("access-control-allow-origin"), "Missing Access-Control-Allow-Origin header on `/`"
    assert res.headers.get("access-control-allow-private-network") == "true", (
        "Missing Access-Control-Allow-Private-Network: true header on `/`"
    )

    report = audit_html_buttons_and_links(client, "/")
    assert report["buttons_checked"] >= 1, f"Expected interactive buttons on {ws_path.name} `/`"
    assert not report["dead_buttons"], f"Dead buttons on {ws_path.name} `/`: {report['dead_buttons']}"
    assert not report["broken_links"], f"Broken links on {ws_path.name} `/`: {report['broken_links']}"
    assert not report["broken_endpoints"], (
        f"Broken API endpoints on {ws_path.name} `/`: {report['broken_endpoints']}"
    )
