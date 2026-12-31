"""Verification suite for the ENVIOR Software Intelligence Forge 20-Repository Expansion."""

from __future__ import annotations

import json
from pathlib import Path

ENVIOR_ROOT = Path(__file__).resolve().parents[1]
INGESTION_ROOT = ENVIOR_ROOT / "knowledge" / "ingestion"
DOCS_DIR = ENVIOR_ROOT / "docs" / "intelligence-forge"

TWENTY_REPOS = [
    "temporal",
    "n8n",
    "kestra",
    "openhands",
    "litellm",
    "vllm",
    "langfuse",
    "promptfoo",
    "ragas",
    "guardrails",
    "browser-use",
    "playwright",
    "e2b",
    "daytona",
    "semgrep",
    "trivy",
    "opentelemetry-collector",
    "dagger",
    "qdrant",
    "neo4j",
]


def test_audit_and_classification_matrix_docs_exist():
    audit_doc = DOCS_DIR / "REPOSITORY_INGESTION_AUDIT.md"
    matrix_doc = DOCS_DIR / "REPOSITORY_INGESTION_MATRIX.md"
    assert audit_doc.exists()
    assert matrix_doc.exists()
    matrix_text = matrix_doc.read_text(encoding="utf-8")
    for slug in TWENTY_REPOS:
        assert slug in matrix_text.lower(), f"Missing {slug} in REPOSITORY_INGESTION_MATRIX.md"


def test_all_20_repos_and_google_stitch_ingested_with_provenance():
    for slug in TWENTY_REPOS:
        repo_dir = INGESTION_ROOT / slug
        assert repo_dir.is_dir(), f"Missing ingestion directory for {slug}"
        snap_file = repo_dir / "snapshot.json"
        report_file = repo_dir / "INGESTION_REPORT.md"
        assert snap_file.exists(), f"Missing snapshot.json for {slug}"
        assert report_file.exists(), f"Missing INGESTION_REPORT.md for {slug}"
        snap = json.loads(snap_file.read_text(encoding="utf-8"))
        assert snap.get("commit_sha"), f"Missing commit_sha provenance for {slug}"
        assert snap.get("content_sha256"), f"Missing content_sha256 for {slug}"

    stitch_caps = json.loads(
        (INGESTION_ROOT / "google-stitch" / "capabilities.json").read_text(encoding="utf-8")
    )
    assert len(stitch_caps["capabilities"]) == 10


def test_copyleft_boundaries_enforced_and_cross_repo_composition():
    # Verify GPL/AGPL repositories are flagged as blocked for direct source reuse
    for copyleft_slug in ("semgrep", "neo4j"):
        report = (INGESTION_ROOT / copyleft_slug / "INGESTION_REPORT.md").read_text(
            encoding="utf-8"
        )
        assert "BLOCKED_FOR_DIRECT_SOURCE_REUSE" in report

    # End-to-end cross-repo composition check: Autonomous Application Validation System
    validation_stack = [
        "playwright",
        "browser-use",
        "trivy",
        "promptfoo",
        "opentelemetry-collector",
        "dagger",
    ]
    composed = []
    for slug in validation_stack:
        snap = json.loads((INGESTION_ROOT / slug / "snapshot.json").read_text(encoding="utf-8"))
        report = (INGESTION_ROOT / slug / "INGESTION_REPORT.md").read_text(encoding="utf-8")
        assert "PERMISSIVE_REUSE_ELIGIBLE" in report, f"{slug} must be permissive for direct reuse"
        composed.append(
            {"slug": slug, "commit_sha": snap["commit_sha"], "files": snap["file_count"]}
        )

    assert len(composed) == len(validation_stack)
    assert all(len(c["commit_sha"]) >= 7 for c in composed)
