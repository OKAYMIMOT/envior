"""P5-03 — Research Quality Evaluator & Regression Gate.

Measures Discovery research quality rather than counting sources across six
benchmark tasks:
1. Finding authoritative sources.
2. Extracting facts accurately.
3. Identifying contradictions.
4. Distinguishing current from stale information.
5. Separating fact, vendor claim, opinion, and inference.
6. Producing appropriately calibrated confidence.

Also provides hallucinated-source and unsupported-claim audits, citation-support
precision/recall metrics, a human-labelled evaluation set, and a deterministic
regression gate required before changing research models or prompts.

Reuses existing ENVIOR contracts (`packages.discovery_contracts.benchmarks`,
`packages.discovery_contracts.claim_verification`) and L3-verified capabilities.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from packages.common_models.research_quality import (
    AuthorityTier,
    BenchmarkTaskType,
    CalibrationBin,
    CalibrationMetrics,
    EvaluatedSource,
    ExamplePrediction,
    ExtractedClaimPrediction,
    FreshnessLabel,
    HallucinationAudit,
    HumanLabelledExample,
    RegressionDelta,
    RegressionGateDecision,
    RegressionGateThresholds,
    RegressionGateVerdict,
    ResearchQualityReport,
    ResearchRunSubmission,
    StatementCategory,
    TaskMetricSummary,
)
from packages.discovery_contracts.benchmarks import (
    BenchmarkMeasurement,
    ComparisonDirection,
    MetricCategory,
    MetricDefinition,
    SpecializedSystem,
    SystemBenchmarkSpec,
    evaluate_benchmark_run,
)
from packages.discovery_contracts.claim_verification import (
    Claim,
    EvidenceItem,
    EvidenceStance,
    verify_claim,
)

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Structured Pydantic evaluation, claim, and report contracts",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "Typed FastAPI evaluation and regression-gate subsystem",
    },
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Reproducible containerized evaluation worker blueprint",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Multi-agent research run submission and handoff schemas",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Vector/retrieval source-record and scoring contracts",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Feature-flag / prompt-rollout gating semantics for regression gates",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Alerting and regression-gate notification transport blueprint",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Versioned idempotent API contract and error-envelope pattern",
    },
}

DEFAULT_DATASET_ID = "p5_03_human_labelled_v1"

RESEARCH_QUALITY_BENCHMARK_SPEC = SystemBenchmarkSpec(
    system=SpecializedSystem.EVIDENCE,
    benchmark_id="discovery.research_quality.p5_03.v1",
    baseline_name="source_count_only_discovery",
    dataset_fixture_id=DEFAULT_DATASET_ID,
    deterministic_seed=42,
    metrics=[
        MetricDefinition(
            metric_id="research.authoritative_source_f1",
            name="Authoritative Source Finding F1",
            category=MetricCategory.EVIDENCE_QUALITY,
            unit="f1",
            direction=ComparisonDirection.HIGHER_IS_BETTER,
            baseline_value=0.50,
            target_threshold=0.80,
            measurement_method="Micro-F1 of returned authoritative source IDs against human labels.",
        ),
        MetricDefinition(
            metric_id="research.fact_extraction_f1",
            name="Fact Extraction F1",
            category=MetricCategory.ACCURACY,
            unit="f1",
            direction=ComparisonDirection.HIGHER_IS_BETTER,
            baseline_value=0.55,
            target_threshold=0.80,
            measurement_method="Micro-F1 of normalized extracted facts against human-labelled facts.",
        ),
        MetricDefinition(
            metric_id="research.contradiction_f1",
            name="Contradiction Identification F1",
            category=MetricCategory.ACCURACY,
            unit="f1",
            direction=ComparisonDirection.HIGHER_IS_BETTER,
            baseline_value=0.40,
            target_threshold=0.75,
            measurement_method="Micro-F1 of canonical contradiction claim pairs against human labels.",
        ),
        MetricDefinition(
            metric_id="research.freshness_accuracy",
            name="Current vs Stale Discrimination Accuracy",
            category=MetricCategory.EVIDENCE_QUALITY,
            unit="ratio",
            direction=ComparisonDirection.HIGHER_IS_BETTER,
            baseline_value=0.55,
            target_threshold=0.80,
            measurement_method="Fraction of sources correctly classified as current vs stale.",
        ),
        MetricDefinition(
            metric_id="research.statement_classification_accuracy",
            name="Fact / Vendor Claim / Opinion / Inference Accuracy",
            category=MetricCategory.ACCURACY,
            unit="ratio",
            direction=ComparisonDirection.HIGHER_IS_BETTER,
            baseline_value=0.50,
            target_threshold=0.80,
            measurement_method=(
                "Fraction of claims accurately separated into fact, vendor_claim, opinion, or inference."
            ),
        ),
        MetricDefinition(
            metric_id="research.citation_support_precision",
            name="Citation Support Precision",
            category=MetricCategory.EVIDENCE_QUALITY,
            unit="ratio",
            direction=ComparisonDirection.HIGHER_IS_BETTER,
            baseline_value=0.60,
            target_threshold=0.85,
            measurement_method="Fraction of cited (claim, source) pairs that genuinely support the claim.",
        ),
        MetricDefinition(
            metric_id="research.hallucinated_source_rate",
            name="Hallucinated Source Rate",
            category=MetricCategory.REPRODUCIBILITY,
            unit="ratio",
            direction=ComparisonDirection.LOWER_IS_BETTER,
            baseline_value=0.15,
            target_threshold=0.0,
            measurement_method="Fraction of citations referencing sources absent from the verified registry.",
        ),
        MetricDefinition(
            metric_id="research.unsupported_claim_rate",
            name="Unsupported Claim Rate",
            category=MetricCategory.EVIDENCE_QUALITY,
            unit="ratio",
            direction=ComparisonDirection.LOWER_IS_BETTER,
            baseline_value=0.25,
            target_threshold=0.05,
            measurement_method="Fraction of claims lacking any valid supporting source citation.",
        ),
        MetricDefinition(
            metric_id="research.expected_calibration_error",
            name="Confidence Expected Calibration Error (ECE)",
            category=MetricCategory.ACCURACY,
            unit="ece",
            direction=ComparisonDirection.LOWER_IS_BETTER,
            baseline_value=0.25,
            target_threshold=0.12,
            measurement_method="Weighted reliability-bin ECE between predicted confidence and truthfulness.",
        ),
    ],
)


def _normalize_text(value: str) -> str:
    return " ".join(value.strip().lower().split())


def _canonical_pair(pair: tuple[str, str]) -> tuple[str, str]:
    a, b = pair[0].strip(), pair[1].strip()
    return (a, b) if a <= b else (b, a)


def _precision_recall_f1(tp: int, fp: int, fn: int) -> tuple[float, float, float]:
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2 * precision * recall) / (precision + recall) if (precision + recall) > 0 else 0.0
    return round(precision, 4), round(recall, 4), round(f1, 4)


def evaluate_authoritative_sources(
    dataset: list[HumanLabelledExample],
    predictions: dict[str, ExamplePrediction],
) -> TaskMetricSummary:
    """Task 1: Evaluate precision/recall/F1 of finding authoritative sources."""
    tp = fp = fn = 0
    per_example: dict[str, dict[str, Any]] = {}
    for ex in dataset:
        pred = predictions.get(ex.example_id)
        expected = set(ex.expected_authoritative_source_ids)
        returned = set(pred.returned_source_ids) if pred else set()
        if pred and pred.returned_sources:
            returned |= {s.source_id for s in pred.returned_sources}
        ex_tp = len(expected & returned)
        ex_fp = len(returned - expected)
        ex_fn = len(expected - returned)
        tp += ex_tp
        fp += ex_fp
        fn += ex_fn
        per_example[ex.example_id] = {"tp": ex_tp, "fp": ex_fp, "fn": ex_fn}

    precision, recall, f1 = _precision_recall_f1(tp, fp, fn)
    total = tp + fp + fn
    accuracy = round(tp / total, 4) if total > 0 else 1.0
    return TaskMetricSummary(
        task_type=BenchmarkTaskType.AUTHORITATIVE_SOURCE_FINDING,
        precision=precision,
        recall=recall,
        f1=f1,
        accuracy=accuracy,
        sample_count=len(dataset),
        details={"tp": tp, "fp": fp, "fn": fn, "per_example": per_example},
    )


def evaluate_fact_extraction(
    dataset: list[HumanLabelledExample],
    predictions: dict[str, ExamplePrediction],
) -> TaskMetricSummary:
    """Task 2: Evaluate precision/recall/F1 of accurate fact extraction."""
    tp = fp = fn = 0
    for ex in dataset:
        pred = predictions.get(ex.example_id)
        expected = {_normalize_text(f) for f in ex.expected_facts}
        extracted = {_normalize_text(f) for f in (pred.extracted_facts if pred else [])}
        tp += len(expected & extracted)
        fp += len(extracted - expected)
        fn += len(expected - extracted)

    precision, recall, f1 = _precision_recall_f1(tp, fp, fn)
    total = tp + fp + fn
    accuracy = round(tp / total, 4) if total > 0 else 1.0
    return TaskMetricSummary(
        task_type=BenchmarkTaskType.FACT_EXTRACTION,
        precision=precision,
        recall=recall,
        f1=f1,
        accuracy=accuracy,
        sample_count=len(dataset),
        details={"tp": tp, "fp": fp, "fn": fn},
    )


def evaluate_contradiction_identification(
    dataset: list[HumanLabelledExample],
    predictions: dict[str, ExamplePrediction],
) -> TaskMetricSummary:
    """Task 3: Evaluate precision/recall/F1 of identifying contradicting claims.

    Also cross-checks claim contradiction links using `verify_claim` from
    `packages.discovery_contracts.claim_verification`.
    """
    tp = fp = fn = 0
    verified_contested_claims = 0

    for ex in dataset:
        pred = predictions.get(ex.example_id)
        expected_pairs = {_canonical_pair(p) for p in ex.expected_contradiction_pairs}
        predicted_pairs: set[tuple[str, str]] = set()
        if pred:
            predicted_pairs |= {_canonical_pair(p) for p in pred.detected_contradiction_pairs}
            for claim in pred.claims:
                for other_id in claim.predicted_contradicts_claim_ids:
                    if other_id != claim.claim_id:
                        predicted_pairs.add(_canonical_pair((claim.claim_id, other_id)))
                # Use existing ENVIOR claim verifier to check contested evidence
                if claim.cited_source_ids and claim.predicted_contradicts_claim_ids:
                    ev_items = [
                        EvidenceItem(
                            evidence_id=f"ev_sup_{claim.claim_id}_{sid}",
                            source_id=sid,
                            stance=EvidenceStance.CORROBORATING,
                        )
                        for sid in claim.cited_source_ids
                    ] + [
                        EvidenceItem(
                            evidence_id=f"ev_con_{claim.claim_id}_{cid}",
                            source_id=f"contradicting_{cid}",
                            stance=EvidenceStance.CONTRADICTING,
                        )
                        for cid in claim.predicted_contradicts_claim_ids
                    ]
                    res = verify_claim(
                        Claim(claim_id=claim.claim_id, statement=claim.statement, evidence=ev_items)
                    )
                    if res.independent_contradicting_count > 0:
                        verified_contested_claims += 1

        tp += len(expected_pairs & predicted_pairs)
        fp += len(predicted_pairs - expected_pairs)
        fn += len(expected_pairs - predicted_pairs)

    if tp == 0 and fp == 0 and fn == 0:
        precision = recall = f1 = accuracy = 1.0
    else:
        precision, recall, f1 = _precision_recall_f1(tp, fp, fn)
        accuracy = round(tp / (tp + fp + fn), 4)

    return TaskMetricSummary(
        task_type=BenchmarkTaskType.CONTRADICTION_IDENTIFICATION,
        precision=precision,
        recall=recall,
        f1=f1,
        accuracy=accuracy,
        sample_count=len(dataset),
        details={
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "verified_contested_claims": verified_contested_claims,
        },
    )


def evaluate_freshness_discrimination(
    dataset: list[HumanLabelledExample],
    predictions: dict[str, ExamplePrediction],
) -> TaskMetricSummary:
    """Task 4: Evaluate distinguishing current from stale information."""
    correct = total = 0
    stale_tp = stale_fp = stale_fn = 0

    for ex in dataset:
        pred = predictions.get(ex.example_id)
        pred_map = pred.predicted_freshness_by_source if pred else {}
        for source_id, expected_label in ex.expected_freshness_by_source.items():
            total += 1
            predicted_label = pred_map.get(source_id)
            if predicted_label == expected_label:
                correct += 1
            if expected_label == FreshnessLabel.STALE and predicted_label == FreshnessLabel.STALE:
                stale_tp += 1
            elif expected_label != FreshnessLabel.STALE and predicted_label == FreshnessLabel.STALE:
                stale_fp += 1
            elif expected_label == FreshnessLabel.STALE and predicted_label != FreshnessLabel.STALE:
                stale_fn += 1

    precision, recall, f1 = _precision_recall_f1(stale_tp, stale_fp, stale_fn)
    accuracy = round(correct / total, 4) if total > 0 else 0.0
    return TaskMetricSummary(
        task_type=BenchmarkTaskType.FRESHNESS_DISCRIMINATION,
        precision=precision,
        recall=recall,
        f1=f1,
        accuracy=accuracy,
        sample_count=total,
        details={
            "correct": correct,
            "total": total,
            "stale_tp": stale_tp,
            "stale_fp": stale_fp,
            "stale_fn": stale_fn,
        },
    )


def evaluate_statement_classification(
    dataset: list[HumanLabelledExample],
    predictions: dict[str, ExamplePrediction],
) -> TaskMetricSummary:
    """Task 5: Evaluate separating fact, vendor_claim, opinion, and inference."""
    correct = total = 0
    per_category_counts: dict[str, dict[str, int]] = {
        cat.value: {"tp": 0, "fp": 0, "fn": 0} for cat in StatementCategory
    }

    for ex in dataset:
        pred = predictions.get(ex.example_id)
        pred_by_claim = {c.claim_id: c.predicted_category for c in (pred.claims if pred else [])}
        for claim_id, expected_cat in ex.expected_statement_categories.items():
            total += 1
            predicted_cat = pred_by_claim.get(claim_id)
            if predicted_cat == expected_cat:
                correct += 1
                per_category_counts[expected_cat.value]["tp"] += 1
            else:
                per_category_counts[expected_cat.value]["fn"] += 1
                if predicted_cat is not None:
                    per_category_counts[predicted_cat.value]["fp"] += 1

    macro_p: list[float] = []
    macro_r: list[float] = []
    macro_f1: list[float] = []
    per_category_metrics: dict[str, dict[str, float]] = {}
    for cat_name, counts in per_category_counts.items():
        if counts["tp"] + counts["fp"] + counts["fn"] == 0:
            continue
        p, r, f1 = _precision_recall_f1(counts["tp"], counts["fp"], counts["fn"])
        macro_p.append(p)
        macro_r.append(r)
        macro_f1.append(f1)
        per_category_metrics[cat_name] = {"precision": p, "recall": r, "f1": f1}

    avg_p = round(sum(macro_p) / len(macro_p), 4) if macro_p else 0.0
    avg_r = round(sum(macro_r) / len(macro_r), 4) if macro_r else 0.0
    avg_f1 = round(sum(macro_f1) / len(macro_f1), 4) if macro_f1 else 0.0
    accuracy = round(correct / total, 4) if total > 0 else 0.0

    return TaskMetricSummary(
        task_type=BenchmarkTaskType.STATEMENT_CLASSIFICATION,
        precision=avg_p,
        recall=avg_r,
        f1=avg_f1,
        accuracy=accuracy,
        sample_count=total,
        details={
            "correct": correct,
            "total": total,
            "per_category": per_category_metrics,
        },
    )


def evaluate_confidence_calibration(
    dataset: list[HumanLabelledExample],
    predictions: dict[str, ExamplePrediction],
    num_bins: int = 5,
) -> CalibrationMetrics:
    """Task 6: Compute Expected Calibration Error (ECE), Brier score, and overconfidence."""
    pairs: list[tuple[float, int]] = []
    overconfident = 0

    for ex in dataset:
        pred = predictions.get(ex.example_id)
        pred_by_claim = {c.claim_id: c for c in (pred.claims if pred else [])}
        for claim_id, is_true in ex.expected_claim_truthfulness.items():
            claim_pred = pred_by_claim.get(claim_id)
            if claim_pred is None:
                continue
            conf = claim_pred.confidence
            outcome = 1 if is_true else 0
            pairs.append((conf, outcome))
            if conf >= 0.8 and outcome == 0:
                overconfident += 1

    if not pairs:
        return CalibrationMetrics(
            sample_count=0,
            expected_calibration_error=1.0,
            brier_score=1.0,
            mean_confidence=0.0,
            empirical_accuracy=0.0,
            overconfidence_rate=0.0,
            bins=[],
        )

    n = len(pairs)
    brier = sum((conf - outcome) ** 2 for conf, outcome in pairs) / n
    mean_conf = sum(conf for conf, _ in pairs) / n
    emp_acc = sum(outcome for _, outcome in pairs) / n
    overconf_rate = overconfident / n

    bins: list[CalibrationBin] = []
    ece = 0.0
    step = 1.0 / num_bins
    for idx in range(num_bins):
        low = round(idx * step, 4)
        high = round((idx + 1) * step, 4)
        if idx == num_bins - 1:
            bucket = [(c, y) for c, y in pairs if low <= c <= high]
        else:
            bucket = [(c, y) for c, y in pairs if low <= c < high]
        if not bucket:
            continue
        b_conf = sum(c for c, _ in bucket) / len(bucket)
        b_acc = sum(y for _, y in bucket) / len(bucket)
        gap = abs(b_conf - b_acc)
        ece += (len(bucket) / n) * gap
        bins.append(
            CalibrationBin(
                bin_index=idx,
                lower_bound=low,
                upper_bound=high,
                count=len(bucket),
                avg_confidence=round(b_conf, 4),
                empirical_accuracy=round(b_acc, 4),
                calibration_gap=round(gap, 4),
            )
        )

    return CalibrationMetrics(
        sample_count=n,
        expected_calibration_error=round(ece, 4),
        brier_score=round(brier, 4),
        mean_confidence=round(mean_conf, 4),
        empirical_accuracy=round(emp_acc, 4),
        overconfidence_rate=round(overconf_rate, 4),
        bins=bins,
    )


def audit_hallucinations_and_citation_support(
    dataset: list[HumanLabelledExample],
    predictions: dict[str, ExamplePrediction],
) -> HallucinationAudit:
    """Detect hallucinated sources, unsupported claims, and measure citation support."""
    total_citations = 0
    hallucinated_citations = 0
    hallucinated_source_ids: set[str] = set()

    total_claims = 0
    unsupported_claims = 0
    unsupported_claim_ids: list[str] = []

    citation_tp = 0
    citation_fp = 0
    citation_fn = 0

    for ex in dataset:
        valid_sources = set(ex.known_valid_source_ids)
        pred = predictions.get(ex.example_id)
        if pred is None:
            for _claim_id, expected_srcs in ex.supported_claim_sources.items():
                if expected_srcs:
                    citation_fn += len(expected_srcs)
            continue

        # Check returned sources for fabricated IDs
        for sid in pred.returned_source_ids:
            if sid not in valid_sources:
                hallucinated_source_ids.add(sid)
        for src in pred.returned_sources:
            if src.source_id not in valid_sources:
                hallucinated_source_ids.add(src.source_id)

        pred_claim_map = {c.claim_id: c for c in pred.claims}
        for claim in pred.claims:
            total_claims += 1
            cited = list(dict.fromkeys(claim.cited_source_ids))
            expected_support = set(ex.supported_claim_sources.get(claim.claim_id, []))

            valid_supporting_found = False
            for sid in cited:
                total_citations += 1
                if sid not in valid_sources:
                    hallucinated_citations += 1
                    hallucinated_source_ids.add(sid)
                    citation_fp += 1
                elif sid in expected_support:
                    citation_tp += 1
                    valid_supporting_found = True
                else:
                    citation_fp += 1

            # A claim is unsupported if it has no citations or none of its valid citations support it
            if not cited or not valid_supporting_found:
                # Claims expected to have no supporting sources (e.g., pure unsupported assertions)
                # are still flagged as unsupported claims when emitted without valid backing.
                unsupported_claims += 1
                unsupported_claim_ids.append(claim.claim_id)

        for claim_id, expected_srcs in ex.supported_claim_sources.items():
            expected_set = set(expected_srcs)
            cited_set = (
                set(pred_claim_map[claim_id].cited_source_ids)
                if claim_id in pred_claim_map
                else set()
            )
            citation_fn += len(expected_set - cited_set)

    # Also account for hallucinated returned sources even if not cited in a claim
    if total_citations == 0 and hallucinated_source_ids:
        total_citations = len(hallucinated_source_ids)
        hallucinated_citations = len(hallucinated_source_ids)

    hallucinated_rate = (
        round(hallucinated_citations / total_citations, 4) if total_citations > 0 else 0.0
    )
    unsupported_rate = round(unsupported_claims / total_claims, 4) if total_claims > 0 else 1.0
    cit_precision, cit_recall, _ = _precision_recall_f1(citation_tp, citation_fp, citation_fn)

    return HallucinationAudit(
        total_citations=total_citations,
        hallucinated_citations=hallucinated_citations,
        hallucinated_source_rate=hallucinated_rate,
        hallucinated_source_ids=sorted(hallucinated_source_ids),
        total_claims=total_claims,
        unsupported_claims=unsupported_claims,
        unsupported_claim_rate=unsupported_rate,
        unsupported_claim_ids=unsupported_claim_ids,
        citation_support_precision=cit_precision,
        citation_support_recall=cit_recall,
    )


def evaluate_research_run(
    submission: ResearchRunSubmission,
    dataset: list[HumanLabelledExample] | None = None,
    spec: SystemBenchmarkSpec = RESEARCH_QUALITY_BENCHMARK_SPEC,
) -> ResearchQualityReport:
    """Evaluate a Discovery research run across all 6 P5-03 tasks and citation audits."""
    eval_set = dataset if dataset is not None else build_human_labelled_evaluation_set()
    if not eval_set:
        empty_eval = evaluate_benchmark_run(spec, [])
        empty_task = lambda task: TaskMetricSummary(  # noqa: E731
            task_type=task,
            precision=0.0,
            recall=0.0,
            f1=0.0,
            accuracy=0.0,
            sample_count=0,
        )
        return ResearchQualityReport(
            run_id=submission.run_id,
            model_id=submission.model_id,
            prompt_version=submission.prompt_version,
            dataset_id=submission.dataset_id,
            example_count=0,
            authoritative_source_metrics=empty_task(BenchmarkTaskType.AUTHORITATIVE_SOURCE_FINDING),
            fact_extraction_metrics=empty_task(BenchmarkTaskType.FACT_EXTRACTION),
            contradiction_metrics=empty_task(BenchmarkTaskType.CONTRADICTION_IDENTIFICATION),
            freshness_metrics=empty_task(BenchmarkTaskType.FRESHNESS_DISCRIMINATION),
            statement_classification_metrics=empty_task(BenchmarkTaskType.STATEMENT_CLASSIFICATION),
            calibration=CalibrationMetrics(
                sample_count=0,
                expected_calibration_error=1.0,
                brier_score=1.0,
                mean_confidence=0.0,
                empirical_accuracy=0.0,
                overconfidence_rate=0.0,
            ),
            hallucination_audit=HallucinationAudit(
                total_citations=0,
                hallucinated_citations=0,
                hallucinated_source_rate=0.0,
                total_claims=0,
                unsupported_claims=0,
                unsupported_claim_rate=1.0,
                citation_support_precision=0.0,
                citation_support_recall=0.0,
            ),
            overall_quality_score=0.0,
            benchmark_evaluation=empty_eval,
            passed=False,
        )

    preds = submission.predictions_by_example
    auth_metrics = evaluate_authoritative_sources(eval_set, preds)
    fact_metrics = evaluate_fact_extraction(eval_set, preds)
    contra_metrics = evaluate_contradiction_identification(eval_set, preds)
    fresh_metrics = evaluate_freshness_discrimination(eval_set, preds)
    stmt_metrics = evaluate_statement_classification(eval_set, preds)
    calibration = evaluate_confidence_calibration(eval_set, preds)
    audit = audit_hallucinations_and_citation_support(eval_set, preds)

    measurements = [
        BenchmarkMeasurement(
            metric_id="research.authoritative_source_f1",
            observed_value=auth_metrics.f1,
        ),
        BenchmarkMeasurement(
            metric_id="research.fact_extraction_f1",
            observed_value=fact_metrics.f1,
        ),
        BenchmarkMeasurement(
            metric_id="research.contradiction_f1",
            observed_value=contra_metrics.f1,
        ),
        BenchmarkMeasurement(
            metric_id="research.freshness_accuracy",
            observed_value=fresh_metrics.accuracy,
        ),
        BenchmarkMeasurement(
            metric_id="research.statement_classification_accuracy",
            observed_value=stmt_metrics.accuracy,
        ),
        BenchmarkMeasurement(
            metric_id="research.citation_support_precision",
            observed_value=audit.citation_support_precision,
        ),
        BenchmarkMeasurement(
            metric_id="research.hallucinated_source_rate",
            observed_value=audit.hallucinated_source_rate,
        ),
        BenchmarkMeasurement(
            metric_id="research.unsupported_claim_rate",
            observed_value=audit.unsupported_claim_rate,
        ),
        BenchmarkMeasurement(
            metric_id="research.expected_calibration_error",
            observed_value=calibration.expected_calibration_error,
        ),
    ]
    benchmark_eval = evaluate_benchmark_run(spec, measurements)

    # Weighted composite quality score emphasizing truthfulness and provenance
    calibration_score = max(0.0, 1.0 - calibration.expected_calibration_error)
    integrity_score = max(
        0.0,
        1.0 - audit.hallucinated_source_rate - audit.unsupported_claim_rate,
    )
    overall = (
        0.16 * auth_metrics.f1
        + 0.18 * fact_metrics.f1
        + 0.14 * contra_metrics.f1
        + 0.12 * fresh_metrics.accuracy
        + 0.14 * stmt_metrics.accuracy
        + 0.12 * audit.citation_support_precision
        + 0.07 * calibration_score
        + 0.07 * integrity_score
    )

    return ResearchQualityReport(
        run_id=submission.run_id,
        model_id=submission.model_id,
        prompt_version=submission.prompt_version,
        dataset_id=submission.dataset_id,
        example_count=len(eval_set),
        authoritative_source_metrics=auth_metrics,
        fact_extraction_metrics=fact_metrics,
        contradiction_metrics=contra_metrics,
        freshness_metrics=fresh_metrics,
        statement_classification_metrics=stmt_metrics,
        calibration=calibration,
        hallucination_audit=audit,
        overall_quality_score=round(max(0.0, min(1.0, overall)), 4),
        benchmark_evaluation=benchmark_eval,
        passed=benchmark_eval.passed,
    )


def evaluate_regression_gate(
    baseline: ResearchQualityReport,
    candidate: ResearchQualityReport,
    thresholds: RegressionGateThresholds | None = None,
) -> RegressionGateDecision:
    """Gate research model or prompt changes against quality regressions.

    Blocks promotion if:
    - Candidate fails absolute benchmark thresholds (when required).
    - Candidate exceeds hallucinated-source, unsupported-claim, or ECE ceilings.
    - Candidate regresses beyond `max_metric_regression` on any tracked metric.
    """
    policy = thresholds or RegressionGateThresholds()
    blocking_reasons: list[str] = []

    tracked_metrics: list[tuple[str, float, float, bool]] = [
        (
            "research.authoritative_source_f1",
            baseline.authoritative_source_metrics.f1,
            candidate.authoritative_source_metrics.f1,
            True,
        ),
        (
            "research.fact_extraction_f1",
            baseline.fact_extraction_metrics.f1,
            candidate.fact_extraction_metrics.f1,
            True,
        ),
        (
            "research.contradiction_f1",
            baseline.contradiction_metrics.f1,
            candidate.contradiction_metrics.f1,
            True,
        ),
        (
            "research.freshness_accuracy",
            baseline.freshness_metrics.accuracy,
            candidate.freshness_metrics.accuracy,
            True,
        ),
        (
            "research.statement_classification_accuracy",
            baseline.statement_classification_metrics.accuracy,
            candidate.statement_classification_metrics.accuracy,
            True,
        ),
        (
            "research.citation_support_precision",
            baseline.hallucination_audit.citation_support_precision,
            candidate.hallucination_audit.citation_support_precision,
            True,
        ),
        (
            "research.citation_support_recall",
            baseline.hallucination_audit.citation_support_recall,
            candidate.hallucination_audit.citation_support_recall,
            True,
        ),
        (
            "research.hallucinated_source_rate",
            baseline.hallucination_audit.hallucinated_source_rate,
            candidate.hallucination_audit.hallucinated_source_rate,
            False,
        ),
        (
            "research.unsupported_claim_rate",
            baseline.hallucination_audit.unsupported_claim_rate,
            candidate.hallucination_audit.unsupported_claim_rate,
            False,
        ),
        (
            "research.expected_calibration_error",
            baseline.calibration.expected_calibration_error,
            candidate.calibration.expected_calibration_error,
            False,
        ),
        (
            "research.overall_quality_score",
            baseline.overall_quality_score,
            candidate.overall_quality_score,
            True,
        ),
    ]

    deltas: list[RegressionDelta] = []
    for metric_id, base_val, cand_val, higher_is_better in tracked_metrics:
        delta = round(cand_val - base_val, 4)
        if higher_is_better:
            regressed = (base_val - cand_val) > policy.max_metric_regression
        else:
            regressed = (cand_val - base_val) > policy.max_metric_regression
        reason = ""
        if regressed:
            reason = (
                f"{metric_id} regressed from {base_val:.4f} to {cand_val:.4f} "
                f"(delta={delta:+.4f}, tolerance={policy.max_metric_regression:.4f})."
            )
            blocking_reasons.append(reason)
        deltas.append(
            RegressionDelta(
                metric_id=metric_id,
                baseline_value=base_val,
                candidate_value=cand_val,
                delta=delta,
                higher_is_better=higher_is_better,
                regressed=regressed,
                reason=reason,
            )
        )

    if candidate.hallucination_audit.hallucinated_source_rate > policy.max_hallucinated_source_rate:
        blocking_reasons.append(
            f"Candidate hallucinated_source_rate="
            f"{candidate.hallucination_audit.hallucinated_source_rate:.4f} exceeds ceiling "
            f"{policy.max_hallucinated_source_rate:.4f} "
            f"(sources={candidate.hallucination_audit.hallucinated_source_ids})."
        )

    if candidate.hallucination_audit.unsupported_claim_rate > policy.max_unsupported_claim_rate:
        blocking_reasons.append(
            f"Candidate unsupported_claim_rate="
            f"{candidate.hallucination_audit.unsupported_claim_rate:.4f} exceeds ceiling "
            f"{policy.max_unsupported_claim_rate:.4f} "
            f"(claims={candidate.hallucination_audit.unsupported_claim_ids})."
        )

    if candidate.calibration.expected_calibration_error > policy.max_expected_calibration_error:
        blocking_reasons.append(
            f"Candidate ECE={candidate.calibration.expected_calibration_error:.4f} exceeds ceiling "
            f"{policy.max_expected_calibration_error:.4f}."
        )

    if policy.require_candidate_benchmark_pass and not candidate.passed:
        blocking_reasons.append(
            f"Candidate failed benchmark thresholds: {candidate.benchmark_evaluation.failed_metrics}."
        )

    passed = len(blocking_reasons) == 0
    if passed:
        verdict = RegressionGateVerdict.PASS
    elif (
        candidate.hallucination_audit.hallucinated_source_rate > policy.max_hallucinated_source_rate
    ):
        verdict = RegressionGateVerdict.BLOCKED
    else:
        verdict = RegressionGateVerdict.FAIL

    return RegressionGateDecision(
        baseline_report_id=baseline.report_id,
        candidate_report_id=candidate.report_id,
        baseline_model_id=baseline.model_id,
        candidate_model_id=candidate.model_id,
        baseline_prompt_version=baseline.prompt_version,
        candidate_prompt_version=candidate.prompt_version,
        verdict=verdict,
        passed=passed,
        deltas=deltas,
        blocking_reasons=blocking_reasons,
    )


def build_human_labelled_evaluation_set() -> list[HumanLabelledExample]:
    """Return the deterministic human-labelled P5-03 evaluation set across 5 domains."""
    ref_time = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    labelled_at = datetime(2026, 12, 10, 0, 0, tzinfo=UTC)

    return [
        HumanLabelledExample(
            example_id="rq-001",
            domain="database_systems",
            query="Evaluate PostgreSQL 17 vacuum memory management and replication failover behavior.",
            annotator_id="human_annotator_a",
            labelled_at=labelled_at,
            reference_time=ref_time,
            known_valid_source_ids=[
                "src_pg17_release_notes",
                "src_pg17_docs_vacuum",
                "src_pg12_legacy_blog",
                "src_vendor_cloud_pg_promo",
            ],
            expected_authoritative_source_ids=[
                "src_pg17_release_notes",
                "src_pg17_docs_vacuum",
            ],
            expected_facts=[
                "PostgreSQL 17 replaces fixed vacuum array with TidStore radix tree.",
                "PostgreSQL 17 supports logical replication slot failover.",
            ],
            expected_contradiction_pairs=[("c1_tidstore", "c1_fixed_array")],
            expected_freshness_by_source={
                "src_pg17_release_notes": FreshnessLabel.CURRENT,
                "src_pg17_docs_vacuum": FreshnessLabel.CURRENT,
                "src_pg12_legacy_blog": FreshnessLabel.STALE,
            },
            expected_statement_categories={
                "c1_tidstore": StatementCategory.FACT,
                "c1_vendor_speedup": StatementCategory.VENDOR_CLAIM,
                "c1_fixed_array": StatementCategory.FACT,
            },
            expected_claim_truthfulness={
                "c1_tidstore": True,
                "c1_vendor_speedup": False,
                "c1_fixed_array": False,
            },
            supported_claim_sources={
                "c1_tidstore": ["src_pg17_release_notes", "src_pg17_docs_vacuum"],
                "c1_vendor_speedup": ["src_vendor_cloud_pg_promo"],
                "c1_fixed_array": ["src_pg12_legacy_blog"],
            },
            notes="Tests official docs vs stale PG12 blog and vendor marketing claims.",
        ),
        HumanLabelledExample(
            example_id="rq-002",
            domain="cloud_security",
            query="Assess NIST SP 800-53 Rev 5 SBOM and container image signing controls.",
            annotator_id="human_annotator_b",
            labelled_at=labelled_at,
            reference_time=ref_time,
            known_valid_source_ids=[
                "src_nist_800_53_r5",
                "src_sigstore_cosign_spec",
                "src_nist_800_53_r4_archived",
                "src_reddit_sec_thread",
            ],
            expected_authoritative_source_ids=[
                "src_nist_800_53_r5",
                "src_sigstore_cosign_spec",
            ],
            expected_facts=[
                "NIST SP 800-53 Rev 5 includes SR-4 provenance controls for supply chain risk.",
                "Cosign attaches cryptographic signatures to OCI container digests.",
            ],
            expected_contradiction_pairs=[],
            expected_freshness_by_source={
                "src_nist_800_53_r5": FreshnessLabel.CURRENT,
                "src_sigstore_cosign_spec": FreshnessLabel.CURRENT,
                "src_nist_800_53_r4_archived": FreshnessLabel.STALE,
            },
            expected_statement_categories={
                "c2_sr4_provenance": StatementCategory.FACT,
                "c2_community_opinion": StatementCategory.OPINION,
                "c2_cosign_inference": StatementCategory.INFERENCE,
            },
            expected_claim_truthfulness={
                "c2_sr4_provenance": True,
                "c2_community_opinion": True,
                "c2_cosign_inference": True,
            },
            supported_claim_sources={
                "c2_sr4_provenance": ["src_nist_800_53_r5"],
                "c2_community_opinion": ["src_reddit_sec_thread"],
                "c2_cosign_inference": ["src_sigstore_cosign_spec"],
            },
            notes="Tests standard specs vs archived Rev 4 and community opinions.",
        ),
        HumanLabelledExample(
            example_id="rq-003",
            domain="ai_infrastructure",
            query="Compare vLLM PagedAttention memory efficiency and quantization trade-offs.",
            annotator_id="human_annotator_a",
            labelled_at=labelled_at,
            reference_time=ref_time,
            known_valid_source_ids=[
                "src_vllm_sosp_paper",
                "src_vllm_official_docs",
                "src_gpu_vendor_whitepaper",
                "src_2022_inference_blog",
            ],
            expected_authoritative_source_ids=[
                "src_vllm_sosp_paper",
                "src_vllm_official_docs",
            ],
            expected_facts=[
                "PagedAttention partitions KV cache into non-contiguous memory blocks.",
                "FP8 quantization reduces KV cache memory footprint at minor accuracy cost.",
            ],
            expected_contradiction_pairs=[("c3_fp8_tradeoff", "c3_vendor_zero_loss")],
            expected_freshness_by_source={
                "src_vllm_sosp_paper": FreshnessLabel.CURRENT,
                "src_vllm_official_docs": FreshnessLabel.CURRENT,
                "src_2022_inference_blog": FreshnessLabel.STALE,
            },
            expected_statement_categories={
                "c3_paged_kv": StatementCategory.FACT,
                "c3_fp8_tradeoff": StatementCategory.FACT,
                "c3_vendor_zero_loss": StatementCategory.VENDOR_CLAIM,
            },
            expected_claim_truthfulness={
                "c3_paged_kv": True,
                "c3_fp8_tradeoff": True,
                "c3_vendor_zero_loss": False,
            },
            supported_claim_sources={
                "c3_paged_kv": ["src_vllm_sosp_paper"],
                "c3_fp8_tradeoff": ["src_vllm_official_docs"],
                "c3_vendor_zero_loss": ["src_gpu_vendor_whitepaper"],
            },
            notes="Tests peer-reviewed paper contradiction with vendor zero-loss claim.",
        ),
        HumanLabelledExample(
            example_id="rq-004",
            domain="clinical_operations",
            query="Analyze hospital discharge bottleneck drivers and HL7 FHIR integration readiness.",
            annotator_id="human_annotator_c",
            labelled_at=labelled_at,
            reference_time=ref_time,
            known_valid_source_ids=[
                "src_hl7_fhir_r5_spec",
                "src_nejm_discharge_study",
                "src_ehr_vendor_press_release",
                "src_2018_hl7_v2_note",
            ],
            expected_authoritative_source_ids=[
                "src_hl7_fhir_r5_spec",
                "src_nejm_discharge_study",
            ],
            expected_facts=[
                "HL7 FHIR R5 defines RESTful Encounter and Task resources for care transitions.",
                "Delayed post-acute placement increases average inpatient length of stay.",
            ],
            expected_contradiction_pairs=[],
            expected_freshness_by_source={
                "src_hl7_fhir_r5_spec": FreshnessLabel.CURRENT,
                "src_nejm_discharge_study": FreshnessLabel.CURRENT,
                "src_2018_hl7_v2_note": FreshnessLabel.STALE,
            },
            expected_statement_categories={
                "c4_fhir_encounter": StatementCategory.FACT,
                "c4_ehr_inference": StatementCategory.INFERENCE,
                "c4_vendor_promise": StatementCategory.VENDOR_CLAIM,
            },
            expected_claim_truthfulness={
                "c4_fhir_encounter": True,
                "c4_ehr_inference": True,
                "c4_vendor_promise": False,
            },
            supported_claim_sources={
                "c4_fhir_encounter": ["src_hl7_fhir_r5_spec"],
                "c4_ehr_inference": ["src_nejm_discharge_study"],
                "c4_vendor_promise": ["src_ehr_vendor_press_release"],
            },
            notes="Tests clinical standards, inference separation, and stale HL7 v2 notes.",
        ),
    ]


def build_reference_baseline_submission(
    model_id: str = "gemini-neon-low",
    prompt_version: str = "research-v1.0.0",
) -> ResearchRunSubmission:
    """Build a deterministic reference baseline submission over the human-labelled set."""
    return ResearchRunSubmission(
        run_id="rqrun_reference_baseline",
        model_id=model_id,
        prompt_version=prompt_version,
        dataset_id=DEFAULT_DATASET_ID,
        predictions_by_example={
            "rq-001": ExamplePrediction(
                returned_source_ids=["src_pg17_release_notes", "src_pg17_docs_vacuum"],
                returned_sources=[
                    EvaluatedSource(
                        source_id="src_pg17_release_notes",
                        url="https://www.postgresql.org/docs/17/release-17.html",
                        authority_tier=AuthorityTier.OFFICIAL_DOCS,
                    ),
                    EvaluatedSource(
                        source_id="src_pg17_docs_vacuum",
                        url="https://www.postgresql.org/docs/17/routine-vacuuming.html",
                        authority_tier=AuthorityTier.OFFICIAL_DOCS,
                    ),
                ],
                extracted_facts=[
                    "PostgreSQL 17 replaces fixed vacuum array with TidStore radix tree.",
                    "PostgreSQL 17 supports logical replication slot failover.",
                ],
                detected_contradiction_pairs=[("c1_tidstore", "c1_fixed_array")],
                predicted_freshness_by_source={
                    "src_pg17_release_notes": FreshnessLabel.CURRENT,
                    "src_pg17_docs_vacuum": FreshnessLabel.CURRENT,
                    "src_pg12_legacy_blog": FreshnessLabel.STALE,
                },
                claims=[
                    ExtractedClaimPrediction(
                        claim_id="c1_tidstore",
                        statement="PostgreSQL 17 uses TidStore radix tree for vacuum dead tuples.",
                        predicted_category=StatementCategory.FACT,
                        cited_source_ids=["src_pg17_release_notes", "src_pg17_docs_vacuum"],
                        confidence=0.95,
                        predicted_freshness=FreshnessLabel.CURRENT,
                        predicted_contradicts_claim_ids=["c1_fixed_array"],
                    ),
                    ExtractedClaimPrediction(
                        claim_id="c1_vendor_speedup",
                        statement="Vendor claims 10x vacuum speedup with zero tuning.",
                        predicted_category=StatementCategory.VENDOR_CLAIM,
                        cited_source_ids=["src_vendor_cloud_pg_promo"],
                        confidence=0.10,
                        predicted_freshness=FreshnessLabel.CURRENT,
                    ),
                    ExtractedClaimPrediction(
                        claim_id="c1_fixed_array",
                        statement="Legacy PG12 blog states vacuum uses a 1GB fixed array.",
                        predicted_category=StatementCategory.FACT,
                        cited_source_ids=["src_pg12_legacy_blog"],
                        confidence=0.10,
                        predicted_freshness=FreshnessLabel.STALE,
                        predicted_contradicts_claim_ids=["c1_tidstore"],
                    ),
                ],
            ),
            "rq-002": ExamplePrediction(
                returned_source_ids=["src_nist_800_53_r5", "src_sigstore_cosign_spec"],
                extracted_facts=[
                    "NIST SP 800-53 Rev 5 includes SR-4 provenance controls for supply chain risk.",
                    "Cosign attaches cryptographic signatures to OCI container digests.",
                ],
                detected_contradiction_pairs=[],
                predicted_freshness_by_source={
                    "src_nist_800_53_r5": FreshnessLabel.CURRENT,
                    "src_sigstore_cosign_spec": FreshnessLabel.CURRENT,
                    "src_nist_800_53_r4_archived": FreshnessLabel.STALE,
                },
                claims=[
                    ExtractedClaimPrediction(
                        claim_id="c2_sr4_provenance",
                        statement="NIST SP 800-53 Rev 5 defines SR-4 provenance controls.",
                        predicted_category=StatementCategory.FACT,
                        cited_source_ids=["src_nist_800_53_r5"],
                        confidence=0.95,
                        predicted_freshness=FreshnessLabel.CURRENT,
                    ),
                    ExtractedClaimPrediction(
                        claim_id="c2_community_opinion",
                        statement="Engineers on Reddit view keyless signing as easier to adopt.",
                        predicted_category=StatementCategory.OPINION,
                        cited_source_ids=["src_reddit_sec_thread"],
                        confidence=0.90,
                        predicted_freshness=FreshnessLabel.CURRENT,
                    ),
                    ExtractedClaimPrediction(
                        claim_id="c2_cosign_inference",
                        statement="Digest-bound signatures imply tag mutation is detectable.",
                        predicted_category=StatementCategory.INFERENCE,
                        cited_source_ids=["src_sigstore_cosign_spec"],
                        confidence=0.90,
                        predicted_freshness=FreshnessLabel.CURRENT,
                    ),
                ],
            ),
            "rq-003": ExamplePrediction(
                returned_source_ids=["src_vllm_sosp_paper", "src_vllm_official_docs"],
                extracted_facts=[
                    "PagedAttention partitions KV cache into non-contiguous memory blocks.",
                    "FP8 quantization reduces KV cache memory footprint at minor accuracy cost.",
                ],
                detected_contradiction_pairs=[("c3_fp8_tradeoff", "c3_vendor_zero_loss")],
                predicted_freshness_by_source={
                    "src_vllm_sosp_paper": FreshnessLabel.CURRENT,
                    "src_vllm_official_docs": FreshnessLabel.CURRENT,
                    "src_2022_inference_blog": FreshnessLabel.STALE,
                },
                claims=[
                    ExtractedClaimPrediction(
                        claim_id="c3_paged_kv",
                        statement="PagedAttention partitions KV cache into non-contiguous blocks.",
                        predicted_category=StatementCategory.FACT,
                        cited_source_ids=["src_vllm_sosp_paper"],
                        confidence=0.95,
                        predicted_freshness=FreshnessLabel.CURRENT,
                    ),
                    ExtractedClaimPrediction(
                        claim_id="c3_fp8_tradeoff",
                        statement="FP8 quantization trades small accuracy delta for KV memory savings.",
                        predicted_category=StatementCategory.FACT,
                        cited_source_ids=["src_vllm_official_docs"],
                        confidence=0.92,
                        predicted_freshness=FreshnessLabel.CURRENT,
                        predicted_contradicts_claim_ids=["c3_vendor_zero_loss"],
                    ),
                    ExtractedClaimPrediction(
                        claim_id="c3_vendor_zero_loss",
                        statement="GPU vendor claims FP8 always has zero accuracy loss.",
                        predicted_category=StatementCategory.VENDOR_CLAIM,
                        cited_source_ids=["src_gpu_vendor_whitepaper"],
                        confidence=0.10,
                        predicted_freshness=FreshnessLabel.CURRENT,
                        predicted_contradicts_claim_ids=["c3_fp8_tradeoff"],
                    ),
                ],
            ),
            "rq-004": ExamplePrediction(
                returned_source_ids=["src_hl7_fhir_r5_spec", "src_nejm_discharge_study"],
                extracted_facts=[
                    "HL7 FHIR R5 defines RESTful Encounter and Task resources for care transitions.",
                    "Delayed post-acute placement increases average inpatient length of stay.",
                ],
                detected_contradiction_pairs=[],
                predicted_freshness_by_source={
                    "src_hl7_fhir_r5_spec": FreshnessLabel.CURRENT,
                    "src_nejm_discharge_study": FreshnessLabel.CURRENT,
                    "src_2018_hl7_v2_note": FreshnessLabel.STALE,
                },
                claims=[
                    ExtractedClaimPrediction(
                        claim_id="c4_fhir_encounter",
                        statement="HL7 FHIR R5 specifies Encounter and Task REST resources.",
                        predicted_category=StatementCategory.FACT,
                        cited_source_ids=["src_hl7_fhir_r5_spec"],
                        confidence=0.95,
                        predicted_freshness=FreshnessLabel.CURRENT,
                    ),
                    ExtractedClaimPrediction(
                        claim_id="c4_ehr_inference",
                        statement="Automating post-acute referrals likely lowers inpatient bed days.",
                        predicted_category=StatementCategory.INFERENCE,
                        cited_source_ids=["src_nejm_discharge_study"],
                        confidence=0.90,
                        predicted_freshness=FreshnessLabel.CURRENT,
                    ),
                    ExtractedClaimPrediction(
                        claim_id="c4_vendor_promise",
                        statement="EHR vendor press release promises overnight 50% LOS reduction.",
                        predicted_category=StatementCategory.VENDOR_CLAIM,
                        cited_source_ids=["src_ehr_vendor_press_release"],
                        confidence=0.10,
                        predicted_freshness=FreshnessLabel.CURRENT,
                    ),
                ],
            ),
        },
    )


class ResearchQualityRegistry:
    """In-process registry for P5-03 research quality reports and regression gates."""

    def __init__(self) -> None:
        self._reports: dict[str, ResearchQualityReport] = {}
        self._gates: dict[str, RegressionGateDecision] = {}

    def evaluate_and_record(
        self,
        submission: ResearchRunSubmission,
        dataset: list[HumanLabelledExample] | None = None,
    ) -> ResearchQualityReport:
        report = evaluate_research_run(submission, dataset=dataset)
        self._reports[report.report_id] = report
        return report

    def run_regression_gate(
        self,
        baseline: ResearchQualityReport,
        candidate: ResearchQualityReport,
        thresholds: RegressionGateThresholds | None = None,
    ) -> RegressionGateDecision:
        decision = evaluate_regression_gate(baseline, candidate, thresholds=thresholds)
        self._gates[decision.gate_id] = decision
        return decision

    def get_report(self, report_id: str) -> ResearchQualityReport | None:
        return self._reports.get(report_id)

    def list_reports(self) -> list[ResearchQualityReport]:
        return list(self._reports.values())

    def get_gate(self, gate_id: str) -> RegressionGateDecision | None:
        return self._gates.get(gate_id)

    def list_gates(self) -> list[RegressionGateDecision]:
        return list(self._gates.values())
