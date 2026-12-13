"""Unit tests for PR 4.2 — Workflow modeling."""

import pytest
from pydantic import ValidationError

from packages.workflow.modeling import (
    OwnershipRole,
    StateKind,
    TransitionKind,
    WorkflowDependency,
    WorkflowModel,
    WorkflowState,
    WorkflowTransition,
)


def _sample_workflow() -> WorkflowModel:
    return WorkflowModel(
        workflow_id="wf-onboarding",
        name="Customer Onboarding",
        owners=[
            OwnershipRole(owner_id="ops", role="Operations", team="Core Ops"),
            OwnershipRole(owner_id="sec", role="Security Reviewer", team="AppSec"),
        ],
        states=[
            WorkflowState(
                state_id="start", name="Submitted", kind=StateKind.INITIAL, owner_id="ops"
            ),
            WorkflowState(
                state_id="review", name="Security Review", kind=StateKind.DECISION, owner_id="sec"
            ),
            WorkflowState(
                state_id="fast_track",
                name="Fast Track Approval",
                kind=StateKind.INTERMEDIATE,
                owner_id="ops",
            ),
            WorkflowState(state_id="error", name="Verification Failed", kind=StateKind.EXCEPTION),
            WorkflowState(
                state_id="done", name="Activated", kind=StateKind.TERMINAL, owner_id="ops"
            ),
        ],
        transitions=[
            WorkflowTransition(
                transition_id="t1",
                from_state="start",
                to_state="review",
                kind=TransitionKind.NORMAL,
            ),
            WorkflowTransition(
                transition_id="t2",
                from_state="review",
                to_state="done",
                kind=TransitionKind.NORMAL,
                condition="approved == true",
            ),
            WorkflowTransition(
                transition_id="t3",
                from_state="start",
                to_state="fast_track",
                kind=TransitionKind.ALTERNATE,
                condition="tier == 'enterprise'",
            ),
            WorkflowTransition(
                transition_id="t4",
                from_state="fast_track",
                to_state="done",
                kind=TransitionKind.NORMAL,
            ),
            WorkflowTransition(
                transition_id="t5",
                from_state="review",
                to_state="error",
                kind=TransitionKind.EXCEPTION,
                exception_type="ComplianceFailure",
                owner_id="sec",
            ),
        ],
        dependencies=[
            WorkflowDependency(
                dependency_id="d1",
                source_state="start",
                target_state="review",
                dependency_type="data",
            )
        ],
    )


def test_valid_workflow_preserves_paths_and_queries() -> None:
    wf = _sample_workflow()
    assert wf.workflow_id == "wf-onboarding"
    assert len(wf.get_alternate_paths()) == 1
    assert wf.get_alternate_paths()[0].transition_id == "t3"

    assert len(wf.get_exception_paths()) == 1
    assert wf.get_exception_paths()[0].exception_type == "ComplianceFailure"

    assert len(wf.get_transitions_from("start")) == 2
    assert len(wf.get_dependencies_for("review")) == 1
    assert [s.state_id for s in wf.get_unowned_states()] == ["error"]


def test_missing_initial_or_terminal_state_fails() -> None:
    with pytest.raises(ValidationError, match="INITIAL"):
        WorkflowModel(
            workflow_id="wf-1",
            name="No Initial",
            states=[
                WorkflowState(state_id="s1", name="Mid", kind=StateKind.INTERMEDIATE),
                WorkflowState(state_id="s2", name="End", kind=StateKind.TERMINAL),
            ],
            transitions=[WorkflowTransition(transition_id="t1", from_state="s1", to_state="s2")],
        )

    with pytest.raises(ValidationError, match="TERMINAL"):
        WorkflowModel(
            workflow_id="wf-2",
            name="No Terminal",
            states=[
                WorkflowState(state_id="s1", name="Start", kind=StateKind.INITIAL),
                WorkflowState(state_id="s2", name="Mid", kind=StateKind.INTERMEDIATE),
            ],
            transitions=[WorkflowTransition(transition_id="t1", from_state="s1", to_state="s2")],
        )


def test_unknown_transition_state_fails() -> None:
    with pytest.raises(ValidationError, match="unknown to_state"):
        WorkflowModel(
            workflow_id="wf-bad-t",
            name="Bad Transition",
            states=[
                WorkflowState(state_id="s1", name="Start", kind=StateKind.INITIAL),
                WorkflowState(state_id="s2", name="End", kind=StateKind.TERMINAL),
            ],
            transitions=[
                WorkflowTransition(transition_id="t1", from_state="s1", to_state="missing")
            ],
        )


def test_exception_transition_requires_exception_type() -> None:
    with pytest.raises(ValidationError, match="exception_type"):
        WorkflowTransition(
            transition_id="t-err",
            from_state="s1",
            to_state="s2",
            kind=TransitionKind.EXCEPTION,
        )


def test_self_dependency_fails() -> None:
    with pytest.raises(ValidationError, match="depend on itself"):
        WorkflowDependency(
            dependency_id="d-self",
            source_state="s1",
            target_state="s1",
            dependency_type="sequential",
        )


def test_unknown_owner_fails_when_owners_defined() -> None:
    with pytest.raises(ValidationError, match="unknown owner_id"):
        WorkflowModel(
            workflow_id="wf-bad-owner",
            name="Bad Owner",
            owners=[OwnershipRole(owner_id="ops", role="Ops")],
            states=[
                WorkflowState(
                    state_id="s1", name="Start", kind=StateKind.INITIAL, owner_id="unknown"
                ),
                WorkflowState(state_id="s2", name="End", kind=StateKind.TERMINAL, owner_id="ops"),
            ],
            transitions=[WorkflowTransition(transition_id="t1", from_state="s1", to_state="s2")],
        )
