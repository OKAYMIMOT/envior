"""Unit tests for PR 5.1 causal mechanism extraction."""

import pytest

from packages.pattern.mechanism_extraction import (
    CausalMechanismExtractor,
    ExtractedCausalMechanism,
    compute_specificity_score,
)


def test_extract_mechanism_with_actors_inputs_conditions_constraints_and_outcome() -> None:
    extractor = CausalMechanismExtractor()
    description = (
        "Automated triage agent processes incoming support tickets using historical resolution logs. "
        "When ticket severity is high, it routes to senior engineers. "
        "Constrained by SLA response budget of 15 minutes. "
        "This produces faster incident containment."
    )
    mech = extractor.extract(
        domain="support_operations",
        process_or_intervention="automated_ticket_triage",
        description=description,
        actors=["triage_agent", "senior_engineer"],
        inputs=["support_ticket", "resolution_logs"],
        evidence_refs=["ev-101"],
    )

    assert isinstance(mech, ExtractedCausalMechanism)
    assert mech.actors == ["triage_agent", "senior_engineer"]
    assert mech.inputs == ["support_ticket", "resolution_logs"]
    assert len(mech.conditions) >= 1
    assert len(mech.constraints) >= 1
    assert "faster incident containment" in mech.outcome
    assert mech.specificity_score >= 0.85
    assert mech.is_specific_mechanism is True
    assert mech.evidence_refs == ["ev-101"]

    rep = mech.to_mechanism_representation()
    assert rep.mechanism_id == mech.mechanism_id
    assert rep.domain == "support_operations"
    assert len(rep.processes) == len(mech.causal_chain)
    assert len(rep.constraints) == len(mech.constraints)


def test_extract_mechanism_rejects_vague_keyword_overlap_below_threshold() -> None:
    extractor = CausalMechanismExtractor()
    with pytest.raises(ValueError, match="specificity"):
        extractor.extract(
            domain="marketing",
            process_or_intervention="social_media_posting",
            description="Social media engagement and content marketing.",
            min_specificity=0.8,
        )


def test_extract_mechanism_rejects_empty_description() -> None:
    extractor = CausalMechanismExtractor()
    with pytest.raises(ValueError, match="description must not be empty"):
        extractor.extract(
            domain="engineering",
            process_or_intervention="code_review",
            description="   ",
        )


def test_compute_specificity_score_rewards_causal_and_structural_elements() -> None:
    low = compute_specificity_score(
        text="keyword overlap",
        actors=["a"],
        inputs=[],
        conditions=[],
        constraints=[],
        outcome="",
    )
    high = compute_specificity_score(
        text="Actor uses input to produce outcome when condition holds, constrained by limit.",
        actors=["actor"],
        inputs=["input"],
        conditions=["when condition holds"],
        constraints=["constrained by limit"],
        outcome="outcome",
    )
    assert high > low
    assert high == 1.0
