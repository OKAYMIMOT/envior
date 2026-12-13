"""Transfer hypothesis generation for cross-domain mechanisms (PR 5.4)."""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict, Field

from packages.pattern.mechanism import MechanismRepresentation
from packages.pattern.retriever import MatchingReason, RetrievalMatch


class TransferCondition(BaseModel):
    """Explicit condition required for a mechanism transfer to hold."""

    model_config = ConfigDict(extra="forbid")

    condition_id: str = Field(..., min_length=1)
    category: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    required_in_target: bool = True


class RequiredAdaptation(BaseModel):
    """Adaptation needed to bridge structural differences between source and target."""

    model_config = ConfigDict(extra="forbid")

    adaptation_id: str = Field(..., min_length=1)
    aspect: str = Field(..., min_length=1)
    source_element: str = Field(..., min_length=1)
    target_gap: str = Field(..., min_length=1)
    adaptation_action: str = Field(..., min_length=1)


class BoundaryCondition(BaseModel):
    """Boundary beyond which the transferred mechanism is expected to break down."""

    model_config = ConfigDict(extra="forbid")

    boundary_id: str = Field(..., min_length=1)
    dimension: str = Field(..., min_length=1)
    limit_description: str = Field(..., min_length=1)
    breaks_when: str = Field(..., min_length=1)


class DisconfirmingTest(BaseModel):
    """Falsifiable test designed to disconfirm the transfer hypothesis."""

    model_config = ConfigDict(extra="forbid")

    test_id: str = Field(..., min_length=1)
    hypothesis_claim: str = Field(..., min_length=1)
    test_procedure: str = Field(..., min_length=1)
    falsification_criterion: str = Field(..., min_length=1)


class FailureMode(BaseModel):
    """Explicit failure mode if transfer conditions or adaptations are violated."""

    model_config = ConfigDict(extra="forbid")

    mode_id: str = Field(..., min_length=1)
    trigger: str = Field(..., min_length=1)
    consequence: str = Field(..., min_length=1)
    mitigation: str = Field(..., min_length=1)


class TransferHypothesis(BaseModel):
    """Structured cross-domain transfer hypothesis with conditions and failure modes."""

    model_config = ConfigDict(extra="forbid")

    hypothesis_id: str = Field(..., min_length=1)
    source_mechanism_id: str = Field(..., min_length=1)
    source_domain: str = Field(..., min_length=1)
    target_mechanism_id: str = Field(..., min_length=1)
    target_domain: str = Field(..., min_length=1)
    structural_score: float = Field(..., ge=0.0, le=1.0)
    summary: str = Field(..., min_length=1)
    transfer_conditions: list[TransferCondition] = Field(..., min_length=1)
    required_adaptations: list[RequiredAdaptation] = Field(default_factory=list)
    boundary_conditions: list[BoundaryCondition] = Field(..., min_length=1)
    disconfirming_tests: list[DisconfirmingTest] = Field(..., min_length=1)
    failure_modes: list[FailureMode] = Field(..., min_length=1)


class TransferHypothesisGenerator:
    """Generates explicit transfer conditions, adaptations, boundaries, tests, and failure modes."""

    def generate(
        self,
        source: MechanismRepresentation,
        target: MechanismRepresentation,
        *,
        structural_score: float = 0.0,
        matching_reasons: Sequence[MatchingReason] | None = None,
    ) -> TransferHypothesis:
        """Generate a TransferHypothesis from a source mechanism to a target mechanism."""
        reasons = list(matching_reasons or [])
        conditions = self._build_conditions(source, target, reasons)
        adaptations = self._build_adaptations(source, target)
        boundaries = self._build_boundaries(source, target)
        tests = self._build_disconfirming_tests(source, target, conditions)
        failures = self._build_failure_modes(source, target, adaptations)

        return TransferHypothesis(
            hypothesis_id=f"hyp:{source.mechanism_id}->{target.mechanism_id}",
            source_mechanism_id=source.mechanism_id,
            source_domain=source.domain,
            target_mechanism_id=target.mechanism_id,
            target_domain=target.domain,
            structural_score=structural_score,
            summary=(
                f"Transfer '{source.name}' ({source.domain}) to "
                f"'{target.name}' ({target.domain}) under {len(conditions)} condition(s) "
                f"with {len(adaptations)} adaptation(s) and {len(failures)} failure mode(s)."
            ),
            transfer_conditions=conditions,
            required_adaptations=adaptations,
            boundary_conditions=boundaries,
            disconfirming_tests=tests,
            failure_modes=failures,
        )

    def generate_from_match(
        self,
        target_query: MechanismRepresentation,
        match: RetrievalMatch,
    ) -> TransferHypothesis:
        """Generate a TransferHypothesis from a CrossDomainRetriever RetrievalMatch."""
        return self.generate(
            source=match.mechanism,
            target=target_query,
            structural_score=match.structural_score,
            matching_reasons=match.reasons,
        )

    def generate_batch(
        self,
        target_query: MechanismRepresentation,
        matches: Sequence[RetrievalMatch],
    ) -> list[TransferHypothesis]:
        """Generate TransferHypotheses for a sequence of RetrievalMatches."""
        return [self.generate_from_match(target_query, m) for m in matches]

    def _build_conditions(
        self,
        source: MechanismRepresentation,
        target: MechanismRepresentation,
        reasons: list[MatchingReason],
    ) -> list[TransferCondition]:
        conditions: list[TransferCondition] = []
        idx = 1

        for reason in reasons:
            if reason.contribution > 0.0:
                conditions.append(
                    TransferCondition(
                        condition_id=f"cond-{idx}",
                        category=reason.dimension,
                        description=f"Preserve {reason.dimension} alignment: {reason.explanation}",
                    )
                )
                idx += 1

        source_ctypes = {c.constraint_type.value for c in source.constraints}
        target_ctypes = {c.constraint_type.value for c in target.constraints}
        for ctype in sorted(source_ctypes & target_ctypes):
            conditions.append(
                TransferCondition(
                    condition_id=f"cond-{idx}",
                    category="constraint",
                    description=f"Target domain must enforce '{ctype}' constraint semantics.",
                )
            )
            idx += 1

        if not conditions:
            conditions.append(
                TransferCondition(
                    condition_id="cond-1",
                    category="structural",
                    description=(
                        f"Target '{target.domain}' must support core process structure "
                        f"of '{source.name}'."
                    ),
                )
            )
        return conditions

    def _build_adaptations(
        self,
        source: MechanismRepresentation,
        target: MechanismRepresentation,
    ) -> list[RequiredAdaptation]:
        adaptations: list[RequiredAdaptation] = []
        idx = 1

        source_ctypes = {c.constraint_type.value for c in source.constraints}
        target_ctypes = {c.constraint_type.value for c in target.constraints}
        for missing in sorted(source_ctypes - target_ctypes):
            adaptations.append(
                RequiredAdaptation(
                    adaptation_id=f"adapt-{idx}",
                    aspect="constraints",
                    source_element=missing,
                    target_gap=f"Target '{target.domain}' lacks '{missing}' constraint.",
                    adaptation_action=f"Introduce or approximate '{missing}' constraint in target.",
                )
            )
            idx += 1

        source_pols = {f.polarity.value for f in source.feedback_loops}
        target_pols = {f.polarity.value for f in target.feedback_loops}
        for missing in sorted(source_pols - target_pols):
            adaptations.append(
                RequiredAdaptation(
                    adaptation_id=f"adapt-{idx}",
                    aspect="feedback_loops",
                    source_element=missing,
                    target_gap=f"Target '{target.domain}' lacks '{missing}' feedback loop.",
                    adaptation_action=f"Add '{missing}' feedback mechanism in target.",
                )
            )
            idx += 1

        source_itypes = {i.incentive_type.value for i in source.incentives}
        target_itypes = {i.incentive_type.value for i in target.incentives}
        for missing in sorted(source_itypes - target_itypes):
            adaptations.append(
                RequiredAdaptation(
                    adaptation_id=f"adapt-{idx}",
                    aspect="incentives",
                    source_element=missing,
                    target_gap=f"Target '{target.domain}' lacks '{missing}' incentive.",
                    adaptation_action=f"Design '{missing}' incentive alignment for target actors.",
                )
            )
            idx += 1

        if len(source.processes) != len(target.processes):
            adaptations.append(
                RequiredAdaptation(
                    adaptation_id=f"adapt-{idx}",
                    aspect="processes",
                    source_element=f"{len(source.processes)} step(s)",
                    target_gap=f"Target has {len(target.processes)} step(s).",
                    adaptation_action="Map or consolidate process steps to match target workflow.",
                )
            )

        return adaptations

    def _build_boundaries(
        self,
        source: MechanismRepresentation,
        target: MechanismRepresentation,
    ) -> list[BoundaryCondition]:
        boundaries: list[BoundaryCondition] = []
        idx = 1

        for c in source.constraints:
            boundaries.append(
                BoundaryCondition(
                    boundary_id=f"bound-{idx}",
                    dimension=c.constraint_type.value,
                    limit_description=f"{c.name}: {c.rule}",
                    breaks_when=(
                        f"Constraint '{c.name}' ({c.rule}) is violated or "
                        f"unenforced in {target.domain}."
                    ),
                )
            )
            idx += 1

        if not boundaries:
            boundaries.append(
                BoundaryCondition(
                    boundary_id="bound-1",
                    dimension="domain_shift",
                    limit_description=(
                        f"Cross-domain transfer from {source.domain} to {target.domain}."
                    ),
                    breaks_when="Target operating regime diverges from source assumptions.",
                )
            )
        return boundaries

    def _build_disconfirming_tests(
        self,
        source: MechanismRepresentation,
        target: MechanismRepresentation,
        conditions: list[TransferCondition],
    ) -> list[DisconfirmingTest]:
        tests: list[DisconfirmingTest] = []
        for idx, cond in enumerate(conditions[:3], start=1):
            tests.append(
                DisconfirmingTest(
                    test_id=f"test-{idx}",
                    hypothesis_claim=cond.description,
                    test_procedure=(
                        f"Evaluate '{target.name}' in {target.domain} when "
                        f"'{cond.category}' condition is perturbed or removed."
                    ),
                    falsification_criterion=(
                        f"Hypothesis is disconfirmed if target outcome persists without "
                        f"'{cond.category}' or fails despite '{cond.category}' holding."
                    ),
                )
            )
        return tests

    def _build_failure_modes(
        self,
        source: MechanismRepresentation,
        target: MechanismRepresentation,
        adaptations: list[RequiredAdaptation],
    ) -> list[FailureMode]:
        failures: list[FailureMode] = []
        idx = 1

        for adapt in adaptations:
            failures.append(
                FailureMode(
                    mode_id=f"fail-{idx}",
                    trigger=f"Unaddressed {adapt.aspect} gap: {adapt.target_gap}",
                    consequence=(
                        f"Transferred mechanism from {source.domain} degrades or "
                        f"produces unintended behavior in {target.domain}."
                    ),
                    mitigation=adapt.adaptation_action,
                )
            )
            idx += 1

        if not failures:
            failures.append(
                FailureMode(
                    mode_id="fail-1",
                    trigger=(
                        f"Hidden contextual mismatch between "
                        f"{source.domain} and {target.domain}."
                    ),
                    consequence="Surface structural analogy fails under real target dynamics.",
                    mitigation="Run bounded prototype test before full-scale transfer.",
                )
            )
        return failures


class EnablingConditionAssessment(BaseModel):
    """Assessment of whether a source enabling condition exists in the target domain."""

    model_config = ConfigDict(extra="forbid")

    condition_id: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    present_in_target: bool
    evidence: str = Field(..., min_length=1)


class TransferabilityEvaluation(BaseModel):
    """Structured transferability evaluation with assumptions, disanalogies, risks, and uncertainty."""

    model_config = ConfigDict(extra="forbid")

    evaluation_id: str = Field(..., min_length=1)
    source_mechanism_id: str = Field(..., min_length=1)
    target_mechanism_id: str = Field(..., min_length=1)
    source_domain: str = Field(..., min_length=1)
    target_domain: str = Field(..., min_length=1)
    enabling_conditions: list[EnablingConditionAssessment] = Field(..., min_length=1)
    assumptions: list[str] = Field(..., min_length=1)
    disanalogies: list[str] = Field(..., min_length=1)
    risks: list[str] = Field(..., min_length=1)
    uncertainty_level: str = Field(..., min_length=1)
    uncertainty_rationale: str = Field(..., min_length=1)
    automatic_transfer_claimed: bool = False
    requires_empirical_validation: bool = True
    hypothesis: TransferHypothesis


class TransferabilityEvaluator:
    """Evaluates whether a mechanism's enabling conditions exist in the target domain."""

    def __init__(self, generator: TransferHypothesisGenerator | None = None) -> None:
        self._generator = generator or TransferHypothesisGenerator()

    def evaluate(
        self,
        source: MechanismRepresentation,
        target: MechanismRepresentation,
        *,
        structural_score: float = 0.0,
        matching_reasons: Sequence[MatchingReason] | None = None,
    ) -> TransferabilityEvaluation:
        """Evaluate transferability without making an automatic transfer claim."""
        hypothesis = self._generator.generate(
            source=source,
            target=target,
            structural_score=structural_score,
            matching_reasons=matching_reasons,
        )

        target_constraint_types = {c.constraint_type for c in target.constraints}
        target_polarities = {f.polarity for f in target.feedback_loops}
        target_incentive_types = {i.incentive_type for i in target.incentives}

        enabling_conditions: list[EnablingConditionAssessment] = []
        for cond in hypothesis.transfer_conditions:
            present = False
            evidence = f"No direct {cond.category} counterpart observed in {target.domain}."
            if cond.category == "constraint":
                present = any(
                    c.constraint_type in target_constraint_types for c in source.constraints
                )
                if present:
                    evidence = f"Target domain {target.domain} has matching constraint type."
            elif cond.category == "feedback_loop":
                present = any(f.polarity in target_polarities for f in source.feedback_loops)
                if present:
                    evidence = f"Target domain {target.domain} exhibits matching feedback polarity."
            elif cond.category == "incentive":
                present = any(i.incentive_type in target_incentive_types for i in source.incentives)
                if present:
                    evidence = f"Target domain {target.domain} has matching incentive structure."
            elif cond.category == "structural_alignment":
                present = structural_score >= 0.5
                evidence = (
                    f"Structural score {structural_score:.2f} "
                    f"{'meets' if present else 'is below'} 0.50 alignment threshold."
                )

            enabling_conditions.append(
                EnablingConditionAssessment(
                    condition_id=cond.condition_id,
                    description=cond.description,
                    present_in_target=present,
                    evidence=evidence,
                )
            )

        assumptions = [
            f"Enabling condition holds: {cond.description}"
            for cond in hypothesis.transfer_conditions
        ]
        disanalogies = [
            f"{adapt.aspect}: source has '{adapt.source_element}', target gap is '{adapt.target_gap}'"
            for adapt in hypothesis.required_adaptations
        ]
        if not disanalogies:
            disanalogies = [
                f"Domain context differs between {source.domain} and {target.domain} even where structure aligns."
            ]

        risks = [
            f"{fm.trigger} -> {fm.consequence} (mitigation: {fm.mitigation})"
            for fm in hypothesis.failure_modes
        ]

        missing_count = sum(1 for ec in enabling_conditions if not ec.present_in_target)
        if missing_count == 0 and structural_score >= 0.7:
            uncertainty_level = "moderate"
            uncertainty_rationale = (
                "Enabling conditions appear present, but cross-domain transfer still requires empirical validation."
            )
        else:
            uncertainty_level = "high"
            uncertainty_rationale = (
                f"{missing_count} enabling condition(s) unverified or missing in {target.domain}; "
                f"structural_score={structural_score:.2f}."
            )

        return TransferabilityEvaluation(
            evaluation_id=f"eval:{source.mechanism_id}->{target.mechanism_id}",
            source_mechanism_id=source.mechanism_id,
            target_mechanism_id=target.mechanism_id,
            source_domain=source.domain,
            target_domain=target.domain,
            enabling_conditions=enabling_conditions,
            assumptions=assumptions,
            disanalogies=disanalogies,
            risks=risks,
            uncertainty_level=uncertainty_level,
            uncertainty_rationale=uncertainty_rationale,
            automatic_transfer_claimed=False,
            requires_empirical_validation=True,
            hypothesis=hypothesis,
        )

    def evaluate_from_match(
        self,
        target_query: MechanismRepresentation,
        match: RetrievalMatch,
    ) -> TransferabilityEvaluation:
        """Evaluate transferability from a CrossDomainRetriever RetrievalMatch."""
        return self.evaluate(
            source=match.mechanism,
            target=target_query,
            structural_score=match.structural_score,
            matching_reasons=match.reasons,
        )

