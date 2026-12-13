"""Hypothesis challenge generator for FAILURE LAB (PR 7.1)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from packages.failure_lab.counterexample_search import (
    AlternativeExplanation,
    EvidenceDirection,
    EvidenceItem,
)


@dataclass(frozen=True)
class HypothesisInput:
    """A hypothesis and its supporting/contradicting evidence to challenge."""

    hypothesis_id: str
    statement: str
    evidence: tuple[EvidenceItem, ...] = ()
    assumptions: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class IdentifiedAssumption:
    """An explicit or evidence-derived assumption underlying a hypothesis."""

    assumption_id: str
    statement: str
    target_evidence_ids: tuple[str, ...] = ()
    risk_if_false: str = ""


@dataclass(frozen=True)
class DisconfirmingTest:
    """A concrete test designed to falsify a hypothesis or its assumptions."""

    test_id: str
    description: str
    target_assumption_id: str | None = None
    target_evidence_ids: tuple[str, ...] = ()
    expected_if_false: str = ""


@dataclass(frozen=True)
class HypothesisChallengeReport:
    """Structured challenge targeting a specific hypothesis and its evidence."""

    hypothesis_id: str
    hypothesis_statement: str
    alternative_explanations: tuple[AlternativeExplanation, ...]
    assumptions: tuple[IdentifiedAssumption, ...]
    disconfirming_tests: tuple[DisconfirmingTest, ...]
    targeted_evidence_ids: tuple[str, ...]
    is_targeted: bool


class HypothesisChallenger:
    """Generates evidence-targeted alternative explanations, assumptions, and disconfirming tests."""

    def challenge(
        self,
        hypothesis: HypothesisInput,
        candidate_alternatives: Sequence[AlternativeExplanation] = (),
    ) -> HypothesisChallengeReport:
        """Challenge a hypothesis using its actual statement and evidence."""
        statement = hypothesis.statement.strip()
        if not statement:
            raise ValueError("hypothesis.statement must not be empty")

        evidence_ids = tuple(item.evidence_id for item in hypothesis.evidence)
        for_evidence = tuple(
            item
            for item in hypothesis.evidence
            if item.direction == EvidenceDirection.FOR
        )

        # 1. Alternative explanations grounded in the hypothesis & evidence
        alternatives: list[AlternativeExplanation] = []
        for alt in candidate_alternatives:
            if alt.plausibility > 0.0:
                alternatives.append(alt)

        if not alternatives:
            if for_evidence:
                top_ev = for_evidence[0]
                alternatives.append(
                    AlternativeExplanation(
                        explanation_id=f"{hypothesis.hypothesis_id}-alt-1",
                        hypothesis=(
                            f"Observed evidence ({top_ev.summary}) may reflect a "
                            f"confounding factor rather than '{statement}'."
                        ),
                        plausibility=0.5,
                        supporting_evidence_ids=(top_ev.evidence_id,),
                        distinguishing_test=(
                            f"Control for confounders in {top_ev.source_id} "
                            f"and check whether '{statement}' still holds."
                        ),
                    )
                )
            else:
                alternatives.append(
                    AlternativeExplanation(
                        explanation_id=f"{hypothesis.hypothesis_id}-alt-1",
                        hypothesis=(
                            f"No supporting evidence provided; '{statement}' may be "
                            "an artifact of selection or measurement bias."
                        ),
                        plausibility=0.5,
                        supporting_evidence_ids=(),
                        distinguishing_test=(
                            f"Collect independent baseline data to test '{statement}'."
                        ),
                    )
                )

        # 2. Identify explicit and evidence-derived assumptions
        assumptions: list[IdentifiedAssumption] = []
        for idx, raw_assumption in enumerate(hypothesis.assumptions, start=1):
            cleaned = raw_assumption.strip()
            if not cleaned:
                continue
            assumptions.append(
                IdentifiedAssumption(
                    assumption_id=f"{hypothesis.hypothesis_id}-asm-{idx}",
                    statement=cleaned,
                    target_evidence_ids=evidence_ids,
                    risk_if_false=(
                        f"If '{cleaned}' is false, '{statement}' is unsupported."
                    ),
                )
            )

        if for_evidence and not assumptions:
            for idx, item in enumerate(for_evidence, start=1):
                assumptions.append(
                    IdentifiedAssumption(
                        assumption_id=f"{hypothesis.hypothesis_id}-asm-{idx}",
                        statement=(
                            f"Evidence '{item.evidence_id}' ({item.summary}) is "
                            f"valid and representative of '{statement}'."
                        ),
                        target_evidence_ids=(item.evidence_id,),
                        risk_if_false=(
                            f"If '{item.evidence_id}' is biased or invalid, "
                            f"support for '{statement}' collapses."
                        ),
                    )
                )

        # 3. Generate disconfirming tests targeting assumptions & evidence
        disconfirming_tests: list[DisconfirmingTest] = []
        for idx, asm in enumerate(assumptions, start=1):
            target_ev = asm.target_evidence_ids or evidence_ids
            disconfirming_tests.append(
                DisconfirmingTest(
                    test_id=f"{hypothesis.hypothesis_id}-test-{idx}",
                    description=(
                        f"Test whether assumption '{asm.statement}' holds under "
                        f"adversarial or out-of-sample conditions for '{statement}'."
                    ),
                    target_assumption_id=asm.assumption_id,
                    target_evidence_ids=target_ev,
                    expected_if_false=(
                        f"Falsifies '{statement}' if outcome contradicts "
                        f"evidence {', '.join(target_ev) or 'baseline'}."
                    ),
                )
            )

        if not disconfirming_tests:
            disconfirming_tests.append(
                DisconfirmingTest(
                    test_id=f"{hypothesis.hypothesis_id}-test-1",
                    description=(
                        f"Attempt to reproduce '{statement}' with independent "
                        "negative controls."
                    ),
                    target_assumption_id=None,
                    target_evidence_ids=evidence_ids,
                    expected_if_false=(
                        f"Null or opposite effect disconfirms '{statement}'."
                    ),
                )
            )

        # Collect all targeted evidence IDs
        targeted_set: list[str] = []
        for alt in alternatives:
            for eid in alt.supporting_evidence_ids:
                if eid not in targeted_set:
                    targeted_set.append(eid)
        for asm in assumptions:
            for eid in asm.target_evidence_ids:
                if eid not in targeted_set:
                    targeted_set.append(eid)
        for test in disconfirming_tests:
            for eid in test.target_evidence_ids:
                if eid not in targeted_set:
                    targeted_set.append(eid)

        is_targeted = bool(statement) and (
            not hypothesis.evidence or len(targeted_set) > 0
        )

        return HypothesisChallengeReport(
            hypothesis_id=hypothesis.hypothesis_id,
            hypothesis_statement=statement,
            alternative_explanations=tuple(alternatives),
            assumptions=tuple(assumptions),
            disconfirming_tests=tuple(disconfirming_tests),
            targeted_evidence_ids=tuple(targeted_set),
            is_targeted=is_targeted,
        )
