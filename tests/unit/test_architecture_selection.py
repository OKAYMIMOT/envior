"""Unit tests for PR 12.3 — Architecture selection."""

from __future__ import annotations

from workers.foundry.architecture_selection import (
    ArchitectureAlternative,
    SelectionPolicy,
    select_architecture,
)


def test_select_architecture_picks_highest_scoring_eligible_and_records_rationale():
    requirements = ["structured_extraction", "vector_search", "email_delivery"]
    alternatives = [
        ArchitectureAlternative(
            alternative_id="alt-minimal",
            name="Minimal Stack",
            capabilities=["instructor-data-models"],
            satisfies_requirements=["structured_extraction"],
            estimated_cost_tier="low",
            risk_level="low",
        ),
        ArchitectureAlternative(
            alternative_id="alt-l3-reused",
            name="L3 Reused Foundry Stack",
            capabilities=[
                "instructor-container-blueprint",
                "instructor-data-models",
                "qdrant-client-data-models",
                "resend-python-container-blueprint",
            ],
            satisfies_requirements=requirements,
            estimated_cost_tier="low",
            risk_level="low",
        ),
    ]

    result = select_architecture(requirements, alternatives)

    assert result.selected_alternative_id == "alt-l3-reused"
    assert result.selected_name == "L3 Reused Foundry Stack"
    assert result.requires_human_approval is False
    assert result.approval_status == "not_required"
    assert "L3 Reused Foundry Stack" in result.rationale
    assert result.recorded_at
    assert len(result.evaluations) == 2
    assert result.evaluations[0].eligible is False
    assert result.evaluations[1].eligible is True


def test_select_architecture_requires_human_approval_per_policy():
    requirements = ["billing", "feature_flags"]
    alternatives = [
        ArchitectureAlternative(
            alternative_id="alt-cloud-billing",
            name="Cloud Billing Stack",
            capabilities=[
                "stripe-python-api-subsystem",
                "unleash-client-python-container-blueprint",
            ],
            satisfies_requirements=requirements,
            estimated_cost_tier="high",
            risk_level="high",
            policy_flags=["billable_cloud"],
        )
    ]

    pending = select_architecture(requirements, alternatives)
    assert pending.selected_alternative_id == "alt-cloud-billing"
    assert pending.requires_human_approval is True
    assert pending.approval_status == "pending_approval"
    assert "risk_level=high" in pending.approval_reasons
    assert "cost_tier=high" in pending.approval_reasons
    assert "policy_flag=billable_cloud" in pending.approval_reasons
    assert "Human approval required" in pending.rationale

    approved = select_architecture(requirements, alternatives, human_approved=True)
    assert approved.approval_status == "approved"

    rejected = select_architecture(requirements, alternatives, human_approved=False)
    assert rejected.approval_status == "rejected"


def test_select_architecture_blocks_disallowed_capabilities_and_handles_no_eligible():
    requirements = ["swarm_orchestration"]
    alternatives = [
        ArchitectureAlternative(
            alternative_id="alt-blocked",
            name="Blocked Stack",
            capabilities=["openai-swarm-data-models", "deprecated-legacy-lib"],
            satisfies_requirements=requirements,
        )
    ]
    policy = SelectionPolicy(blocked_capabilities=["deprecated-legacy-lib"])

    result = select_architecture(requirements, alternatives, policy=policy)

    assert result.selected_alternative_id is None
    assert result.approval_status == "no_eligible_alternative"
    assert result.requires_human_approval is False
    assert result.evaluations[0].eligible is False
    assert "deprecated-legacy-lib" in result.evaluations[0].policy_violations[0]
