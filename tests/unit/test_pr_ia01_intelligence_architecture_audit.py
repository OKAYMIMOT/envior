"""Unit tests for PR IA-01 — Existing Intelligence Architecture Audit."""

from __future__ import annotations

from pathlib import Path

from workers.intelligence.runtime_architecture_audit import (
    REQUIRED_L3_CAPABILITIES,
    BaselineTestSummary,
    ReuseDecision,
    SubsystemStatus,
    render_markdown_report,
    run_intelligence_architecture_audit,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_audit_verifies_all_inventoried_files_exist_on_disk() -> None:
    report = run_intelligence_architecture_audit(REPO_ROOT)

    assert report.pr_id == "IA-01"
    assert len(report.subsystems) == 8

    for sub in report.subsystems:
        assert sub.missing_files == [], f"Missing files in {sub.subsystem_id}: {sub.missing_files}"
        assert len(sub.existing_files_verified) == len(sub.files)
        assert sub.current_capabilities
        assert sub.known_limitations


def test_audit_reuses_all_required_l3_capabilities() -> None:
    report = run_intelligence_architecture_audit(REPO_ROOT)

    for cap in REQUIRED_L3_CAPABILITIES:
        assert cap in report.reused_l3_capabilities
        assert report.reused_l3_capabilities[cap]["maturity"] == "L3"


def test_audit_captures_qwen_inventory_and_policy_discrepancy() -> None:
    report = run_intelligence_architecture_audit(REPO_ROOT)
    qwen = report.qwen_inventory

    assert "qwen2.5-coder:7b" in qwen.registered_local_models
    assert qwen.allowed_planning_model == "gemini-neon-low"
    assert qwen.allowed_task_model == "gemini-hydrogen-low"
    assert "gemini-2.5-flash" in qwen.gateway_gemini_default_discrepancy
    assert len(qwen.missing_qwen_capabilities) >= 3
    assert len(report.specialist_systems) == 7
    assert "FRONTIER" in report.specialist_systems
    assert "GHOST" in report.specialist_systems


def test_audit_identifies_overlaps_gaps_and_reuse_decisions() -> None:
    report = run_intelligence_architecture_audit(REPO_ROOT)

    overlap_areas = {o.area for o in report.overlaps}
    assert {
        "Model Routing",
        "Secret Redaction",
        "Workflow State Machines",
        "Memory Stores",
    } <= overlap_areas

    gap_ids = {g.gap_id for g in report.gaps}
    assert len(gap_ids) >= 6

    decisions = {entry.decision for entry in report.reuse_matrix}
    assert ReuseDecision.EXTEND in decisions
    assert ReuseDecision.CONSOLIDATE in decisions
    assert ReuseDecision.BUILD_NEW in decisions

    statuses = {s.status for s in report.subsystems}
    assert SubsystemStatus.IMPLEMENTED in statuses
    assert SubsystemStatus.PARTIAL in statuses


def test_pr_dependency_graph_is_valid_acyclic_dag() -> None:
    report = run_intelligence_architecture_audit(REPO_ROOT)
    nodes = {n.pr_id: n for n in report.pr_dependency_graph}

    assert "IA-01" in nodes
    assert "IA-19" in nodes
    assert len(nodes) == 19
    assert nodes["IA-01"].dependencies == []

    # Verify all dependencies exist and graph has no cycles (topological sort)
    visited: set[str] = set()
    visiting: set[str] = set()

    def _visit(pr_id: str) -> None:
        assert pr_id not in visiting, f"Cycle detected at {pr_id}"
        if pr_id in visited:
            return
        visiting.add(pr_id)
        for dep in nodes[pr_id].dependencies:
            assert dep in nodes, f"Unknown dependency {dep} referenced by {pr_id}"
            _visit(dep)
        visiting.remove(pr_id)
        visited.add(pr_id)

    for pr_id in nodes:
        _visit(pr_id)

    assert len(visited) == 19


def test_render_markdown_report_contains_all_seven_deliverables() -> None:
    baseline = BaselineTestSummary(
        command="pytest (22 core intelligence suites)",
        suites_executed=22,
        passed=123,
        failed=0,
        skipped=0,
        errors=0,
        duration_seconds=18.19,
        known_failures=[],
    )
    report = run_intelligence_architecture_audit(REPO_ROOT, baseline_tests=baseline)
    md = render_markdown_report(report)

    for heading in (
        "## 1. Existing Architecture Inventory",
        "## 2. Reuse-versus-Extension Matrix",
        "## 3. Dependency Diagram",
        "## 4. Gap Analysis & Overlapping Components",
        "## 5. Technical Implementation Plan",
        "## 6. Risk Register",
        "## 7. Baseline Test Report",
    ):
        assert heading in md

    assert "```mermaid" in md
    assert "123" in md
    assert "IA_01 --> IA_02" in md
    assert "IA_01 --> IA_05" in md
