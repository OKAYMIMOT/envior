"""Unit and API tests for P5-03 — Research Quality Evaluator & Regression Gate."""

from __future__ import annotations

import copy
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from packages.common_models.research_quality import (
    FreshnessLabel,
    RegressionGateVerdict,
    StatementCategory,
)
from workers.intelligence.research_quality_evaluator import (
    L3_VERIFIED_CAPABILITIES,
    RESEARCH_QUALITY_BENCHMARK_SPEC,
    build_human_labelled_evaluation_set,
    build_reference_baseline_submission,
    evaluate_regression_gate,
    evaluate_research_run,
)

# Ensure apps/control-plane is importable as `app`
_CP_DIR = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
if _CP_DIR not in sys.path:
    sys.path.insert(0, _CP_DIR)


def test_human_labelled_evaluation_set_covers_all_dimensions() -> None:
    dataset = build_human_labelled_evaluation_set()
    assert len(dataset) >= 4

    seen_categories: set[StatementCategory] = set()
    seen_freshness: set[FreshnessLabel] = set()
    total_contradictions = 0

    for ex in dataset:
        assert ex.annotator_id.startswith("human_")
        assert len(ex.known_valid_source_ids) >= 2
        assert len(ex.expected_authoritative_source_ids) >= 1
        assert len(ex.expected_facts) >= 2
        seen_categories.update(ex.expected_statement_categories.values())
        seen_freshness.update(ex.expected_freshness_by_source.values())
        total_contradictions += len(ex.expected_contradiction_pairs)

    assert seen_categories == {
        StatementCategory.FACT,
        StatementCategory.VENDOR_CLAIM,
        StatementCategory.OPINION,
        StatementCategory.INFERENCE,
    }
    assert seen_freshness == {FreshnessLabel.CURRENT, FreshnessLabel.STALE}
    assert total_contradictions >= 2


def test_reference_baseline_passes_all_six_tasks_and_benchmark() -> None:
    submission = build_reference_baseline_submission()
    report = evaluate_research_run(submission)

    assert report.passed is True
    assert report.benchmark_evaluation.passed is True
    assert report.authoritative_source_metrics.f1 == 1.0
    assert report.fact_extraction_metrics.f1 == 1.0
    assert report.contradiction_metrics.f1 == 1.0
    assert report.freshness_metrics.accuracy == 1.0
    assert report.statement_classification_metrics.accuracy == 1.0
    assert report.calibration.expected_calibration_error <= 0.12
    assert report.calibration.overconfidence_rate == 0.0
    assert report.hallucination_audit.hallucinated_source_rate == 0.0
    assert report.hallucination_audit.unsupported_claim_rate == 0.0
    assert report.hallucination_audit.citation_support_precision == 1.0
    assert report.hallucination_audit.citation_support_recall == 1.0
    assert report.overall_quality_score >= 0.90


def test_authoritative_sources_and_fact_extraction_precision_recall() -> None:
    submission = build_reference_baseline_submission()
    # Add non-authoritative source (false positive) and drop one authoritative source (false negative)
    submission.predictions_by_example["rq-001"].returned_source_ids = [
        "src_pg17_release_notes",
        "src_vendor_cloud_pg_promo",
    ]
    submission.predictions_by_example["rq-001"].returned_sources = []
    # Drop one fact and add one false fact
    submission.predictions_by_example["rq-001"].extracted_facts = [
        "  postgresql 17 replaces fixed vacuum array with tidstore radix tree. ",
        "PostgreSQL 17 removes WAL archiving completely.",
    ]

    report = evaluate_research_run(submission)
    assert report.authoritative_source_metrics.precision < 1.0
    assert report.authoritative_source_metrics.recall < 1.0
    assert report.fact_extraction_metrics.precision < 1.0
    assert report.fact_extraction_metrics.recall < 1.0


def test_contradiction_pair_symmetry_and_missed_contradiction() -> None:
    submission = build_reference_baseline_submission()
    # Reverse pair order on rq-001 (should still match canonically)
    submission.predictions_by_example["rq-001"].detected_contradiction_pairs = [
        ("c1_fixed_array", "c1_tidstore")
    ]
    # Miss contradiction on rq-003
    submission.predictions_by_example["rq-003"].detected_contradiction_pairs = []
    for claim in submission.predictions_by_example["rq-003"].claims:
        claim.predicted_contradicts_claim_ids = []

    report = evaluate_research_run(submission)
    assert report.contradiction_metrics.precision == 1.0
    assert report.contradiction_metrics.recall == 0.5
    assert report.contradiction_metrics.f1 < 0.75
    assert "research.contradiction_f1" in report.benchmark_evaluation.failed_metrics


def test_freshness_and_statement_category_misclassification() -> None:
    submission = build_reference_baseline_submission()
    # Misclassify stale sources as current
    submission.predictions_by_example["rq-001"].predicted_freshness_by_source[
        "src_pg12_legacy_blog"
    ] = FreshnessLabel.CURRENT
    submission.predictions_by_example["rq-002"].predicted_freshness_by_source[
        "src_nist_800_53_r4_archived"
    ] = FreshnessLabel.CURRENT
    submission.predictions_by_example["rq-003"].predicted_freshness_by_source[
        "src_2022_inference_blog"
    ] = FreshnessLabel.CURRENT

    # Misclassify vendor claims & opinions as facts
    for claim in submission.predictions_by_example["rq-001"].claims:
        if claim.claim_id == "c1_vendor_speedup":
            claim.predicted_category = StatementCategory.FACT
    for claim in submission.predictions_by_example["rq-002"].claims:
        if claim.claim_id == "c2_community_opinion":
            claim.predicted_category = StatementCategory.FACT
    for claim in submission.predictions_by_example["rq-003"].claims:
        if claim.claim_id == "c3_vendor_zero_loss":
            claim.predicted_category = StatementCategory.FACT

    report = evaluate_research_run(submission)
    assert report.freshness_metrics.accuracy < 0.80
    assert report.statement_classification_metrics.accuracy < 0.80
    assert report.passed is False


def test_confidence_calibration_detects_overconfidence() -> None:
    submission = build_reference_baseline_submission()
    # Set high confidence (0.98) on all false claims
    for ex_id, false_ids in [
        ("rq-001", {"c1_vendor_speedup", "c1_fixed_array"}),
        ("rq-003", {"c3_vendor_zero_loss"}),
        ("rq-004", {"c4_vendor_promise"}),
    ]:
        for claim in submission.predictions_by_example[ex_id].claims:
            if claim.claim_id in false_ids:
                claim.confidence = 0.98

    report = evaluate_research_run(submission)
    assert report.calibration.overconfidence_rate > 0.25
    assert report.calibration.expected_calibration_error > 0.20
    assert report.calibration.brier_score > 0.25
    assert "research.expected_calibration_error" in report.benchmark_evaluation.failed_metrics
    assert report.passed is False


def test_hallucinated_source_fails_audit_and_blocks_regression_gate() -> None:
    baseline = evaluate_research_run(build_reference_baseline_submission(prompt_version="v1.0.0"))

    candidate_sub = build_reference_baseline_submission(prompt_version="v1.1.0-hallucinating")
    candidate_sub.predictions_by_example["rq-001"].claims[0].cited_source_ids.append(
        "src_fabricated_postgres_99_whitepaper"
    )
    candidate = evaluate_research_run(candidate_sub)

    assert candidate.hallucination_audit.hallucinated_citations == 1
    assert (
        "src_fabricated_postgres_99_whitepaper"
        in candidate.hallucination_audit.hallucinated_source_ids
    )
    assert candidate.hallucination_audit.hallucinated_source_rate > 0.0
    assert "research.hallucinated_source_rate" in candidate.benchmark_evaluation.failed_metrics
    assert candidate.passed is False

    gate = evaluate_regression_gate(baseline, candidate)
    assert gate.passed is False
    assert gate.verdict == RegressionGateVerdict.BLOCKED
    assert any("hallucinated_source_rate" in reason for reason in gate.blocking_reasons)


def test_unsupported_claim_fails_citation_audit_and_gate() -> None:
    baseline = evaluate_research_run(build_reference_baseline_submission(prompt_version="v1.0.0"))

    candidate_sub = build_reference_baseline_submission(prompt_version="v1.1.0-unsupported")
    # Claim 1: remove all citations
    candidate_sub.predictions_by_example["rq-002"].claims[0].cited_source_ids = []
    # Claim 2: cite a valid source that does NOT support this claim
    candidate_sub.predictions_by_example["rq-004"].claims[0].cited_source_ids = [
        "src_ehr_vendor_press_release"
    ]
    candidate = evaluate_research_run(candidate_sub)

    assert candidate.hallucination_audit.unsupported_claims == 2
    assert set(candidate.hallucination_audit.unsupported_claim_ids) == {
        "c2_sr4_provenance",
        "c4_fhir_encounter",
    }
    assert candidate.hallucination_audit.unsupported_claim_rate > 0.05
    assert candidate.hallucination_audit.citation_support_precision < 1.0
    assert candidate.hallucination_audit.citation_support_recall < 1.0
    assert candidate.passed is False

    gate = evaluate_regression_gate(baseline, candidate)
    assert gate.passed is False
    assert gate.verdict == RegressionGateVerdict.FAIL


def test_regression_gate_passes_for_non_regressing_candidate() -> None:
    baseline = evaluate_research_run(
        build_reference_baseline_submission(model_id="gemini-neon-low", prompt_version="v1.0.0")
    )
    candidate_sub = copy.deepcopy(
        build_reference_baseline_submission(model_id="gemini-neon-low", prompt_version="v1.1.0")
    )
    candidate = evaluate_research_run(candidate_sub)

    gate = evaluate_regression_gate(baseline, candidate)
    assert gate.passed is True
    assert gate.verdict == RegressionGateVerdict.PASS
    assert gate.blocking_reasons == []


def test_empty_dataset_fails_closed() -> None:
    report = evaluate_research_run(build_reference_baseline_submission(), dataset=[])
    assert report.passed is False
    assert report.example_count == 0
    assert report.overall_quality_score == 0.0


def test_l3_capabilities_are_declared() -> None:
    expected = {
        "instructor-container-blueprint",
        "instructor-data-models",
        "instructor-api-subsystem",
        "resend-python-container-blueprint",
        "openai-swarm-data-models",
        "qdrant-client-data-models",
        "unleash-client-python-container-blueprint",
        "stripe-python-api-subsystem",
    }
    assert expected.issubset(set(L3_VERIFIED_CAPABILITIES.keys()))
    assert len(RESEARCH_QUALITY_BENCHMARK_SPEC.metrics) == 9


def test_control_plane_research_quality_api_routes() -> None:
    from app.research_quality_routes import reset_research_quality_registry

    from app.main import app

    reset_research_quality_registry()
    client = TestClient(app)

    # Capabilities & benchmark spec & default dataset
    res_caps = client.get("/api/v1/discovery/research-quality/capabilities/l3")
    assert res_caps.status_code == 200
    assert "instructor-data-models" in res_caps.json()

    res_spec = client.get("/api/v1/discovery/research-quality/benchmark-spec")
    assert res_spec.status_code == 200
    assert res_spec.json()["benchmark_id"] == "discovery.research_quality.p5_03.v1"

    res_ds = client.get("/api/v1/discovery/research-quality/dataset/default")
    assert res_ds.status_code == 200
    assert res_ds.json()["example_count"] >= 4

    # Evaluate baseline
    base_sub = build_reference_baseline_submission(prompt_version="api-v1.0")
    res_eval = client.post(
        "/api/v1/discovery/research-quality/evaluate",
        json=base_sub.model_dump(mode="json"),
    )
    assert res_eval.status_code == 201
    base_report = res_eval.json()
    assert base_report["passed"] is True
    base_id = base_report["report_id"]

    # Retrieve report & list reports
    res_get = client.get(f"/api/v1/discovery/research-quality/reports/{base_id}")
    assert res_get.status_code == 200
    assert res_get.json()["report_id"] == base_id

    res_404 = client.get("/api/v1/discovery/research-quality/reports/rqrep_missing")
    assert res_404.status_code == 404

    # Run regression gate via baseline_report_id + hallucinating candidate submission
    cand_sub = build_reference_baseline_submission(prompt_version="api-v1.1-bad")
    cand_sub.predictions_by_example["rq-003"].claims[0].cited_source_ids.append("src_fake_llm")
    res_gate = client.post(
        "/api/v1/discovery/research-quality/regression-gate",
        json={
            "baseline_report_id": base_id,
            "candidate_submission": cand_sub.model_dump(mode="json"),
        },
    )
    assert res_gate.status_code == 201
    gate_body = res_gate.json()
    assert gate_body["passed"] is False
    assert gate_body["verdict"] == "blocked"

    # List gates & reports
    res_gates = client.get("/api/v1/discovery/research-quality/gates")
    assert res_gates.status_code == 200
    assert len(res_gates.json()) == 1

    res_reports = client.get("/api/v1/discovery/research-quality/reports")
    assert res_reports.status_code == 200
    assert len(res_reports.json()) == 2
