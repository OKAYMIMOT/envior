"""Security testing runner with finding triage and release policy enforcement."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from workers.testing.security_gate import (
    SecurityFindingItem,
    SecurityGate,
    SecurityGateResult,
)

_TOOL_CATEGORY: dict[str, str] = {
    "gitleaks": "secret",
    "semgrep": "static_analysis",
    "trivy": "dependency",
    "nuclei": "dynamic",
}


@dataclass(frozen=True)
class SecurityPolicy:
    """Policy governing which security findings block release."""

    blocking_severities: tuple[str, ...] = ("CRITICAL", "HIGH")
    waived_finding_ids: frozenset[str] = field(default_factory=frozenset)
    mandatory_scanners: tuple[str, ...] = ()


@dataclass(frozen=True)
class TriagedFinding:
    """A security finding enriched with category and policy triage status."""

    id: str
    tool: str
    category: str
    severity: str
    title: str
    location: str
    triage_status: str  # blocking | non_blocking | waived


@dataclass
class SecurityTestReport:
    """Machine-readable security test report with triage and release decision."""

    build_revision: str
    passed: bool
    release_blocked: bool
    triaged_findings: list[TriagedFinding]
    summary_by_severity: dict[str, int]
    summary_by_category: dict[str, int]
    tools_executed: list[str]
    scanner_status: dict[str, str]
    missing_mandatory_scanners: list[str]
    failed_scanners: list[str]
    executed_at: str

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable dictionary representation."""
        return asdict(self)

    def to_json(self) -> str:
        """Return a machine-readable JSON string representation."""
        return json.dumps(self.to_dict(), indent=2)


def triage_finding(
    finding: SecurityFindingItem,
    policy: SecurityPolicy,
) -> TriagedFinding:
    """Classify a finding by category and determine its policy triage status."""
    category = _TOOL_CATEGORY.get(finding.tool, "other")
    if finding.id in policy.waived_finding_ids:
        status = "waived"
    elif finding.severity in policy.blocking_severities:
        status = "blocking"
    else:
        status = "non_blocking"

    return TriagedFinding(
        id=finding.id,
        tool=finding.tool,
        category=category,
        severity=finding.severity,
        title=finding.title,
        location=finding.location,
        triage_status=status,
    )


class SecurityTestRunner:
    """Runs dependency, secret, static, and dynamic checks and enforces release policy."""

    def __init__(self, gate: SecurityGate | None = None) -> None:
        self._gate = gate or SecurityGate()

    def run(
        self,
        repo_path: Path,
        build_revision: str,
        target_url: str | None = None,
        policy: SecurityPolicy | None = None,
    ) -> SecurityTestReport:
        """Execute security checks, triage findings, and evaluate release policy."""
        if not build_revision or not build_revision.strip():
            raise ValueError("build_revision must be a non-empty string")

        active_policy = policy or SecurityPolicy()
        gate_result: SecurityGateResult = self._gate.run(
            repo_path=repo_path,
            target_url=target_url,
            fail_on_severities=active_policy.blocking_severities,
            mandatory_scanners=active_policy.mandatory_scanners,
        )

        triaged = [triage_finding(f, active_policy) for f in gate_result.findings]

        by_severity: dict[str, int] = {}
        by_category: dict[str, int] = {}
        for item in triaged:
            by_severity[item.severity] = by_severity.get(item.severity, 0) + 1
            by_category[item.category] = by_category.get(item.category, 0) + 1

        has_blocking = any(item.triage_status == "blocking" for item in triaged)
        infra_failed = bool(
            gate_result.missing_mandatory_scanners or gate_result.failed_scanners
        )
        release_blocked = has_blocking or infra_failed

        return SecurityTestReport(
            build_revision=build_revision,
            passed=not release_blocked,
            release_blocked=release_blocked,
            triaged_findings=triaged,
            summary_by_severity=by_severity,
            summary_by_category=by_category,
            tools_executed=list(gate_result.tools_executed),
            scanner_status=dict(gate_result.scanner_status),
            missing_mandatory_scanners=list(gate_result.missing_mandatory_scanners),
            failed_scanners=list(gate_result.failed_scanners),
            executed_at=datetime.now(timezone.utc).isoformat(),
        )
