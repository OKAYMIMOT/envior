"""Unit tests for PR 1.4 (LM-01) — Existing Model and Agent Architecture Audit."""

from __future__ import annotations

from pathlib import Path

from workers.intelligence.local_model_architecture_audit import (
    INITIAL_SPECIALIST_PROFILES,
    LM01_PR_ID,
    MatrixAction,
    run_local_model_architecture_audit,
)
from workers.intelligence.runtime_architecture_audit import (
    REQUIRED_L3_CAPABILITIES,
    SubsystemStatus,
)


def test_lm01_audit_inventories_all_13_domains_with_verified_files() -> None:
    report = run_local_model_architecture_audit()

    assert report.pr_id == LM01_PR_ID
    assert len(report.subsystems) == 13
    # Every audited subsystem in the live repo must have at least one verified file
    for sub in report.subsystems:
        assert sub.existing_files_verified, f"No verified files for {sub.subsystem_id}"
        assert sub.status in (SubsystemStatus.IMPLEMENTED, SubsystemStatus.PARTIAL)


def test_lm01_reuses_all_required_l3_capabilities() -> None:
    report = run_local_model_architecture_audit()

    assert tuple(report.reused_l3_capabilities) == REQUIRED_L3_CAPABILITIES


def test_lm01_reuse_replace_matrix_passes_no_duplication_exit_gate() -> None:
    report = run_local_model_architecture_audit()

    assert report.exit_gate_passed is True
    target_prs = {entry.target_pr for entry in report.reuse_replace_matrix}
    for num in range(2, 15):
        assert f"LM-{num:02d}" in target_prs

    for entry in report.reuse_replace_matrix:
        assert entry.duplication_proposed is False
        assert entry.existing_modules
        assert entry.rationale.strip()
        assert entry.action in (
            MatrixAction.REUSE,
            MatrixAction.EXTEND,
            MatrixAction.CONSOLIDATE,
        )


def test_lm01_specialist_profiles_never_claim_unbenchmarked_qualification() -> None:
    report = run_local_model_architecture_audit()

    assert len(report.specialist_profiles) == len(INITIAL_SPECIALIST_PROFILES) == 8
    for profile in report.specialist_profiles:
        assert profile.qualified_model_id is None
        assert profile.qualification_status == "unbenchmarked"
        assert profile.benchmark_evidence_present is False


def test_lm01_baseline_benchmark_report_captures_hardware_and_policy() -> None:
    report = run_local_model_architecture_audit()
    baseline = report.baseline_benchmark

    assert baseline.total_ram_gb == 32.0
    assert baseline.is_integrated_gpu is True
    assert baseline.max_concurrent_local_models_default == 1
    assert baseline.benchmark_suite_exists is True
    assert baseline.live_qwen_benchmarks_executed is False
    assert baseline.allowed_planning_model in baseline.allowed_remote_models
    assert baseline.allowed_task_model in baseline.allowed_remote_models


def test_lm01_missing_repo_root_marks_subsystems_missing(tmp_path: Path) -> None:
    report = run_local_model_architecture_audit(repo_root=tmp_path)

    counts = report.summary_counts()
    assert counts[SubsystemStatus.MISSING.value] == len(report.subsystems)
    assert report.baseline_benchmark.benchmark_suite_exists is False


def test_lm01_markdown_rendering_includes_inventory_and_matrix() -> None:
    report = run_local_model_architecture_audit()
    md = report.to_markdown()

    assert LM01_PR_ID in md
    assert "## Subsystem Inventory" in md
    assert "## Reuse / Extend / Replace Matrix" in md
    assert "LM-02" in md
    assert "LM-14" in md
