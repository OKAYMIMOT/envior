"""Unit tests for PR 14.4 security testing runner and triage policy."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from workers.testing.security_gate import SecurityFindingItem, SecurityGateResult
from workers.testing.security_testing import (
    SecurityPolicy,
    SecurityTestRunner,
    triage_finding,
)


class _FakeGate:
    def __init__(self, result: SecurityGateResult) -> None:
        self._result = result

    def run(
        self,
        repo_path: Path,
        target_url: str | None = None,
        fail_on_severities: tuple[str, ...] = ("CRITICAL", "HIGH"),
        mandatory_scanners: tuple[str, ...] | None = None,
    ) -> SecurityGateResult:
        return self._result


def test_triage_categorizes_and_blocks_critical_and_high() -> None:
    findings = (
        SecurityFindingItem("SEC-1", "gitleaks", "CRITICAL", "Hardcoded key", "a.py"),
        SecurityFindingItem("SAST-1", "semgrep", "HIGH", "SQL injection", "b.py"),
        SecurityFindingItem("CVE-1", "trivy", "MEDIUM", "Old lib", "requirements.txt"),
        SecurityFindingItem("DAST-1", "nuclei", "LOW", "Info header", "https://app"),
    )
    gate = _FakeGate(
        SecurityGateResult(
            passed=False,
            findings=findings,
            tools_executed=("gitleaks", "semgrep", "trivy", "nuclei"),
            scanner_status={
                "gitleaks": "executed",
                "semgrep": "executed",
                "trivy": "executed",
                "nuclei": "executed",
            },
        )
    )
    runner = SecurityTestRunner(gate=gate)  # type: ignore[arg-type]
    report = runner.run(Path("."), build_revision="rev-144", target_url="https://app")

    assert report.passed is False
    assert report.release_blocked is True
    assert report.build_revision == "rev-144"
    assert report.summary_by_severity == {"CRITICAL": 1, "HIGH": 1, "MEDIUM": 1, "LOW": 1}
    assert report.summary_by_category == {
        "secret": 1,
        "static_analysis": 1,
        "dependency": 1,
        "dynamic": 1,
    }
    statuses = {f.id: f.triage_status for f in report.triaged_findings}
    assert statuses == {
        "SEC-1": "blocking",
        "SAST-1": "blocking",
        "CVE-1": "non_blocking",
        "DAST-1": "non_blocking",
    }

    parsed = json.loads(report.to_json())
    assert parsed["build_revision"] == "rev-144"
    assert parsed["release_blocked"] is True


def test_medium_and_low_do_not_block_release() -> None:
    findings = (
        SecurityFindingItem("CVE-2", "trivy", "MEDIUM", "Minor CVE", "poetry.lock"),
        SecurityFindingItem("SAST-2", "semgrep", "LOW", "Style note", "c.py"),
    )
    gate = _FakeGate(SecurityGateResult(passed=True, findings=findings))
    runner = SecurityTestRunner(gate=gate)  # type: ignore[arg-type]
    report = runner.run(Path("."), build_revision="rev-145")

    assert report.passed is True
    assert report.release_blocked is False
    assert all(f.triage_status == "non_blocking" for f in report.triaged_findings)


def test_waived_finding_does_not_block_release() -> None:
    finding = SecurityFindingItem("CVE-999", "trivy", "HIGH", "Accepted risk", "lock")
    policy = SecurityPolicy(waived_finding_ids=frozenset({"CVE-999"}))
    triaged = triage_finding(finding, policy)
    assert triaged.triage_status == "waived"

    gate = _FakeGate(SecurityGateResult(passed=False, findings=(finding,)))
    runner = SecurityTestRunner(gate=gate)  # type: ignore[arg-type]
    report = runner.run(Path("."), build_revision="rev-146", policy=policy)

    assert report.passed is True
    assert report.release_blocked is False


def test_missing_mandatory_or_failed_scanner_blocks_release() -> None:
    gate = _FakeGate(
        SecurityGateResult(
            passed=False,
            findings=(),
            missing_mandatory_scanners=("gitleaks",),
            failed_scanners=("semgrep",),
        )
    )
    runner = SecurityTestRunner(gate=gate)  # type: ignore[arg-type]
    report = runner.run(Path("."), build_revision="rev-147")

    assert report.passed is False
    assert report.release_blocked is True
    assert report.missing_mandatory_scanners == ["gitleaks"]
    assert report.failed_scanners == ["semgrep"]


def test_empty_build_revision_raises() -> None:
    runner = SecurityTestRunner(gate=_FakeGate(SecurityGateResult(passed=True)))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="build_revision"):
        runner.run(Path("."), build_revision="  ")
