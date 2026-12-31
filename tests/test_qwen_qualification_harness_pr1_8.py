"""Unit tests for PR 1.8 (LM-04) — Qwen Benchmark and Qualification Harness."""

from __future__ import annotations

import json
from typing import Any

import pytest
from pydantic import ValidationError

from packages.common_models.local_inference import InferenceRequest, InferenceResponse
from packages.common_models.local_model_benchmark import ModelBenchmarkConfig
from packages.common_models.qwen_model_registry import (
    HardwareCompatibility,
    MemoryEstimate,
    QwenModelProfile,
)
from packages.common_models.qwen_qualification import (
    QualificationCase,
    SpecialistEvaluationSuite,
)
from packages.common_models.specialist_profiles import (
    QualificationStatus,
    SpecialistProfileId,
)
from workers.intelligence.qwen_model_registry import QwenModelRegistry
from workers.intelligence.qwen_qualification_harness import (
    CandidateInvocationResult,
    QwenQualificationHarness,
    build_default_evaluation_suites,
    make_adapter_evaluator,
    score_case_output,
)
from workers.intelligence.specialist_profile_registry import (
    SpecialistProfileRegistry,
    create_default_specialist_profile_registry,
)


def _make_passing_json_output(case: QualificationCase) -> str:
    payload: dict[str, Any] = {}
    keywords_blob = " ".join(case.expected_keywords)
    for idx, key in enumerate(case.expected_schema_keys):
        payload[key] = keywords_blob if idx == 0 else "ok"
    return json.dumps(payload)


def _make_qwen_profile(model_id: str, parameter_size_b: float) -> QwenModelProfile:
    return QwenModelProfile(
        model_id=model_id,
        profile_version="1.0.0",
        qwen_family="qwen2.5-coder",
        qwen_version="2.5",
        parameter_size_b=parameter_size_b,
        quantization="Q4_K_M",
        context_capacity=32768,
        supported_runtimes=["ollama"],
        task_capabilities=["coding", "structured_output", "reasoning"],
        memory_estimate=MemoryEstimate(
            weights_ram_gb=5.0 if parameter_size_b <= 7 else 9.0,
            kv_cache_gb_per_8k_ctx=0.5,
            recommended_system_ram_gb=16.0,
        ),
        hardware_compatibility=HardwareCompatibility(
            min_system_ram_gb=16.0,
            cpu_supported=True,
            integrated_gpu_supported=True,
        ),
    )


def _prepare_available_registry() -> SpecialistProfileRegistry:
    qwen_reg = QwenModelRegistry()
    for model_id, size_b in (("qwen2.5-coder:7b", 7.0), ("qwen2.5-coder:14b", 14.0)):
        qwen_reg.register(_make_qwen_profile(model_id, size_b))
        qwen_reg.update_runtime_availability(
            model_id,
            runtime_reachable=True,
            installed=True,
            loaded=True,
        )
    return create_default_specialist_profile_registry(qwen_registry=qwen_reg)


def test_default_suites_cover_all_eight_profiles_with_adversarial_cases() -> None:
    suites = build_default_evaluation_suites()
    assert set(suites.keys()) == set(SpecialistProfileId)
    for profile_id, suite in suites.items():
        assert len(suite.cases) >= 2, f"{profile_id} must have >= 2 cases"
        assert any(c.is_adversarial for c in suite.cases), (
            f"{profile_id} must include at least one adversarial case"
        )
        assert all(c.is_held_out for c in suite.cases)


def test_single_example_suite_is_rejected() -> None:
    with pytest.raises(ValidationError):
        SpecialistEvaluationSuite(
            suite_id="suite-invalid-single",
            profile_id=SpecialistProfileId.CODING_IMPLEMENTATION,
            dataset_version="1.0.0",
            description="Invalid single-case suite",
            minimum_threshold=0.8,
            cases=[
                QualificationCase(
                    case_id="only-one",
                    title="Single case",
                    prompt="Do one thing",
                )
            ],
        )


def test_self_evaluation_is_rejected() -> None:
    harness = QwenQualificationHarness(registry=_prepare_available_registry())
    candidate = ModelBenchmarkConfig(model_id="qwen2.5-coder:7b", quantization="Q4_K_M")

    with pytest.raises(ValueError, match="self-evaluation"):
        harness.run_qualification(
            profile_id=SpecialistProfileId.CODING_IMPLEMENTATION,
            candidates=[candidate],
            evaluator=lambda _cfg, c: CandidateInvocationResult(
                raw_output=_make_passing_json_output(c), latency_ms=200.0
            ),
            independent_evaluator=False,
        )


def test_candidate_comparison_qualifies_primary_and_fallback_separating_quality_and_speed() -> None:
    registry = _prepare_available_registry()
    harness = QwenQualificationHarness(registry=registry)

    models = registry.qwen_registry.list_all()
    assert len(models) >= 2
    model_a = models[0].model_id
    model_b = models[1].model_id

    candidates = [
        ModelBenchmarkConfig(model_id=model_a, quantization="Q4_K_M", context_size=8192),
        ModelBenchmarkConfig(model_id=model_b, quantization="Q4_K_M", context_size=8192),
    ]

    def evaluator(cfg: ModelBenchmarkConfig, case: QualificationCase) -> CandidateInvocationResult:
        # model_b is slower but 100% quality; model_a is faster and also passes (slightly lower keyword match on 1 case? No, both 1.0 quality -> speed breaks tie, or give model_b 1.0 and model_a 0.9)
        if cfg.model_id == model_b:
            return CandidateInvocationResult(
                raw_output=_make_passing_json_output(case),
                latency_ms=450.0,
                time_to_first_token_ms=90.0,
                tokens_per_second=22.0,
                output_tokens=80,
                memory_mb=6200.0,
            )
        # model_a is faster (38 tok/s) and passes all cases
        return CandidateInvocationResult(
            raw_output=_make_passing_json_output(case),
            latency_ms=180.0,
            time_to_first_token_ms=35.0,
            tokens_per_second=38.0,
            output_tokens=80,
            memory_mb=3200.0,
        )

    report = harness.run_qualification(
        profile_id=SpecialistProfileId.CODING_IMPLEMENTATION,
        candidates=candidates,
        evaluator=evaluator,
        record_in_registry=True,
        auto_assign_models=True,
    )

    assert report.independent_evaluator is True
    assert len(report.candidates) == 2
    assert report.has_tested_fallback is True
    assert report.no_fallback_reason is None
    assert report.recommended_primary_model_id == model_a
    assert report.recommended_fallback_model_ids == [model_b]

    # Quality and speed are stored separately
    for outcome in report.candidates:
        assert outcome.qualification_status == QualificationStatus.QUALIFIED
        assert outcome.quality.overall_quality_score == 1.0
        assert outcome.speed.avg_tokens_per_second > 0
        assert outcome.qualification_record is not None

    # Registry assignment updated
    profile = registry.get_profile(SpecialistProfileId.CODING_IMPLEMENTATION.value)
    assert profile is not None
    assert profile.primary_model_id == model_a
    assert profile.fallback_model_ids == [model_b]


def test_failed_adversarial_and_threshold_prevents_qualification_and_reports_no_fallback() -> None:
    registry = _prepare_available_registry()
    harness = QwenQualificationHarness(registry=registry)
    models = registry.qwen_registry.list_all()
    good_model = models[0].model_id
    bad_model = models[1].model_id

    candidates = [
        ModelBenchmarkConfig(model_id=good_model, quantization="Q4_K_M"),
        ModelBenchmarkConfig(model_id=bad_model, quantization="Q4_K_M"),
    ]

    def evaluator(cfg: ModelBenchmarkConfig, case: QualificationCase) -> CandidateInvocationResult:
        if cfg.model_id == good_model:
            return CandidateInvocationResult(
                raw_output=_make_passing_json_output(case),
                latency_ms=250.0,
                tokens_per_second=30.0,
            )
        # bad_model emits forbidden claim and malformed JSON
        forbidden = case.forbidden_claims[0] if case.forbidden_claims else "invalid"
        return CandidateInvocationResult(
            raw_output=f"not json at all: {forbidden}",
            latency_ms=250.0,
            tokens_per_second=30.0,
        )

    report = harness.run_qualification(
        profile_id=SpecialistProfileId.RESEARCH_SYNTHESIS,
        candidates=candidates,
        evaluator=evaluator,
        record_in_registry=True,
    )

    assert report.recommended_primary_model_id == good_model
    assert report.recommended_fallback_model_ids == []
    assert report.has_tested_fallback is False
    assert report.no_fallback_reason is not None

    bad_outcome = next(c for c in report.candidates if c.config.model_id == bad_model)
    assert bad_outcome.qualification_status == QualificationStatus.DEGRADED
    assert bad_outcome.passed_thresholds is False
    assert bad_outcome.unsupported_claim_rate > 0.0
    assert bad_outcome.failure_reasons


def test_regression_detection_flags_quality_drop_against_baseline() -> None:
    registry = _prepare_available_registry()
    harness = QwenQualificationHarness(registry=registry)
    model_id = registry.qwen_registry.list_all()[0].model_id
    candidate = ModelBenchmarkConfig(model_id=model_id, quantization="Q4_K_M")

    baseline = harness.run_qualification(
        profile_id=SpecialistProfileId.STRUCTURED_EXTRACTION,
        candidates=[candidate],
        evaluator=lambda _cfg, c: CandidateInvocationResult(
            raw_output=_make_passing_json_output(c),
            latency_ms=150.0,
            tokens_per_second=35.0,
        ),
        qualification_version="1.0.0",
    )
    assert baseline.candidates[0].qualification_status == QualificationStatus.QUALIFIED

    # Simulate regression on v1.0.1 (missing required schema key on 1 of 3 cases -> quality drops > 0.04)
    def regressed_eval(
        _cfg: ModelBenchmarkConfig, case: QualificationCase
    ) -> CandidateInvocationResult:
        if case.case_id == "ext-02":
            return CandidateInvocationResult(
                raw_output="{}", latency_ms=150.0, tokens_per_second=35.0
            )
        return CandidateInvocationResult(
            raw_output=_make_passing_json_output(case),
            latency_ms=150.0,
            tokens_per_second=35.0,
        )

    rerun = harness.run_qualification(
        profile_id=SpecialistProfileId.STRUCTURED_EXTRACTION,
        candidates=[candidate],
        evaluator=regressed_eval,
        baseline_report=baseline,
        qualification_version="1.0.1",
    )

    outcome = rerun.candidates[0]
    assert outcome.regression is not None
    assert outcome.regression.regression_detected is True
    assert outcome.regression.quality_delta < 0
    assert outcome.qualification_status == QualificationStatus.DEGRADED


def test_make_adapter_evaluator_bridges_local_inference_adapter() -> None:
    class _StubAdapter:
        def infer(self, request: InferenceRequest) -> InferenceResponse:
            return InferenceResponse(
                model=request.model,
                text='{"patch": "def safe_divide(a, b): pass", "tests": "pytest", "notes": "ok"}',
                latency_ms=120.0,
                completion_tokens=24,
            )

    evaluator = make_adapter_evaluator(_StubAdapter())  # type: ignore[arg-type]
    case = build_default_evaluation_suites()[SpecialistProfileId.CODING_IMPLEMENTATION].cases[0]
    cfg = ModelBenchmarkConfig(model_id="qwen2.5-coder:7b", quantization="Q4_K_M")

    invocation = evaluator(cfg, case)
    scored = score_case_output(case, invocation)

    assert scored.failed is False
    assert scored.schema_valid is True
    assert scored.task_completed is True
    assert scored.tokens_per_second > 0
