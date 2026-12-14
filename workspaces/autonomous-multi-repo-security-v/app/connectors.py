"""Live connector framework and deterministic offline fixtures for CI/CD security signal ingestion.

Implements PR 2.1 for autonomous-multi-repo-security-v:
- Pluggable connector base class and registry for multi-repo CI/CD security & compliance sources.
- Built-in normalizers for GitHub Security (Dependabot/CodeQL), Trivy, Semgrep, CI/CD Compliance,
  and generic webhook/API payloads.
- Deterministic synthetic fallback fixtures for offline testing and reproducible verification.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import UTC, datetime
from typing import Any

from app.models import SeverityLevel, Signal
from app.store import TenantStore

_SEVERITY_MAP: dict[str, SeverityLevel] = {
    "critical": SeverityLevel.CRITICAL,
    "crit": SeverityLevel.CRITICAL,
    "sev1": SeverityLevel.CRITICAL,
    "high": SeverityLevel.HIGH,
    "error": SeverityLevel.HIGH,
    "sev2": SeverityLevel.HIGH,
    "medium": SeverityLevel.MEDIUM,
    "moderate": SeverityLevel.MEDIUM,
    "warning": SeverityLevel.MEDIUM,
    "warn": SeverityLevel.MEDIUM,
    "sev3": SeverityLevel.MEDIUM,
    "low": SeverityLevel.LOW,
    "sev4": SeverityLevel.LOW,
    "info": SeverityLevel.INFO,
    "informational": SeverityLevel.INFO,
    "note": SeverityLevel.INFO,
}


def normalize_severity(raw_severity: Any) -> SeverityLevel:
    """Map external tool severity labels to canonical SeverityLevel."""
    if isinstance(raw_severity, SeverityLevel):
        return raw_severity
    key = str(raw_severity or "medium").strip().lower()
    return _SEVERITY_MAP.get(key, SeverityLevel.MEDIUM)


def _parse_timestamp(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    if isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
            return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
        except ValueError:
            pass
    return datetime.now(UTC)


class SignalConnector(ABC):
    """Base interface for external CI/CD security & compliance signal connectors."""

    source_name: str = "generic"

    @abstractmethod
    def normalize(self, raw: dict[str, Any], tenant_id: str) -> Signal:
        """Normalize an external record into a canonical Signal model."""

    @abstractmethod
    def synthetic_fixtures(self, tenant_id: str) -> list[dict[str, Any]]:
        """Return deterministic offline fixtures for testing and fallback ingestion."""


class GitHubSecurityConnector(SignalConnector):
    """Normalizes GitHub Dependabot, CodeQL, and secret-scanning alerts."""

    source_name = "github_security"

    def normalize(self, raw: dict[str, Any], tenant_id: str) -> Signal:
        repo = str(raw.get("repository") or raw.get("repo") or "org/unknown-repo")
        pipeline_id = str(raw.get("workflow_run_id") or raw.get("pipeline_id") or "gh-actions-0")
        advisory = raw.get("security_advisory") or {}
        severity = normalize_severity(raw.get("severity") or advisory.get("severity") or "high")
        title = str(
            raw.get("title")
            or advisory.get("summary")
            or raw.get("rule_description")
            or "GitHub security alert"
        )
        description = str(
            raw.get("description")
            or advisory.get("description")
            or f"Alert in {repo} ({raw.get('cve_id', 'no-cve')})"
        )
        signal_id = raw.get("id")
        kwargs: dict[str, Any] = {}
        if isinstance(signal_id, str) and signal_id.strip():
            kwargs["id"] = signal_id.strip()

        return Signal(
            **kwargs,
            tenant_id=tenant_id,
            repo=repo,
            pipeline_id=pipeline_id,
            source=self.source_name,
            severity=severity,
            title=title[:256],
            description=description[:4096],
            payload={
                "alert_type": raw.get("alert_type", "dependabot"),
                "cve_id": raw.get("cve_id") or advisory.get("cve_id"),
                "package": raw.get("package"),
                "ecosystem": raw.get("ecosystem"),
                "fixed_in": raw.get("fixed_in"),
                "raw": raw,
            },
            observed_at=_parse_timestamp(raw.get("observed_at") or raw.get("created_at")),
        )

    def synthetic_fixtures(self, tenant_id: str) -> list[dict[str, Any]]:
        return [
            {
                "id": f"sig_gh_{tenant_id}_001",
                "repository": "acme/payments-api",
                "workflow_run_id": "gha-run-9012",
                "alert_type": "dependabot",
                "severity": "critical",
                "cve_id": "CVE-2026-1042",
                "package": "cryptography",
                "ecosystem": "pip",
                "fixed_in": "43.0.1",
                "title": "Critical TLS verification bypass in cryptography",
                "description": "Dependabot flagged vulnerable cryptography pin in payments-api.",
                "observed_at": "2026-01-15T10:00:00Z",
            },
            {
                "id": f"sig_gh_{tenant_id}_002",
                "repository": "acme/auth-gateway",
                "workflow_run_id": "gha-run-9018",
                "alert_type": "secret_scanning",
                "severity": "high",
                "title": "Exposed CI deploy token detected in workflow logs",
                "description": "GitHub secret scanning detected a high-entropy token in auth-gateway.",
                "observed_at": "2026-01-15T10:05:00Z",
            },
        ]


class TrivyScannerConnector(SignalConnector):
    """Normalizes Trivy container, SBOM, and IaC vulnerability scan findings."""

    source_name = "trivy"

    def normalize(self, raw: dict[str, Any], tenant_id: str) -> Signal:
        repo = str(raw.get("repo") or raw.get("Target") or "org/container-image")
        pipeline_id = str(raw.get("pipeline_id") or raw.get("PipelineID") or "trivy-ci-0")
        severity = normalize_severity(raw.get("severity") or raw.get("Severity") or "high")
        vuln_id = str(raw.get("VulnerabilityID") or raw.get("cve_id") or "TRIVY-FINDING")
        title = str(raw.get("title") or raw.get("Title") or f"{vuln_id} detected in {repo}")
        description = str(
            raw.get("description")
            or raw.get("Description")
            or f"Trivy finding {vuln_id} on {raw.get('PkgName', 'unknown-pkg')}"
        )
        signal_id = raw.get("id")
        kwargs: dict[str, Any] = {}
        if isinstance(signal_id, str) and signal_id.strip():
            kwargs["id"] = signal_id.strip()

        return Signal(
            **kwargs,
            tenant_id=tenant_id,
            repo=repo,
            pipeline_id=pipeline_id,
            source=self.source_name,
            severity=severity,
            title=title[:256],
            description=description[:4096],
            payload={
                "vulnerability_id": vuln_id,
                "pkg_name": raw.get("PkgName") or raw.get("pkg_name"),
                "installed_version": raw.get("InstalledVersion") or raw.get("installed_version"),
                "fixed_version": raw.get("FixedVersion") or raw.get("fixed_version"),
                "raw": raw,
            },
            observed_at=_parse_timestamp(raw.get("observed_at") or raw.get("PublishedDate")),
        )

    def synthetic_fixtures(self, tenant_id: str) -> list[dict[str, Any]]:
        return [
            {
                "id": f"sig_trivy_{tenant_id}_001",
                "Target": "acme/billing-worker:sha-4f91a",
                "PipelineID": "gitlab-pipe-4421",
                "VulnerabilityID": "CVE-2026-2219",
                "Severity": "CRITICAL",
                "PkgName": "openssl",
                "InstalledVersion": "3.0.11",
                "FixedVersion": "3.0.14",
                "Title": "OpenSSL buffer overflow in container base image",
                "Description": "Trivy container scan found unpatched OpenSSL in billing-worker.",
                "observed_at": "2026-01-15T10:10:00Z",
            },
        ]


class SemgrepSastConnector(SignalConnector):
    """Normalizes Semgrep SAST rule findings from CI pull-request checks."""

    source_name = "semgrep"

    def normalize(self, raw: dict[str, Any], tenant_id: str) -> Signal:
        extra = raw.get("extra") or {}
        repo = str(raw.get("repo") or raw.get("repository") or "org/sast-repo")
        pipeline_id = str(raw.get("pipeline_id") or "semgrep-ci-0")
        severity = normalize_severity(raw.get("severity") or extra.get("severity") or "medium")
        check_id = str(raw.get("check_id") or "semgrep.rule")
        title = str(raw.get("title") or extra.get("message") or f"Semgrep rule {check_id}")
        path = str(raw.get("path") or "unknown")
        line = (raw.get("start") or {}).get("line", raw.get("line", 0))
        description = str(
            raw.get("description") or f"Rule {check_id} triggered at {path}:{line}"
        )
        signal_id = raw.get("id")
        kwargs: dict[str, Any] = {}
        if isinstance(signal_id, str) and signal_id.strip():
            kwargs["id"] = signal_id.strip()

        return Signal(
            **kwargs,
            tenant_id=tenant_id,
            repo=repo,
            pipeline_id=pipeline_id,
            source=self.source_name,
            severity=severity,
            title=title[:256],
            description=description[:4096],
            payload={
                "check_id": check_id,
                "path": path,
                "line": line,
                "raw": raw,
            },
            observed_at=_parse_timestamp(raw.get("observed_at")),
        )

    def synthetic_fixtures(self, tenant_id: str) -> list[dict[str, Any]]:
        return [
            {
                "id": f"sig_semgrep_{tenant_id}_001",
                "repo": "acme/edge-router",
                "pipeline_id": "gha-run-9044",
                "check_id": "python.lang.security.audit.subprocess-shell-true",
                "path": "src/deploy/runner.py",
                "start": {"line": 84},
                "extra": {
                    "severity": "ERROR",
                    "message": "Detected subprocess call with shell=True",
                },
                "observed_at": "2026-01-15T10:15:00Z",
            },
        ]


class CicdComplianceConnector(SignalConnector):
    """Normalizes CI/CD compliance gate and supply-chain attestation signals."""

    source_name = "cicd_compliance"

    def normalize(self, raw: dict[str, Any], tenant_id: str) -> Signal:
        repo = str(raw.get("repo") or raw.get("repository") or "org/compliance-repo")
        pipeline_id = str(raw.get("pipeline_id") or "compliance-gate-0")
        severity = normalize_severity(raw.get("severity") or "high")
        control_id = str(raw.get("control_id") or "SLSA-L2")
        title = str(raw.get("title") or f"Compliance gate violation: {control_id}")
        description = str(
            raw.get("description") or f"CI/CD compliance check failed for {control_id} in {repo}."
        )
        signal_id = raw.get("id")
        kwargs: dict[str, Any] = {}
        if isinstance(signal_id, str) and signal_id.strip():
            kwargs["id"] = signal_id.strip()

        return Signal(
            **kwargs,
            tenant_id=tenant_id,
            repo=repo,
            pipeline_id=pipeline_id,
            source=self.source_name,
            severity=severity,
            title=title[:256],
            description=description[:4096],
            payload={
                "control_id": control_id,
                "framework": raw.get("framework", "SOC2"),
                "gate_status": raw.get("gate_status", "failed"),
                "raw": raw,
            },
            observed_at=_parse_timestamp(raw.get("observed_at")),
        )

    def synthetic_fixtures(self, tenant_id: str) -> list[dict[str, Any]]:
        return [
            {
                "id": f"sig_comp_{tenant_id}_001",
                "repo": "acme/core-ledger",
                "pipeline_id": "gha-run-9051",
                "control_id": "SLSA-PROVENANCE-01",
                "framework": "SLSA",
                "gate_status": "failed",
                "severity": "high",
                "title": "Unsigned release artifact blocked by provenance gate",
                "description": "Release artifact lacked Cosign attestation prior to production deploy.",
                "observed_at": "2026-01-15T10:20:00Z",
            },
        ]


class GenericSignalConnector(SignalConnector):
    """Fallback normalizer for custom or unmapped external security signals."""

    source_name = "generic"

    def normalize(self, raw: dict[str, Any], tenant_id: str) -> Signal:
        repo = str(raw.get("repo") or raw.get("repository") or "org/default-repo")
        pipeline_id = str(raw.get("pipeline_id") or "ci-default-0")
        severity = normalize_severity(raw.get("severity") or "medium")
        title = str(raw.get("title") or "External security signal")
        description = str(raw.get("description") or "")
        source = str(raw.get("source") or self.source_name)
        signal_id = raw.get("id")
        kwargs: dict[str, Any] = {}
        if isinstance(signal_id, str) and signal_id.strip():
            kwargs["id"] = signal_id.strip()

        return Signal(
            **kwargs,
            tenant_id=tenant_id,
            repo=repo,
            pipeline_id=pipeline_id,
            source=source,
            severity=severity,
            title=title[:256],
            description=description[:4096],
            payload={"raw": raw},
            observed_at=_parse_timestamp(raw.get("observed_at")),
        )

    def synthetic_fixtures(self, tenant_id: str) -> list[dict[str, Any]]:
        return [
            {
                "id": f"sig_gen_{tenant_id}_001",
                "repo": "acme/platform-infra",
                "pipeline_id": "ci-pipe-1001",
                "severity": "medium",
                "title": "Unpinned CI action SHA detected",
                "description": "Workflow references mutable tag instead of full commit SHA.",
                "observed_at": "2026-01-15T10:25:00Z",
            },
        ]


class ConnectorRegistry:
    """Registry of live/offline CI/CD security signal connectors."""

    def __init__(self) -> None:
        self._connectors: dict[str, SignalConnector] = {}
        for connector in (
            GitHubSecurityConnector(),
            TrivyScannerConnector(),
            SemgrepSastConnector(),
            CicdComplianceConnector(),
            GenericSignalConnector(),
        ):
            self.register(connector)

    def register(self, connector: SignalConnector) -> None:
        self._connectors[connector.source_name] = connector

    def get(self, source: str) -> SignalConnector:
        return self._connectors.get(source, self._connectors["generic"])

    def list_sources(self) -> list[str]:
        return sorted(self._connectors.keys())

    def normalize_record(
        self, source: str, raw: dict[str, Any], tenant_id: str
    ) -> Signal:
        connector = self.get(source)
        return connector.normalize(raw, tenant_id=tenant_id)

    def get_synthetic_fixtures(
        self, source: str | None = None, tenant_id: str = "default"
    ) -> list[dict[str, Any]]:
        if source is not None:
            return self.get(source).synthetic_fixtures(tenant_id=tenant_id)
        fixtures: list[dict[str, Any]] = []
        for name in self.list_sources():
            fixtures.extend(self._connectors[name].synthetic_fixtures(tenant_id=tenant_id))
        return fixtures

    def ingest_batch(
        self,
        store: TenantStore,
        tenant_id: str,
        source: str,
        records: list[dict[str, Any]] | None = None,
        use_synthetic_fallback: bool = True,
        actor: str = "connector",
    ) -> tuple[list[dict[str, Any]], bool]:
        """Normalize and persist a batch of records, falling back to deterministic fixtures."""
        raw_records = list(records) if records else []
        used_fallback = False
        if not raw_records and use_synthetic_fallback:
            raw_records = self.get_synthetic_fixtures(source=source, tenant_id=tenant_id)
            used_fallback = True

        stored: list[dict[str, Any]] = []
        for raw in raw_records:
            signal = self.normalize_record(source=source, raw=raw, tenant_id=tenant_id)
            saved = store.save_signal(tenant_id=tenant_id, signal=signal, actor=actor)
            stored.append(saved)

        return stored, used_fallback
