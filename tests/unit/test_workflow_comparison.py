"""Unit tests for PR 4.4 — Workflow comparison."""

from packages.workflow.comparison import (
    ComparisonScope,
    EquivalenceStatus,
    ScopedWorkflow,
    WorkflowContext,
    compare_workflows,
)
from packages.workflow.modeling import (
    OwnershipRole,
    StateKind,
    TransitionKind,
    WorkflowModel,
    WorkflowState,
    WorkflowTransition,
)


def _build_workflow(
    workflow_id: str,
    review_kind: StateKind = StateKind.DECISION,
    review_blocking: bool = True,
    owner_role: str = "Reviewer",
    include_exception: bool = True,
) -> WorkflowModel:
    states = [
        WorkflowState(state_id="s1", name="Submit", kind=StateKind.INITIAL),
        WorkflowState(
            state_id="s2",
            name="Review",
            kind=review_kind,
            is_blocking=review_blocking,
            owner_id="o1",
        ),
        WorkflowState(state_id="s3", name="Complete", kind=StateKind.TERMINAL),
    ]
    transitions = [
        WorkflowTransition(
            transition_id="t1",
            from_state="s1",
            to_state="s2",
            kind=TransitionKind.NORMAL,
        ),
        WorkflowTransition(
            transition_id="t2",
            from_state="s2",
            to_state="s3",
            kind=TransitionKind.NORMAL,
        ),
    ]
    if include_exception:
        states.append(
            WorkflowState(state_id="s4", name="Rejected", kind=StateKind.EXCEPTION)
        )
        transitions.append(
            WorkflowTransition(
                transition_id="t3",
                from_state="s2",
                to_state="s4",
                kind=TransitionKind.EXCEPTION,
                exception_type="validation_failed",
            )
        )
    return WorkflowModel(
        workflow_id=workflow_id,
        name=f"Workflow {workflow_id}",
        owners=[OwnershipRole(owner_id="o1", role=owner_role)],
        states=states,
        transitions=transitions,
    )


def test_structurally_equivalent_workflows_across_orgs():
    left = ScopedWorkflow(
        workflow=_build_workflow("wf-left"),
        context=WorkflowContext(organization="OrgA", domain="fintech"),
    )
    right = ScopedWorkflow(
        workflow=_build_workflow("wf-right"),
        context=WorkflowContext(organization="OrgB", domain="healthcare"),
    )

    result = compare_workflows(left, right)

    assert result.scope_compatible is True
    assert result.equivalent_count == 4
    assert result.superficial_matches_rejected == 0
    assert result.similarity_score == 1.0
    assert any("organization: OrgA vs OrgB" in d for d in result.context_differences)
    assert any("domain: fintech vs healthcare" in d for d in result.context_differences)


def test_superficial_label_match_is_rejected():
    left = ScopedWorkflow(
        workflow=_build_workflow(
            "wf-left",
            review_kind=StateKind.DECISION,
            review_blocking=True,
            owner_role="Security Reviewer",
            include_exception=True,
        ),
        context=WorkflowContext(organization="OrgA", domain="fintech"),
    )
    right = ScopedWorkflow(
        workflow=_build_workflow(
            "wf-right",
            review_kind=StateKind.INTERMEDIATE,
            review_blocking=False,
            owner_role="Bot",
            include_exception=False,
        ),
        context=WorkflowContext(organization="OrgB", domain="fintech"),
    )

    result = compare_workflows(left, right)

    assert result.superficial_matches_rejected == 1
    review_alignment = next(a for a in result.alignments if a.left_name == "Review")
    assert review_alignment.label_similar is True
    assert review_alignment.structurally_equivalent is False
    assert review_alignment.equivalence_status == EquivalenceStatus.SUPERFICIAL_LABEL_MATCH
    assert len(review_alignment.reasons) >= 3
    assert result.similarity_score < 1.0
    assert result.unmatched_left_states == ["s4"]


def test_scope_controls_enforce_domain_org_and_constraints():
    left = ScopedWorkflow(
        workflow=_build_workflow("wf-left"),
        context=WorkflowContext(
            organization="OrgA",
            domain="fintech",
            constraints=["soc2"],
        ),
    )
    right = ScopedWorkflow(
        workflow=_build_workflow("wf-right"),
        context=WorkflowContext(
            organization="OrgB",
            domain="healthcare",
            constraints=["hipaa"],
        ),
    )

    scope = ComparisonScope(
        require_same_domain=True,
        require_same_organization=True,
        required_constraints=["soc2"],
    )
    result = compare_workflows(left, right, scope=scope)

    assert result.scope_compatible is False
    assert "missing_required_constraint: soc2" in result.context_differences
