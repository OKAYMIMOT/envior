"""Unit tests for PR 1.3 — Phase 0 — Audit and baseline (LM-01)."""

from __future__ import annotations

from pathlib import Path

from workers.intelligence.local_model_audit import (
    INITIAL_SPECIALIST_PROFILES,
    PR_CODE,
    render_local_model_audit_markdown,
    run_local_model_architecture_audit,
)
from workers.intelligence.runtime_architecture_audit import (
    REQUIRED_L3_CAPABILITIES,
    ReuseDecision,
    SubsystemStatus,
)


def test_audit_report_reuses_all_required_l3_capabilities() -> None:
    report = run_local_model_architecture_audit()
    assert report.pr_code == PR_CODE
    assert report.exit_gate_passed is True
    for cap in REQUIRED_L3_CAPABILITIES:
        assert cap in report.reused_l3_capabilities


def test_audit_inventory_verifies_existing_envior_files() -> None:
    report = run_local_model_architecture_audit()
    assert len(report.inventory) >= 10

    by_id = {item.component_id: item for item in report.inventory}
    assert by_id["lm_gateway"].status == SubsystemStatus.IMPLEMENTED
    assert by_id["lm_gateway"].missing_files == []
    assert by_id["lm_qwen_support"].status == SubsystemStatus.IMPLEMENTED
    assert by_id["lm_session_handling"].status == SubsystemStatus.IMPLEMENTED
    assert by_id["lm_hardware_monitoring"].status == SubsystemStatus.IMPLEMENTED
    assert by_id["lm_memory"].status == SubsystemStatus.IMPLEMENTED


def test_audit_inventory_flags_missing_files_on_empty_repo(tmp_path: Path) -> None:
    report = run_local_model_architecture_audit(repo_root=tmp_path)
    assert all(item.status == SubsystemStatus.MISSING for item in report.inventory)
    assert all(len(item.verified_files) == 0 for item in report.inventory)
    assert any("Missing components detected" in note for note in report.exit_gate_notes)


def test_reuse_matrix_enforces_no_undocumented_duplication() -> None:
    report = run_local_model_architecture_audit()
    assert len(report.reuse_matrix) >= 10
    for entry in report.reuse_matrix:
        assert entry.rationale.strip() != ""
        assert entry.decision in {
            ReuseDecision.REUSE_AS_IS,
            ReuseDecision.EXTEND,
            ReuseDecision.CONSOLIDATE,
            ReuseDecision.BUILD_NEW,
        }
    # Phase 0 audit should reuse/extend existing modules rather than proposing duplicate rebuilds
    assert all(entry.decision != ReuseDecision.BUILD_NEW for entry in report.reuse_matrix)


def test_baseline_benchmark_does_not_fabricate_qualifications() -> None:
    report = run_local_model_architecture_audit()
    bm = report.baseline_benchmark
    assert bm.total_ram_gb == 32.0
    assert bm.base_registry_model_count > 0
    assert len(bm.qwen_registered_models) > 0
    assert bm.specialist_profiles_defined == list(INITIAL_SPECIALIST_PROFILES)
    assert bm.specialist_profiles_qualified == 0
    assert bm.measured_live_inference_runs == 0
    assert len(bm.limitations) >= 2


def test_render_markdown_contains_required_sections() -> None:
    report = run_local_model_architecture_audit()
    md = render_local_model_audit_markdown(report)
    assert "# PR 1.3 — Phase 0 — Audit and baseline (LM-01)" in md
    assert "## 1. Component Inventory" in md
    assert "## 2. Reuse / Extend / Replace Matrix" in md
    assert "## 3. Baseline Benchmark Report" in md
    assert "instructor-data-models" in md
