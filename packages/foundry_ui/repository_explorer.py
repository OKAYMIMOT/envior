"""UI-15 — Repository Explorer domain projection, comparison, and Stitch-ready UI renderer.

Connects ENVIOR's persisted RepositoryRecord, SoftwareDnaRecord, and CapabilityRecord
tables into a truthful Repository Explorer surface:
- Repository search & multi-facet filtering
- Source host & repository identity parsing
- Pinned commit & immutable Software DNA snapshot history
- License & compliance classification
- Languages, frameworks, dependencies, and architecture signals
- Explicit distinction between ANALYZED and merely DISCOVERED repositories
- Extracted capabilities, artifacts, and evidence-backed security/quality findings
- Repository & snapshot comparison and supported re-ingest actions
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from html import escape
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from packages.common_models.repository_explorer import (
    ExtractedCapabilitySummary,
    FindingCategory,
    FindingSeverity,
    LicenseComplianceStatus,
    RepositoryActionAvailability,
    RepositoryAnalysisState,
    RepositoryArchitectureSignals,
    RepositoryComparisonResponse,
    RepositoryExplorerCard,
    RepositoryExplorerDetail,
    RepositoryExplorerListResponse,
    RepositoryFinding,
    RepositorySnapshotSummary,
)

# L3-verified ENVIOR capabilities reused by UI-15 (reuse-first; never rebuilt).
L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Containerized isolation blueprint for repository ingestion & Software DNA analysis",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Structured Pydantic v2 contracts for repository cards, snapshots, findings, and diffs",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI Control Plane API subsystem serving /api/v1/ux/repository-explorer",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Notification delivery blueprint for repository re-ingestion & compliance alerts",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Agent provenance & multi-agent analysis attribution metadata",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Semantic repository & capability indexing metadata for Intelligence search",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Feature-flag & progressive disclosure gating for Repository Explorer surfaces",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Usage metering & ingestion quota attribution across Intelligence workloads",
    },
}

_PERMISSIVE_LICENSES = {
    "MIT",
    "Apache-2.0",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "ISC",
    "0BSD",
    "Unlicense",
}
_COPYLEFT_LICENSES = {
    "GPL-2.0",
    "GPL-3.0",
    "AGPL-3.0",
    "LGPL-2.1",
    "LGPL-3.0",
    "MPL-2.0",
}
_HEX_SHA_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")

_FRAMEWORK_SIGNALS: dict[str, str] = {
    "fastapi": "FastAPI",
    "flask": "Flask",
    "django": "Django",
    "pydantic": "Pydantic",
    "sqlalchemy": "SQLAlchemy",
    "react": "React",
    "next": "Next.js",
    "vite": "Vite",
    "express": "Express",
    "fastify": "Fastify",
    "instructor": "Instructor",
    "qdrant-client": "Qdrant",
    "stripe": "Stripe",
    "resend": "Resend",
    "unleashclient": "Unleash",
    "openai": "OpenAI",
    "pytest": "pytest",
    "playwright": "Playwright",
}


def parse_source_host(source_url: str, local_path: str) -> str:
    """Derive a clean source host label from a repository URL or local path."""
    cleaned = (source_url or "").strip()
    if cleaned:
        parsed = urlparse(cleaned)
        if parsed.hostname:
            return parsed.hostname.lower()
        return "remote"
    if (local_path or "").strip():
        return "local"
    return "unknown"


def is_pinned_commit_sha(commit_sha: str) -> bool:
    """Return True when commit_sha is an immutable hex SHA rather than a floating ref."""
    cleaned = (commit_sha or "").strip()
    return bool(_HEX_SHA_RE.match(cleaned))


def classify_license_compliance(license_id: str) -> LicenseComplianceStatus:
    """Classify an SPDX license string into a compliance status."""
    cleaned = (license_id or "").strip()
    if cleaned in _PERMISSIVE_LICENSES:
        return LicenseComplianceStatus.PERMISSIVE
    if cleaned in _COPYLEFT_LICENSES:
        return LicenseComplianceStatus.COPYLEFT_REVIEW
    return LicenseComplianceStatus.UNKNOWN_REVIEW


def detect_frameworks(dependencies: list[str], container_files: list[str]) -> list[str]:
    """Infer observed frameworks/tooling from parsed dependencies and container files."""
    found: set[str] = set()
    for dep in dependencies:
        normalized = re.split(r"[=<>!~;\s\[@]", dep.strip().lower(), maxsplit=1)[0]
        if normalized in _FRAMEWORK_SIGNALS:
            found.add(_FRAMEWORK_SIGNALS[normalized])
    if container_files:
        found.add("Docker")
    return sorted(found)


def _safe_load_dna(dna_json: str) -> dict[str, Any]:
    try:
        loaded = json.loads(dna_json)
        return loaded if isinstance(loaded, dict) else {}
    except Exception:
        return {}


def resolve_analysis_state(
    raw_status: str, has_snapshots: bool
) -> tuple[RepositoryAnalysisState, str]:
    """Resolve truthful analysis state, strictly separating ANALYZED from DISCOVERED."""
    upper = (raw_status or "").upper()
    if upper == "FAILED":
        return RepositoryAnalysisState.FAILED, "Ingestion Failed"
    if upper == "ANALYZING":
        return RepositoryAnalysisState.ANALYZING, "Analyzing..."
    if has_snapshots and upper in {"ANALYZED", "READY", ""}:
        return RepositoryAnalysisState.ANALYZED, "Analyzed"
    if has_snapshots:
        return RepositoryAnalysisState.ANALYZED, "Analyzed"
    return RepositoryAnalysisState.DISCOVERED, "Discovered (Not Analyzed)"


def build_snapshot_summary(snapshot_record: Any) -> RepositorySnapshotSummary:
    """Project a SoftwareDnaRecord ORM instance into a RepositorySnapshotSummary."""
    dna = _safe_load_dna(getattr(snapshot_record, "dna_json", "{}"))
    identity = dna.get("identity", {}) if isinstance(dna.get("identity"), dict) else {}
    tech = dna.get("technology", {}) if isinstance(dna.get("technology"), dict) else {}
    structure = dna.get("structure", {}) if isinstance(dna.get("structure"), dict) else {}
    interfaces = dna.get("interfaces", {}) if isinstance(dna.get("interfaces"), dict) else {}
    data_sec = dna.get("data", {}) if isinstance(dna.get("data"), dict) else {}
    quality = dna.get("quality", {}) if isinstance(dna.get("quality"), dict) else {}
    commit_sha = str(
        getattr(snapshot_record, "commit_sha", "") or identity.get("commit_sha", "HEAD")
    )
    return RepositorySnapshotSummary(
        snapshot_id=str(getattr(snapshot_record, "id", "")),
        commit_sha=commit_sha,
        is_pinned_commit=is_pinned_commit_sha(commit_sha),
        analyzer_version=str(
            getattr(snapshot_record, "analyzer_version", "")
            or dna.get("analyzer_version", "unknown")
        ),
        license=str(identity.get("license") or "unknown"),
        files_scanned=int(structure.get("files_scanned") or 0),
        routes_count=len(interfaces.get("routes") or []),
        models_count=len(data_sec.get("models") or []),
        dependencies_count=len(tech.get("dependencies") or []),
        test_file_count=int(quality.get("test_file_count") or 0),
        created_at=getattr(snapshot_record, "created_at", None),
    )


def build_architecture_signals(dna: dict[str, Any]) -> RepositoryArchitectureSignals:
    """Extract architecture, technology, and artifact signals from Software DNA."""
    if not dna:
        return RepositoryArchitectureSignals()
    tech = dna.get("technology", {}) if isinstance(dna.get("technology"), dict) else {}
    structure = dna.get("structure", {}) if isinstance(dna.get("structure"), dict) else {}
    interfaces = dna.get("interfaces", {}) if isinstance(dna.get("interfaces"), dict) else {}
    data_sec = dna.get("data", {}) if isinstance(dna.get("data"), dict) else {}
    quality = dna.get("quality", {}) if isinstance(dna.get("quality"), dict) else {}
    deployment = dna.get("deployment", {}) if isinstance(dna.get("deployment"), dict) else {}

    dependencies = [str(d) for d in (tech.get("dependencies") or [])]
    container_files = [str(c) for c in (deployment.get("container_files") or [])]
    return RepositoryArchitectureSignals(
        languages=[str(lang) for lang in (tech.get("languages") or [])],
        frameworks=detect_frameworks(dependencies, container_files),
        dependencies=dependencies,
        manifests=[str(m) for m in (tech.get("manifests") or [])],
        api_files=[str(a) for a in (interfaces.get("api_files") or [])],
        container_files=container_files,
        sample_tests=[str(t) for t in (quality.get("sample_tests") or [])],
        files_scanned=int(structure.get("files_scanned") or 0),
        routes_count=len(interfaces.get("routes") or []),
        models_count=len(data_sec.get("models") or []),
        test_file_count=int(quality.get("test_file_count") or 0),
        truncated=bool(structure.get("truncated", False)),
    )


def derive_repository_findings(
    *,
    analysis_state: RepositoryAnalysisState,
    commit_sha: str,
    license_id: str,
    compliance_status: LicenseComplianceStatus,
    architecture: RepositoryArchitectureSignals,
    capabilities: list[ExtractedCapabilitySummary],
    limitations: list[str],
) -> list[RepositoryFinding]:
    """Derive truthful security, quality, compliance, and provenance findings."""
    findings: list[RepositoryFinding] = []

    if analysis_state == RepositoryAnalysisState.DISCOVERED:
        findings.append(
            RepositoryFinding(
                finding_id="provenance-not-analyzed",
                severity=FindingSeverity.INFO,
                category=FindingCategory.PROVENANCE,
                title="Repository discovered but not yet analyzed",
                detail="Run repository ingestion to produce an immutable Software DNA snapshot.",
            )
        )
    elif analysis_state == RepositoryAnalysisState.FAILED:
        findings.append(
            RepositoryFinding(
                finding_id="ingestion-failed",
                severity=FindingSeverity.CRITICAL,
                category=FindingCategory.PROVENANCE,
                title="Last repository ingestion failed",
                detail="Verify repository accessibility and re-ingest to establish provenance.",
            )
        )

    if not is_pinned_commit_sha(commit_sha):
        findings.append(
            RepositoryFinding(
                finding_id="unpinned-commit",
                severity=FindingSeverity.WARNING,
                category=FindingCategory.PROVENANCE,
                title="Floating commit reference (unpinned)",
                detail=(
                    f"Commit '{commit_sha or 'HEAD'}' is not an immutable SHA; pin an exact commit "
                    "before promoting capabilities to L3+."
                ),
            )
        )

    if compliance_status == LicenseComplianceStatus.COPYLEFT_REVIEW:
        findings.append(
            RepositoryFinding(
                finding_id="copyleft-license",
                severity=FindingSeverity.WARNING,
                category=FindingCategory.COMPLIANCE,
                title=f"Copyleft license detected ({license_id})",
                detail="Review copyleft distribution obligations before reusing in proprietary builds.",
            )
        )
    elif (
        compliance_status == LicenseComplianceStatus.UNKNOWN_REVIEW
        and analysis_state == RepositoryAnalysisState.ANALYZED
    ):
        findings.append(
            RepositoryFinding(
                finding_id="unknown-license",
                severity=FindingSeverity.WARNING,
                category=FindingCategory.COMPLIANCE,
                title="License unknown or missing",
                detail="No recognized SPDX LICENSE file was detected; manual legal review required.",
            )
        )

    if analysis_state == RepositoryAnalysisState.ANALYZED and architecture.test_file_count == 0:
        findings.append(
            RepositoryFinding(
                finding_id="no-tests-detected",
                severity=FindingSeverity.WARNING,
                category=FindingCategory.QUALITY,
                title="No automated tests detected",
                detail="Static DNA scan found zero test files; verification coverage cannot be assumed.",
            )
        )

    if architecture.truncated:
        findings.append(
            RepositoryFinding(
                finding_id="inventory-truncated",
                severity=FindingSeverity.INFO,
                category=FindingCategory.QUALITY,
                title="Static inventory truncated",
                detail="Repository exceeded scanner file limit; partial structural inventory recorded.",
            )
        )

    for cap in capabilities:
        if cap.quarantined:
            findings.append(
                RepositoryFinding(
                    finding_id=f"quarantined-{cap.capability_id}",
                    severity=FindingSeverity.CRITICAL,
                    category=FindingCategory.SECURITY,
                    title=f"Quarantined capability: {cap.name}",
                    detail=cap.quarantine_reason or "Capability quarantined by security policy.",
                    evidence_ref=f"capability:{cap.capability_id}",
                )
            )
        if cap.critical_findings > 0:
            findings.append(
                RepositoryFinding(
                    finding_id=f"critical-cap-{cap.capability_id}",
                    severity=FindingSeverity.CRITICAL,
                    category=FindingCategory.SECURITY,
                    title=f"{cap.critical_findings} critical finding(s) in {cap.name}",
                    detail="Resolve critical security findings before reusing this capability.",
                    evidence_ref=f"capability:{cap.capability_id}",
                )
            )

    for idx, note in enumerate(limitations):
        if "license" in note.lower() or "test" in note.lower() or "truncated" in note.lower():
            continue
        findings.append(
            RepositoryFinding(
                finding_id=f"limitation-{idx}",
                severity=FindingSeverity.INFO,
                category=FindingCategory.QUALITY,
                title="Analyzer limitation",
                detail=note,
            )
        )

    return findings


def build_repository_detail(
    repo: Any,
    snapshots: list[Any],
    capabilities: list[Any],
) -> RepositoryExplorerDetail:
    """Assemble a complete RepositoryExplorerDetail from persisted ORM records."""
    ordered_snapshots = sorted(
        snapshots,
        key=lambda s: getattr(s, "created_at", None) or datetime.min,
        reverse=True,
    )
    snapshot_summaries = [build_snapshot_summary(s) for s in ordered_snapshots]
    latest_snapshot = ordered_snapshots[0] if ordered_snapshots else None
    latest_dna = (
        _safe_load_dna(getattr(latest_snapshot, "dna_json", "{}")) if latest_snapshot else {}
    )

    analysis_state, badge_label = resolve_analysis_state(
        str(getattr(repo, "status", "")),
        has_snapshots=bool(ordered_snapshots),
    )

    identity = (
        latest_dna.get("identity", {}) if isinstance(latest_dna.get("identity"), dict) else {}
    )
    license_id = str(getattr(repo, "license", "") or identity.get("license") or "unknown")
    license_evidence = identity.get("license_evidence")
    compliance_status = classify_license_compliance(license_id)
    architecture = build_architecture_signals(latest_dna)
    limitations = [str(item) for item in (latest_dna.get("limitations") or [])]

    cap_summaries = [
        ExtractedCapabilitySummary(
            capability_id=str(getattr(c, "id", "")),
            name=str(getattr(c, "name", "")),
            level=str(getattr(c, "level", "component")),
            maturity=str(getattr(c, "maturity", "L0")),
            license=str(getattr(c, "license", "unknown")),
            source_commit=str(getattr(c, "source_commit", "")),
            tests_passed=bool(getattr(c, "tests_passed", False)),
            critical_findings=int(getattr(c, "critical_findings", 0)),
            quarantined=bool(getattr(c, "quarantined", False)),
            quarantine_reason=str(getattr(c, "quarantine_reason", "")),
        )
        for c in capabilities
    ]

    commit_sha = str(getattr(repo, "commit_sha", "HEAD") or "HEAD")
    findings = derive_repository_findings(
        analysis_state=analysis_state,
        commit_sha=commit_sha,
        license_id=license_id,
        compliance_status=compliance_status,
        architecture=architecture,
        capabilities=cap_summaries,
        limitations=limitations,
    )

    local_path = str(getattr(repo, "local_path", "") or "")
    source_url = str(getattr(repo, "source_url", "") or "")
    can_reingest = bool(
        (local_path and Path(local_path).exists()) or source_url.startswith("https://")
    )
    reingest_reason = (
        "Supported via local directory or safe HTTPS clone."
        if can_reingest
        else "Re-ingest unavailable: local path does not exist and no HTTPS source URL is configured."
    )
    can_compare_snapshots = len(snapshot_summaries) >= 2
    compare_reason = (
        f"Compare across {len(snapshot_summaries)} immutable snapshots."
        if can_compare_snapshots
        else "At least 2 immutable snapshots are required to compare snapshot history."
    )

    card = RepositoryExplorerCard(
        repository_id=str(getattr(repo, "id", "")),
        name=str(getattr(repo, "name", "")),
        source_host=parse_source_host(source_url, local_path),
        source_url=source_url,
        local_path=local_path,
        analysis_state=analysis_state,
        analysis_badge_label=badge_label,
        commit_sha=commit_sha,
        is_pinned_commit=is_pinned_commit_sha(commit_sha),
        latest_snapshot_id=snapshot_summaries[0].snapshot_id if snapshot_summaries else None,
        analyzer_version=snapshot_summaries[0].analyzer_version if snapshot_summaries else None,
        license=license_id,
        license_evidence=str(license_evidence) if license_evidence else None,
        compliance_status=compliance_status,
        languages=architecture.languages,
        frameworks=architecture.frameworks,
        dependency_count=len(architecture.dependencies),
        extracted_capability_count=len(cap_summaries),
        snapshot_count=len(snapshot_summaries),
        critical_finding_count=sum(1 for f in findings if f.severity == FindingSeverity.CRITICAL),
        warning_finding_count=sum(1 for f in findings if f.severity == FindingSeverity.WARNING),
        created_at=getattr(repo, "created_at", None),
        last_analyzed_at=snapshot_summaries[0].created_at if snapshot_summaries else None,
    )

    return RepositoryExplorerDetail(
        card=card,
        architecture=architecture,
        capabilities=cap_summaries,
        findings=findings,
        snapshots=snapshot_summaries,
        limitations=limitations,
        actions=RepositoryActionAvailability(
            can_reingest=can_reingest,
            reingest_reason=reingest_reason,
            can_compare_snapshots=can_compare_snapshots,
            compare_snapshots_reason=compare_reason,
        ),
    )


def filter_repository_details(
    details: list[RepositoryExplorerDetail],
    *,
    q: str = "",
    analysis_state: RepositoryAnalysisState | None = None,
    source_host: str = "",
    language: str = "",
    framework: str = "",
    license_filter: str = "",
    compliance_status: LicenseComplianceStatus | None = None,
) -> RepositoryExplorerListResponse:
    """Filter RepositoryExplorerDetail items and return truthful counts & facet lists."""
    query = q.strip().lower()
    host_q = source_host.strip().lower()
    lang_q = language.strip().lower()
    fw_q = framework.strip().lower()
    lic_q = license_filter.strip().lower()

    available_hosts = sorted({d.card.source_host for d in details if d.card.source_host})
    available_languages = sorted({lang for d in details for lang in d.card.languages})
    available_licenses = sorted({d.card.license for d in details if d.card.license})

    matched: list[RepositoryExplorerCard] = []
    for d in details:
        c = d.card
        if analysis_state is not None and c.analysis_state != analysis_state:
            continue
        if host_q and c.source_host.lower() != host_q:
            continue
        if lang_q and not any(lang.lower() == lang_q for lang in c.languages):
            continue
        if fw_q and not any(fw.lower() == fw_q for fw in c.frameworks):
            continue
        if lic_q and c.license.lower() != lic_q:
            continue
        if compliance_status is not None and c.compliance_status != compliance_status:
            continue
        if query:
            haystack = " ".join(
                [
                    c.name,
                    c.source_host,
                    c.source_url,
                    c.commit_sha,
                    c.license,
                    " ".join(c.languages),
                    " ".join(c.frameworks),
                    " ".join(d.architecture.dependencies),
                ]
            ).lower()
            if query not in haystack:
                continue
        matched.append(c)

    return RepositoryExplorerListResponse(
        total_count=len(matched),
        analyzed_count=sum(
            1 for c in matched if c.analysis_state == RepositoryAnalysisState.ANALYZED
        ),
        discovered_count=sum(
            1 for c in matched if c.analysis_state == RepositoryAnalysisState.DISCOVERED
        ),
        analyzing_count=sum(
            1 for c in matched if c.analysis_state == RepositoryAnalysisState.ANALYZING
        ),
        failed_count=sum(1 for c in matched if c.analysis_state == RepositoryAnalysisState.FAILED),
        available_hosts=available_hosts,
        available_languages=available_languages,
        available_licenses=available_licenses,
        repositories=matched,
    )


def compare_dna_payloads(
    *,
    mode: str,
    left_label: str,
    right_label: str,
    left_commit_sha: str,
    right_commit_sha: str,
    left_license: str,
    right_license: str,
    left_dna: dict[str, Any],
    right_dna: dict[str, Any],
    left_capability_count: int = 0,
    right_capability_count: int = 0,
) -> RepositoryComparisonResponse:
    """Compute a deterministic diff between two repositories or two snapshots."""
    left_arch = build_architecture_signals(left_dna)
    right_arch = build_architecture_signals(right_dna)

    left_langs = set(left_arch.languages)
    right_langs = set(right_arch.languages)
    left_fws = set(left_arch.frameworks)
    right_fws = set(right_arch.frameworks)
    left_deps = set(left_arch.dependencies)
    right_deps = set(right_arch.dependencies)

    return RepositoryComparisonResponse(
        mode=mode,
        left_label=left_label,
        right_label=right_label,
        left_commit_sha=left_commit_sha,
        right_commit_sha=right_commit_sha,
        left_license=left_license,
        right_license=right_license,
        shared_languages=sorted(left_langs & right_langs),
        only_left_languages=sorted(left_langs - right_langs),
        only_right_languages=sorted(right_langs - left_langs),
        shared_frameworks=sorted(left_fws & right_fws),
        only_left_frameworks=sorted(left_fws - right_fws),
        only_right_frameworks=sorted(right_fws - left_fws),
        added_dependencies=sorted(right_deps - left_deps),
        removed_dependencies=sorted(left_deps - right_deps),
        shared_dependencies_count=len(left_deps & right_deps),
        files_scanned_delta=right_arch.files_scanned - left_arch.files_scanned,
        routes_count_delta=right_arch.routes_count - left_arch.routes_count,
        models_count_delta=right_arch.models_count - left_arch.models_count,
        test_file_count_delta=right_arch.test_file_count - left_arch.test_file_count,
        capability_count_delta=right_capability_count - left_capability_count,
    )


def _state_pill_class(state: RepositoryAnalysisState) -> str:
    if state == RepositoryAnalysisState.ANALYZED:
        return "pill-analyzed"
    if state == RepositoryAnalysisState.ANALYZING:
        return "pill-analyzing"
    if state == RepositoryAnalysisState.FAILED:
        return "pill-failed"
    return "pill-discovered"


def render_repository_explorer_html(
    listing: RepositoryExplorerListResponse,
    *,
    selected_detail: RepositoryExplorerDetail | None = None,
    query: str = "",
) -> str:
    """Render Stitch-ready, XSS-safe HTML for UI-15 Repository Explorer."""
    cards_html: list[str] = []
    for card in listing.repositories:
        langs = ", ".join(card.languages) if card.languages else "Not scanned"
        fws = ", ".join(card.frameworks) if card.frameworks else "None detected"
        pill_cls = _state_pill_class(card.analysis_state)
        pin_label = "Pinned SHA" if card.is_pinned_commit else "Floating ref"
        cards_html.append(
            f"""
            <article class="repo-card" data-state="{escape(card.analysis_state.value, quote=True)}">
              <div class="card-head">
                <div>
                  <h3>{escape(card.name, quote=True)}</h3>
                  <div class="mono meta">{escape(card.source_host, quote=True)} · {escape(card.commit_sha[:12], quote=True)} ({pin_label})</div>
                </div>
                <span class="pill {pill_cls}">{escape(card.analysis_badge_label, quote=True)}</span>
              </div>
              <div class="meta-row">
                <span>License: <strong>{escape(card.license, quote=True)}</strong> ({escape(card.compliance_status.value, quote=True)})</span>
                <span>Capabilities: <strong>{card.extracted_capability_count}</strong></span>
                <span>Snapshots: <strong>{card.snapshot_count}</strong></span>
              </div>
              <div class="meta-row">
                <span>Languages: {escape(langs, quote=True)}</span>
                <span>Frameworks: {escape(fws, quote=True)}</span>
              </div>
              <div class="card-foot">
                <span class="mono">Findings: {card.critical_finding_count} critical / {card.warning_finding_count} warning</span>
                <a class="btn-link" href="/api/v1/ux/repository-explorer/ui?repo_id={escape(card.repository_id, quote=True)}">Inspect</a>
              </div>
            </article>
            """
        )

    if not cards_html:
        cards_markup = (
            '<div class="empty-state">No repositories match the current filter. '
            "Register a repository via <code>POST /api/v1/repositories</code> to populate Intelligence.</div>"
        )
    else:
        cards_markup = "\n".join(cards_html)

    inspector_markup = (
        '<div class="empty-state">Select a repository card to inspect Software DNA, '
        "provenance snapshots, extracted capabilities, and findings.</div>"
    )
    if selected_detail is not None:
        c = selected_detail.card
        arch = selected_detail.architecture
        findings_items = (
            "".join(
                f'<li class="finding-{escape(f.severity.value, quote=True)}">'
                f"<strong>[{escape(f.severity.value.upper(), quote=True)}] {escape(f.title, quote=True)}</strong>"
                f" — {escape(f.detail, quote=True)}</li>"
                for f in selected_detail.findings
            )
            or "<li>No findings recorded.</li>"
        )
        cap_items = (
            "".join(
                f"<li><span class='mono'>{escape(cap.maturity, quote=True)}</span> "
                f"<strong>{escape(cap.name, quote=True)}</strong> ({escape(cap.level, quote=True)})</li>"
                for cap in selected_detail.capabilities
            )
            or "<li>No extracted capabilities yet.</li>"
        )
        snap_items = (
            "".join(
                f"<li class='mono'>{escape(s.commit_sha[:12], quote=True)} · v{escape(s.analyzer_version, quote=True)} · "
                f"{s.files_scanned} files · {s.routes_count} routes · {s.models_count} models</li>"
                for s in selected_detail.snapshots
            )
            or "<li>No immutable Software DNA snapshots yet.</li>"
        )
        inspector_markup = f"""
        <div class="inspector-content">
          <div class="card-head">
            <div>
              <h2>{escape(c.name, quote=True)}</h2>
              <div class="mono meta">{escape(c.source_host, quote=True)} · {escape(c.source_url or c.local_path, quote=True)}</div>
            </div>
            <span class="pill {_state_pill_class(c.analysis_state)}">{escape(c.analysis_badge_label, quote=True)}</span>
          </div>
          <div class="kv-grid">
            <div class="kv"><span>Commit</span><strong class="mono">{escape(c.commit_sha, quote=True)}</strong></div>
            <div class="kv"><span>License</span><strong>{escape(c.license, quote=True)}</strong></div>
            <div class="kv"><span>Files Scanned</span><strong class="mono">{arch.files_scanned}</strong></div>
            <div class="kv"><span>Routes / Models</span><strong class="mono">{arch.routes_count} / {arch.models_count}</strong></div>
          </div>
          <h4>Security &amp; Quality Findings</h4>
          <ul class="detail-list">{findings_items}</ul>
          <h4>Extracted Capabilities ({len(selected_detail.capabilities)})</h4>
          <ul class="detail-list">{cap_items}</ul>
          <h4>Provenance Snapshot History ({len(selected_detail.snapshots)})</h4>
          <ul class="detail-list">{snap_items}</ul>
          <p class="meta">Re-ingest: {escape(selected_detail.actions.reingest_reason, quote=True)}</p>
        </div>
        """

    return f"""<!doctype html>
<html lang="en" data-theme="dark">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>ENVIOR — Repository Explorer (UI-15)</title>
  <style>
    :root {{
      --bg-canvas: #0b0c0e;
      --bg-surface: #14161a;
      --bg-elevated: #22262e;
      --border-subtle: #262a32;
      --border-strong: #363c48;
      --text-primary: #f1f3f5;
      --text-secondary: #a1a8b3;
      --text-muted: #6b7280;
      --accent: #315c4b;
      --emerald: #10b981;
      --amber: #d97706;
      --rose: #f43f5e;
      --sky: #06b6d4;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      background: var(--bg-canvas);
      color: var(--text-primary);
      font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      padding: 24px;
      line-height: 1.5;
    }}
    .shell {{ max-width: 1280px; margin: 0 auto; display: flex; flex-direction: column; gap: 16px; }}
    .topbar {{
      display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px;
      background: var(--bg-surface); border: 1px solid var(--border-subtle); border-radius: 12px; padding: 16px 18px;
    }}
    .kpis {{ display: flex; gap: 12px; flex-wrap: wrap; }}
    .kpi {{
      background: var(--bg-elevated); border: 1px solid var(--border-subtle); border-radius: 8px;
      padding: 6px 12px; font-size: 12px; color: var(--text-secondary);
    }}
    .kpi strong {{ color: var(--text-primary); font-family: "JetBrains Mono", ui-monospace, monospace; }}
    .layout {{ display: grid; grid-template-columns: minmax(0, 1.3fr) minmax(300px, 0.9fr); gap: 16px; }}
    @media (max-width: 960px) {{ .layout {{ grid-template-columns: 1fr; }} }}
    .list-col, .inspector-col {{ display: flex; flex-direction: column; gap: 12px; }}
    .repo-card, .inspector-panel {{
      background: var(--bg-surface); border: 1px solid var(--border-subtle); border-radius: 12px; padding: 18px;
    }}
    .card-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; margin-bottom: 10px; }}
    .meta {{ color: var(--text-secondary); font-size: 12px; }}
    .mono {{ font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; }}
    .meta-row {{ display: flex; gap: 14px; flex-wrap: wrap; font-size: 12.5px; color: var(--text-secondary); margin-bottom: 6px; }}
    .card-foot {{ display: flex; justify-content: space-between; align-items: center; margin-top: 10px; padding-top: 10px; border-top: 1px solid var(--border-subtle); }}
    .pill {{ padding: 2px 10px; border-radius: 999px; font-size: 11px; font-weight: 600; white-space: nowrap; }}
    .pill-analyzed {{ background: rgba(16, 185, 129, 0.16); color: var(--emerald); border: 1px solid rgba(16, 185, 129, 0.35); }}
    .pill-discovered {{ background: rgba(217, 119, 6, 0.16); color: var(--amber); border: 1px solid rgba(217, 119, 6, 0.35); }}
    .pill-analyzing {{ background: rgba(6, 182, 212, 0.16); color: var(--sky); border: 1px solid rgba(6, 182, 212, 0.35); }}
    .pill-failed {{ background: rgba(244, 63, 94, 0.16); color: var(--rose); border: 1px solid rgba(244, 63, 94, 0.35); }}
    .btn-link {{
      background: var(--accent); color: #ffffff; text-decoration: none;
      padding: 5px 12px; border-radius: 8px; font-size: 12px; font-weight: 600;
    }}
    .kv-grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; margin: 12px 0; }}
    .kv {{ background: var(--bg-elevated); border-radius: 8px; padding: 10px 12px; display: flex; flex-direction: column; gap: 2px; }}
    .kv span {{ font-size: 11px; text-transform: uppercase; color: var(--text-muted); }}
    h4 {{ font-size: 12px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--text-secondary); margin: 12px 0 6px; }}
    .detail-list {{ list-style: none; display: flex; flex-direction: column; gap: 6px; font-size: 12.5px; }}
    .detail-list li {{ background: var(--bg-elevated); padding: 8px 10px; border-radius: 8px; }}
    .finding-critical {{ border-left: 3px solid var(--rose); }}
    .finding-warning {{ border-left: 3px solid var(--amber); }}
    .finding-info {{ border-left: 3px solid var(--sky); }}
    .empty-state {{ color: var(--text-secondary); font-size: 13px; padding: 16px; background: var(--bg-elevated); border-radius: 8px; }}
    .search-bar {{ display: flex; gap: 8px; }}
    .search-bar input {{
      background: var(--bg-elevated); color: var(--text-primary); border: 1px solid var(--border-strong);
      border-radius: 8px; padding: 6px 10px; font-size: 13px; min-width: 240px;
    }}
    .search-bar button {{
      background: var(--accent); color: #ffffff; border: none; border-radius: 8px;
      padding: 6px 14px; font-size: 12.5px; font-weight: 600; cursor: pointer;
    }}
  </style>
</head>
<body>
  <main class="shell">
    <header class="topbar">
      <div>
        <h1>Repository Explorer</h1>
        <p class="meta">Intelligence Environment · Software DNA, Provenance Snapshots &amp; Extracted Capabilities</p>
      </div>
      <form class="search-bar" method="get" action="/api/v1/ux/repository-explorer/ui">
        <input type="search" name="q" value="{escape(query, quote=True)}" placeholder="Search repos, hosts, licenses, stacks..." />
        <button type="submit">Filter</button>
      </form>
      <div class="kpis">
        <span class="kpi">Total <strong>{listing.total_count}</strong></span>
        <span class="kpi">Analyzed <strong>{listing.analyzed_count}</strong></span>
        <span class="kpi">Discovered <strong>{listing.discovered_count}</strong></span>
        <span class="kpi">Failed <strong>{listing.failed_count}</strong></span>
      </div>
    </header>
    <section class="layout">
      <div class="list-col">
        {cards_markup}
      </div>
      <aside class="inspector-col">
        <div class="inspector-panel">
          {inspector_markup}
        </div>
      </aside>
    </section>
  </main>
</body>
</html>"""
