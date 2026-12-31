"""P4-01 — Independent Verifier Evidence-Contract Redesign.

Eliminates false-positive gate completion by enforcing strict per-gate
evidence contracts:
- Each of the 18 minimum independent gates executes its own isolated check.
- Each gate declares its own inputs, expected_result, actual_result, artifacts
  (with SHA-256 hashes), status (passed | failed | not_run), and provenance.
- No shared ``base_ok`` boolean can satisfy unrelated gates.
- Missing evidence results in ``not_run`` or ``failed`` — never ``passed``.
- Acceptance criteria cannot auto-verify from generic ``/health`` checks.
- Builder output is treated strictly as an untrusted claim.
- Verifier records tool_name, tool_version, commit, timestamp, environment,
  and artifact_hash on every gate result and on the overall report.
"""

from __future__ import annotations

import ast
import concurrent.futures
import hashlib
import importlib
import json
import os
import platform
import re
import subprocess
import sys
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, Field

VERIFIER_TOOL_NAME = "envior-independent-verifier"
VERIFIER_TOOL_VERSION = "2.0.0-p4-01"

EVIDENCE_CONTRACT_GATES: tuple[str, ...] = (
    "requirement_coverage",
    "build_dependency_integrity",
    "unit_tests",
    "integration_tests",
    "e2e_user_journeys",
    "api_contracts",
    "persistence_migrations",
    "auth_authorization",
    "security_vulnerability",
    "privacy_secret_handling",
    "accessibility",
    "responsive_cross_browser",
    "performance_resource_limits",
    "reliability_retries_recovery",
    "reproducibility_provenance",
    "license_compliance",
    "deployment_rollback",
    "observability_operational_readiness",
)

# Gates that only prove generic liveness/health and can NEVER by themselves
# satisfy domain acceptance criteria.
HEALTH_ONLY_GATES: frozenset[str] = frozenset(
    {
        "deployment_rollback",
        "deployment_and_runtime_health",
        "observability_operational_readiness",
    }
)

_GENERIC_HEALTH_TOKENS: frozenset[str] = frozenset(
    {"health", "status", "ping", "ready", "alive", "http", "server", "running"}
)
_STOP_WORDS: frozenset[str] = frozenset(
    {"must", "with", "that", "from", "have", "this", "when", "into", "only", "each", "over"}
)


class GateStatus(StrEnum):
    """Explicit tri-state outcome for every independent verification gate."""

    PASSED = "passed"
    FAILED = "failed"
    NOT_RUN = "not_run"


class GateArtifact(BaseModel):
    """Immutable evidence artifact produced by a single verification gate."""

    model_config = ConfigDict(frozen=True)

    name: str = Field(min_length=1)
    path: str | None = None
    media_type: str = "application/json"
    sha256: str = Field(min_length=64, max_length=64)
    size_bytes: int = Field(ge=0, default=0)


class VerifierProvenance(BaseModel):
    """Execution provenance recorded by the independent verifier."""

    model_config = ConfigDict(frozen=True)

    tool_name: str = Field(min_length=1)
    tool_version: str = Field(min_length=1)
    commit: str = Field(min_length=1)
    timestamp: str = Field(min_length=1)
    environment: dict[str, str]
    artifact_hash: str = Field(min_length=64, max_length=64)


class BuilderClaim(BaseModel):
    """Untrusted claim emitted by a builder agent; never authoritative."""

    model_config = ConfigDict(frozen=True)

    gate_id: str = Field(min_length=1)
    claimed_passed: bool
    claim_summary: str = ""
    source: str = "builder"


class GateCheckResult(BaseModel):
    """Self-contained evidence contract for a single independent gate."""

    model_config = ConfigDict(frozen=True)

    gate_id: str = Field(min_length=1)
    status: GateStatus
    inputs: dict[str, Any] = Field(default_factory=dict)
    expected_result: str = Field(min_length=1)
    actual_result: str = Field(min_length=1)
    artifacts: list[GateArtifact] = Field(default_factory=list)
    artifact_hash: str = ""
    tool_name: str = VERIFIER_TOOL_NAME
    tool_version: str = VERIFIER_TOOL_VERSION
    commit: str = "unknown"
    timestamp: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    environment: dict[str, str] = Field(default_factory=dict)
    evidence_summary: str = Field(min_length=1)


class AcceptanceCriterionEvidence(BaseModel):
    """Evidence-backed verdict for a single acceptance criterion."""

    model_config = ConfigDict(frozen=True)

    criterion: str = Field(min_length=1)
    status: GateStatus
    supporting_gate_ids: list[str] = Field(default_factory=list)
    evidence_artifact_hashes: list[str] = Field(default_factory=list)
    reason: str = Field(min_length=1)


class EvidenceContractReport(BaseModel):
    """Full P4-01 independent verification report across all 18 gates."""

    model_config = ConfigDict(frozen=True)

    project_slug: str
    approved: bool
    gate_results: dict[str, GateCheckResult]
    passed_gates: list[str]
    failed_gates: list[str]
    not_run_gates: list[str]
    acceptance_results: list[AcceptanceCriterionEvidence]
    unmet_acceptance_criteria: list[str]
    untrusted_builder_claims: list[BuilderClaim] = Field(default_factory=list)
    disputed_builder_claims: list[str] = Field(default_factory=list)
    provenance: VerifierProvenance
    verdict_reason: str


@dataclass(frozen=True)
class _ProvenanceMeta:
    tool_name: str
    tool_version: str
    commit: str
    timestamp: str
    environment: dict[str, str]


@dataclass
class VerificationContext:
    """Isolated workspace context passed to each independent gate check.

    Intentionally contains NO shared ``base_ok`` flag so no gate can inherit
    another gate's pass/fail outcome.
    """

    project_slug: str
    workspace_dir: Path
    preview_url: str | None
    acceptance_criteria: list[str]
    meta: _ProvenanceMeta
    _app_cache: Any = field(default=None, repr=False)
    _app_loaded: bool = field(default=False, repr=False)

    def load_app(self) -> Any | None:
        if not self._app_loaded:
            self._app_loaded = True
            self._app_cache = _load_isolated_fastapi_app(self.workspace_dir)
        return self._app_cache


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_json(payload: Any) -> str:
    encoded = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return _sha256_bytes(encoded)


def _make_json_artifact(name: str, payload: Any, path: str | None = None) -> GateArtifact:
    encoded = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return GateArtifact(
        name=name,
        path=path,
        media_type="application/json",
        sha256=_sha256_bytes(encoded),
        size_bytes=len(encoded),
    )


def _resolve_git_commit(cwd: Path) -> str:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    except Exception:
        pass
    return "unknown"


def _collect_provenance_meta(workspace_dir: Path | None = None) -> _ProvenanceMeta:
    commit_dir = workspace_dir if (workspace_dir and workspace_dir.exists()) else Path.cwd()
    commit = _resolve_git_commit(commit_dir)
    if commit == "unknown" and commit_dir != Path.cwd():
        commit = _resolve_git_commit(Path.cwd())
    return _ProvenanceMeta(
        tool_name=VERIFIER_TOOL_NAME,
        tool_version=VERIFIER_TOOL_VERSION,
        commit=commit,
        timestamp=datetime.now(UTC).isoformat(),
        environment={
            "python_version": platform.python_version(),
            "platform": platform.platform(),
            "os": os.name,
        },
    )


def _build_gate_result(
    *,
    gate_id: str,
    status: GateStatus,
    inputs: dict[str, Any],
    expected_result: str,
    actual_result: str,
    artifacts: list[GateArtifact],
    meta: _ProvenanceMeta,
    evidence_summary: str,
) -> GateCheckResult:
    artifact_hash = (
        _sha256_json(
            {
                "gate_id": gate_id,
                "status": status.value,
                "actual_result": actual_result,
                "artifacts": [a.model_dump() for a in artifacts],
            }
        )
        if artifacts
        else ""
    )
    return GateCheckResult(
        gate_id=gate_id,
        status=status,
        inputs=inputs,
        expected_result=expected_result,
        actual_result=actual_result,
        artifacts=artifacts,
        artifact_hash=artifact_hash,
        tool_name=meta.tool_name,
        tool_version=meta.tool_version,
        commit=meta.commit,
        timestamp=meta.timestamp,
        environment=meta.environment,
        evidence_summary=evidence_summary,
    )


def _load_isolated_fastapi_app(workspace_dir: Path) -> Any | None:
    app_main = workspace_dir / "app" / "main.py"
    if not app_main.exists():
        return None
    ws_str = str(workspace_dir.resolve())
    saved_path = list(sys.path)
    saved_app_modules = {k: v for k, v in sys.modules.items() if k == "app" or k.startswith("app.")}
    try:
        # Remove any cached `app` modules so each workspace loads cleanly in isolation.
        for mod_name in list(sys.modules):
            if mod_name == "app" or mod_name.startswith("app."):
                del sys.modules[mod_name]
        if ws_str in sys.path:
            sys.path.remove(ws_str)
        sys.path.insert(0, ws_str)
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


def _read_app_py_files(workspace_dir: Path) -> dict[str, str]:
    app_dir = workspace_dir / "app"
    if not app_dir.is_dir():
        return {}
    return {
        str(p.relative_to(workspace_dir)): p.read_text(encoding="utf-8", errors="replace")
        for p in sorted(app_dir.rglob("*.py"))
    }


def _run_pytest_on_files(workspace_dir: Path, test_files: list[Path]) -> tuple[bool, int, str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(workspace_dir.resolve())
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", *[str(f) for f in test_files]],
        cwd=str(workspace_dir),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    output = (proc.stdout or proc.stderr or f"exit={proc.returncode}").strip()
    passed_match = re.search(r"(\d+)\s+passed", output)
    passed_count = int(passed_match.group(1)) if passed_match else 0
    ok = proc.returncode == 0 and passed_count > 0
    return ok, proc.returncode, output[:300]


def _classify_test_files(workspace_dir: Path) -> dict[str, list[Path]]:
    tests_dir = workspace_dir / "tests"
    buckets: dict[str, list[Path]] = {"unit": [], "integration": [], "e2e": []}
    if not tests_dir.is_dir():
        return buckets
    for path in sorted(tests_dir.rglob("test_*.py")):
        rel = path.relative_to(tests_dir).as_posix().lower()
        name = path.name.lower()
        if "e2e" in rel or "journey" in rel:
            buckets["e2e"].append(path)
        elif "integration" in rel or "integration" in name:
            buckets["integration"].append(path)
        else:
            buckets["unit"].append(path)
    return buckets


class _A11yHTMLInspector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.html_lang: str | None = None
        self.has_landmark: bool = False
        self.has_viewport: bool = False
        self.imgs_missing_alt: list[str] = []
        self.unlabeled_buttons: list[int] = []
        self.inputs_missing_label: list[str] = []
        self.label_fors: set[str] = set()
        self.input_ids: list[tuple[str, bool]] = []
        self._in_button = False
        self._button_text = ""
        self._button_has_aria = False
        self._button_idx = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if t == "html":
            lang = attr_map.get("lang", "").strip()
            if lang:
                self.html_lang = lang
        elif t in {"main", "h1"}:
            self.has_landmark = True
        elif t == "meta" and attr_map.get("name", "").lower() == "viewport":
            if attr_map.get("content", "").strip():
                self.has_viewport = True
        elif t == "img":
            if not attr_map.get("alt", "").strip():
                self.imgs_missing_alt.append(attr_map.get("src", "img"))
        elif t == "label":
            if attr_map.get("for", "").strip():
                self.label_fors.add(attr_map["for"].strip())
        elif t == "input" and attr_map.get("type", "").lower() not in {"hidden", "submit"}:
            has_aria = bool(
                attr_map.get("aria-label", "").strip()
                or attr_map.get("aria-labelledby", "").strip()
            )
            self.input_ids.append((attr_map.get("id", "").strip(), has_aria))
        elif t == "button":
            self._in_button = True
            self._button_text = ""
            self._button_has_aria = bool(attr_map.get("aria-label", "").strip())

    def handle_data(self, data: str) -> None:
        if self._in_button:
            self._button_text += data.strip()

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "button" and self._in_button:
            if not self._button_text and not self._button_has_aria:
                self.unlabeled_buttons.append(self._button_idx)
            self._button_idx += 1
            self._in_button = False

    def finalize(self) -> None:
        for inp_id, has_aria in self.input_ids:
            if not has_aria and (not inp_id or inp_id not in self.label_fors):
                self.inputs_missing_label.append(inp_id or "unnamed-input")


# ---------------------------------------------------------------------------
# 18 Independent Gate Check Functions
# ---------------------------------------------------------------------------


def _check_requirement_coverage(ctx: VerificationContext) -> GateCheckResult:
    gate_id = "requirement_coverage"
    criteria = list(ctx.acceptance_criteria)
    expected = "Every acceptance criterion is backed by domain implementation (never satisfied by generic /health)."
    if not criteria:
        art = _make_json_artifact(
            "requirement_coverage.json", {"criteria": [], "status": "not_run"}
        )
        return _build_gate_result(
            gate_id=gate_id,
            status=GateStatus.NOT_RUN,
            inputs={"acceptance_criteria_count": 0},
            expected_result=expected,
            actual_result="No acceptance criteria supplied; cannot claim requirement coverage.",
            artifacts=[art],
            meta=ctx.meta,
            evidence_summary="not_run: no acceptance criteria supplied",
        )

    app_files = _read_app_py_files(ctx.workspace_dir)
    # Strip generic /health handler snippets so health-only apps cannot satisfy domain criteria.
    domain_corpus_parts: list[str] = []
    for content in app_files.values():
        stripped = re.sub(
            r"@\w+\.get\(['\"]/health['\"]\).*?(?=@\w+\.|def\s+(?!health)|\Z)",
            "",
            content,
            flags=re.DOTALL,
        )
        domain_corpus_parts.append(stripped)
    domain_corpus = "\n".join(domain_corpus_parts).lower()

    matched: list[str] = []
    unmatched: list[str] = []
    for crit in criteria:
        tokens = [
            t
            for t in re.findall(r"[a-z0-9_]{4,}", crit.lower())
            if t not in _STOP_WORDS and t not in _GENERIC_HEALTH_TOKENS
        ]
        if tokens and any(tok in domain_corpus for tok in tokens):
            matched.append(crit)
        else:
            unmatched.append(crit)

    status = GateStatus.PASSED if (matched and not unmatched) else GateStatus.FAILED
    payload = {"matched": matched, "unmatched": unmatched, "total": len(criteria)}
    art = _make_json_artifact("requirement_coverage.json", payload)
    return _build_gate_result(
        gate_id=gate_id,
        status=status,
        inputs={"acceptance_criteria": criteria, "app_files": sorted(app_files.keys())},
        expected_result=expected,
        actual_result=f"matched={len(matched)}/{len(criteria)}, unmatched={unmatched}",
        artifacts=[art],
        meta=ctx.meta,
        evidence_summary=f"covered {len(matched)}/{len(criteria)} domain criteria",
    )


def _check_build_dependency_integrity(ctx: VerificationContext) -> GateCheckResult:
    gate_id = "build_dependency_integrity"
    manifest_path = ctx.workspace_dir / "assembly.manifest.json"
    app_main = ctx.workspace_dir / "app" / "main.py"
    expected = "assembly.manifest.json is valid JSON with project_slug, app/*.py parses cleanly, and app imports."

    errors: list[str] = []
    if not manifest_path.exists():
        errors.append("assembly.manifest.json missing")
    else:
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if not isinstance(manifest, dict) or not manifest.get("project_slug"):
                errors.append("assembly.manifest.json missing project_slug")
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"assembly.manifest.json invalid: {exc}")

    app_files = _read_app_py_files(ctx.workspace_dir)
    if not app_main.exists():
        errors.append("app/main.py missing")
    else:
        for rel, src in app_files.items():
            try:
                ast.parse(src, filename=rel)
            except SyntaxError as exc:
                errors.append(f"syntax error in {rel}: {exc.msg}")

    loaded_app = ctx.load_app() if not errors else None
    if not errors and loaded_app is None:
        errors.append("app.main failed to import or expose ASGI app")

    status = GateStatus.PASSED if not errors else GateStatus.FAILED
    art = _make_json_artifact(
        "build_integrity.json",
        {
            "manifest_exists": manifest_path.exists(),
            "app_files": sorted(app_files.keys()),
            "errors": errors,
        },
        path=str(manifest_path) if manifest_path.exists() else None,
    )
    return _build_gate_result(
        gate_id=gate_id,
        status=status,
        inputs={"manifest": str(manifest_path), "app_main": str(app_main)},
        expected_result=expected,
        actual_result="build and import succeeded" if not errors else "; ".join(errors),
        artifacts=[art],
        meta=ctx.meta,
        evidence_summary="build & dependency integrity verified"
        if not errors
        else f"failed: {'; '.join(errors)}",
    )


def _check_test_bucket(
    ctx: VerificationContext, *, gate_id: str, bucket: str, label: str
) -> GateCheckResult:
    files = _classify_test_files(ctx.workspace_dir)[bucket]
    expected = f"At least one {label} test file exists and passes via pytest."
    if not files:
        art = _make_json_artifact(f"{gate_id}.json", {"files": [], "status": "not_run"})
        return _build_gate_result(
            gate_id=gate_id,
            status=GateStatus.NOT_RUN,
            inputs={"test_files": []},
            expected_result=expected,
            actual_result=f"No {label} test files found.",
            artifacts=[art],
            meta=ctx.meta,
            evidence_summary=f"not_run: no {label} tests found",
        )

    ok, rc, out = _run_pytest_on_files(ctx.workspace_dir, files)
    status = GateStatus.PASSED if ok else GateStatus.FAILED
    rel_files = [str(f.relative_to(ctx.workspace_dir)) for f in files]
    art = _make_json_artifact(
        f"{gate_id}.json",
        {"files": rel_files, "returncode": rc, "output": out},
    )
    return _build_gate_result(
        gate_id=gate_id,
        status=status,
        inputs={"test_files": rel_files},
        expected_result=expected,
        actual_result=f"returncode={rc}; {out}",
        artifacts=[art],
        meta=ctx.meta,
        evidence_summary=out if len(out) >= 3 else f"pytest exit={rc}",
    )


def _check_unit_tests(ctx: VerificationContext) -> GateCheckResult:
    return _check_test_bucket(ctx, gate_id="unit_tests", bucket="unit", label="unit")


def _check_integration_tests(ctx: VerificationContext) -> GateCheckResult:
    return _check_test_bucket(
        ctx, gate_id="integration_tests", bucket="integration", label="integration"
    )


def _check_e2e_user_journeys(ctx: VerificationContext) -> GateCheckResult:
    return _check_test_bucket(
        ctx, gate_id="e2e_user_journeys", bucket="e2e", label="end-to-end user journey"
    )


def _check_api_contracts(ctx: VerificationContext) -> GateCheckResult:
    gate_id = "api_contracts"
    expected = "OpenAPI schema is valid, exposes >=1 domain /api/ route, and GET domain routes return non-5xx JSON."
    ws_app = ctx.load_app()
    if ws_app is None:
        art = _make_json_artifact("api_contracts.json", {"loaded": False})
        return _build_gate_result(
            gate_id=gate_id,
            status=GateStatus.FAILED,
            inputs={"app_loaded": False},
            expected_result=expected,
            actual_result="ASGI app could not be loaded for OpenAPI contract inspection.",
            artifacts=[art],
            meta=ctx.meta,
            evidence_summary="app unavailable for API contract verification",
        )

    schema = ws_app.openapi()
    paths = schema.get("paths", {}) if isinstance(schema, dict) else {}
    domain_paths = sorted(p for p in paths if p.startswith("/api/"))
    probed: dict[str, int] = {}
    server_errors: list[str] = []
    client = TestClient(ws_app, raise_server_exceptions=False)
    for path in domain_paths:
        if "{" in path:
            continue
        methods = paths.get(path, {})
        if "get" in methods:
            resp = client.get(path, headers={"X-Tenant-ID": "verify-tenant"})
            probed[path] = resp.status_code
            if resp.status_code >= 500:
                server_errors.append(f"{path}->{resp.status_code}")

    ok = bool(schema.get("openapi")) and len(domain_paths) >= 1 and not server_errors
    status = GateStatus.PASSED if ok else GateStatus.FAILED
    art = _make_json_artifact(
        "api_contracts.json",
        {
            "openapi": schema.get("openapi"),
            "domain_paths": domain_paths,
            "probed": probed,
            "server_errors": server_errors,
        },
    )
    return _build_gate_result(
        gate_id=gate_id,
        status=status,
        inputs={"domain_paths": domain_paths},
        expected_result=expected,
        actual_result=f"domain_paths={len(domain_paths)}, probed={probed}, server_errors={server_errors}",
        artifacts=[art],
        meta=ctx.meta,
        evidence_summary=f"verified {len(domain_paths)} /api/ routes, errors={len(server_errors)}",
    )


def _check_persistence_migrations(ctx: VerificationContext) -> GateCheckResult:
    gate_id = "persistence_migrations"
    expected = "Persistent storage driver and schema/migration definition exist (rejects pure in-memory stubs)."
    app_files = _read_app_py_files(ctx.workspace_dir)
    combined = "\n".join(app_files.values())
    migrations_dir = ctx.workspace_dir / "migrations"
    alembic_dir = ctx.workspace_dir / "alembic"

    driver_markers = ("sqlite3", "sqlalchemy", "psycopg", "asyncpg", "TenantStore")
    schema_markers = ("CREATE TABLE", "Base.metadata", "alembic", "db_path", "TenantStore")
    has_driver = any(m in combined for m in driver_markers)
    has_schema = (
        any(m in combined for m in schema_markers)
        or migrations_dir.is_dir()
        or alembic_dir.is_dir()
    )
    ok = has_driver and has_schema
    status = GateStatus.PASSED if ok else GateStatus.FAILED
    art = _make_json_artifact(
        "persistence_migrations.json",
        {"has_driver": has_driver, "has_schema": has_schema, "files": sorted(app_files.keys())},
    )
    return _build_gate_result(
        gate_id=gate_id,
        status=status,
        inputs={"app_files": sorted(app_files.keys())},
        expected_result=expected,
        actual_result=f"has_driver={has_driver}, has_schema={has_schema}",
        artifacts=[art],
        meta=ctx.meta,
        evidence_summary="persistent storage & schema verified"
        if ok
        else "missing persistent DB driver or schema/migration",
    )


def _check_auth_authorization(ctx: VerificationContext) -> GateCheckResult:
    gate_id = "auth_authorization"
    expected = "Authentication or tenant-isolation guard is implemented in app routes."
    app_files = _read_app_py_files(ctx.workspace_dir)
    combined = "\n".join(app_files.values())
    auth_markers = (
        "X-Tenant-ID",
        "x_tenant_id",
        "HTTPBearer",
        "OAuth2PasswordBearer",
        "Authorization",
        "Depends(",
    )
    matched_markers = [m for m in auth_markers if m in combined]
    ok = bool(matched_markers)
    status = GateStatus.PASSED if ok else GateStatus.FAILED
    art = _make_json_artifact(
        "auth_authorization.json",
        {"matched_markers": matched_markers, "files": sorted(app_files.keys())},
    )
    return _build_gate_result(
        gate_id=gate_id,
        status=status,
        inputs={"app_files": sorted(app_files.keys())},
        expected_result=expected,
        actual_result=f"matched_markers={matched_markers}",
        artifacts=[art],
        meta=ctx.meta,
        evidence_summary=f"auth/tenancy markers={matched_markers}"
        if ok
        else "no auth or tenant isolation enforcement found",
    )


def _check_security_vulnerability(ctx: VerificationContext) -> GateCheckResult:
    gate_id = "security_vulnerability"
    expected = "Zero critical static security vulnerabilities (eval, exec, shell=True, pickle.loads, unsafe yaml.load)."
    app_files = _read_app_py_files(ctx.workspace_dir)
    if not app_files:
        art = _make_json_artifact(
            "security_vulnerability.json", {"files": [], "findings": ["no app source"]}
        )
        return _build_gate_result(
            gate_id=gate_id,
            status=GateStatus.NOT_RUN,
            inputs={"app_files": []},
            expected_result=expected,
            actual_result="No app/*.py files found to scan.",
            artifacts=[art],
            meta=ctx.meta,
            evidence_summary="not_run: no app source files to scan",
        )

    danger_patterns = [
        (r"\beval\s*\(", "unsafe eval()"),
        (r"\bexec\s*\(", "unsafe exec()"),
        (r"shell\s*=\s*True", "subprocess shell=True"),
        (r"pickle\.loads\s*\(", "unsafe pickle.loads()"),
        (r"yaml\.load\s*\((?!.*SafeLoader)", "unsafe yaml.load()"),
    ]
    findings: list[str] = []
    for rel, src in app_files.items():
        for pat, label in danger_patterns:
            if re.search(pat, src):
                findings.append(f"{rel}: {label}")

    status = GateStatus.PASSED if not findings else GateStatus.FAILED
    art = _make_json_artifact(
        "security_vulnerability.json",
        {"scanned_files": sorted(app_files.keys()), "findings": findings},
    )
    return _build_gate_result(
        gate_id=gate_id,
        status=status,
        inputs={"scanned_files": sorted(app_files.keys())},
        expected_result=expected,
        actual_result="0 critical findings" if not findings else "; ".join(findings),
        artifacts=[art],
        meta=ctx.meta,
        evidence_summary="0 critical security vulnerabilities"
        if not findings
        else f"findings: {', '.join(findings)}",
    )


def _check_privacy_secret_handling(ctx: VerificationContext) -> GateCheckResult:
    gate_id = "privacy_secret_handling"
    expected = (
        "Zero hardcoded secrets, private keys, or credentials in workspace source or env files."
    )
    scan_targets: dict[str, str] = _read_app_py_files(ctx.workspace_dir)
    env_file = ctx.workspace_dir / ".env"
    if env_file.exists():
        scan_targets[".env"] = env_file.read_text(encoding="utf-8", errors="replace")

    if not scan_targets:
        art = _make_json_artifact("privacy_secret_handling.json", {"scanned": [], "findings": []})
        return _build_gate_result(
            gate_id=gate_id,
            status=GateStatus.NOT_RUN,
            inputs={"scanned_files": []},
            expected_result=expected,
            actual_result="No files available to scan for secrets.",
            artifacts=[art],
            meta=ctx.meta,
            evidence_summary="not_run: no files to scan for secrets",
        )

    secret_patterns = [
        (r"AKIA[0-9A-Z]{16}", "hardcoded AWS access key"),
        (r"sk-[A-Za-z0-9_-]{12,}", "hardcoded API secret key"),
        (r"ghp_[A-Za-z0-9]{12,}", "hardcoded GitHub token"),
        (r"-----BEGIN [A-Z ]*PRIVATE KEY-----", "hardcoded private key"),
        (
            r"""(?i)\b(?:api_key|secret_key|password)\s*=\s*["'][^"']{8,}["']""",
            "hardcoded credential literal",
        ),
    ]
    findings: list[str] = []
    for rel, content in scan_targets.items():
        for pat, label in secret_patterns:
            if re.search(pat, content):
                findings.append(f"{rel}: {label}")

    status = GateStatus.PASSED if not findings else GateStatus.FAILED
    art = _make_json_artifact(
        "privacy_secret_handling.json",
        {"scanned_files": sorted(scan_targets.keys()), "findings": findings},
    )
    return _build_gate_result(
        gate_id=gate_id,
        status=status,
        inputs={"scanned_files": sorted(scan_targets.keys())},
        expected_result=expected,
        actual_result="0 secret/privacy leaks" if not findings else "; ".join(findings),
        artifacts=[art],
        meta=ctx.meta,
        evidence_summary="0 hardcoded secrets detected"
        if not findings
        else f"secret findings: {', '.join(findings)}",
    )


def _fetch_ui_html(ctx: VerificationContext) -> tuple[int, str]:
    ws_app = ctx.load_app()
    if ws_app is None:
        return 0, ""
    client = TestClient(ws_app, raise_server_exceptions=False)
    res = client.get("/")
    return res.status_code, (res.text if res.status_code == 200 else "")


def _check_accessibility(ctx: VerificationContext) -> GateCheckResult:
    gate_id = "accessibility"
    expected = "UI HTML declares lang attribute, semantic landmark (<main>/<h1>), alt text on images, and accessible button/input labels."
    ui_status, ui_html = _fetch_ui_html(ctx)
    if ui_status != 200 or not ui_html.strip():
        art = _make_json_artifact("accessibility.json", {"ui_status": ui_status, "has_html": False})
        return _build_gate_result(
            gate_id=gate_id,
            status=GateStatus.FAILED,
            inputs={"ui_status": ui_status},
            expected_result=expected,
            actual_result=f"UI route '/' returned HTTP {ui_status} with no HTML.",
            artifacts=[art],
            meta=ctx.meta,
            evidence_summary=f"UI unavailable (HTTP {ui_status})",
        )

    inspector = _A11yHTMLInspector()
    inspector.feed(ui_html)
    inspector.finalize()
    issues: list[str] = []
    if not inspector.html_lang:
        issues.append("missing <html lang=...>")
    if not inspector.has_landmark:
        issues.append("missing semantic landmark (<main> or <h1>)")
    if inspector.imgs_missing_alt:
        issues.append(f"images missing alt: {inspector.imgs_missing_alt}")
    if inspector.unlabeled_buttons:
        issues.append(f"unlabeled buttons: {inspector.unlabeled_buttons}")
    if inspector.inputs_missing_label:
        issues.append(f"inputs missing label: {inspector.inputs_missing_label}")

    status = GateStatus.PASSED if not issues else GateStatus.FAILED
    art = _make_json_artifact(
        "accessibility.json",
        {"lang": inspector.html_lang, "has_landmark": inspector.has_landmark, "issues": issues},
    )
    return _build_gate_result(
        gate_id=gate_id,
        status=status,
        inputs={"ui_route": "/", "html_bytes": len(ui_html.encode("utf-8"))},
        expected_result=expected,
        actual_result="0 accessibility issues" if not issues else "; ".join(issues),
        artifacts=[art],
        meta=ctx.meta,
        evidence_summary="accessibility checks passed"
        if not issues
        else f"a11y issues: {'; '.join(issues)}",
    )


def _check_responsive_cross_browser(ctx: VerificationContext) -> GateCheckResult:
    gate_id = "responsive_cross_browser"
    expected = "UI HTML declares <!doctype html>, <meta name='viewport'>, and responsive layout rules (@media/grid/flex)."
    ui_status, ui_html = _fetch_ui_html(ctx)
    if ui_status != 200 or not ui_html.strip():
        art = _make_json_artifact("responsive_cross_browser.json", {"ui_status": ui_status})
        return _build_gate_result(
            gate_id=gate_id,
            status=GateStatus.FAILED,
            inputs={"ui_status": ui_status},
            expected_result=expected,
            actual_result=f"UI route '/' returned HTTP {ui_status}.",
            artifacts=[art],
            meta=ctx.meta,
            evidence_summary=f"UI unavailable (HTTP {ui_status})",
        )

    lower = ui_html.lower()
    has_doctype = "<!doctype html>" in lower
    has_viewport = 'name="viewport"' in lower or "name='viewport'" in lower
    has_responsive_css = any(
        tok in lower
        for tok in (
            "@media",
            "display:grid",
            "display: grid",
            "display:flex",
            "display: flex",
            "grid-template",
        )
    )
    missing: list[str] = []
    if not has_doctype:
        missing.append("missing <!doctype html>")
    if not has_viewport:
        missing.append("missing <meta name='viewport'>")
    if not has_responsive_css:
        missing.append("missing responsive CSS (@media/grid/flex)")

    status = GateStatus.PASSED if not missing else GateStatus.FAILED
    art = _make_json_artifact(
        "responsive_cross_browser.json",
        {
            "has_doctype": has_doctype,
            "has_viewport": has_viewport,
            "has_responsive_css": has_responsive_css,
            "missing": missing,
        },
    )
    return _build_gate_result(
        gate_id=gate_id,
        status=status,
        inputs={"ui_route": "/"},
        expected_result=expected,
        actual_result="standards mode + viewport + responsive CSS present"
        if not missing
        else "; ".join(missing),
        artifacts=[art],
        meta=ctx.meta,
        evidence_summary="responsive/cross-browser markers verified"
        if not missing
        else "; ".join(missing),
    )


def _check_performance_resource_limits(ctx: VerificationContext) -> GateCheckResult:
    gate_id = "performance_resource_limits"
    expected = "10 concurrent requests complete with 0 errors and p95 latency < 500ms."
    ws_app = ctx.load_app()
    if ws_app is None:
        art = _make_json_artifact("performance_resource_limits.json", {"loaded": False})
        return _build_gate_result(
            gate_id=gate_id,
            status=GateStatus.FAILED,
            inputs={"app_loaded": False},
            expected_result=expected,
            actual_result="App unavailable for performance burst.",
            artifacts=[art],
            meta=ctx.meta,
            evidence_summary="app unavailable for load test",
        )

    client = TestClient(ws_app, raise_server_exceptions=False)
    latencies: list[float] = []
    errors = 0

    def _hit() -> float:
        t0 = time.monotonic()
        r = client.get("/health")
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code}")
        return (time.monotonic() - t0) * 1000.0

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        futs = [pool.submit(_hit) for _ in range(10)]
        for fut in futs:
            try:
                latencies.append(fut.result())
            except Exception:
                errors += 1

    p95 = sorted(latencies)[max(0, int(len(latencies) * 0.95) - 1)] if latencies else 9999.0
    ok = errors == 0 and p95 < 500.0
    status = GateStatus.PASSED if ok else GateStatus.FAILED
    art = _make_json_artifact(
        "performance_resource_limits.json",
        {"requests": 10, "errors": errors, "p95_ms": round(p95, 2), "budget_ms": 500.0},
    )
    return _build_gate_result(
        gate_id=gate_id,
        status=status,
        inputs={"concurrency": 5, "requests": 10, "p95_budget_ms": 500.0},
        expected_result=expected,
        actual_result=f"errors={errors}, p95={p95:.1f}ms",
        artifacts=[art],
        meta=ctx.meta,
        evidence_summary=f"10 req burst: errors={errors}, p95={p95:.1f}ms",
    )


def _check_reliability_retries_recovery(ctx: VerificationContext) -> GateCheckResult:
    gate_id = "reliability_retries_recovery"
    expected = "App implements explicit error/retry/recovery handling and returns clean 404 on unknown routes."
    app_files = _read_app_py_files(ctx.workspace_dir)
    combined = "\n".join(app_files.values())
    reliability_markers = ("HTTPException", "exception_handler", "retry", "backoff", "try:")
    matched = [m for m in reliability_markers if m in combined]

    ws_app = ctx.load_app()
    not_found_status = 0
    if ws_app is not None:
        client = TestClient(ws_app, raise_server_exceptions=False)
        not_found_status = client.get("/__verifier_nonexistent_route__").status_code

    ok = bool(matched) and not_found_status == 404
    status = GateStatus.PASSED if ok else GateStatus.FAILED
    art = _make_json_artifact(
        "reliability_retries_recovery.json",
        {"matched_markers": matched, "unknown_route_status": not_found_status},
    )
    return _build_gate_result(
        gate_id=gate_id,
        status=status,
        inputs={"unknown_route": "/__verifier_nonexistent_route__"},
        expected_result=expected,
        actual_result=f"markers={matched}, unknown_route_status={not_found_status}",
        artifacts=[art],
        meta=ctx.meta,
        evidence_summary=f"reliability markers={len(matched)}, 404_check={not_found_status}",
    )


def _check_reproducibility_provenance(ctx: VerificationContext) -> GateCheckResult:
    gate_id = "reproducibility_provenance"
    expected = "assembly.manifest.json and DESIGN.md exist and all reused capabilities have SHA-256 provenance."
    manifest_path = ctx.workspace_dir / "assembly.manifest.json"
    design_path = ctx.workspace_dir / "DESIGN.md"

    issues: list[str] = []
    reused_count = 0
    if not manifest_path.exists():
        issues.append("assembly.manifest.json missing")
    else:
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            caps = manifest.get("reused_capabilities", [])
            reused_count = len(caps)
            for cap in caps:
                if not str(cap.get("source_sha256") or "").strip():
                    issues.append(
                        f"missing source_sha256 for {cap.get('capability_name', 'unknown')}"
                    )
        except (OSError, json.JSONDecodeError) as exc:
            issues.append(f"invalid manifest: {exc}")

    if not design_path.exists():
        issues.append("DESIGN.md missing")

    status = GateStatus.PASSED if not issues else GateStatus.FAILED
    art = _make_json_artifact(
        "reproducibility_provenance.json",
        {
            "manifest_exists": manifest_path.exists(),
            "design_md_exists": design_path.exists(),
            "reused_count": reused_count,
            "issues": issues,
        },
    )
    return _build_gate_result(
        gate_id=gate_id,
        status=status,
        inputs={"manifest": str(manifest_path), "design_md": str(design_path)},
        expected_result=expected,
        actual_result="provenance & reproducibility verified" if not issues else "; ".join(issues),
        artifacts=[art],
        meta=ctx.meta,
        evidence_summary="provenance verified"
        if not issues
        else f"provenance issues: {'; '.join(issues)}",
    )


def _check_license_compliance(ctx: VerificationContext) -> GateCheckResult:
    gate_id = "license_compliance"
    expected = (
        "All reused capabilities declare permissive licenses with zero blocked copyleft licenses."
    )
    manifest_path = ctx.workspace_dir / "assembly.manifest.json"
    if not manifest_path.exists():
        art = _make_json_artifact("license_compliance.json", {"manifest_exists": False})
        return _build_gate_result(
            gate_id=gate_id,
            status=GateStatus.NOT_RUN,
            inputs={"manifest": str(manifest_path)},
            expected_result=expected,
            actual_result="assembly.manifest.json missing; cannot audit licenses.",
            artifacts=[art],
            meta=ctx.meta,
            evidence_summary="not_run: manifest missing for license audit",
        )

    blocked = ("AGPL", "GPL", "LGPL", "SSPL", "BUSL")
    violations: list[str] = []
    caps: list[dict[str, Any]] = []
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        caps = manifest.get("reused_capabilities", [])
    except (OSError, json.JSONDecodeError) as exc:
        violations.append(f"manifest unreadable: {exc}")

    for cap in caps:
        lic = str(cap.get("license_id") or cap.get("license") or "").strip().upper()
        name = str(cap.get("capability_name") or "unknown")
        if not lic or any(b in lic for b in blocked):
            violations.append(f"{name}({lic or 'missing-license'})")

    status = GateStatus.PASSED if not violations else GateStatus.FAILED
    art = _make_json_artifact(
        "license_compliance.json",
        {"checked_capabilities": len(caps), "violations": violations},
    )
    return _build_gate_result(
        gate_id=gate_id,
        status=status,
        inputs={"reused_capabilities_count": len(caps)},
        expected_result=expected,
        actual_result=f"checked={len(caps)}, violations={violations}",
        artifacts=[art],
        meta=ctx.meta,
        evidence_summary=f"verified {len(caps)} permissive capabilities"
        if not violations
        else f"license violations: {', '.join(violations)}",
    )


def _check_deployment_rollback(ctx: VerificationContext) -> GateCheckResult:
    gate_id = "deployment_rollback"
    expected = "Health endpoint returns HTTP 200 AND deployment/rollback metadata (Dockerfile or manifest version/rollback_strategy) exists."
    health_ok = False
    health_detail = "health check not executed"
    if ctx.preview_url:
        try:
            with urllib.request.urlopen(
                f"{ctx.preview_url.rstrip('/')}/health", timeout=5.0
            ) as resp:
                health_ok = resp.status == 200
                health_detail = f"GET {ctx.preview_url}/health -> HTTP {resp.status}"
        except Exception as exc:
            health_detail = f"GET {ctx.preview_url}/health failed: {exc}"
    else:
        ws_app = ctx.load_app()
        if ws_app is not None:
            client = TestClient(ws_app, raise_server_exceptions=False)
            resp = client.get("/health")
            health_ok = resp.status_code == 200
            health_detail = f"TestClient GET /health -> HTTP {resp.status_code}"
        else:
            health_detail = "app unavailable for /health probe"

    has_deploy_spec = (ctx.workspace_dir / "Dockerfile").exists() or (
        ctx.workspace_dir / "docker-compose.yml"
    ).exists()
    manifest_path = ctx.workspace_dir / "assembly.manifest.json"
    if not has_deploy_spec and manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            has_deploy_spec = bool(
                manifest.get("version")
                or manifest.get("rollback_strategy")
                or manifest.get("deployment")
            )
        except (OSError, json.JSONDecodeError):
            has_deploy_spec = False

    ok = health_ok and has_deploy_spec
    status = GateStatus.PASSED if ok else GateStatus.FAILED
    art = _make_json_artifact(
        "deployment_rollback.json",
        {
            "health_ok": health_ok,
            "health_detail": health_detail,
            "has_deploy_spec": has_deploy_spec,
        },
    )
    return _build_gate_result(
        gate_id=gate_id,
        status=status,
        inputs={
            "preview_url": ctx.preview_url,
            "dockerfile_exists": (ctx.workspace_dir / "Dockerfile").exists(),
        },
        expected_result=expected,
        actual_result=f"{health_detail}; deploy_rollback_metadata={has_deploy_spec}",
        artifacts=[art],
        meta=ctx.meta,
        evidence_summary=f"{health_detail}; deploy_spec={has_deploy_spec}",
    )


def _check_observability_operational_readiness(ctx: VerificationContext) -> GateCheckResult:
    gate_id = "observability_operational_readiness"
    expected = "App includes structured logging/metrics/tracing instrumentation and exposes structured JSON status."
    app_files = _read_app_py_files(ctx.workspace_dir)
    combined = "\n".join(app_files.values())
    obs_markers = (
        "import logging",
        "getLogger",
        "structlog",
        "opentelemetry",
        "/metrics",
        "X-Request-ID",
    )
    matched = [m for m in obs_markers if m in combined]

    json_health = False
    ws_app = ctx.load_app()
    if ws_app is not None:
        client = TestClient(ws_app, raise_server_exceptions=False)
        resp = client.get("/health")
        try:
            body = resp.json()
            json_health = resp.status_code == 200 and isinstance(body, dict) and bool(body)
        except Exception:
            json_health = False

    ok = bool(matched) and json_health
    status = GateStatus.PASSED if ok else GateStatus.FAILED
    art = _make_json_artifact(
        "observability_operational_readiness.json",
        {"matched_markers": matched, "json_health": json_health},
    )
    return _build_gate_result(
        gate_id=gate_id,
        status=status,
        inputs={"app_files": sorted(app_files.keys())},
        expected_result=expected,
        actual_result=f"observability_markers={matched}, json_health={json_health}",
        artifacts=[art],
        meta=ctx.meta,
        evidence_summary=f"obs_markers={len(matched)}, json_health={json_health}",
    )


GateCheckFn = Callable[[VerificationContext], GateCheckResult]

GATE_REGISTRY: dict[str, GateCheckFn] = {
    "requirement_coverage": _check_requirement_coverage,
    "build_dependency_integrity": _check_build_dependency_integrity,
    "unit_tests": _check_unit_tests,
    "integration_tests": _check_integration_tests,
    "e2e_user_journeys": _check_e2e_user_journeys,
    "api_contracts": _check_api_contracts,
    "persistence_migrations": _check_persistence_migrations,
    "auth_authorization": _check_auth_authorization,
    "security_vulnerability": _check_security_vulnerability,
    "privacy_secret_handling": _check_privacy_secret_handling,
    "accessibility": _check_accessibility,
    "responsive_cross_browser": _check_responsive_cross_browser,
    "performance_resource_limits": _check_performance_resource_limits,
    "reliability_retries_recovery": _check_reliability_retries_recovery,
    "reproducibility_provenance": _check_reproducibility_provenance,
    "license_compliance": _check_license_compliance,
    "deployment_rollback": _check_deployment_rollback,
    "observability_operational_readiness": _check_observability_operational_readiness,
}


class EvidenceContractVerifier:
    """Evaluates the 18 independent verification gates with strict evidence contracts."""

    def evaluate_contract(
        self,
        *,
        project_slug: str,
        gate_results: dict[str, GateCheckResult],
        acceptance_criteria: list[str] | None = None,
        acceptance_evidence: dict[str, AcceptanceCriterionEvidence] | None = None,
        builder_claims: list[BuilderClaim] | None = None,
        workspace_dir: Path | None = None,
    ) -> EvidenceContractReport:
        """Validate supplied per-gate evidence without trusting builder claims or missing evidence."""
        meta = _collect_provenance_meta(workspace_dir)
        normalized: dict[str, GateCheckResult] = {}

        for gate_id in EVIDENCE_CONTRACT_GATES:
            supplied = gate_results.get(gate_id)
            if supplied is None:
                normalized[gate_id] = _build_gate_result(
                    gate_id=gate_id,
                    status=GateStatus.NOT_RUN,
                    inputs={},
                    expected_result=f"Independent evidence required for gate '{gate_id}'.",
                    actual_result="No gate execution result supplied.",
                    artifacts=[],
                    meta=meta,
                    evidence_summary=f"not_run: missing evidence for {gate_id}",
                )
                continue

            # Enforce: a gate claiming PASSED without artifacts or artifact_hash CANNOT pass.
            if supplied.status == GateStatus.PASSED and (
                not supplied.artifacts or not supplied.artifact_hash.strip()
            ):
                normalized[gate_id] = supplied.model_copy(
                    update={
                        "status": GateStatus.FAILED,
                        "actual_result": f"{supplied.actual_result} [rejected: missing artifact or artifact_hash]",
                        "evidence_summary": f"rejected {gate_id}: missing required evidence artifact/hash",
                    }
                )
            else:
                normalized[gate_id] = supplied

        passed_gates = [
            g for g in EVIDENCE_CONTRACT_GATES if normalized[g].status == GateStatus.PASSED
        ]
        failed_gates = [
            g for g in EVIDENCE_CONTRACT_GATES if normalized[g].status == GateStatus.FAILED
        ]
        not_run_gates = [
            g for g in EVIDENCE_CONTRACT_GATES if normalized[g].status == GateStatus.NOT_RUN
        ]

        # Evaluate acceptance criteria strictly: cannot auto-verify from generic health gates.
        criteria = list(acceptance_criteria or [])
        ev_map = acceptance_evidence or {}
        acceptance_results: list[AcceptanceCriterionEvidence] = []
        unmet: list[str] = []

        for crit in criteria:
            ev = ev_map.get(crit)
            if ev is None:
                acceptance_results.append(
                    AcceptanceCriterionEvidence(
                        criterion=crit,
                        status=GateStatus.NOT_RUN,
                        supporting_gate_ids=[],
                        evidence_artifact_hashes=[],
                        reason="No independent acceptance evidence recorded.",
                    )
                )
                unmet.append(crit)
                continue

            non_health_supporting = [
                gid
                for gid in ev.supporting_gate_ids
                if gid not in HEALTH_ONLY_GATES
                and gid in normalized
                and normalized[gid].status == GateStatus.PASSED
            ]
            if (
                ev.status == GateStatus.PASSED
                and non_health_supporting
                and ev.evidence_artifact_hashes
            ):
                acceptance_results.append(ev)
            else:
                reason = (
                    "Rejected: acceptance criterion cannot auto-verify from generic health gates or missing artifacts."
                    if ev.status == GateStatus.PASSED
                    else ev.reason
                )
                acceptance_results.append(
                    ev.model_copy(update={"status": GateStatus.FAILED, "reason": reason})
                )
                unmet.append(crit)

        # Record untrusted builder claims and flag any dispute where builder claimed pass
        # but independent verification did not pass.
        claims = list(builder_claims or [])
        disputed = [
            claim.gate_id
            for claim in claims
            if claim.claimed_passed
            and (
                claim.gate_id not in normalized
                or normalized[claim.gate_id].status != GateStatus.PASSED
            )
        ]

        approved = not failed_gates and not not_run_gates and not unmet
        if approved:
            verdict_reason = (
                f"Approved: all {len(EVIDENCE_CONTRACT_GATES)} independent gates and "
                f"{len(criteria)} acceptance criteria verified with evidence artifacts."
            )
        else:
            verdict_reason = (
                f"Rejected: failed_gates={len(failed_gates)}, not_run_gates={len(not_run_gates)}, "
                f"unmet_criteria={len(unmet)}, disputed_builder_claims={len(disputed)}."
            )

        report_hash = _sha256_json(
            {
                "project_slug": project_slug,
                "gate_hashes": {g: normalized[g].artifact_hash for g in EVIDENCE_CONTRACT_GATES},
                "unmet": unmet,
            }
        )
        provenance = VerifierProvenance(
            tool_name=meta.tool_name,
            tool_version=meta.tool_version,
            commit=meta.commit,
            timestamp=meta.timestamp,
            environment=meta.environment,
            artifact_hash=report_hash,
        )

        return EvidenceContractReport(
            project_slug=project_slug,
            approved=approved,
            gate_results=normalized,
            passed_gates=passed_gates,
            failed_gates=failed_gates,
            not_run_gates=not_run_gates,
            acceptance_results=acceptance_results,
            unmet_acceptance_criteria=unmet,
            untrusted_builder_claims=claims,
            disputed_builder_claims=disputed,
            provenance=provenance,
            verdict_reason=verdict_reason,
        )

    def verify_workspace_contract(
        self,
        *,
        project_slug: str,
        workspace_dir: Path,
        preview_url: str | None = None,
        acceptance_criteria: list[str] | None = None,
        builder_claims: list[BuilderClaim] | None = None,
    ) -> EvidenceContractReport:
        """Execute all 18 independent gates against a real workspace directory."""
        meta = _collect_provenance_meta(workspace_dir)
        criteria = list(acceptance_criteria or [])
        ctx = VerificationContext(
            project_slug=project_slug,
            workspace_dir=workspace_dir,
            preview_url=preview_url,
            acceptance_criteria=criteria,
            meta=meta,
        )

        gate_results: dict[str, GateCheckResult] = {}
        for gate_id in EVIDENCE_CONTRACT_GATES:
            check_fn = GATE_REGISTRY[gate_id]
            try:
                gate_results[gate_id] = check_fn(ctx)
            except Exception as exc:
                art = _make_json_artifact(f"{gate_id}_error.json", {"error": str(exc)})
                gate_results[gate_id] = _build_gate_result(
                    gate_id=gate_id,
                    status=GateStatus.FAILED,
                    inputs={"workspace_dir": str(workspace_dir)},
                    expected_result=f"Gate '{gate_id}' executes cleanly and meets its contract.",
                    actual_result=f"Unhandled verifier exception: {exc}",
                    artifacts=[art],
                    meta=meta,
                    evidence_summary=f"gate error: {exc}",
                )

        # Build per-criterion evidence from requirement_coverage (never from generic health).
        req_gate = gate_results["requirement_coverage"]
        acceptance_evidence: dict[str, AcceptanceCriterionEvidence] = {}
        if criteria:
            # Parse matched criteria from requirement_coverage actual_result / re-check domain corpus
            app_files = _read_app_py_files(workspace_dir)
            domain_corpus = "\n".join(
                re.sub(
                    r"@\w+\.get\(['\"]/health['\"]\).*?(?=@\w+\.|def\s+(?!health)|\Z)",
                    "",
                    content,
                    flags=re.DOTALL,
                )
                for content in app_files.values()
            ).lower()
            for crit in criteria:
                tokens = [
                    t
                    for t in re.findall(r"[a-z0-9_]{4,}", crit.lower())
                    if t not in _STOP_WORDS and t not in _GENERIC_HEALTH_TOKENS
                ]
                covered = bool(tokens) and any(tok in domain_corpus for tok in tokens)
                if covered and req_gate.status == GateStatus.PASSED and req_gate.artifact_hash:
                    acceptance_evidence[crit] = AcceptanceCriterionEvidence(
                        criterion=crit,
                        status=GateStatus.PASSED,
                        supporting_gate_ids=["requirement_coverage"],
                        evidence_artifact_hashes=[req_gate.artifact_hash],
                        reason="Verified against domain implementation artifacts.",
                    )
                else:
                    acceptance_evidence[crit] = AcceptanceCriterionEvidence(
                        criterion=crit,
                        status=GateStatus.FAILED,
                        supporting_gate_ids=[],
                        evidence_artifact_hashes=[],
                        reason="Domain implementation does not satisfy acceptance criterion.",
                    )

        return self.evaluate_contract(
            project_slug=project_slug,
            gate_results=gate_results,
            acceptance_criteria=criteria,
            acceptance_evidence=acceptance_evidence,
            builder_claims=builder_claims,
            workspace_dir=workspace_dir,
        )
