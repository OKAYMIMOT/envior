"""Research question and hypothesis generation for FRONTIER (PR 2.8)."""

from __future__ import annotations

from pydantic import BaseModel, Field

from packages.discovery_contracts.models import Hypothesis, HypothesisStatus


class ResearchQuestion(BaseModel):
    """A falsifiable research question derived from a candidate problem."""

    id: str = Field(min_length=1)
    problem_id: str = Field(min_length=1)
    question: str = Field(min_length=5)
    target_mechanism: str = Field(min_length=3)
    falsification_criteria: str = Field(min_length=5)


class CompetingExplanation(BaseModel):
    """An alternative explanation for the observed problem."""

    id: str = Field(min_length=1)
    label: str = Field(min_length=2)
    explanation: str = Field(min_length=5)
    distinguishing_evidence: str = Field(min_length=5)


class DiscriminatingEvidenceSpec(BaseModel):
    """Evidence specification needed to distinguish between competing explanations."""

    evidence_type: str = Field(min_length=2)
    description: str = Field(min_length=5)
    distinguishes_between: list[str] = Field(min_length=2)
    expected_if_supported: str = Field(min_length=3)
    expected_if_falsified: str = Field(min_length=3)


class FrontierHypothesis(BaseModel):
    """FRONTIER hypothesis with predictions, assumptions, and disconfirmation evidence."""

    id: str = Field(min_length=1)
    problem_id: str = Field(min_length=1)
    question_id: str = Field(min_length=1)
    statement: str = Field(min_length=5)
    assumptions: list[str] = Field(min_length=1)
    predictions: list[str] = Field(min_length=1)
    disconfirmation_evidence: list[str] = Field(min_length=1)
    competing_explanations: list[CompetingExplanation] = Field(default_factory=list)
    distinguishing_evidence: list[DiscriminatingEvidenceSpec] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0, default=0.6)
    status: HypothesisStatus = HypothesisStatus.DRAFT

    def to_discovery_hypothesis(self) -> Hypothesis:
        """Convert to a Discovery Core Hypothesis contract for registration."""
        return Hypothesis(
            id=self.id,
            problem_id=self.problem_id,
            statement=self.statement,
            assumptions=list(self.assumptions),
            predictions=list(self.predictions),
            competing_explanations=[c.explanation for c in self.competing_explanations],
            confidence=self.confidence,
            status=self.status,
        )


class HypothesisGenerationInput(BaseModel):
    """Input for generating falsifiable research questions and hypotheses."""

    problem_id: str = Field(min_length=1)
    problem_statement: str = Field(min_length=5)
    domain: str = Field(default="general", min_length=2)
    observed_symptoms: list[str] = Field(default_factory=list)
    candidate_mechanisms: list[str] = Field(default_factory=list)
    known_constraints: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0, default=0.6)


class HypothesisGenerationResult(BaseModel):
    """Generated research questions, hypotheses, and Discovery Core registrations."""

    problem_id: str
    questions: list[ResearchQuestion] = Field(default_factory=list)
    hypotheses: list[FrontierHypothesis] = Field(default_factory=list)
    discovery_hypotheses: list[Hypothesis] = Field(default_factory=list)


class ResearchHypothesisGenerator:
    """Deterministic generator for falsifiable questions, competing explanations, and hypotheses."""

    def generate(self, item: HypothesisGenerationInput) -> HypothesisGenerationResult:
        """Generate falsifiable questions, competing explanations, and Discovery Core hypotheses."""
        mechanisms = item.candidate_mechanisms or [
            f"primary {item.domain} bottleneck",
            f"confounding {item.domain} environmental factor",
        ]
        if len(mechanisms) == 1:
            mechanisms = [mechanisms[0], f"confounding {item.domain} factor"]

        symptoms_text = (
            "; ".join(item.observed_symptoms)
            if item.observed_symptoms
            else item.problem_statement
        )
        constraints_text = (
            "; ".join(item.known_constraints)
            if item.known_constraints
            else "standard operational bounds"
        )

        questions: list[ResearchQuestion] = []
        hypotheses: list[FrontierHypothesis] = []
        discovery_hypotheses: list[Hypothesis] = []

        for idx, mechanism in enumerate(mechanisms, start=1):
            q_id = f"{item.problem_id}-q{idx}"
            h_id = f"{item.problem_id}-h{idx}"

            question = ResearchQuestion(
                id=q_id,
                problem_id=item.problem_id,
                question=f"Does {mechanism} causally drive '{item.problem_statement}'?",
                target_mechanism=mechanism,
                falsification_criteria=(
                    f"Falsified if controlling or isolating {mechanism} produces no measurable "
                    f"reduction in observed symptoms ({symptoms_text})."
                ),
            )
            questions.append(question)

            alternatives = [m for m in mechanisms if m != mechanism]
            competing = [
                CompetingExplanation(
                    id=f"{h_id}-alt{alt_idx}",
                    label=f"Alternative {alt_idx}: {alt_mech}",
                    explanation=f"Observed symptoms are instead driven by {alt_mech}.",
                    distinguishing_evidence=(
                        f"Controlled comparison isolating {mechanism} from {alt_mech} "
                        f"under {constraints_text}."
                    ),
                )
                for alt_idx, alt_mech in enumerate(alternatives, start=1)
            ]

            distinguishing = [
                DiscriminatingEvidenceSpec(
                    evidence_type="controlled_ablation",
                    description=(
                        f"Measure symptom change when {mechanism} is modulated while "
                        f"holding {alt.label} constant."
                    ),
                    distinguishes_between=[mechanism, alt.label],
                    expected_if_supported=f"Symptoms decrease significantly when {mechanism} is addressed.",
                    expected_if_falsified=f"Symptoms persist unchanged despite {mechanism} intervention.",
                )
                for alt in competing
            ]

            hypothesis = FrontierHypothesis(
                id=h_id,
                problem_id=item.problem_id,
                question_id=q_id,
                statement=(
                    f"If {mechanism} is the primary driver of '{item.problem_statement}', "
                    f"then targeted intervention on {mechanism} will measurably reduce "
                    f"observed symptoms."
                ),
                assumptions=[
                    f"{mechanism} is measurable and isolatable within {item.domain}.",
                    f"Operational constraints hold: {constraints_text}.",
                ],
                predictions=[
                    f"Intervening on {mechanism} reduces symptoms ({symptoms_text}).",
                    f"Metrics tied to {mechanism} correlate with problem severity.",
                ],
                disconfirmation_evidence=[
                    f"Controlled intervention on {mechanism} yields zero or negative effect.",
                    f"An alternative mechanism ({alternatives[0]}) explains variance without {mechanism}.",
                ],
                competing_explanations=competing,
                distinguishing_evidence=distinguishing,
                confidence=item.confidence,
                status=HypothesisStatus.DRAFT,
            )
            hypotheses.append(hypothesis)
            discovery_hypotheses.append(hypothesis.to_discovery_hypothesis())

        return HypothesisGenerationResult(
            problem_id=item.problem_id,
            questions=questions,
            hypotheses=hypotheses,
            discovery_hypotheses=discovery_hypotheses,
        )
