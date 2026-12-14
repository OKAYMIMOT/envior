"""Unit tests for PR 6.0 — Project-Aware Continuous Builder."""

from __future__ import annotations

from pathlib import Path

from packages.dscvrysrch.continuous_builder import (
    L3_VERIFIED_CAPABILITIES,
    WORKFLOW_STAGES,
    ContinuousBuilder,
    CriterionStatus,
    LoopLimits,
    ProjectBuildState,
    ProjectStateStore,
    StopReason,
)
from scripts import continuous_discovery_loop


def _make_builder(
    tmp_path: Path,
    limits: LoopLimits | None = None,
    stage_handlers: dict | None = None,
) -> ContinuousBuilder:
    store = ProjectStateStore(tmp_path / "builder_state")
    return ContinuousBuilder(
        state_store=store,
        repo_root=Path(__file__).resolve().parent.parent,
        limits=limits,
        stage_handlers=stage_handlers,
    )


def test_clean_project_full_cycle(tmp_path: Path) -> None:
    builder = _make_builder(tmp_path)
    state = builder.run(
        project_id="proj-clean",
        project_goal="Build an invoice reconciliation service",
        approved=True,
    )
    assert state.stop_reason == StopReason.VERIFIED_SUCCESS.value
    assert state.current_stage == "repair_or_complete"
    assert state.final_report is not None
    assert state.final_report["criteria_results"][0]["status"] == CriterionStatus.VERIFIED.value
    for stage in WORKFLOW_STAGES:
        assert state.stages[stage]["status"] == "completed"
    selected = state.stages["capability_selection"]["outputs"]["selected_capabilities"]
    assert set(L3_VERIFIED_CAPABILITIES).issubset(set(selected))


def test_hardcoded_prompt_regression(tmp_path: Path) -> None:
    loop_src = Path(continuous_discovery_loop.__file__).read_text(encoding="utf-8")
    assert "autonomous social media workflow bottlenecks" not in loop_src

    builder = _make_builder(tmp_path)
    state = builder.run(
        project_id="proj-custom",
        project_goal="Custom telemetry pipeline for edge devices",
        approved=True,
    )
    assert (
        state.stages["discovery"]["outputs"]["research_topic"]
        == "Custom telemetry pipeline for edge devices"
    )


def test_multiple_project_isolation(tmp_path: Path) -> None:
    builder = _make_builder(tmp_path)
    s1 = builder.run("proj-alpha", "Alpha goal", approved=True)
    s2 = builder.run("proj-beta", "Beta goal", approved=False)

    assert s1.project_id == "proj-alpha"
    assert s1.stop_reason == StopReason.VERIFIED_SUCCESS.value
    assert s2.project_id == "proj-beta"
    assert s2.stop_reason == StopReason.APPROVAL_REQUIRED.value
    assert (
        builder.state_store.load("proj-alpha").run_id
        != builder.state_store.load("proj-beta").run_id
    )


def test_intentional_defect_detection_and_bounded_repair(tmp_path: Path) -> None:
    attempts = {"count": 0}

    def flaky_test(state: ProjectBuildState) -> dict:
        attempts["count"] += 1
        if attempts["count"] == 1:
            return {
                "tests_passed": False,
                "test_refs": ["pytest://defect/1"],
                "log_refs": ["log://defect/1"],
            }
        return {
            "tests_passed": True,
            "test_refs": ["pytest://fixed/2"],
            "log_refs": ["log://fixed/2"],
        }

    builder = _make_builder(
        tmp_path,
        limits=LoopLimits(max_iterations=3),
        stage_handlers={"test": flaky_test},
    )
    state = builder.run("proj-repair", "Fix intentional defect", approved=True)
    assert state.stop_reason == StopReason.VERIFIED_SUCCESS.value
    assert len(state.repair_tasks) == 1
    assert len(state.attempts) == 2
    assert state.attempts[0]["verified"] is False
    assert state.attempts[1]["verified"] is True


def test_service_restart_and_resume(tmp_path: Path) -> None:
    builder1 = _make_builder(tmp_path)
    paused = builder1.run("proj-resume", "Resumable project", approved=False)
    assert paused.stop_reason == StopReason.APPROVAL_REQUIRED.value
    assert paused.current_stage == "approval"

    # Simulate service restart with a new ContinuousBuilder instance pointing to same store
    builder2 = _make_builder(tmp_path)
    resumed = builder2.run("proj-resume", "Resumable project", approved=True)
    assert resumed.stop_reason == StopReason.VERIFIED_SUCCESS.value
    assert resumed.run_id == paused.run_id


def test_budget_iteration_stop(tmp_path: Path) -> None:
    def always_fail_test(_state: ProjectBuildState) -> dict:
        return {"tests_passed": False, "test_refs": ["pytest://fail"], "log_refs": ["log://fail"]}

    builder = _make_builder(
        tmp_path,
        limits=LoopLimits(max_iterations=2),
        stage_handlers={"test": always_fail_test},
    )
    state = builder.run("proj-budget", "Exhaust iterations", approved=True)
    assert state.stop_reason == StopReason.BUDGET_EXHAUSTED.value
    assert state.iteration == 2


def test_approval_gate(tmp_path: Path) -> None:
    builder = _make_builder(tmp_path)
    state = builder.run("proj-gate", "Needs approval", approved=False)
    assert state.stop_reason == StopReason.APPROVAL_REQUIRED.value
    assert state.stages["implementation"]["status"] == "pending"


def test_cancellation(tmp_path: Path) -> None:
    builder = _make_builder(tmp_path)
    builder.initialize_or_resume("proj-cancel", "Cancel me", approved=True)
    builder.cancel("proj-cancel")
    state = builder.run("proj-cancel", "Cancel me", approved=True)
    assert state.stop_reason == StopReason.CANCELLED.value


def test_failed_partial_unverified_reporting(tmp_path: Path) -> None:
    def mixed_verification(state: ProjectBuildState) -> dict:
        return {
            "verified": True,
            "criteria_results": [
                {
                    "criterion_id": "AC-1",
                    "description": "Unit tests",
                    "status": CriterionStatus.VERIFIED.value,
                    "test_refs": ["pytest://unit"],
                    "source_revision": state.source_revision,
                },
                {
                    "criterion_id": "AC-2",
                    "description": "E2E",
                    "status": CriterionStatus.PARTIALLY_VERIFIED.value,
                    "test_refs": ["pytest://e2e"],
                    "source_revision": state.source_revision,
                },
                {
                    "criterion_id": "AC-3",
                    "description": "Security scan",
                    "status": CriterionStatus.UNVERIFIED.value,
                    "source_revision": state.source_revision,
                },
                {
                    "criterion_id": "AC-4",
                    "description": "Perf",
                    "status": CriterionStatus.FAILED.value,
                    "source_revision": state.source_revision,
                },
            ],
        }

    builder = _make_builder(
        tmp_path,
        stage_handlers={"independent_verification": mixed_verification},
    )
    state = builder.run("proj-report", "Mixed reporting", approved=True)
    statuses = [c["status"] for c in state.final_report["criteria_results"]]
    assert statuses == [
        CriterionStatus.VERIFIED.value,
        CriterionStatus.PARTIALLY_VERIFIED.value,
        CriterionStatus.UNVERIFIED.value,
        CriterionStatus.FAILED.value,
    ]
