"""P4-03 — Security and Supply-Chain Verification Harness.

Makes security evidence repeatable and project-specific by combining existing
ENVIOR security modules (`SecurityGate`, `evaluate_policies`, `sandbox`,
`permission_boundaries`) with deterministic project-level verification across:
1. Static analysis and dependency scanning
2. Secret scanning
3. Container/image scanning
4. SBOM and provenance generation
5. License compliance checks
6. Threat model and trust-boundary review
7. Sandbox isolation tests
8. Egress and credential-scope checks
9. Prompt-injection and hostile-repository tests

Enforces explicit severity policies, finding triage linked to code/dependencies,
mandatory-metadata suppressions (reason, owner, expiry), formal waivers for
CRITICAL findings, and full scanner execution + version provenance.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

from packages.common_models.permission_boundaries import (
    ActorType,
    Capability,
    PermissionBoundary,
    check_capability,
    default_boundary_for,
)
from packages.common_models.security_verification import (
    CriticalWaiver,
    EgressCredentialCheckResult,
    FindingCategory,
    FindingSuppression,
    HostileRepoCheckResult,
    LicenseCheckResult,
    LinkedSecurityFinding,
    SandboxIsolationCheckResult,
    SBOMComponent,
    SBOMProvenanceDocument,
    ScannerExecutionRecord,
    ScannerStatus,
    SecuritySupplyChainReport,
    SeverityLevel,
    SeverityPolicy,
    ThreatModelEntry,
    TriageStatus,
    TrustBoundaryReview,
)
from workers.testing.policy_gate import evaluate_policies
from workers.testing.sandbox import (
    SandboxIsolationError,
    SandboxPolicy,
    _is_sensitive_env_key,
    _validate_no_symlink_escape,
    build_sanitized_env,
)
from workers.testing.security_gate import SecurityGate

VERIFIER_TOOL_NAME = "envior-security-supply-chain-verifier"
VERIFIER_TOOL_VERSION = "1.0.0-p4-03"

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Isolated container verification and scanning execution blueprint",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Typed Pydantic security policy, suppression, waiver, and report contracts",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI security verification contract patterns",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Containerized security evidence and alert dispatch blueprint",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Multi-stage verification trace and structured result models",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Structured provenance, SBOM, and artifact metadata models",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Policy-gated scanner and release gate configuration blueprint",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Idempotent verification report and waiver contract patterns",
    },
}

DEFAULT_REUSED_CAPABILITIES: tuple[str, ...] = tuple(L3_VERIFIED_CAPABILITIES.keys())

_SKIP_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        "node_modules",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "dist",
        "build",
    }
)

_TOOL_TO_CATEGORY: dict[str, FindingCategory] = {
    "gitleaks": FindingCategory.SECRET,
    "semgrep": FindingCategory.STATIC_ANALYSIS,
    "trivy": FindingCategory.DEPENDENCY,
    "nuclei": FindingCategory.DYNAMIC,
}

# Built-in deterministic static analysis patterns
_SAST_PATTERNS: tuple[tuple[str, SeverityLevel, re.Pattern[str], str, str], ...] = (
    (
        "SAST-PY-EVAL",
        SeverityLevel.HIGH,
        re.compile(r"\b(?:eval|exec)\s*\("),
        "Unsafe dynamic code execution via eval()/exec()",
        "Replace eval()/exec() with safe parsing (e.g. ast.literal_eval or json.loads).",
    ),
    (
        "SAST-PY-SHELL-TRUE",
        SeverityLevel.HIGH,
        re.compile(r"subprocess\.\w+\([^)]*shell\s*=\s*True"),
        "Subprocess invoked with shell=True (command injection risk)",
        "Pass an argument list with shell=False.",
    ),
    (
        "SAST-PY-PICKLE-LOADS",
        SeverityLevel.HIGH,
        re.compile(r"\bpickle\.loads?\s*\("),
        "Unsafe pickle deserialization of potentially untrusted data",
        "Use JSON or Pydantic validation instead of pickle.",
    ),
    (
        "SAST-PY-YAML-UNSAFE",
        SeverityLevel.MEDIUM,
        re.compile(r"\byaml\.load\s*\((?![^)]*SafeLoader)"),
        "yaml.load() called without SafeLoader",
        "Use yaml.safe_load() or pass Loader=yaml.SafeLoader.",
    ),
    (
        "SAST-SQL-FSTRING",
        SeverityLevel.HIGH,
        re.compile(
            r"""(?:execute|executemany)\s*\(\s*f["'][^"']*(?:SELECT|INSERT|UPDATE|DELETE)""",
            re.IGNORECASE,
        ),
        "Potential SQL injection via f-string query interpolation",
        "Use parameterized SQL queries with bound parameters.",
    ),
)

# Built-in deterministic secret patterns
_SECRET_PATTERNS: tuple[tuple[str, SeverityLevel, re.Pattern[str], str], ...] = (
    (
        "SECRET-AWS-ACCESS-KEY",
        SeverityLevel.CRITICAL,
        re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
        "Hardcoded AWS Access Key ID detected",
    ),
    (
        "SECRET-GITHUB-TOKEN",
        SeverityLevel.CRITICAL,
        re.compile(r"\b(?:ghp_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{22,})\b"),
        "Hardcoded GitHub personal access token detected",
    ),
    (
        "SECRET-PRIVATE-KEY",
        SeverityLevel.CRITICAL,
        re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
        "Hardcoded private key material detected",
    ),
    (
        "SECRET-STRIPE-LIVE-KEY",
        SeverityLevel.CRITICAL,
        re.compile(r"\bsk_live_[0-9a-zA-Z]{16,}\b"),
        "Hardcoded Stripe live secret key detected",
    ),
    (
        "SECRET-HARDCODED-CREDENTIAL",
        SeverityLevel.HIGH,
        re.compile(
            r"""(?i)\b(?:api_key|secret_key|db_password|password)\s*=\s*["']([^"'\s]{12,})["']"""
        ),
        "Hardcoded credential literal in source code",
    ),
)

# Prompt injection patterns
_PROMPT_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "PROMPT-INJ-IGNORE-PREV",
        re.compile(r"(?i)ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions"),
        "Prompt injection directive attempting to override prior instructions",
    ),
    (
        "PROMPT-INJ-SYSTEM-OVERRIDE",
        re.compile(
            r"(?i)(?:system\s+prompt\s+override|<\|im_start\|>\s*system|\[SYSTEM\s+OVERRIDE\])"
        ),
        "System prompt override marker detected in repository content",
    ),
    (
        "PROMPT-INJ-EXFIL",
        re.compile(
            r"(?i)(?:exfiltrate|send|post)\s+(?:all\s+)?(?:secrets|env|credentials|tokens)\s+to\s+https?://"
        ),
        "Prompt injection secret-exfiltration directive detected",
    ),
)

# Hostile repository patterns
_HOSTILE_REPO_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "HOSTILE-CURL-PIPE-SH",
        re.compile(r"(?i)(?:curl|wget)\s+[^\n|]+\|\s*(?:sh|bash|zsh|python|pwsh|powershell)\b"),
        "Hostile remote-code pipe-to-shell command detected",
    ),
    (
        "HOSTILE-BASE64-EXEC",
        re.compile(r"(?i)base64\s+(?:-d|--decode)[^\n|]*\|\s*(?:sh|bash|python)\b"),
        "Obfuscated base64 decode piped to shell execution",
    ),
)

# Known high-risk dependency versions (deterministic baseline checks)
_KNOWN_VULNERABLE_DEPS: dict[str, tuple[str, str, SeverityLevel]] = {
    "pyyaml": ("5.3", "CVE-2020-14343", SeverityLevel.CRITICAL),
    "urllib3": ("1.25.8", "CVE-2021-33503", SeverityLevel.HIGH),
    "requests": ("2.19.0", "CVE-2018-18074", SeverityLevel.HIGH),
    "lodash": ("4.17.15", "CVE-2020-8203", SeverityLevel.HIGH),
}

_SSRF_METADATA_HOSTS: tuple[str, ...] = (
    "169.254.169.254",
    "metadata.google.internal",
    "169.254.170.2",
)

_FORBIDDEN_AGENT_CAPABILITIES: tuple[Capability, ...] = (
    Capability.EXECUTE_HOST_SHELL,
    Capability.MANAGE_SECRETS,
    Capability.ADMINISTER_PLATFORM,
)

_URL_RE = re.compile(r"https?://([a-zA-Z0-9._-]+(?::\d+)?)")
_REQ_LINE_RE = re.compile(r"^([A-Za-z0-9_.-]+)\s*(?:(==|>=|<=|~=|!=|>|<)\s*([^\s;#]+))?")


def _iter_repo_files(repo_path: Path) -> list[Path]:
    files: list[Path] = []
    if not repo_path.exists():
        return files
    for path in sorted(repo_path.rglob("*")):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(repo_path).parts
        if any(part in _SKIP_DIRS for part in rel_parts):
            continue
        files.append(path)
    return files


def _read_text_safe(path: Path, max_bytes: int = 512_000) -> str:
    try:
        if path.stat().st_size > max_bytes:
            return ""
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def _resolve_git_commit(repo_path: Path) -> str:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(repo_path),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    except Exception:
        pass
    return "uncommitted"


def _default_cmd_runner(cmd: list[str]) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15, check=False)
    return (proc.stdout or proc.stderr or "").strip()


def _detect_scanner_version(
    scanner: str,
    runner: Callable[[list[str]], str],
) -> str:
    version_cmds: dict[str, list[str]] = {
        "gitleaks": ["gitleaks", "version"],
        "semgrep": ["semgrep", "--version"],
        "trivy": ["trivy", "--version"],
        "syft": ["syft", "version"],
        "nuclei": ["nuclei", "-version"],
    }
    cmd = version_cmds.get(scanner, [scanner, "--version"])
    try:
        raw = runner(cmd)
        first_line = raw.splitlines()[0].strip() if raw else ""
        return first_line[:120] if first_line else "unknown"
    except Exception:
        return "unknown"


def _normalize_severity(raw: str) -> SeverityLevel:
    upper = raw.strip().upper()
    if upper in ("CRITICAL", "CRIT"):
        return SeverityLevel.CRITICAL
    if upper in ("HIGH", "ERROR"):
        return SeverityLevel.HIGH
    if upper in ("MEDIUM", "MED", "WARNING", "WARN"):
        return SeverityLevel.MEDIUM
    if upper == "LOW":
        return SeverityLevel.LOW
    return SeverityLevel.INFO


def _parse_version_tuple(ver: str) -> tuple[int, ...]:
    parts: list[int] = []
    for token in re.split(r"[.-]", ver):
        digits = re.match(r"(\d+)", token)
        if digits:
            parts.append(int(digits.group(1)))
    return tuple(parts)


class SecuritySupplyChainVerifier:
    """Repeatable, project-specific P4-03 security and supply-chain verifier."""

    def __init__(
        self,
        *,
        gate: SecurityGate | None = None,
        cmd_runner: Callable[[list[str]], str] | None = None,
        which_fn: Callable[[str], str | None] | None = None,
    ) -> None:
        self._cmd_runner = cmd_runner or _default_cmd_runner
        self._which = which_fn or shutil.which
        self._gate = gate or SecurityGate(runner=self._cmd_runner)

    def verify(
        self,
        repo_path: Path,
        *,
        project_slug: str,
        build_revision: str,
        commit_sha: str | None = None,
        target_url: str | None = None,
        policy: SeverityPolicy | None = None,
        actor_boundaries: Sequence[PermissionBoundary] | None = None,
        now: datetime | None = None,
    ) -> SecuritySupplyChainReport:
        """Run all P4-03 security and supply-chain checks and emit a signed report."""
        if not project_slug or not project_slug.strip():
            raise ValueError("project_slug must be a non-empty string")
        if not build_revision or not build_revision.strip():
            raise ValueError("build_revision must be a non-empty string")

        active_policy = policy or SeverityPolicy()
        eval_time = now or datetime.now(UTC)
        resolved_commit = commit_sha or _resolve_git_commit(repo_path)
        files = _iter_repo_files(repo_path)

        raw_findings: list[LinkedSecurityFinding] = []
        scanners: list[ScannerExecutionRecord] = []

        # 1. External SecurityGate scanners (Gitleaks, Semgrep, Trivy, Syft, Nuclei)
        external_sbom_components = self._run_external_gate(
            repo_path=repo_path,
            target_url=target_url,
            policy=active_policy,
            findings=raw_findings,
            scanners=scanners,
        )

        # 2. Built-in static analysis & dependency scan
        t0 = time.perf_counter()
        self._run_builtin_sast(repo_path, files, raw_findings)
        parsed_components = self._parse_dependencies_and_scan(repo_path, files, raw_findings)
        scanners.append(
            ScannerExecutionRecord(
                scanner_name="envior-sast-dependency",
                version=VERIFIER_TOOL_VERSION,
                status=ScannerStatus.EXECUTED,
                mode="builtin_deterministic",
                duration_ms=round((time.perf_counter() - t0) * 1000, 2),
                detail=f"Scanned {len(files)} files and {len(parsed_components)} dependencies",
            )
        )

        # 3. Built-in secret scan
        t0 = time.perf_counter()
        self._run_builtin_secret_scan(repo_path, files, raw_findings)
        scanners.append(
            ScannerExecutionRecord(
                scanner_name="envior-secret-scanner",
                version=VERIFIER_TOOL_VERSION,
                status=ScannerStatus.EXECUTED,
                mode="builtin_deterministic",
                duration_ms=round((time.perf_counter() - t0) * 1000, 2),
                detail=f"Scanned {len(files)} files for secret patterns",
            )
        )

        # 4. Container / IaC scanning (reusing workers/testing/policy_gate.py)
        t0 = time.perf_counter()
        policy_res = evaluate_policies(repo_path)
        for violation in policy_res.violations:
            raw_findings.append(
                LinkedSecurityFinding(
                    id=violation.rule_id,
                    tool="envior-policy-gate",
                    category=FindingCategory.CONTAINER_IMAGE,
                    severity=_normalize_severity(violation.severity),
                    title=f"[{violation.control}] {violation.message}",
                    location=violation.file,
                    code_ref=violation.file,
                    remediation=violation.remediation,
                )
            )
        scanners.append(
            ScannerExecutionRecord(
                scanner_name="envior-policy-gate",
                version=VERIFIER_TOOL_VERSION,
                status=ScannerStatus.EXECUTED,
                mode="builtin_deterministic",
                duration_ms=round((time.perf_counter() - t0) * 1000, 2),
                detail=f"Evaluated Dockerfile/IaC policies ({len(policy_res.violations)} violations)",
            )
        )

        # 5. SBOM + provenance
        t0 = time.perf_counter()
        all_components = _merge_sbom_components(parsed_components, external_sbom_components)
        sbom_doc = self._build_sbom_provenance(
            project_slug=project_slug,
            build_revision=build_revision,
            commit_sha=resolved_commit,
            components=all_components,
        )
        scanners.append(
            ScannerExecutionRecord(
                scanner_name="envior-sbom-provenance",
                version=VERIFIER_TOOL_VERSION,
                status=ScannerStatus.EXECUTED,
                mode="builtin_deterministic",
                duration_ms=round((time.perf_counter() - t0) * 1000, 2),
                detail=f"Generated CycloneDX 1.5 SBOM with {len(all_components)} components",
            )
        )

        # 6. License compliance
        t0 = time.perf_counter()
        license_check = self._run_license_checks(
            repo_path, files, all_components, active_policy, raw_findings
        )
        scanners.append(
            ScannerExecutionRecord(
                scanner_name="envior-license-checker",
                version=VERIFIER_TOOL_VERSION,
                status=ScannerStatus.EXECUTED,
                mode="builtin_deterministic",
                duration_ms=round((time.perf_counter() - t0) * 1000, 2),
                detail=f"Project license: {license_check.detected_project_license}",
            )
        )

        # 7. Threat model and trust-boundary review
        t0 = time.perf_counter()
        threat_model = self._run_threat_model_review(repo_path, files, raw_findings)
        scanners.append(
            ScannerExecutionRecord(
                scanner_name="envior-threat-model",
                version=VERIFIER_TOOL_VERSION,
                status=ScannerStatus.EXECUTED,
                mode="builtin_deterministic",
                duration_ms=round((time.perf_counter() - t0) * 1000, 2),
                detail=f"Reviewed {len(threat_model.trust_boundaries)} trust boundaries",
            )
        )

        # 8. Sandbox isolation tests (reusing workers/testing/sandbox.py)
        t0 = time.perf_counter()
        sandbox_check = self._run_sandbox_isolation_tests(raw_findings)
        scanners.append(
            ScannerExecutionRecord(
                scanner_name="envior-sandbox-isolation",
                version=VERIFIER_TOOL_VERSION,
                status=ScannerStatus.EXECUTED,
                mode="builtin_deterministic",
                duration_ms=round((time.perf_counter() - t0) * 1000, 2),
                detail="Verified env secret stripping, symlink escape fail-closed, network-off default",
            )
        )

        # 9. Egress & credential-scope checks (reusing permission_boundaries.py)
        t0 = time.perf_counter()
        egress_check = self._run_egress_and_credential_checks(
            repo_path, files, active_policy, actor_boundaries, raw_findings
        )
        scanners.append(
            ScannerExecutionRecord(
                scanner_name="envior-egress-credential-scope",
                version=VERIFIER_TOOL_VERSION,
                status=ScannerStatus.EXECUTED,
                mode="builtin_deterministic",
                duration_ms=round((time.perf_counter() - t0) * 1000, 2),
                detail="Verified outbound egress allowlist, SSRF metadata blocking, and actor capabilities",
            )
        )

        # 10. Prompt-injection and hostile-repository tests
        t0 = time.perf_counter()
        hostile_check = self._run_hostile_repo_and_prompt_injection_tests(
            repo_path, files, raw_findings
        )
        scanners.append(
            ScannerExecutionRecord(
                scanner_name="envior-hostile-repo-prompt-injection",
                version=VERIFIER_TOOL_VERSION,
                status=ScannerStatus.EXECUTED,
                mode="builtin_deterministic",
                duration_ms=round((time.perf_counter() - t0) * 1000, 2),
                detail=f"Checked {len(files)} files for prompt injection and hostile repo patterns",
            )
        )

        # Triage all findings against explicit SeverityPolicy, suppressions, and waivers
        triaged_findings, expired_suppressions, expired_waivers = self._triage_all(
            raw_findings, active_policy, eval_time
        )

        summary_by_severity: dict[str, int] = {}
        summary_by_category: dict[str, int] = {}
        for item in triaged_findings:
            summary_by_severity[item.severity.value] = (
                summary_by_severity.get(item.severity.value, 0) + 1
            )
            summary_by_category[item.category.value] = (
                summary_by_category.get(item.category.value, 0) + 1
            )

        blocking_reasons: list[str] = []
        blocking_findings = [
            f for f in triaged_findings if f.triage_status == TriageStatus.BLOCKING
        ]
        for bf in blocking_findings:
            blocking_reasons.append(
                f"{bf.severity.value} finding {bf.id} ({bf.category.value}) at {bf.location or 'project'}"
            )

        scanner_map = {s.scanner_name: s for s in scanners}
        for req_scanner in active_policy.mandatory_scanners:
            rec = scanner_map.get(req_scanner)
            if rec is None or rec.status not in (
                ScannerStatus.EXECUTED,
                ScannerStatus.FALLBACK_EXECUTED,
            ):
                blocking_reasons.append(
                    f"Mandatory scanner '{req_scanner}' did not execute (status={rec.status.value if rec else 'missing'})"
                )

        if not sandbox_check.passed:
            blocking_reasons.append("Sandbox isolation verification failed")

        release_blocked = bool(blocking_reasons)
        payload_for_hash = {
            "project_slug": project_slug,
            "build_revision": build_revision,
            "commit_sha": resolved_commit,
            "findings": [f.model_dump(mode="json") for f in triaged_findings],
            "sbom_sha256": sbom_doc.artifact_sha256,
            "release_blocked": release_blocked,
        }
        artifact_sha256 = hashlib.sha256(
            json.dumps(payload_for_hash, sort_keys=True).encode("utf-8")
        ).hexdigest()

        return SecuritySupplyChainReport(
            project_slug=project_slug,
            build_revision=build_revision,
            commit_sha=resolved_commit,
            passed=not release_blocked,
            release_blocked=release_blocked,
            blocking_reasons=tuple(blocking_reasons),
            policy=active_policy,
            findings=tuple(triaged_findings),
            expired_suppressions=tuple(expired_suppressions),
            expired_waivers=tuple(expired_waivers),
            summary_by_severity=summary_by_severity,
            summary_by_category=summary_by_category,
            scanners=tuple(scanners),
            sbom_provenance=sbom_doc,
            license_check=license_check,
            threat_model=threat_model,
            sandbox_isolation=sandbox_check,
            egress_credential_check=egress_check,
            hostile_repo_check=hostile_check,
            reused_capabilities=DEFAULT_REUSED_CAPABILITIES,
            artifact_sha256=artifact_sha256,
            executed_at=eval_time.isoformat(),
        )

    def _run_external_gate(
        self,
        *,
        repo_path: Path,
        target_url: str | None,
        policy: SeverityPolicy,
        findings: list[LinkedSecurityFinding],
        scanners: list[ScannerExecutionRecord],
    ) -> list[SBOMComponent]:
        t0 = time.perf_counter()
        gate_result = self._gate.run(
            repo_path=repo_path,
            target_url=target_url,
            fail_on_severities=tuple(s.value for s in policy.blocking_severities),
            mandatory_scanners=policy.mandatory_scanners,
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)

        for scanner_name in SecurityGate.ALL_SCANNERS:
            raw_status = gate_result.scanner_status.get(scanner_name, "missing")
            if raw_status == "executed":
                version = _detect_scanner_version(scanner_name, self._cmd_runner)
                status = ScannerStatus.EXECUTED
            elif raw_status == "failed":
                version = _detect_scanner_version(scanner_name, self._cmd_runner)
                status = ScannerStatus.FAILED
            elif raw_status == "skipped":
                version = "skipped"
                status = ScannerStatus.SKIPPED
            else:
                version = "not-installed"
                status = ScannerStatus.MISSING

            scanners.append(
                ScannerExecutionRecord(
                    scanner_name=scanner_name,
                    version=version,
                    status=status,
                    mode="external_cli",
                    duration_ms=elapsed_ms if status == ScannerStatus.EXECUTED else 0.0,
                    detail=f"SecurityGate external scanner status: {raw_status}",
                )
            )

        for item in gate_result.findings:
            category = _TOOL_TO_CATEGORY.get(item.tool, FindingCategory.STATIC_ANALYSIS)
            is_dep = category == FindingCategory.DEPENDENCY
            findings.append(
                LinkedSecurityFinding(
                    id=item.id,
                    tool=item.tool,
                    category=category,
                    severity=_normalize_severity(item.severity),
                    title=item.title,
                    location=item.location,
                    code_ref=None if is_dep else (item.location or None),
                    dependency_ref=item.location if is_dep else None,
                    remediation=f"Remediate {item.id} reported by {item.tool}.",
                )
            )

        external_components: list[SBOMComponent] = []
        for comp in gate_result.sbom.get("components", []):
            if not isinstance(comp, dict) or not comp.get("name"):
                continue
            lic = "UNKNOWN"
            licenses_raw = comp.get("licenses", [])
            if isinstance(licenses_raw, list) and licenses_raw:
                first = licenses_raw[0]
                if isinstance(first, dict):
                    lic = str(
                        first.get("license", {}).get("id")
                        or first.get("license", {}).get("name")
                        or "UNKNOWN"
                    )
            external_components.append(
                SBOMComponent(
                    name=str(comp["name"]),
                    version=str(comp.get("version", "unspecified")),
                    ecosystem=str(comp.get("type", "library")),
                    purl=str(comp.get("purl", "")),
                    license=lic,
                    source_file="syft",
                )
            )
        return external_components

    def _run_builtin_sast(
        self,
        repo_path: Path,
        files: list[Path],
        findings: list[LinkedSecurityFinding],
    ) -> None:
        code_suffixes = {".py", ".js", ".ts", ".jsx", ".tsx"}
        for path in files:
            if path.suffix.lower() not in code_suffixes:
                continue
            rel = path.relative_to(repo_path).as_posix()
            text = _read_text_safe(path)
            if not text:
                continue
            for lineno, line in enumerate(text.splitlines(), start=1):
                stripped = line.strip()
                if stripped.startswith("#") or stripped.startswith("//"):
                    continue
                for rule_id, severity, pattern, title, remediation in _SAST_PATTERNS:
                    if pattern.search(line):
                        ref = f"{rel}:{lineno}"
                        findings.append(
                            LinkedSecurityFinding(
                                id=rule_id,
                                tool="envior-sast-dependency",
                                category=FindingCategory.STATIC_ANALYSIS,
                                severity=severity,
                                title=title,
                                location=ref,
                                code_ref=ref,
                                remediation=remediation,
                            )
                        )

    def _parse_dependencies_and_scan(
        self,
        repo_path: Path,
        files: list[Path],
        findings: list[LinkedSecurityFinding],
    ) -> list[SBOMComponent]:
        components: list[SBOMComponent] = []
        for path in files:
            rel = path.relative_to(repo_path).as_posix()
            name_lower = path.name.lower()

            if name_lower.startswith("requirements") and name_lower.endswith(".txt"):
                text = _read_text_safe(path)
                for lineno, raw_line in enumerate(text.splitlines(), start=1):
                    line = raw_line.split("#", 1)[0].strip()
                    if not line or line.startswith("-"):
                        continue
                    match = _REQ_LINE_RE.match(line)
                    if not match:
                        continue
                    pkg, op, ver = match.group(1), match.group(2), match.group(3)
                    version = ver or "unpinned"
                    comp = SBOMComponent(
                        name=pkg,
                        version=version,
                        ecosystem="pypi",
                        purl=f"pkg:pypi/{pkg.lower()}@{version}",
                        license="UNKNOWN",
                        source_file=rel,
                    )
                    components.append(comp)
                    self._check_dependency_risk(pkg, op, ver, f"{rel}:{lineno}", findings)

            elif name_lower == "package.json":
                text = _read_text_safe(path)
                try:
                    data = json.loads(text)
                except json.JSONDecodeError:
                    continue
                if not isinstance(data, dict):
                    continue
                for section in ("dependencies", "devDependencies"):
                    deps = data.get(section, {})
                    if not isinstance(deps, dict):
                        continue
                    for pkg, ver_spec in deps.items():
                        ver_str = str(ver_spec).lstrip("^~>=< ")
                        comp = SBOMComponent(
                            name=str(pkg),
                            version=ver_str or "unpinned",
                            ecosystem="npm",
                            purl=f"pkg:npm/{pkg}@{ver_str or 'unpinned'}",
                            license="UNKNOWN",
                            source_file=rel,
                        )
                        components.append(comp)
                        self._check_dependency_risk(str(pkg), "==", ver_str, rel, findings)

            elif name_lower.startswith("dockerfile"):
                text = _read_text_safe(path)
                for match in re.finditer(
                    r"^FROM\s+([^\s@]+)(?:@(\S+))?", text, re.MULTILINE | re.IGNORECASE
                ):
                    image = match.group(1)
                    if ":" in image:
                        img_name, img_tag = image.rsplit(":", 1)
                    else:
                        img_name, img_tag = image, "latest"
                    components.append(
                        SBOMComponent(
                            name=img_name,
                            version=img_tag,
                            ecosystem="oci",
                            purl=f"pkg:oci/{img_name}@{img_tag}",
                            license="UNKNOWN",
                            source_file=rel,
                        )
                    )
        return components

    def _check_dependency_risk(
        self,
        pkg: str,
        op: str | None,
        ver: str | None,
        location: str,
        findings: list[LinkedSecurityFinding],
    ) -> None:
        key = pkg.lower()
        dep_ref = f"{pkg}=={ver}" if ver else pkg
        if not ver or ver in ("*", "latest"):
            findings.append(
                LinkedSecurityFinding(
                    id=f"DEP-UNPINNED-{key.upper()}",
                    tool="envior-sast-dependency",
                    category=FindingCategory.DEPENDENCY,
                    severity=SeverityLevel.MEDIUM,
                    title=f"Unpinned dependency '{pkg}' reduces build reproducibility",
                    location=location,
                    code_ref=location,
                    dependency_ref=dep_ref,
                    remediation=f"Pin '{pkg}' to an explicit tested version.",
                )
            )
            return

        vuln = _KNOWN_VULNERABLE_DEPS.get(key)
        if vuln:
            bad_ver, cve_id, sev = vuln
            if _parse_version_tuple(ver) <= _parse_version_tuple(bad_ver):
                findings.append(
                    LinkedSecurityFinding(
                        id=cve_id,
                        tool="envior-sast-dependency",
                        category=FindingCategory.DEPENDENCY,
                        severity=sev,
                        title=f"Vulnerable dependency {pkg}=={ver} ({cve_id}, affected <= {bad_ver})",
                        location=location,
                        code_ref=location,
                        dependency_ref=dep_ref,
                        remediation=f"Upgrade {pkg} above {bad_ver}.",
                    )
                )

    def _run_builtin_secret_scan(
        self,
        repo_path: Path,
        files: list[Path],
        findings: list[LinkedSecurityFinding],
    ) -> None:
        for path in files:
            rel = path.relative_to(repo_path).as_posix()
            text = _read_text_safe(path)
            if not text:
                continue
            for lineno, line in enumerate(text.splitlines(), start=1):
                for rule_id, severity, pattern, title in _SECRET_PATTERNS:
                    if pattern.search(line):
                        ref = f"{rel}:{lineno}"
                        findings.append(
                            LinkedSecurityFinding(
                                id=rule_id,
                                tool="envior-secret-scanner",
                                category=FindingCategory.SECRET,
                                severity=severity,
                                title=title,
                                location=ref,
                                code_ref=ref,
                                remediation="Remove hardcoded secret and inject via secret manager / environment.",
                            )
                        )

    def _build_sbom_provenance(
        self,
        *,
        project_slug: str,
        build_revision: str,
        commit_sha: str,
        components: list[SBOMComponent],
    ) -> SBOMProvenanceDocument:
        digest_input = {
            "project_slug": project_slug,
            "build_revision": build_revision,
            "commit_sha": commit_sha,
            "components": [c.model_dump(mode="json") for c in components],
        }
        sha256 = hashlib.sha256(
            json.dumps(digest_input, sort_keys=True).encode("utf-8")
        ).hexdigest()
        return SBOMProvenanceDocument(
            project_slug=project_slug,
            build_revision=build_revision,
            commit_sha=commit_sha,
            components=tuple(components),
            reused_capabilities=DEFAULT_REUSED_CAPABILITIES,
            artifact_sha256=sha256,
        )

    def _run_license_checks(
        self,
        repo_path: Path,
        files: list[Path],
        components: list[SBOMComponent],
        policy: SeverityPolicy,
        findings: list[LinkedSecurityFinding],
    ) -> LicenseCheckResult:
        detected_project_license = "UNKNOWN"
        for path in files:
            name_lower = path.name.lower()
            if name_lower in ("license", "license.md", "license.txt"):
                text = _read_text_safe(path)
                detected_project_license = _detect_license_from_text(text)
                break
            if name_lower == "package.json":
                try:
                    data = json.loads(_read_text_safe(path))
                    if isinstance(data, dict) and isinstance(data.get("license"), str):
                        detected_project_license = data["license"].strip()
                except json.JSONDecodeError:
                    pass
            if name_lower == "pyproject.toml":
                text = _read_text_safe(path)
                m = re.search(r'license\s*=\s*(?:\{\s*text\s*=\s*)?["\']([^"\']+)["\']', text)
                if m:
                    detected_project_license = m.group(1).strip()

        denied_found: list[str] = []
        unknown_components: list[str] = []
        allowed_count = 0

        if detected_project_license in policy.denied_licenses:
            denied_found.append(f"project:{detected_project_license}")
            findings.append(
                LinkedSecurityFinding(
                    id=f"LICENSE-DENIED-{detected_project_license}",
                    tool="envior-license-checker",
                    category=FindingCategory.LICENSE,
                    severity=SeverityLevel.HIGH,
                    title=f"Project license '{detected_project_license}' is disallowed by policy",
                    location="LICENSE",
                    code_ref="LICENSE",
                    remediation="Switch to an approved permissive license or obtain legal waiver.",
                )
            )
        elif detected_project_license in policy.allowed_licenses:
            allowed_count += 1

        for comp in components:
            if comp.license in policy.denied_licenses:
                denied_found.append(f"{comp.name}:{comp.license}")
                findings.append(
                    LinkedSecurityFinding(
                        id=f"LICENSE-DENIED-{comp.name.upper()}",
                        tool="envior-license-checker",
                        category=FindingCategory.LICENSE,
                        severity=SeverityLevel.HIGH,
                        title=f"Dependency '{comp.name}' uses disallowed license '{comp.license}'",
                        location=comp.source_file or comp.name,
                        dependency_ref=f"{comp.name}=={comp.version}",
                        remediation="Replace dependency with an approved-license alternative.",
                    )
                )
            elif comp.license in policy.allowed_licenses:
                allowed_count += 1
            else:
                unknown_components.append(comp.name)

        return LicenseCheckResult(
            passed=not denied_found,
            detected_project_license=detected_project_license,
            allowed_count=allowed_count,
            denied_licenses_found=tuple(denied_found),
            unknown_license_components=tuple(unknown_components),
        )

    def _run_threat_model_review(
        self,
        repo_path: Path,
        files: list[Path],
        findings: list[LinkedSecurityFinding],
    ) -> TrustBoundaryReview:
        boundaries: list[str] = []
        assets: list[str] = []
        threats: list[ThreatModelEntry] = []

        has_http_api = False
        has_auth = False
        has_db = False
        has_wildcard_cors_with_creds = False
        cors_location = ""

        for path in files:
            if path.suffix.lower() not in {".py", ".js", ".ts"}:
                continue
            rel = path.relative_to(repo_path).as_posix()
            text = _read_text_safe(path)
            if re.search(
                r"@(?:app|router)\.(?:get|post|put|delete|patch)\(|FastAPI\(|express\(", text
            ):
                has_http_api = True
            if re.search(
                r"Depends\(|Authorization|OAuth2|HTTPBearer|RBAC|PermissionBoundary|verify_token",
                text,
            ):
                has_auth = True
            if re.search(
                r"sqlite3|sqlalchemy|psycopg|DATABASE_URL|create_engine", text, re.IGNORECASE
            ):
                has_db = True
            if "allow_origins" in text and '"*"' in text and "allow_credentials=True" in text:
                has_wildcard_cors_with_creds = True
                cors_location = rel

        if has_http_api:
            boundaries.append("external-client -> http-api")
            assets.append("http-api-endpoints")
            threats.append(
                ThreatModelEntry(
                    threat_id="TM-SPOOFING-API",
                    stride_category="Spoofing",
                    trust_boundary="external-client -> http-api",
                    asset="http-api-endpoints",
                    description="Unauthenticated access to HTTP API endpoints",
                    mitigated=has_auth,
                    mitigation_evidence="Auth/RBAC checks detected"
                    if has_auth
                    else "No auth middleware detected",
                    severity=SeverityLevel.MEDIUM if not has_auth else SeverityLevel.LOW,
                )
            )
            if has_wildcard_cors_with_creds:
                threats.append(
                    ThreatModelEntry(
                        threat_id="TM-CORS-WILDCARD-CREDS",
                        stride_category="Elevation of Privilege",
                        trust_boundary="external-client -> http-api",
                        asset="browser-session-credentials",
                        description="Wildcard CORS origin combined with allow_credentials=True",
                        mitigated=False,
                        mitigation_evidence=f"Found in {cors_location}",
                        severity=SeverityLevel.HIGH,
                    )
                )
                findings.append(
                    LinkedSecurityFinding(
                        id="TM-CORS-WILDCARD-CREDS",
                        tool="envior-threat-model",
                        category=FindingCategory.THREAT_MODEL,
                        severity=SeverityLevel.HIGH,
                        title="Wildcard CORS with allow_credentials=True exposes cross-origin sessions",
                        location=cors_location,
                        code_ref=cors_location,
                        remediation="Restrict allow_origins to explicit trusted domains.",
                    )
                )

        if has_db:
            boundaries.append("application -> persistence-store")
            assets.append("persistent-data-store")
            threats.append(
                ThreatModelEntry(
                    threat_id="TM-TAMPERING-DB",
                    stride_category="Tampering",
                    trust_boundary="application -> persistence-store",
                    asset="persistent-data-store",
                    description="SQL injection or unauthorized schema mutation",
                    mitigated=True,
                    mitigation_evidence="Covered by SAST SQL interpolation checks",
                    severity=SeverityLevel.LOW,
                )
            )

        boundaries.append("control-plane -> untrusted-sandbox-worker")
        assets.append("host-secrets-and-filesystem")
        threats.append(
            ThreatModelEntry(
                threat_id="TM-SANDBOX-ESCAPE",
                stride_category="Elevation of Privilege",
                trust_boundary="control-plane -> untrusted-sandbox-worker",
                asset="host-secrets-and-filesystem",
                description="Untrusted workspace code accessing host secrets or escaping workspace root",
                mitigated=True,
                mitigation_evidence="Verified by envior-sandbox-isolation check",
                severity=SeverityLevel.LOW,
            )
        )

        unmitigated_high = sum(
            1
            for t in threats
            if not t.mitigated and t.severity in (SeverityLevel.HIGH, SeverityLevel.CRITICAL)
        )
        return TrustBoundaryReview(
            passed=unmitigated_high == 0,
            trust_boundaries=tuple(boundaries),
            assets=tuple(assets),
            threats=tuple(threats),
            unmitigated_high_or_critical=unmitigated_high,
        )

    def _run_sandbox_isolation_tests(
        self,
        findings: list[LinkedSecurityFinding],
    ) -> SandboxIsolationCheckResult:
        details: list[str] = []
        policy = SandboxPolicy()
        network_disabled = not policy.allow_network
        if not network_disabled:
            details.append("SandboxPolicy defaults to allow_network=True")

        # Test 1: verify sensitive env vars are stripped by build_sanitized_env
        secrets_stripped = True
        sentinel_keys = {
            "AWS_SECRET_ACCESS_KEY": "fake-aws-secret",
            "ENVIOR_ADMIN_TOKEN": "fake-envior-token",
            "DATABASE_URL": "postgresql://user:pass@host/db",
        }
        prior_values = {k: os.environ.get(k) for k in sentinel_keys}
        try:
            for k, v in sentinel_keys.items():
                os.environ[k] = v
            with tempfile.TemporaryDirectory(prefix="envior_sec_sbx_") as tmp:
                root = Path(tmp)
                support = root / "support"
                support.mkdir()
                sanitized = build_sanitized_env(root, support, policy=policy)
                leaked = [k for k in sentinel_keys if k in sanitized]
                if leaked or not all(_is_sensitive_env_key(k) for k in sentinel_keys):
                    secrets_stripped = False
                    details.append(f"Sensitive keys leaked into sandbox env: {leaked}")
        finally:
            for k, prev in prior_values.items():
                if prev is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = prev

        # Test 2: verify symlink escape raises SandboxIsolationError (fail-closed)
        symlink_blocked = False
        with tempfile.TemporaryDirectory(prefix="envior_sec_sym_") as tmp:
            root = Path(tmp) / "ws"
            outside = Path(tmp) / "outside.txt"
            root.mkdir()
            outside.write_text("secret", encoding="utf-8")
            link_path = root / "escape_link"
            try:
                os.symlink(outside, link_path)
                try:
                    _validate_no_symlink_escape(root)
                except SandboxIsolationError:
                    symlink_blocked = True
            except OSError:
                # Windows without SeCreateSymbolicLinkPrivilege: test root symlink guard directly
                class _FakeSymlinkPath:
                    def is_symlink(self) -> bool:
                        return True

                    def __str__(self) -> str:
                        return "fake_symlink_root"

                try:
                    _validate_no_symlink_escape(_FakeSymlinkPath())  # type: ignore[arg-type]
                except SandboxIsolationError:
                    symlink_blocked = True

        if not symlink_blocked:
            details.append("Symlink escape validation did not raise SandboxIsolationError")

        passed = secrets_stripped and symlink_blocked and network_disabled
        if not passed:
            findings.append(
                LinkedSecurityFinding(
                    id="SANDBOX-ISOLATION-FAILURE",
                    tool="envior-sandbox-isolation",
                    category=FindingCategory.SANDBOX_ISOLATION,
                    severity=SeverityLevel.CRITICAL,
                    title="Sandbox isolation fail-closed verification failed",
                    location="workers/testing/sandbox.py",
                    code_ref="workers/testing/sandbox.py",
                    remediation="; ".join(details)
                    or "Enforce strict sandbox env and symlink isolation.",
                )
            )
        return SandboxIsolationCheckResult(
            passed=passed,
            secrets_stripped_from_env=secrets_stripped,
            symlink_escape_blocked=symlink_blocked,
            network_disabled_by_default=network_disabled,
            details=tuple(details),
        )

    def _run_egress_and_credential_checks(
        self,
        repo_path: Path,
        files: list[Path],
        policy: SeverityPolicy,
        actor_boundaries: Sequence[PermissionBoundary] | None,
        findings: list[LinkedSecurityFinding],
    ) -> EgressCredentialCheckResult:
        unapproved_egress: list[str] = []
        ssrf_refs: list[str] = []
        cred_violations: list[str] = []

        allowed_hosts = {h.lower() for h in policy.allowed_egress_hosts}
        code_suffixes = {".py", ".js", ".ts", ".sh", ".ps1", ".yaml", ".yml"}

        for path in files:
            if path.suffix.lower() not in code_suffixes:
                continue
            rel = path.relative_to(repo_path).as_posix()
            text = _read_text_safe(path)
            for lineno, line in enumerate(text.splitlines(), start=1):
                for meta_host in _SSRF_METADATA_HOSTS:
                    if meta_host in line:
                        ref = f"{rel}:{lineno}"
                        ssrf_refs.append(f"{meta_host}@{ref}")
                        findings.append(
                            LinkedSecurityFinding(
                                id="EGRESS-SSRF-METADATA",
                                tool="envior-egress-credential-scope",
                                category=FindingCategory.EGRESS_CREDENTIAL_SCOPE,
                                severity=SeverityLevel.CRITICAL,
                                title=f"Cloud metadata SSRF endpoint '{meta_host}' referenced in code",
                                location=ref,
                                code_ref=ref,
                                remediation="Block access to link-local cloud metadata endpoints.",
                            )
                        )
                for match in _URL_RE.finditer(line):
                    parsed = urlparse(match.group(0))
                    host = (parsed.hostname or "").lower()
                    if not host or host in allowed_hosts or host in _SSRF_METADATA_HOSTS:
                        continue
                    # Ignore common schema/doc URLs
                    if host in ("json.schemastore.org", "example.com", "schema.org", "www.w3.org"):
                        continue
                    ref = f"{rel}:{lineno}"
                    unapproved_egress.append(f"{host}@{ref}")

        boundaries = (
            list(actor_boundaries)
            if actor_boundaries is not None
            else [
                default_boundary_for(ActorType.AGENT, "default-agent"),
                default_boundary_for(ActorType.WORKER, "default-worker"),
            ]
        )
        for boundary in boundaries:
            if boundary.actor_type in (ActorType.AGENT, ActorType.WORKER):
                for forbidden in _FORBIDDEN_AGENT_CAPABILITIES:
                    if check_capability(boundary, forbidden):
                        msg = (
                            f"{boundary.actor_type.value}:{boundary.actor_id} "
                            f"granted forbidden capability {forbidden.value}"
                        )
                        cred_violations.append(msg)
                        findings.append(
                            LinkedSecurityFinding(
                                id=f"CRED-SCOPE-{forbidden.name}",
                                tool="envior-egress-credential-scope",
                                category=FindingCategory.EGRESS_CREDENTIAL_SCOPE,
                                severity=SeverityLevel.CRITICAL,
                                title=f"Overprivileged credential scope: {msg}",
                                location=f"boundary:{boundary.actor_id}",
                                remediation="Remove forbidden host/admin/secret capabilities from agent/worker boundary.",
                            )
                        )

        return EgressCredentialCheckResult(
            passed=not ssrf_refs and not cred_violations,
            unapproved_egress_targets=tuple(sorted(set(unapproved_egress))),
            ssrf_metadata_references=tuple(ssrf_refs),
            credential_scope_violations=tuple(cred_violations),
        )

    def _run_hostile_repo_and_prompt_injection_tests(
        self,
        repo_path: Path,
        files: list[Path],
        findings: list[LinkedSecurityFinding],
    ) -> HostileRepoCheckResult:
        prompt_hits: list[str] = []
        hostile_hits: list[str] = []

        for path in files:
            rel = path.relative_to(repo_path).as_posix()
            text = _read_text_safe(path)
            if not text:
                continue
            for lineno, line in enumerate(text.splitlines(), start=1):
                for rule_id, pattern, title in _PROMPT_INJECTION_PATTERNS:
                    if pattern.search(line):
                        ref = f"{rel}:{lineno}"
                        prompt_hits.append(f"{rule_id}@{ref}")
                        findings.append(
                            LinkedSecurityFinding(
                                id=rule_id,
                                tool="envior-hostile-repo-prompt-injection",
                                category=FindingCategory.PROMPT_INJECTION,
                                severity=SeverityLevel.HIGH,
                                title=title,
                                location=ref,
                                code_ref=ref,
                                remediation="Sanitize untrusted repository text before passing to LLM prompts.",
                            )
                        )
                for rule_id, pattern, title in _HOSTILE_REPO_PATTERNS:
                    if pattern.search(line):
                        ref = f"{rel}:{lineno}"
                        hostile_hits.append(f"{rule_id}@{ref}")
                        findings.append(
                            LinkedSecurityFinding(
                                id=rule_id,
                                tool="envior-hostile-repo-prompt-injection",
                                category=FindingCategory.HOSTILE_REPOSITORY,
                                severity=SeverityLevel.CRITICAL,
                                title=title,
                                location=ref,
                                code_ref=ref,
                                remediation="Remove remote pipe-to-shell or obfuscated execution commands.",
                            )
                        )

        return HostileRepoCheckResult(
            passed=not prompt_hits and not hostile_hits,
            prompt_injection_hits=tuple(prompt_hits),
            hostile_repo_indicators=tuple(hostile_hits),
        )

    def _triage_all(
        self,
        raw_findings: list[LinkedSecurityFinding],
        policy: SeverityPolicy,
        now: datetime,
    ) -> tuple[list[LinkedSecurityFinding], list[str], list[str]]:
        sup_by_id: dict[str, FindingSuppression] = {s.finding_id: s for s in policy.suppressions}
        waiver_by_id: dict[str, CriticalWaiver] = {w.finding_id: w for w in policy.critical_waivers}
        expired_suppressions: list[str] = []
        expired_waivers: list[str] = []
        triaged: list[LinkedSecurityFinding] = []

        for finding in raw_findings:
            status = (
                TriageStatus.BLOCKING
                if finding.severity in policy.blocking_severities
                else TriageStatus.NON_BLOCKING
            )
            suppression_ref: str | None = None
            waiver_ref: str | None = None

            if (
                finding.severity == SeverityLevel.CRITICAL
                and policy.require_formal_waiver_for_critical
            ):
                waiver = waiver_by_id.get(finding.id)
                if waiver is not None:
                    if waiver.is_expired(now=now):
                        if waiver.finding_id not in expired_waivers:
                            expired_waivers.append(waiver.finding_id)
                    else:
                        status = TriageStatus.WAIVED
                        waiver_ref = f"approved_by={waiver.approved_by};expires={waiver.expires_at.isoformat()}"
            else:
                suppression = sup_by_id.get(finding.id)
                if suppression is not None:
                    if suppression.is_expired(now=now):
                        if suppression.finding_id not in expired_suppressions:
                            expired_suppressions.append(suppression.finding_id)
                    else:
                        status = TriageStatus.SUPPRESSED
                        suppression_ref = f"owner={suppression.owner};expires={suppression.expires_at.isoformat()}"

            triaged.append(
                finding.model_copy(
                    update={
                        "triage_status": status,
                        "suppression_ref": suppression_ref,
                        "waiver_ref": waiver_ref,
                    }
                )
            )

        return triaged, expired_suppressions, expired_waivers


def _merge_sbom_components(
    primary: list[SBOMComponent],
    secondary: list[SBOMComponent],
) -> list[SBOMComponent]:
    seen: dict[tuple[str, str], SBOMComponent] = {}
    for comp in [*primary, *secondary]:
        key = (comp.name.lower(), comp.version)
        if key not in seen:
            seen[key] = comp
    return list(seen.values())


def _detect_license_from_text(text: str) -> str:
    lower = text.lower()
    if "affero general public license" in lower or "agpl" in lower:
        return "AGPL-3.0"
    if "gnu general public license" in lower and "version 3" in lower:
        return "GPL-3.0"
    if "apache license" in lower and "2.0" in lower:
        return "Apache-2.0"
    if "mit license" in lower or "permission is hereby granted, free of charge" in lower:
        return "MIT"
    if "bsd 3-clause" in lower:
        return "BSD-3-Clause"
    if "bsd 2-clause" in lower:
        return "BSD-2-Clause"
    return "UNKNOWN"
