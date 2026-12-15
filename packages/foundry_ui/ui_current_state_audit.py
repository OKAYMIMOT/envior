"""UI-01 — Current-State UI Audit & Repository Reconnaissance Verifier.

Reuses the canonical L3-verified ENVIOR capability registry from
``packages.foundry_ui.ux_information_architecture`` and inspects the live
dashboard SPA, FastAPI Control Plane HTML routes, and
``docs/ui/UI_CURRENT_STATE_AUDIT.md`` to enforce the UI-01 gate.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from pydantic import BaseModel, Field

from packages.foundry_ui.ux_information_architecture import L3_VERIFIED_CAPABILITIES

REQUIRED_INVENTORY_COLUMNS: tuple[str, ...] = (
    "Route/view",
    "User purpose",
    "Current components",
    "Data source",
    "Actions",
    "State coverage",
    "Test coverage",
    "Status",
    "Target location",
    "Migration",
    "Risks",
)

EXPECTED_L3_CAPABILITY_IDS: tuple[str, ...] = (
    "instructor-container-blueprint",
    "instructor-data-models",
    "instructor-api-subsystem",
    "resend-python-container-blueprint",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
    "unleash-client-python-container-blueprint",
    "stripe-python-api-subsystem",
)


class UiCurrentStateAuditReport(BaseModel):
    """Structured result of live UI-01 repository reconnaissance."""

    spa_nav_sections: list[str] = Field(default_factory=list)
    orphan_components: list[str] = Field(default_factory=list)
    local_bridge_files: list[str] = Field(default_factory=list)
    server_rendered_html_routes: list[str] = Field(default_factory=list)
    missing_audit_columns: list[str] = Field(default_factory=list)
    undocumented_spa_sections: list[str] = Field(default_factory=list)
    undocumented_orphans: list[str] = Field(default_factory=list)
    reused_l3_capabilities: list[str] = Field(default_factory=list)
    gate_passed: bool = False


def _discover_spa_nav_sections(dashboard_src: Path) -> list[str]:
    app_tsx = (dashboard_src / "App.tsx").read_text(encoding="utf-8")
    return re.findall(r"""\{\s*id:\s*"([a-z0-9-]+)",\s*num:""", app_tsx)


def _discover_orphan_components(dashboard_src: Path) -> list[str]:
    components_dir = dashboard_src / "components"
    if not components_dir.is_dir():
        return []
    all_sources = {
        p: p.read_text(encoding="utf-8") for p in sorted(dashboard_src.rglob("*.tsx"))
    }
    orphans: list[str] = []
    for comp in sorted(components_dir.glob("*.tsx")):
        stem = comp.stem
        imported_elsewhere = any(
            path != comp and re.search(rf"""from\s+["'][^"']*/{re.escape(stem)}["']""", text)
            for path, text in all_sources.items()
        )
        if not imported_elsewhere:
            orphans.append(stem)
    return orphans


def _discover_local_bridge_files(dashboard_src: Path) -> list[str]:
    found: list[str] = []
    for path in sorted(dashboard_src.rglob("*.ts*")):
        text = path.read_text(encoding="utf-8")
        if "localhost:8787" in text or "127.0.0.1:8787" in text:
            found.append(path.relative_to(dashboard_src).as_posix())
    return found


def _discover_server_rendered_html_routes(control_plane_app_dir: Path) -> list[str]:
    if not control_plane_app_dir.is_dir():
        return []
    routes: list[str] = []
    for path in sorted(control_plane_app_dir.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        if "HTMLResponse" not in text:
            continue
        prefix_match = re.search(r"""APIRouter\([^)]*prefix\s*=\s*["']([^"']+)["']""", text)
        prefix = prefix_match.group(1) if prefix_match else ""
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            returns_html = (
                isinstance(node.returns, ast.Name) and node.returns.id == "HTMLResponse"
            )
            for dec in node.decorator_list:
                if not isinstance(dec, ast.Call) or not isinstance(dec.func, ast.Attribute):
                    continue
                if dec.func.attr != "get" or not dec.args:
                    continue
                first_arg = dec.args[0]
                if not isinstance(first_arg, ast.Constant) or not isinstance(first_arg.value, str):
                    continue
                has_html_resp_cls = any(
                    kw.arg == "response_class"
                    and isinstance(kw.value, ast.Name)
                    and kw.value.id == "HTMLResponse"
                    for kw in dec.keywords
                )
                if not (returns_html or has_html_resp_cls):
                    continue
                route_path = first_arg.value
                full_path = (
                    f"{prefix}{route_path}"
                    if prefix and not route_path.startswith(prefix)
                    else route_path
                )
                routes.append(full_path)
    return sorted(set(routes))


def build_ui_current_state_audit(repo_root: Path) -> UiCurrentStateAuditReport:
    """Run live UI-01 repository reconnaissance and validate docs/ui/UI_CURRENT_STATE_AUDIT.md."""
    dashboard_src = repo_root / "apps" / "dashboard" / "src"
    control_plane_app_dir = repo_root / "apps" / "control-plane" / "app"
    audit_doc = repo_root / "docs" / "ui" / "UI_CURRENT_STATE_AUDIT.md"

    spa_nav_sections = _discover_spa_nav_sections(dashboard_src)
    orphan_components = _discover_orphan_components(dashboard_src)
    local_bridge_files = _discover_local_bridge_files(dashboard_src)
    server_rendered_html_routes = _discover_server_rendered_html_routes(control_plane_app_dir)

    doc_text = audit_doc.read_text(encoding="utf-8") if audit_doc.exists() else ""
    missing_audit_columns = [col for col in REQUIRED_INVENTORY_COLUMNS if col not in doc_text]
    undocumented_spa_sections = [sec for sec in spa_nav_sections if f"#/{sec}" not in doc_text]
    undocumented_orphans = [comp for comp in orphan_components if comp not in doc_text]

    reused_l3 = [cap for cap in EXPECTED_L3_CAPABILITY_IDS if cap in L3_VERIFIED_CAPABILITIES]

    gate_passed = (
        audit_doc.exists()
        and len(spa_nav_sections) >= 17
        and not missing_audit_columns
        and not undocumented_spa_sections
        and not undocumented_orphans
        and len(reused_l3) == len(EXPECTED_L3_CAPABILITY_IDS)
    )

    return UiCurrentStateAuditReport(
        spa_nav_sections=spa_nav_sections,
        orphan_components=orphan_components,
        local_bridge_files=local_bridge_files,
        server_rendered_html_routes=server_rendered_html_routes,
        missing_audit_columns=missing_audit_columns,
        undocumented_spa_sections=undocumented_spa_sections,
        undocumented_orphans=undocumented_orphans,
        reused_l3_capabilities=reused_l3,
        gate_passed=gate_passed,
    )
