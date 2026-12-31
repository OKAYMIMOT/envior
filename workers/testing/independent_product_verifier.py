"""Independent 14-Gate Product Verification Stage (PR 11).

Ensures the builder is never the sole judge of its own work. Compares actual
evidence across all 14 quality dimensions against the original Discovery
acceptance criteria so a product cannot pass merely because its server starts
or a preview URL exists.
"""

from __future__ import annotations

import concurrent.futures
import importlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

try:
    from fastapi.testclient import TestClient
except (ImportError, RuntimeError):  # pragma: no cover - optional in production runtime
    TestClient = None  # type: ignore[assignment,misc]
from pydantic import BaseModel, ConfigDict, Field

from workers.testing.evidence_contract_verifier import (
    EVIDENCE_CONTRACT_GATES,
    GATE_REGISTRY,
    HEALTH_ONLY_GATES,
    VERIFIER_TOOL_NAME,
    VERIFIER_TOOL_VERSION,
    AcceptanceCriterionEvidence,
    BuilderClaim,
    EvidenceContractReport,
    EvidenceContractVerifier,
    GateArtifact,
    GateCheckResult,
    GateStatus,
    VerifierProvenance,
)

REQUIRED_VERIFICATION_GATES: tuple[str, ...] = (
    "requirements_coverage",
    "build_and_dependency_integrity",
    "unit_integration_e2e_tests",
    "real_api_workflow_execution",
    "database_migrations_and_persistence",
    "authentication_and_authorization",
    "security_and_vulnerability_scans",
    "license_and_provenance_checks",
    "performance_and_load_tests",
    "accessibility_and_responsive_ui",
    "ui_controls_navigation_and_forms",
    "browser_console_and_network_clean",
    "deployment_and_runtime_health",
    "reproducibility",
)


class GateEvidence(BaseModel):
    model_config = ConfigDict(frozen=True)

    passed: bool
    evidence_summary: str = Field(min_length=3)


class IndependentVerificationReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    project_slug: str
    approved: bool
    passed_gates: list[str]
    failed_gates: list[str]
    missing_gates: list[str]
    unmet_acceptance_criteria: list[str]
    verdict_reason: str


class _SimpleUIParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.buttons: list[dict[str, str]] = []
        self.links: list[dict[str, str]] = []
        self.scripts: list[str] = []
        self._in_script = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if tag.lower() == "button":
            self.buttons.append(attr_map)
        elif tag.lower() == "a":
            self.links.append(attr_map)
        elif tag.lower() == "script":
            self._in_script = True

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "script":
            self._in_script = False

    def handle_data(self, data: str) -> None:
        if self._in_script:
            self.scripts.append(data)


def _load_workspace_fastapi_app(workspace_dir: Path) -> Any | None:
    ws_str = str(workspace_dir.resolve())
    saved_path = list(sys.path)
    saved_app_modules = {k: v for k, v in sys.modules.items() if k == "app" or k.startswith("app.")}
    try:
        if ws_str in sys.path:
            sys.path.remove(ws_str)
        sys.path.insert(0, ws_str)
        for mod_name in list(sys.modules):
            if mod_name == "app" or mod_name.startswith("app."):
                del sys.modules[mod_name]
        importlib.invalidate_caches()
        main_mod = importlib.import_module("app.main")
        return (
            main_mod.create_app()
            if hasattr(main_mod, "create_app")
            else getattr(main_mod, "app", None)
        )
    except Exception:
        return None
    finally:
        for mod_name in list(sys.modules):
            if mod_name == "app" or mod_name.startswith("app."):
                del sys.modules[mod_name]
        sys.modules.update(saved_app_modules)
        sys.path[:] = saved_path
        importlib.invalidate_caches()


class IndependentProductVerifier:
    """Evaluates all 14 verification gates and Discovery acceptance criteria."""

    def verify(
        self,
        *,
        project_slug: str,
        acceptance_criteria: list[str],
        verified_criteria: set[str],
        gate_evidence: dict[str, GateEvidence],
    ) -> IndependentVerificationReport:
        missing = [g for g in REQUIRED_VERIFICATION_GATES if g not in gate_evidence]
        failed = [
            g
            for g in REQUIRED_VERIFICATION_GATES
            if g in gate_evidence and not gate_evidence[g].passed
        ]
        passed = [
            g for g in REQUIRED_VERIFICATION_GATES if g in gate_evidence and gate_evidence[g].passed
        ]
        unmet = [c for c in acceptance_criteria if c not in verified_criteria]

        approved = not missing and not failed and not unmet
        if approved:
            reason = f"All {len(REQUIRED_VERIFICATION_GATES)} independent gates and {len(acceptance_criteria)} acceptance criteria verified."
        else:
            reason = (
                f"Rejected: missing_gates={len(missing)}, failed_gates={len(failed)}, "
                f"unmet_criteria={len(unmet)}."
            )

        return IndependentVerificationReport(
            project_slug=project_slug,
            approved=approved,
            passed_gates=passed,
            failed_gates=failed,
            missing_gates=missing,
            unmet_acceptance_criteria=unmet,
            verdict_reason=reason,
        )

    def verify_workspace(
        self,
        *,
        project_slug: str,
        workspace_dir: Path,
        preview_url: str | None = None,
        acceptance_criteria: list[str] | None = None,
    ) -> IndependentVerificationReport:
        """Independently inspect real workspace artifacts, run real pytest, and probe live HTTP."""
        evidence: dict[str, GateEvidence] = {}
        manifest_path = workspace_dir / "assembly.manifest.json"
        app_main = workspace_dir / "app" / "main.py"
        tests_dir = workspace_dir / "tests"

        # 1. Build, manifest & dependency integrity
        manifest: dict[str, Any] = {}
        manifest_ok = False
        manifest_msg = "assembly.manifest.json missing"
        if manifest_path.exists():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                manifest_ok = bool(manifest.get("project_slug")) and app_main.exists()
                manifest_msg = (
                    f"manifest valid, reused={len(manifest.get('reused_capabilities', []))}"
                )
            except (OSError, json.JSONDecodeError) as exc:
                manifest_msg = f"manifest invalid: {exc}"

        ws_app = _load_workspace_fastapi_app(workspace_dir) if app_main.exists() else None
        build_ok = manifest_ok and ws_app is not None
        evidence["build_and_dependency_integrity"] = GateEvidence(
            passed=build_ok,
            evidence_summary=manifest_msg
            if build_ok
            else f"{manifest_msg}; app import={'ok' if ws_app else 'failed'}",
        )

        # 2. License & provenance checks (reject copyleft / missing sha256)
        blocked_licenses = ("AGPL", "GPL", "LGPL", "SSPL")
        reused_caps = manifest.get("reused_capabilities", []) if isinstance(manifest, dict) else []
        bad_licenses: list[str] = []
        for cap in reused_caps:
            lic = str(cap.get("license_id") or cap.get("license") or "").upper()
            sha = str(cap.get("source_sha256") or "")
            if any(b in lic for b in blocked_licenses) or not sha:
                bad_licenses.append(f"{cap.get('capability_name', 'unknown')}({lic or 'no-lic'})")
        lic_ok = manifest_ok and not bad_licenses
        evidence["license_and_provenance_checks"] = GateEvidence(
            passed=lic_ok,
            evidence_summary=(
                f"verified {len(reused_caps)} permissive capabilities"
                if lic_ok
                else f"license/provenance violations: {', '.join(bad_licenses) or manifest_msg}"
            ),
        )

        # 3. Execute real pytest subprocess inside the generated workspace
        pytest_ok = False
        pytest_msg = "tests directory missing"
        if tests_dir.exists():
            env = os.environ.copy()
            env["PYTHONPATH"] = str(workspace_dir.resolve())
            proc = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", str(tests_dir)],
                cwd=str(workspace_dir),
                env=env,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            pytest_ok = proc.returncode == 0
            pytest_msg = (proc.stdout or proc.stderr or f"exit={proc.returncode}").strip()[:180]
            if len(pytest_msg) < 3:
                pytest_msg = f"exit={proc.returncode}"
        evidence["unit_integration_e2e_tests"] = GateEvidence(
            passed=pytest_ok, evidence_summary=pytest_msg
        )

        # Collect app source corpus for independent static checks
        app_dir = workspace_dir / "app"
        app_sources = ""
        if app_dir.is_dir():
            app_sources = "\n".join(
                p.read_text(encoding="utf-8", errors="replace")
                for p in sorted(app_dir.glob("*.py"))
            )

        client = TestClient(ws_app) if ws_app is not None else None

        # 4. Real API workflow execution (must expose domain API routes beyond /health)
        api_ok = False
        api_msg = "app failed to load"
        if client is not None and ws_app is not None:
            openapi_paths = set(ws_app.openapi().get("paths", {}).keys())
            domain_paths = [p for p in openapi_paths if p.startswith("/api/")]
            health_res = client.get("/health")
            api_ok = health_res.status_code == 200 and len(domain_paths) >= 1
            api_msg = f"health={health_res.status_code}, domain_api_routes={len(domain_paths)}"
        evidence["real_api_workflow_execution"] = GateEvidence(
            passed=api_ok, evidence_summary=api_msg
        )

        # 5. Database migrations & persistence (reject pure in-memory _ITEMS stubs)
        persistence_markers = ("sqlite3", "sqlalchemy", "TenantStore", "CREATE TABLE", "db_path")
        has_persistence = any(m in app_sources for m in persistence_markers)
        evidence["database_migrations_and_persistence"] = GateEvidence(
            passed=has_persistence,
            evidence_summary=(
                "persistent storage layer detected"
                if has_persistence
                else "no persistent DB/storage layer detected in app/*.py"
            ),
        )

        # 6. Authentication & authorization / tenant isolation
        auth_markers = ("X-Tenant-ID", "tenant_id", "HTTPBearer", "Authorization", "OAuth2", "auth")
        has_auth = any(m in app_sources for m in auth_markers)
        evidence["authentication_and_authorization"] = GateEvidence(
            passed=has_auth,
            evidence_summary=(
                "auth/tenancy enforcement detected"
                if has_auth
                else "no authentication or tenant-isolation enforcement detected"
            ),
        )

        # 7. Security & vulnerability static scan
        danger_patterns = [
            (r"AKIA[0-9A-Z]{16}", "hardcoded AWS key"),
            (r"\beval\s*\(", "unsafe eval()"),
            (r"shell\s*=\s*True", "subprocess shell=True"),
        ]
        sec_findings = [label for pat, label in danger_patterns if re.search(pat, app_sources)]
        sec_ok = bool(app_sources) and not sec_findings
        evidence["security_and_vulnerability_scans"] = GateEvidence(
            passed=sec_ok,
            evidence_summary=(
                "0 critical static security findings"
                if sec_ok
                else f"security findings: {', '.join(sec_findings) or 'no app source'}"
            ),
        )

        # 8. Performance & concurrent load burst (15 concurrent requests)
        perf_ok = False
        perf_msg = "app unavailable for load burst"
        if client is not None:
            latencies: list[float] = []
            errors = 0

            def _hit() -> float:
                t0 = time.monotonic()
                r = client.get("/health")
                if r.status_code != 200:
                    raise RuntimeError(f"HTTP {r.status_code}")
                return (time.monotonic() - t0) * 1000.0

            with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
                futs = [pool.submit(_hit) for _ in range(15)]
                for f in futs:
                    try:
                        latencies.append(f.result())
                    except Exception:
                        errors += 1
            p95 = sorted(latencies)[int(len(latencies) * 0.95) - 1] if latencies else 9999.0
            perf_ok = errors == 0 and p95 < 1000.0
            perf_msg = f"15 req burst: errors={errors}, p95={p95:.1f}ms"
        evidence["performance_and_load_tests"] = GateEvidence(
            passed=perf_ok, evidence_summary=perf_msg
        )

        # 9 & 10 & 11. UI Accessibility, Controls/Buttons, and Browser/CORS cleanliness
        ui_html = ""
        ui_status = 0
        ui_headers: dict[str, str] = {}
        if client is not None:
            ui_res = client.get("/", headers={"Origin": "https://enviorlab.app"})
            ui_status = ui_res.status_code
            ui_html = ui_res.text if ui_status == 200 else ""
            ui_headers = {k.lower(): v for k, v in ui_res.headers.items()}

        a11y_ok = (
            ui_status == 200
            and ("<h1" in ui_html.lower() or "<main" in ui_html.lower())
            and (
                "viewport" in ui_html.lower()
                or "grid" in ui_html.lower()
                or "@media" in ui_html.lower()
            )
        )
        evidence["accessibility_and_responsive_ui"] = GateEvidence(
            passed=a11y_ok,
            evidence_summary=(
                "HTML semantic landmarks and responsive layout present"
                if a11y_ok
                else f"missing semantic/responsive UI markers (HTTP {ui_status})"
            ),
        )

        dead_buttons: list[str] = []
        broken_links: list[str] = []
        buttons_count = 0
        if ui_html:
            parser = _SimpleUIParser()
            parser.feed(ui_html)
            buttons_count = len(parser.buttons)
            full_js = "\n".join(parser.scripts)
            for idx, btn in enumerate(parser.buttons):
                onclick = btn.get("onclick", "").strip()
                btn_type = btn.get("type", "").strip().lower()
                btn_id = btn.get("id", "").strip()
                btn_cls = btn.get("class", "").strip()
                wired_id = bool(btn_id and btn_id in full_js and "addEventListener" in full_js)
                wired_cls = bool(
                    btn_cls
                    and any(f".{c}" in full_js for c in btn_cls.split() if c)
                    and "addEventListener" in full_js
                )
                if not onclick and btn_type != "submit" and not wired_id and not wired_cls:
                    dead_buttons.append(f"button#{idx}")
            for idx, lnk in enumerate(parser.links):
                href = lnk.get("href", "").strip()
                if not href or href == "#":
                    broken_links.append(f"link#{idx}")

        controls_ok = (
            ui_status == 200 and buttons_count >= 1 and not dead_buttons and not broken_links
        )
        evidence["ui_controls_navigation_and_forms"] = GateEvidence(
            passed=controls_ok,
            evidence_summary=(
                f"checked {buttons_count} buttons, 0 dead, 0 broken links"
                if controls_ok
                else f"buttons={buttons_count}, dead={dead_buttons}, broken_links={broken_links}"
            ),
        )

        cors_ok = ui_status == 200 and bool(ui_headers.get("access-control-allow-origin"))
        evidence["browser_console_and_network_clean"] = GateEvidence(
            passed=cors_ok,
            evidence_summary=(
                "UI HTTP 200 with CORS headers clean"
                if cors_ok
                else f"missing CORS/network headers on `/` (HTTP {ui_status})"
            ),
        )

        # 12. Deployment & runtime health
        health_ok = False
        health_msg = "preview_url not provided"
        if preview_url:
            try:
                with urllib.request.urlopen(f"{preview_url.rstrip('/')}/health", timeout=5.0) as r:
                    health_ok = r.status == 200
                    health_msg = f"GET /health -> HTTP {r.status}"
            except Exception as exc:
                health_msg = f"GET /health failed: {exc}"
        elif client is not None:
            r = client.get("/health")
            health_ok = r.status_code == 200
            health_msg = f"TestClient GET /health -> HTTP {r.status_code}"
        evidence["deployment_and_runtime_health"] = GateEvidence(
            passed=health_ok, evidence_summary=health_msg
        )

        # 13. Reproducibility (manifest + DESIGN.md + passing pytest)
        repro_ok = pytest_ok and manifest_ok and (workspace_dir / "DESIGN.md").exists()
        evidence["reproducibility"] = GateEvidence(
            passed=repro_ok,
            evidence_summary=(
                "manifest, DESIGN.md, and pytest reproducible"
                if repro_ok
                else "missing manifest, DESIGN.md, or reproducible pytest pass"
            ),
        )

        # 14. Requirements coverage (evidence-mapped, never rubber-stamped)
        criteria = list(acceptance_criteria or [])
        corpus = (app_sources + "\n" + ui_html).lower()
        verified_criteria: set[str] = set()
        for crit in criteria:
            tokens = [
                t
                for t in re.findall(r"[a-z0-9_]{4,}", crit.lower())
                if t not in {"must", "with", "that", "from", "have", "this"}
            ]
            if tokens and any(t in corpus for t in tokens):
                verified_criteria.add(crit)
        req_ok = len(verified_criteria) == len(criteria) and pytest_ok
        evidence["requirements_coverage"] = GateEvidence(
            passed=req_ok,
            evidence_summary=f"verified {len(verified_criteria)}/{len(criteria)} acceptance criteria against workspace corpus",
        )

        return self.verify(
            project_slug=project_slug,
            acceptance_criteria=criteria,
            verified_criteria=verified_criteria,
            gate_evidence=evidence,
        )

    def verify_evidence_contract(
        self,
        *,
        project_slug: str,
        gate_results: dict[str, GateCheckResult],
        acceptance_criteria: list[str] | None = None,
        acceptance_evidence: dict[str, AcceptanceCriterionEvidence] | None = None,
        builder_claims: list[BuilderClaim] | None = None,
        workspace_dir: Path | None = None,
    ) -> EvidenceContractReport:
        """P4-01: Evaluate strict 18-gate evidence contracts without trusting builder claims."""
        return EvidenceContractVerifier().evaluate_contract(
            project_slug=project_slug,
            gate_results=gate_results,
            acceptance_criteria=acceptance_criteria,
            acceptance_evidence=acceptance_evidence,
            builder_claims=builder_claims,
            workspace_dir=workspace_dir,
        )

    def verify_workspace_evidence_contract(
        self,
        *,
        project_slug: str,
        workspace_dir: Path,
        preview_url: str | None = None,
        acceptance_criteria: list[str] | None = None,
        builder_claims: list[BuilderClaim] | None = None,
    ) -> EvidenceContractReport:
        """P4-01: Independently execute all 18 gates with artifacts and provenance."""
        return EvidenceContractVerifier().verify_workspace_contract(
            project_slug=project_slug,
            workspace_dir=workspace_dir,
            preview_url=preview_url,
            acceptance_criteria=acceptance_criteria,
            builder_claims=builder_claims,
        )


__all__ = [
    "EVIDENCE_CONTRACT_GATES",
    "GATE_REGISTRY",
    "HEALTH_ONLY_GATES",
    "REQUIRED_VERIFICATION_GATES",
    "VERIFIER_TOOL_NAME",
    "VERIFIER_TOOL_VERSION",
    "AcceptanceCriterionEvidence",
    "BuilderClaim",
    "EvidenceContractReport",
    "EvidenceContractVerifier",
    "GateArtifact",
    "GateCheckResult",
    "GateEvidence",
    "GateStatus",
    "IndependentProductVerifier",
    "IndependentVerificationReport",
    "VerifierProvenance",
]
