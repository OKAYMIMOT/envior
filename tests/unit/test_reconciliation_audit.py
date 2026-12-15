"""Unit tests for P0-01 Repository, PR, and Runtime Reconciliation Audit."""

from __future__ import annotations

import json
from pathlib import Path

from workers.reporting.reconciliation_audit import (
    CAPABILITY_REGISTRY,
    KEY_DOCUMENT_PATHS,
    CapabilitySpec,
    EvidenceStatus,
    audit_capabilities,
    render_markdown_report,
    run_reconciliation_audit,
    write_audit_report,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_evidence_status_enum_contains_all_canonical_values() -> None:
    expected = {
        "implemented_unverified",
        "experimental",
        "verified",
        "production_hardened",
        "deprecated",
        "blocked",
        "simulated",
    }
    assert {s.value for s in EvidenceStatus} == expected


def test_real_repo_reconciliation_audit_covers_all_docs_and_capabilities() -> None:
    report = run_reconciliation_audit(REPO_ROOT, commit_limit=5, query_github=False)

    assert report.work_package == "P0-01"
    assert report.schema_version == "1.0.0"
    assert report.git_state.head_sha != ""
    assert len(report.git_state.recent_commits) <= 5
    assert report.github_state.open_prs_status == "skipped"
    assert "ci.yml" in report.github_state.ci_workflows

    doc_map = {d.path: d for d in report.documents}
    for rel in KEY_DOCUMENT_PATHS:
        assert rel in doc_map
        assert doc_map[rel].exists is True
        assert doc_map[rel].size_bytes > 0
        assert len(doc_map[rel].sha256) == 64

    assert len(report.capabilities) == len(CAPABILITY_REGISTRY)
    for cap in report.capabilities:
        assert cap.status in {s.value for s in EvidenceStatus}
        assert len(cap.existing_implementation_paths) > 0 or cap.documentation_only is True
        # No capability may be marked verified/production_hardened without test files.
        if cap.status in {EvidenceStatus.VERIFIED.value, EvidenceStatus.PRODUCTION_HARDENED.value}:
            assert len(cap.matched_test_paths) > 0


def test_documentation_only_and_missing_tests_downgrade_status(tmp_path: Path) -> None:
    # Create a synthetic repo with one doc-only capability and one code-without-tests capability.
    impl_file = tmp_path / "workers" / "demo.py"
    impl_file.parent.mkdir(parents=True, exist_ok=True)
    impl_file.write_text("def demo():\n    return True\n", encoding="utf-8")

    custom_registry = (
        CapabilitySpec(
            capability_id="doc_only_cap",
            name="Doc Only Capability",
            pillar="Test",
            implementation_paths=("workers/nonexistent.py",),
            test_globs=("tests/unit/*nonexistent*.py",),
            baseline_status=EvidenceStatus.VERIFIED,
            evidence_notes="No implementation on disk.",
        ),
        CapabilitySpec(
            capability_id="untested_verified_cap",
            name="Untested Verified Claim",
            pillar="Test",
            implementation_paths=("workers/demo.py",),
            test_globs=("tests/unit/*demo*.py",),
            baseline_status=EvidenceStatus.PRODUCTION_HARDENED,
            evidence_notes="Claimed hardened without tests.",
        ),
    )

    records = audit_capabilities(tmp_path, registry=custom_registry)
    by_id = {r.capability_id: r for r in records}

    assert by_id["doc_only_cap"].documentation_only is True
    assert by_id["doc_only_cap"].status == EvidenceStatus.IMPLEMENTED_UNVERIFIED.value
    assert by_id["doc_only_cap"].missing_implementation_paths == ["workers/nonexistent.py"]

    assert by_id["untested_verified_cap"].documentation_only is False
    assert by_id["untested_verified_cap"].matched_test_paths == []
    assert by_id["untested_verified_cap"].status == EvidenceStatus.IMPLEMENTED_UNVERIFIED.value


def test_report_serialization_and_markdown_regeneration(tmp_path: Path) -> None:
    report = run_reconciliation_audit(REPO_ROOT, commit_limit=3, query_github=False)
    json_path, md_path = write_audit_report(report, tmp_path / "out")

    assert json_path.is_file()
    assert md_path.is_file()

    parsed = json.loads(json_path.read_text(encoding="utf-8"))
    assert parsed["work_package"] == "P0-01"
    assert sum(parsed["status_summary"].values()) == len(parsed["capabilities"])

    md_text = md_path.read_text(encoding="utf-8")
    assert "# ENVIOR P0-01" in md_text
    assert "## 3. Capability-to-Implementation & Test Mapping" in md_text
    assert render_markdown_report(report) == md_text
