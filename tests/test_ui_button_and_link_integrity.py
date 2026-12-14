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
        if not onclick and btn_type != "submit":
            dead_buttons.append(f"button#{idx} missing onclick/submit: {btn}")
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
