"""PR 1.28 — PR 01: CI recovery and security gate service.

Provides:
- Live AST static security scanning of `app/` for Bandit B310 (`urllib.request.urlopen`),
  `eval`/`exec`, `shell=True`, and unnarrowed global `# nosec` suppressions.
- Full CI pipeline stage tracking (dependency audit, Bandit, ruff static analysis,
  unit/integration tests, PostgreSQL/migrations, Docker build, browser E2E tests).
- Root-cause finding remediation tracking with strict no-global-suppression enforcement.
- Gemini HTTPS transport verification preserving timeout, model validation/encoding,
  header-only API key handling, response validation, and deterministic fallback.
"""

from __future__ import annotations

import ast
import io
import re
import tokenize
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from app.security_transport import (
    DEFAULT_TIMEOUT_SECONDS,
    UnsafeTransportError,
    build_gemini_endpoint,
    deterministic_fallback,
    redact_secrets,
    validate_ai_response_payload,
)

StageStatus = Literal["pass", "warn", "fail", "pending"]
GateStatus = Literal["pass", "degraded", "fail"]
DispositionType = Literal["fixed", "narrowly_documented", "global_suppression", "lowered_gate"]

REQUIRED_CI_STAGES: tuple[tuple[str, str, str], ...] = (
    ("dependency_audit", "Dependency Audit", "pip-audit / dependency vulnerability scan"),
    ("bandit_security_scan", "Bandit Security Scan", "bandit -r app -ll (no global suppression)"),
    ("static_analysis_ruff", "Static Analysis (ruff)", "ruff check app tests"),
    ("unit_integration_tests", "Unit & Integration Tests", "pytest -q"),
    ("postgres_migration_tests", "PostgreSQL & Migration Tests", "pytest -m postgres / alembic upgrade head"),
    ("docker_build", "Docker Image Build", "docker build --no-cache ."),
    ("browser_e2e_tests", "Browser E2E Tests", "playwright E2E critical pantry workflows"),
)

_GLOBAL_NOSEC_RE = re.compile(r"#\s*nosec\b(?!\s*:\s*B\d{3}\b)")


@dataclass(frozen=True)
class StaticScanFinding:
    rule_id: str
    severity: Literal["HIGH", "MEDIUM", "LOW"]
    file_path: str
    line: int
    message: str


@dataclass
class CIStageRecord:
    stage_id: str
    name: str
    command: str
    status: StageStatus = "pending"
    commit_sha: str | None = None
    workflow_url: str | None = None
    duration_seconds: float | None = None
    detail: str = ""
    updated_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())


@dataclass
class CIFindingRecord:
    finding_id: str
    rule_id: str
    title: str
    root_cause: str
    disposition: DispositionType
    justification: str
    evidence_ref: str
    recorded_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())


def scan_python_source(source: str, file_path: str = "<memory>") -> list[StaticScanFinding]:
    """Scan Python source code for Bandit B310, unsafe execution, and global nosec suppressions."""
    findings: list[StaticScanFinding] = []

    try:
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type == tokenize.COMMENT and _GLOBAL_NOSEC_RE.search(tok.string):
                findings.append(
                    StaticScanFinding(
                        rule_id="POLICY-NOSEC",
                        severity="HIGH",
                        file_path=file_path,
                        line=tok.start[0],
                        message="Global '# nosec' suppression without narrow Bandit rule ID is prohibited.",
                    )
                )
    except tokenize.TokenError:
        pass

    try:
        tree = ast.parse(source, filename=file_path)
    except SyntaxError as exc:
        findings.append(
            StaticScanFinding(
                rule_id="SYNTAX-ERR",
                severity="HIGH",
                file_path=file_path,
                line=exc.lineno or 1,
                message=f"Syntax error prevented AST security scan: {exc.msg}",
            )
        )
        return findings

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func_name = _resolve_call_name(node.func)
            if func_name in {"urlopen", "urllib.request.urlopen", "request.urlopen"}:
                findings.append(
                    StaticScanFinding(
                        rule_id="B310",
                        severity="MEDIUM",
                        file_path=file_path,
                        line=node.lineno,
                        message="Audit url open for permitted schemes (use validated httpx client instead of urlopen).",
                    )
                )
            elif func_name in {"eval", "exec"}:
                findings.append(
                    StaticScanFinding(
                        rule_id="B307",
                        severity="HIGH",
                        file_path=file_path,
                        line=node.lineno,
                        message=f"Unsafe dynamic code execution via '{func_name}()' is prohibited.",
                    )
                )
            elif func_name.startswith("subprocess."):
                for kw in node.keywords:
                    if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                        findings.append(
                            StaticScanFinding(
                                rule_id="B602",
                                severity="HIGH",
                                file_path=file_path,
                                line=node.lineno,
                                message="subprocess call with shell=True is prohibited.",
                            )
                        )

    return findings


def _resolve_call_name(func: ast.expr) -> str:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        parent = _resolve_call_name(func.value)
        return f"{parent}.{func.attr}" if parent else func.attr
    return ""


def scan_directory_for_security_findings(root_dir: Path) -> list[StaticScanFinding]:
    """Scan all Python files under `root_dir` for security gate violations."""
    findings: list[StaticScanFinding] = []
    if not root_dir.exists():
        return findings
    for py_file in sorted(root_dir.rglob("*.py")):
        try:
            source = py_file.read_text(encoding="utf-8")
        except OSError:
            continue
        rel_path = py_file.relative_to(root_dir).as_posix()
        findings.extend(scan_python_source(source, file_path=rel_path))
    return findings


def verify_gemini_transport_config(
    *,
    model: str,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    api_key_in_header: bool = True,
    sample_payload: dict[str, Any] | None = None,
    ai_enabled: bool = True,
) -> dict[str, Any]:
    """Verify Gemini HTTP transport guardrails without making live external network calls."""
    if timeout_seconds <= 0 or timeout_seconds > 60.0:
        raise UnsafeTransportError("Timeout must be > 0 and <= 60 seconds.")
    if not api_key_in_header:
        raise UnsafeTransportError("API keys must be transmitted via request header, never in URL query params.")

    endpoint = build_gemini_endpoint(model)
    safe_endpoint = redact_secrets(endpoint)

    if not ai_enabled:
        fallback = deterministic_fallback(prompt="ci-transport-check", reason="ai_disabled")
        return {
            "valid": True,
            "endpoint": safe_endpoint,
            "timeout_seconds": timeout_seconds,
            "api_key_in_header": True,
            "advisory_only": fallback.advisory_only,
            "fallback_used": True,
            "output_preview": fallback.content,
        }

    if sample_payload is not None:
        extracted = validate_ai_response_payload(sample_payload)
        return {
            "valid": True,
            "endpoint": safe_endpoint,
            "timeout_seconds": timeout_seconds,
            "api_key_in_header": True,
            "advisory_only": True,
            "fallback_used": False,
            "output_preview": redact_secrets(extracted),
        }

    fallback = deterministic_fallback(prompt="ci-transport-check", reason="no_live_call_in_ci")
    return {
        "valid": True,
        "endpoint": safe_endpoint,
        "timeout_seconds": timeout_seconds,
        "api_key_in_header": True,
        "advisory_only": fallback.advisory_only,
        "fallback_used": True,
        "output_preview": fallback.content,
    }


class CIRecoveryGateService:
    """Tracks PR 1.28 (PR 01) CI recovery stages, findings, and live security scans."""

    def __init__(self, app_dir: Path | None = None) -> None:
        self._app_dir = app_dir or Path(__file__).resolve().parent
        self._stages: dict[str, CIStageRecord] = {}
        self._findings: list[CIFindingRecord] = []
        self.reset()

    def reset(self) -> None:
        self._stages = {
            stage_id: CIStageRecord(stage_id=stage_id, name=name, command=command)
            for stage_id, name, command in REQUIRED_CI_STAGES
        }
        self._findings = []

    def run_static_scan(self) -> list[StaticScanFinding]:
        return scan_directory_for_security_findings(self._app_dir)

    def record_stage(
        self,
        *,
        stage_id: str,
        status: StageStatus,
        commit_sha: str | None = None,
        workflow_url: str | None = None,
        duration_seconds: float | None = None,
        detail: str = "",
    ) -> CIStageRecord:
        if stage_id not in self._stages:
            raise KeyError(f"Unknown CI stage '{stage_id}'.")
        stage = self._stages[stage_id]
        stage.status = status
        stage.commit_sha = commit_sha
        stage.workflow_url = workflow_url
        stage.duration_seconds = duration_seconds
        stage.detail = redact_secrets(detail)
        stage.updated_at = datetime.now(UTC).isoformat()
        return stage

    def record_finding(
        self,
        *,
        finding_id: str,
        rule_id: str,
        title: str,
        root_cause: str,
        disposition: DispositionType,
        justification: str,
        evidence_ref: str,
    ) -> CIFindingRecord:
        if disposition in {"global_suppression", "lowered_gate"}:
            raise ValueError(
                f"Disposition '{disposition}' violates PR 01 policy: never globally suppress findings or lower gates."
            )
        if not justification.strip() or not evidence_ref.strip():
            raise ValueError("Justification and evidence_ref are required for every recorded finding.")
        record = CIFindingRecord(
            finding_id=finding_id.strip(),
            rule_id=rule_id.strip(),
            title=title.strip(),
            root_cause=root_cause.strip(),
            disposition=disposition,
            justification=justification.strip(),
            evidence_ref=evidence_ref.strip(),
        )
        self._findings.append(record)
        return record

    def get_status(self) -> dict[str, Any]:
        scan_findings = self.run_static_scan()
        stages = list(self._stages.values())

        has_scan_violation = len(scan_findings) > 0
        has_stage_fail = any(s.status == "fail" for s in stages)
        has_stage_warn_or_pending = any(s.status in {"warn", "pending"} for s in stages)

        if has_scan_violation or has_stage_fail:
            gate_status: GateStatus = "fail"
        elif has_stage_warn_or_pending:
            gate_status = "degraded"
        else:
            gate_status = "pass"

        return {
            "pr": "PR 1.28",
            "logical_pr": "PR 01",
            "title": "CI recovery and security gate",
            "gate_status": gate_status,
            "bandit_b310_clean": not any(f.rule_id == "B310" for f in scan_findings),
            "static_scan_finding_count": len(scan_findings),
            "static_scan_findings": [
                {
                    "rule_id": f.rule_id,
                    "severity": f.severity,
                    "file_path": f.file_path,
                    "line": f.line,
                    "message": f.message,
                }
                for f in scan_findings
            ],
            "stages": [
                {
                    "stage_id": s.stage_id,
                    "name": s.name,
                    "command": s.command,
                    "status": s.status,
                    "commit_sha": s.commit_sha,
                    "workflow_url": s.workflow_url,
                    "duration_seconds": s.duration_seconds,
                    "detail": s.detail,
                    "updated_at": s.updated_at,
                }
                for s in stages
            ],
            "recorded_findings": [
                {
                    "finding_id": r.finding_id,
                    "rule_id": r.rule_id,
                    "title": r.title,
                    "root_cause": r.root_cause,
                    "disposition": r.disposition,
                    "justification": r.justification,
                    "evidence_ref": r.evidence_ref,
                    "recorded_at": r.recorded_at,
                }
                for r in self._findings
            ],
            "checked_at": datetime.now(UTC).isoformat(),
        }


ci_recovery_gate_service = CIRecoveryGateService()
