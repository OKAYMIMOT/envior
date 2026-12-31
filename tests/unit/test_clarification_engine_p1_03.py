"""Unit tests for P1-03: Consequential clarification engine."""

from __future__ import annotations

from workers.foundry.clarification_engine import (
    BenchmarkCase,
    ConsequentialClarificationEngine,
    ImpactDimension,
    ImpactEstimate,
    ProvenanceSource,
    UnknownCandidate,
    UnknownStatus,
    evaluate_clarification_benchmark,
)


def test_skips_questions_already_answered_in_brief_or_state() -> None:
    engine = ConsequentialClarificationEngine()
    session = engine.analyze(
        session_id="sess-1",
        project_name="InventoryHub",
        brief="Build a multi-tenant inventory app with RBAC and Postgres storage.",
        project_state={"billing_integration": "stripe"},
    )
    asked_keys = {q.key for g in session.question_groups for q in g.questions}
    assert "tenancy_model" not in asked_keys
    assert "auth_strategy" not in asked_keys
    assert "data_persistence" not in asked_keys
    assert "billing_integration" not in asked_keys

    decided_by_key = {d.key: d for d in session.decisions}
    assert decided_by_key["tenancy_model"].provenance.source_type == ProvenanceSource.BRIEF
    assert (
        decided_by_key["billing_integration"].provenance.source_type
        == ProvenanceSource.PROJECT_STATE
    )
    assert not session.is_blocked


def test_does_not_block_on_optional_details_and_discloses_safe_defaults() -> None:
    engine = ConsequentialClarificationEngine()
    optional_only = [
        UnknownCandidate(
            unknown_id="opt-1",
            key="pagination_style",
            question="Cursor or offset pagination?",
            topic="api_ergonomics",
            is_optional=True,
            safe_default="offset_limit",
            default_rationale="Offset/limit is sufficient for standard lists.",
            impact=ImpactEstimate(architecture=0.1, acceptance=0.2),
        ),
        UnknownCandidate(
            unknown_id="opt-2",
            key="ui_color_theme",
            question="Light or dark mode?",
            topic="ux_polish",
            is_optional=True,
            safe_default="system_default",
            default_rationale="Respect user OS theme preference.",
            impact=ImpactEstimate(acceptance=0.1),
        ),
    ]
    session = engine.analyze(
        session_id="sess-opt",
        project_name="QuickApp",
        brief="Simple task tracker.",
        candidates=optional_only,
    )
    assert session.total_questions_asked == 0
    assert not session.is_blocked
    assert len(session.assumptions) == 2
    assert all(a.disclosed for a in session.assumptions)
    assert all(
        a.provenance.source_type == ProvenanceSource.SAFE_DEFAULT for a in session.assumptions
    )


def test_identifies_architecture_changing_ambiguity_and_ranks_and_groups() -> None:
    engine = ConsequentialClarificationEngine(max_questions_per_batch=3)
    session = engine.analyze(
        session_id="sess-arch",
        project_name="CorePlatform",
        brief="Build a core platform for managing records.",
    )
    assert session.is_blocked
    assert "tenancy_model" in session.architecture_changing_ambiguities
    assert "auth_strategy" in session.architecture_changing_ambiguities
    assert "data_persistence" in session.architecture_changing_ambiguities
    assert session.total_questions_asked <= 3

    # Verify groups are ordered by max_impact descending
    group_impacts = [g.max_impact for g in session.question_groups]
    assert group_impacts == sorted(group_impacts, reverse=True)

    # Verify architecture-changing questions carry the right metadata
    all_qs = [q for g in session.question_groups for q in g.questions]
    assert all(q.changes_architecture for q in all_qs)
    assert all(ImpactDimension.ARCHITECTURE in q.affected_dimensions for q in all_qs)


def test_records_user_answer_and_decision_provenance() -> None:
    engine = ConsequentialClarificationEngine()
    session = engine.analyze(
        session_id="sess-ans",
        project_name="CorePlatform",
        brief="Build a record management service.",
    )
    before_count = session.total_questions_asked
    decision = engine.record_answer(
        session=session,
        unknown_id="unk-tenancy",
        answer_value="multi_tenant_row_level",
        actor="architect@example.com",
        rationale="Enterprise customers require strict row-level isolation.",
    )
    assert decision.key == "tenancy_model"
    assert decision.value == "multi_tenant_row_level"
    assert decision.provenance.source_type == ProvenanceSource.USER_ANSWER
    assert decision.provenance.actor == "architect@example.com"
    assert session.project_state["tenancy_model"] == "multi_tenant_row_level"
    assert session.total_questions_asked == before_count - 1


def test_reopens_clarification_when_new_fact_invalidates_assumption() -> None:
    engine = ConsequentialClarificationEngine()
    session = engine.analyze(
        session_id="sess-reopen",
        project_name="FeedApp",
        brief="Build a multi-tenant feed with RBAC and Postgres.",
    )
    # pagination_style was assumed as offset_limit with trigger 'million_row_feeds'
    assert any(a.key == "pagination_style" for a in session.assumptions)

    reopened = engine.reopen_on_new_fact(
        session=session,
        fact_key="million_row_feeds",
        fact_value=True,
        source_ref="prd_update_v2",
    )
    assert len(reopened) == 1
    assert reopened[0].key == "pagination_style"
    assert reopened[0].is_blocking is True
    assert "prd_update_v2" in session.audit_log[-1].source_ref

    pag_assumption = next(a for a in session.assumptions if a.key == "pagination_style")
    assert pag_assumption.status == UnknownStatus.INVALIDATED
    assert session.is_blocked


def test_benchmark_measures_user_effort_and_missed_critical_unknowns() -> None:
    cases = [
        BenchmarkCase(
            case_id="c1",
            project_name="BlankApp",
            brief="Build an internal operations tool.",
            expected_critical_unknown_keys=["tenancy_model", "auth_strategy", "data_persistence"],
            expected_optional_unknown_keys=["pagination_style", "ui_color_theme"],
        ),
        BenchmarkCase(
            case_id="c2",
            project_name="SpecifiedApp",
            brief="Build a single-tenant app using Postgres and OAuth2.",
            expected_critical_unknown_keys=[],
            expected_optional_unknown_keys=["pagination_style", "ui_color_theme"],
        ),
    ]
    report = evaluate_clarification_benchmark(cases)
    assert report.total_cases == 2
    assert report.missed_critical_unknown_count == 0
    assert report.missed_critical_unknown_rate == 0.0
    assert report.critical_recall == 1.0
    assert report.auto_resolved_optional_rate == 1.0
    assert report.provenance_completeness_rate == 1.0
    assert 0.0 <= report.user_effort_score <= 1.0
