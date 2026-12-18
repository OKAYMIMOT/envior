"""Unit tests for ENVIOR autonomous runner intelligence, PR extraction, and target detection."""

from __future__ import annotations

from pathlib import Path

from scripts.envior_autonomous_runner import (
    _detect_target_mode,
    _extract_pr_code,
    _extract_prs,
    _find_existing_external_repo,
    _group_prs_by_phase,
    _is_pr_already_merged,
)


def test_extracts_all_15_lm_prs_without_truncation() -> None:
    roadmap = Path(
        r"C:\Users\miles\ENVIOR\project-inbox\roadmap\ENVIOR_SPECIALIZED_LOCAL_MODEL_SYSTEM_ROADMAP.md"
    )
    if not roadmap.exists():
        return
    md = roadmap.read_text(encoding="utf-8")
    prs = _extract_prs(md)
    codes = [_extract_pr_code(p) for p in prs]
    assert len(prs) == 15
    assert codes == [f"LM-{i:02d}" for i in range(1, 16)]

    grouped = _group_prs_by_phase(prs, md)
    phase_names = [p for p, _ in grouped]
    assert phase_names == ["0", "1", "2", "3", "4", "5"]


def test_smart_target_mode_detection() -> None:
    assert _detect_target_mode("envior-uiux-roadmap", "") == "self_upgrade"
    assert (
        _detect_target_mode(
            "local-ai-upgrade",
            "# Local Model System\nTransform ENVIOR's existing model gateway in apps/control-plane",
        )
        == "self_upgrade"
    )
    assert (
        _detect_target_mode(
            "medlit-citation-workbench",
            "# MedLit Citation Workbench\nA standalone clinical literature citation app.",
        )
        == "workspace_project"
    )


def test_pr_already_merged_precision() -> None:
    git_log = "a218813 feat(intelligence): PR 1.12 — LM-07 — Specialist Model Router\n"
    assert _is_pr_already_merged("LM-07 — Specialist Model Router", git_log) is True
    assert _is_pr_already_merged("LM-08 — Agent-to-Specialist Binding", git_log) is False
    # Generic fallback PR 1.1 must not falsely match unrelated commits
    assert _is_pr_already_merged("PR 1.1 — Brand New Feature", "abc123 PR 1.1 old stuff") is False


def test_prefixed_slug_resolves_to_real_project_repo() -> None:
    harborlight_repo = Path(r"C:\Users\miles\harborlight")
    if harborlight_repo.is_dir() and (harborlight_repo / ".git").exists():
        assert _find_existing_external_repo("harborlight-big-bear-food-bank1") == harborlight_repo
        assert _find_existing_external_repo("harborlight") == harborlight_repo
    filmbrain_repo = Path(r"C:\Users\miles\filmbrain")
    if filmbrain_repo.is_dir() and (filmbrain_repo / ".git").exists():
        assert _find_existing_external_repo("filmbrain-mac-fix") == filmbrain_repo
