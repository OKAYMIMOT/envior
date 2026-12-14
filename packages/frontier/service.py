"""FRONTIER standalone service for problem discovery against fixtures (PR 2.1)."""

from __future__ import annotations

from typing import Any

from packages.discovery_contracts.models import (
    EvidenceItem,
    ProblemCandidate,
    ProblemStatus,
)
from packages.frontier.assessment import (
    DimensionInput,
    ImpactOpportunityAssessor,
    OpportunityAssessmentResult,
    WeightProfile,
)
from packages.frontier.contracts import (
    DimensionScore,
    FrontierInvestigationInput,
    FrontierMethodologyContract,
    ProblemDossier,
    ResearchStage,
    is_valid_candidate_problem,
)
from packages.frontier.dossier import (
    DossierInput,
    DossierWorkflow,
    ExpertReviewRecord,
)
from packages.frontier.dossier import (
    ProblemDossier as DetailedProblemDossier,
)
from packages.frontier.hypotheses import (
    HypothesisGenerationInput,
    HypothesisGenerationResult,
    ResearchHypothesisGenerator,
)
from packages.frontier.intake import InvestigationIntakePlanner, InvestigationPlan
from packages.frontier.prior_art import (
    PriorArtInvestigationResult,
    PriorArtInvestigator,
    PriorArtRecord,
    SolutionCategory,
)
from packages.frontier.signals import (
    ApprovedSourceRecord,
    ProblemSignalDiscoverer,
    SignalDiscoveryResult,
)
from packages.frontier.taxonomy import (
    ClusteringBenchmarkResult,
    ProblemClusterer,
    ProblemClusteringResult,
    ProblemStatement,
)
from packages.frontier.validation import (
    ProblemValidationEngine,
    ProblemValidationInput,
    ProblemValidationResult,
)


class FrontierService:
    """Independent FRONTIER service implementing the PR 2.1 methodology contract."""

    def __init__(self, contract: FrontierMethodologyContract | None = None) -> None:
        self.contract = contract or FrontierMethodologyContract()
        self._intake_planner = InvestigationIntakePlanner()
        self._signal_discoverer = ProblemSignalDiscoverer()
        self._problem_clusterer = ProblemClusterer()
        self._validation_engine = ProblemValidationEngine()
        self._prior_art_investigator = PriorArtInvestigator()
        self._impact_assessor = ImpactOpportunityAssessor()
        self._hypothesis_generator = ResearchHypothesisGenerator()
        self._dossier_workflow = DossierWorkflow()

    def get_contract(self) -> FrontierMethodologyContract:
        """Return the active FRONTIER methodology contract."""
        return self.contract

    def plan_investigation(self, investigation: FrontierInvestigationInput) -> InvestigationPlan:
        """Convert an investigation intake request into a bounded InvestigationPlan."""
        return self._intake_planner.plan(investigation)

    def discover_signals(self, sources: list[ApprovedSourceRecord]) -> SignalDiscoveryResult:
        """Detect and cluster problem signals from approved sources (PR 2.3)."""
        return self._signal_discoverer.discover(sources)

    def cluster_problems(
        self,
        problems: list[ProblemStatement],
        duplicate_threshold: float = 0.75,
    ) -> ProblemClusteringResult:
        """Classify, cluster, and detect duplicate problem statements (PR 2.4)."""
        return self._problem_clusterer.cluster(problems, duplicate_threshold=duplicate_threshold)

    def evaluate_clustering_benchmark(
        self,
        problems: list[ProblemStatement],
        expected_labels: dict[str, str],
        expected_duplicates: set[tuple[str, str]] | None = None,
        duplicate_threshold: float = 0.75,
    ) -> ClusteringBenchmarkResult:
        """Evaluate problem clustering quality against a labelled benchmark (PR 2.4)."""
        return self._problem_clusterer.evaluate_benchmark(
            problems=problems,
            expected_labels=expected_labels,
            expected_duplicates=expected_duplicates,
            duplicate_threshold=duplicate_threshold,
        )

    def validate_problem(self, problem: ProblemValidationInput) -> ProblemValidationResult:
        """Validate a candidate problem across all required dimensions (PR 2.5)."""
        return self._validation_engine.validate(problem)

    def validate_problems(
        self, problems: list[ProblemValidationInput]
    ) -> list[ProblemValidationResult]:
        """Validate a batch of candidate problems (PR 2.5)."""
        return self._validation_engine.validate_batch(problems)

    def investigate_prior_art(
        self,
        problem_id: str,
        problem_title: str,
        problem_description: str,
        catalog: list[PriorArtRecord],
        sources_searched: list[str] | None = None,
        categories: list[SolutionCategory] | None = None,
        min_relevance: float = 0.15,
    ) -> PriorArtInvestigationResult:
        """Investigate existing solutions and prior art for a problem (PR 2.6)."""
        return self._prior_art_investigator.investigate(
            problem_id=problem_id,
            problem_title=problem_title,
            problem_description=problem_description,
            catalog=catalog,
            sources_searched=sources_searched,
            categories=categories,
            min_relevance=min_relevance,
        )

    def assess_opportunity(
        self,
        problem_id: str,
        problem_title: str,
        dimension_inputs: list[DimensionInput],
        weight_profiles: list[WeightProfile] | None = None,
    ) -> OpportunityAssessmentResult:
        """Assess impact, feasibility, and opportunity across 6 separate dimensions (PR 2.7)."""
        return self._impact_assessor.assess(
            problem_id=problem_id,
            problem_title=problem_title,
            dimension_inputs=dimension_inputs,
            weight_profiles=weight_profiles,
        )

    def run_on_fixture(
        self,
        investigation: FrontierInvestigationInput,
        fixtures: list[dict[str, Any]],
    ) -> list[ProblemDossier]:
        """Run FRONTIER against test fixtures and return schema-valid ProblemDossiers."""
        dossiers: list[ProblemDossier] = []
        for item in fixtures:
            evidence_items = self._build_evidence(item)
            if not evidence_items:
                continue

            candidate = ProblemCandidate(
                title=str(item["title"]),
                domain=investigation.domain,
                description=str(item["description"]),
                affected_groups=[str(g) for g in item.get("affected_groups", [])],
                evidence_ids=[ev.id for ev in evidence_items],
                status=ProblemStatus.CANDIDATE,
            )
            if not is_valid_candidate_problem(candidate, self.contract.candidate_criteria):
                continue

            dimension_scores = self._build_dimension_scores(item, [ev.id for ev in evidence_items])
            uncertainty_summary = self._summarize_uncertainty(evidence_items)

            dossier = ProblemDossier(
                investigation_id=investigation.investigation_id,
                problem=candidate,
                stages_completed=[
                    ResearchStage.INTAKE,
                    ResearchStage.SIGNAL_DISCOVERY,
                    ResearchStage.VALIDATION,
                    ResearchStage.IMPACT_ASSESSMENT,
                    ResearchStage.DOSSIER_SYNTHESIS,
                ],
                dimension_scores=dimension_scores,
                uncertainty_summary=uncertainty_summary,
                evidence_items=evidence_items,
                gaps=[str(g) for g in item.get("gaps", ["Further field validation needed."])],
                recommended_next_steps=[
                    str(s)
                    for s in item.get(
                        "recommended_next_steps",
                        ["Verify signal frequency with primary source data."],
                    )
                ],
            )
            dossiers.append(dossier)
        return dossiers

    def _build_evidence(self, item: dict[str, Any]) -> list[EvidenceItem]:
        raw_evidence = item.get("evidence", [])
        results: list[EvidenceItem] = []
        for ev in raw_evidence:
            results.append(
                EvidenceItem(
                    source_id=str(ev.get("source_id", "fixture-source")),
                    excerpt=str(ev["excerpt"]),
                    citation_locator=str(ev.get("citation_locator", "fixture:line-1")),
                    quality_score=float(ev.get("quality_score", 0.7)),
                    limitations=[str(lim) for lim in ev.get("limitations", [])],
                )
            )
        return results

    def _build_dimension_scores(
        self,
        item: dict[str, Any],
        evidence_ids: list[str],
    ) -> list[DimensionScore]:
        raw_scores: dict[str, float] = item.get("dimension_scores", {})
        scores: list[DimensionScore] = []
        min_ev = self.contract.uncertainty_policy.min_evidence_for_validation
        has_sufficient = len(evidence_ids) >= min_ev
        confidence = 0.6 if has_sufficient else 0.35
        note = (
            "Supported by multiple fixture evidence items; subject to field bias."
            if has_sufficient
            else "Preliminary fixture-based estimate; requires independent corroboration."
        )
        for dim in self.contract.ranking_dimensions:
            val = float(raw_scores.get(dim.value, 0.5))
            scores.append(
                DimensionScore(
                    dimension=dim,
                    score=max(0.0, min(1.0, val)),
                    confidence=confidence,
                    evidence_ids=evidence_ids,
                    uncertainty_note=note,
                )
            )
        return scores

    def _summarize_uncertainty(self, evidence_items: list[EvidenceItem]) -> str:
        if len(evidence_items) < self.contract.uncertainty_policy.min_evidence_for_validation:
            return (
                f"{self.contract.uncertainty_policy.insufficient_evidence_label}: "
                f"only {len(evidence_items)} evidence item(s) available."
            )
        return "Moderate uncertainty: grounded in fixture evidence; external validation pending."

    def generate_hypotheses(self, item: HypothesisGenerationInput) -> HypothesisGenerationResult:
        """Generate falsifiable research questions, competing explanations, and hypotheses (PR 2.8)."""
        return self._hypothesis_generator.generate(item)

    def build_dossier(self, data: DossierInput) -> DetailedProblemDossier:
        """Build a structured problem dossier with citations, gaps, and alternatives (PR 2.9)."""
        return self._dossier_workflow.build_dossier(data)

    def submit_dossier_review(
        self,
        dossier: DetailedProblemDossier,
        review: ExpertReviewRecord,
    ) -> DetailedProblemDossier:
        """Record an independent expert review without mutating AI claims (PR 2.9)."""
        return self._dossier_workflow.submit_review(dossier, review)
