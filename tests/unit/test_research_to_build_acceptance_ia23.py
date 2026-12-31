"""Tests for PR IA-23: Autonomous Research-to-Build Acceptance Workflow."""

from __future__ import annotations

from pathlib import Path

from packages.common_models.research_to_build_acceptance import AcceptanceStage
from workers.intelligence.research_to_build_acceptance import (
    AutonomousResearchToBuildWorkflow,
)


def test_full_20_step_acceptance_workflow_with_repair(tmp_path: Path) -> None:
    """Proves all 20 steps and all 11 acceptance criteria pass end-to-end with real pytest + repair."""
    wf = AutonomousResearchToBuildWorkflow(
        checkpoint_dir=tmp_path / "checkpoints",
        workspace_root=tmp_path / "isolated_ws",
    )
    report = wf.run(
        objective="Investigate and build a structured circuit breaker capability for ENVIOR",
        capability_name="structured-circuit-breaker",
        inject_initial_defect=True,
    )

    assert report.status == "passed"
    assert len(set(report.stages_completed)) == len(AcceptanceStage)

    # Evidence & research
    assert len(report.evidence_sources) >= 2
    assert all(e.verified and len(e.content_sha256) == 64 for e in report.evidence_sources)
    assert any(c.recommended for c in report.comparisons)

    # Qwen routing & shared model sessions
    assert len(report.agent_assignments) == 5
    assert all(a.qwen_model.startswith("qwen") for a in report.agent_assignments)
    assert len(report.shared_session_ids) >= 1
    assert any(a.shared_session for a in report.agent_assignments)

    # Tool permission enforcement (both allowed and denied recorded)
    assert any(a.allowed for a in report.tool_audits)
    assert any(not a.allowed and a.tool_name == "workspace_write" for a in report.tool_audits)

    # Real pytest execution + autonomous repair loop
    assert len(report.test_executions) == 2
    assert report.test_executions[0].passed is False
    assert report.test_executions[0].exit_code != 0
    assert report.repair_performed is True
    assert report.test_executions[1].passed is True
    assert report.test_executions[1].exit_code == 0

    # Independent security & quality evaluation
    assert report.security_evaluation is not None
    assert report.security_evaluation.passed is True
    assert report.security_evaluation.sandbox_enforced is True

    # Provenance memory & subsequent task improvement
    assert len(report.recorded_memory_ids) == 1
    assert report.subsequent_task_benchmark is not None
    assert report.subsequent_task_benchmark.improved is True
    assert (
        report.subsequent_task_benchmark.assisted_tokens
        < report.subsequent_task_benchmark.baseline_tokens
    )
    assert report.recorded_memory_ids[0] in report.subsequent_task_benchmark.retrieved_memory_ids

    # All 11 acceptance criteria verified
    assert len(report.acceptance_criteria_met) == 11
    assert all(report.acceptance_criteria_met.values())


def test_workflow_checkpoint_persistence_and_recovery(tmp_path: Path) -> None:
    """Proves the workflow persists checkpoints and recovers cleanly after interruption."""
    ckpt_dir = tmp_path / "checkpoints"
    ws_dir = tmp_path / "ws"
    wf_id = "ia23-recovery-test"

    # Run until stage 9 (handoff) and simulate interruption
    wf1 = AutonomousResearchToBuildWorkflow(checkpoint_dir=ckpt_dir, workspace_root=ws_dir)
    partial = wf1.run(
        objective="Research and build circuit breaker with recovery",
        capability_name="structured-circuit-breaker",
        workflow_id=wf_id,
        stop_after_stage=AcceptanceStage.TRANSFER_HANDOFF,
    )
    assert partial.status == "paused"
    assert partial.checkpoint is not None
    assert partial.checkpoint.last_completed_stage == AcceptanceStage.TRANSFER_HANDOFF

    # Recover in a fresh workflow instance using the persisted checkpoint
    wf2 = AutonomousResearchToBuildWorkflow(checkpoint_dir=ckpt_dir, workspace_root=ws_dir)
    loaded = wf2.load_checkpoint(wf_id)
    assert loaded is not None
    assert loaded.workflow_id == wf_id
    assert AcceptanceStage.TRANSFER_HANDOFF in loaded.completed_stages

    final = wf2.run(
        objective="Research and build circuit breaker with recovery",
        capability_name="structured-circuit-breaker",
        workflow_id=wf_id,
        inject_initial_defect=False,
    )
    assert final.status == "passed"
    assert final.handoff_id == loaded.state_snapshot["handoff_id"]
    assert final.repair_performed is False
    assert len(final.test_executions) == 1
    assert final.test_executions[0].passed is True
