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
