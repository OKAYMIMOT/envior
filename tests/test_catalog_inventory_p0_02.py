"""Unit tests for P0-02: Live catalog inventory and repository reconciliation."""

from __future__ import annotations

import csv
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from workers.intelligence.catalog_inventory import (
    RECONCILIATION_TARGETS,
    VALID_RECONCILIATION_STATUSES,
    cluster_similar_capabilities,
    export_inventory,
    inspect_ingestion_dir,
    normalize_repo_key,
    reconcile_catalog,
)


def _write_repo_fixture(
    root: Path,
    slug: str,
    *,
    repo_url: str,
    commit_sha: str = "196a3b98251a45c16ca567217b0551cc7cfb7ed8",
    snapshot_id: str = "snap_1234567890abcdef",
    license_spdx: str = "MIT",
    tests_passed: bool = False,
    maturity: str = "L1",
    capabilities: list[dict] | None = None,
    corrupt_snapshot: bool = False,
) -> Path:
    repo_dir = root / slug
    repo_dir.mkdir(parents=True, exist_ok=True)

    if corrupt_snapshot:
        (repo_dir / "snapshot.json").write_text("{invalid json", encoding="utf-8")
        return repo_dir

    (repo_dir / "snapshot.json").write_text(
        json.dumps(
            {
                "snapshot_id": snapshot_id,
                "repo_url": repo_url,
                "commit_sha": commit_sha,
                "content_sha256": "abc123",
                "file_count": 42,
                "licenses": [{"path": "LICENSE", "spdx_id": license_spdx}],
            }
        ),
        encoding="utf-8",
    )
    (repo_dir / "software_dna_summary.json").write_text(
        json.dumps({"module_count": 12, "dependency_edge_count": 34}),
        encoding="utf-8",
    )
    (repo_dir / "runtime_report.json").write_text(
        json.dumps(
            {
                "tests_discovered": 5 if tests_passed else 0,
                "tests_executed": tests_passed,
                "tests_passed": tests_passed,
                "unrun_reason": None if tests_passed else "no_tests_discovered",
                "maturity_score": maturity,
                "discovery": {
                    "test_frameworks": ["pytest"] if tests_passed else [],
                    "runtime_requirements": ["python3.11"],
                },
            }
        ),
        encoding="utf-8",
    )
    caps = (
        capabilities
        if capabilities is not None
        else [
            {
                "name": "auth",
                "level": "subsystem",
                "source_paths": ["src/auth/service.py", "src/auth/tokens.py"],
                "dependency_closure": ["pydantic", "jose"],
            }
        ]
    )
    (repo_dir / "capabilities.json").write_text(json.dumps(caps), encoding="utf-8")
    return repo_dir


def test_normalize_repo_key_handles_urls_and_slugs() -> None:
    assert normalize_repo_key("https://github.com/temporalio/temporal.git") == (
        "temporalio/temporal",
        "https://github.com/temporalio/temporal",
    )
    assert normalize_repo_key("OpenHands/OpenHands") == (
        "openhands/openhands",
        "https://github.com/OpenHands/OpenHands",
    )


def test_reconcile_catalog_classifies_all_statuses(tmp_path: Path) -> None:
    _write_repo_fixture(
        tmp_path,
        "temporal",
        repo_url="https://github.com/temporalio/temporal",
        tests_passed=True,
        maturity="L3",
    )
    _write_repo_fixture(
        tmp_path,
        "kestra",
        repo_url="https://github.com/kestra-io/kestra",
        tests_passed=False,
        maturity="L1",
    )
    _write_repo_fixture(
        tmp_path,
        "langfuse",
        repo_url="https://github.com/langfuse/langfuse",
        corrupt_snapshot=True,
    )

    targets = (
        "temporalio/temporal",
        "kestra-io/kestra",
        "langfuse/langfuse",
        "qdrant/qdrant",
    )
    inventory = reconcile_catalog(tmp_path, targets=targets)
    by_target = {row["target"]: row for row in inventory["reconciliation"]}

    assert by_target["temporalio/temporal"]["status"] == "present_verified"
    assert by_target["temporalio/temporal"]["validated_capabilities_count"] == 1
    assert by_target["temporalio/temporal"]["commit_sha"] is not None

    assert by_target["kestra-io/kestra"]["status"] == "present_unverified"
    assert by_target["kestra-io/kestra"]["validated_capabilities_count"] == 0

    assert by_target["langfuse/langfuse"]["status"] == "failed"
    assert by_target["qdrant/qdrant"]["status"] == "missing"

    for row in inventory["reconciliation"]:
        assert row["status"] in VALID_RECONCILIATION_STATUSES


def test_duplicate_repositories_detected_without_deleting_records(tmp_path: Path) -> None:
    _write_repo_fixture(
        tmp_path,
        "temporal_a",
        repo_url="https://github.com/temporalio/temporal",
        tests_passed=True,
        maturity="L3",
    )
    _write_repo_fixture(
        tmp_path,
        "temporal_b",
        repo_url="https://github.com/temporalio/temporal",
        tests_passed=False,
        maturity="L1",
    )

    inventory = reconcile_catalog(tmp_path, targets=("temporalio/temporal",))
    assert inventory["summary"]["duplicate_repositories_count"] == 1
    assert len(inventory["repositories"]) == 2
    dups = [r for r in inventory["repositories"] if r.get("duplicate_of")]
    assert len(dups) == 1
    assert dups[0]["duplicate_of"] == "temporal_a"


def test_cluster_similar_capabilities_preserves_distinct_implementations(tmp_path: Path) -> None:
    _write_repo_fixture(
        tmp_path,
        "repo_one",
        repo_url="https://github.com/org/repo-one",
        capabilities=[
            {
                "name": "auth-service",
                "level": "subsystem",
                "source_paths": ["auth/main.py"],
                "dependency_closure": ["fastapi"],
            }
        ],
    )
    _write_repo_fixture(
        tmp_path,
        "repo_two",
        repo_url="https://github.com/org/repo-two",
        capabilities=[
            {
                "name": "auth_service",
                "level": "subsystem",
                "source_paths": ["pkg/auth.go"],
                "dependency_closure": ["net/http"],
            }
        ],
    )

    records = [
        inspect_ingestion_dir(tmp_path / "repo_one"),
        inspect_ingestion_dir(tmp_path / "repo_two"),
    ]
    clusters, overlaps = cluster_similar_capabilities(records)

    assert len(clusters) == 1
    assert clusters[0]["member_count"] == 2
    assert set(clusters[0]["repositories"]) == {"org/repo-one", "org/repo-two"}
    assert len(overlaps) == 1
    assert overlaps[0]["relationship"] == "similar_capability_preserved"


def test_stale_detection_and_export_formats(tmp_path: Path) -> None:
    ingest_dir = tmp_path / "ingestion"
    out_dir = tmp_path / "out"
    _write_repo_fixture(
        ingest_dir,
        "temporal",
        repo_url="https://github.com/temporalio/temporal",
        tests_passed=True,
        maturity="L3",
    )

    future_now = datetime.now(tz=UTC) + timedelta(days=45)
    inventory = reconcile_catalog(
        ingest_dir,
        targets=("temporalio/temporal",),
        stale_after_days=30,
        now=future_now,
    )
    assert inventory["repositories"][0]["stale"] is True

    outputs = export_inventory(inventory, out_dir)
    assert outputs["json"].exists()
    assert outputs["csv"].exists()
    assert outputs["markdown"].exists()

    loaded_json = json.loads(outputs["json"].read_text(encoding="utf-8"))
    assert loaded_json["work_package"] == "P0-02"

    with outputs["csv"].open("r", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 1
    assert rows[0]["status"] == "present_verified"

    md_text = outputs["markdown"].read_text(encoding="utf-8")
    assert "P0-02" in md_text
    assert "temporalio/temporal" in md_text
    assert len(RECONCILIATION_TARGETS) == 20
