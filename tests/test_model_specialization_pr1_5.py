"""Unit tests for PR 1.5 — Phase 1 — Model Specialization Foundations."""

from __future__ import annotations

import pytest

from packages.common_models.local_model_benchmark import (
    BenchmarkCategory,
    BenchmarkTask,
)
from packages.common_models.model_specialization import (
    QualificationStatus,
    SpecialistBenchmarkSuite,
)
from packages.common_models.qwen_model_registry import (
    CapabilitySupport,
    CapabilityVerificationStatus,
    HardwareCompatibility,
    MemoryEstimate,
    QwenModelProfile,
    RuntimeAvailability,
    RuntimeAvailabilityStatus,
)
from workers.intelligence.model_specialization import (
    SpecialistProfileRegistry,
    SpecialistQualificationHarness,
)
from workers.intelligence.qwen_model_registry import QwenModelRegistry


def _make_qwen_model(
    model_id: str = "qwen2.5-coder:14b",
    *,
    available: bool = True,
    embeddings: bool = False,
) -> QwenModelProfile:
    caps = ["coding", "structured_output", "tool_calling"]
    if embeddings:
        caps.append("embeddings")
    return QwenModelProfile(
        model_id=model_id,
        qwen_family="qwen2.5-coder",
        qwen_version="2.5",
        parameter_size_b=14.0,
        quantization="Q4_K_M",
        context_capacity=32768,
        supported_runtimes=["ollama"],
        task_capabilities=caps,
        tool_calling=CapabilitySupport(
            advertised=True, status=CapabilityVerificationStatus.VERIFIED
        ),
        structured_output=CapabilitySupport(
            advertised=True, status=CapabilityVerificationStatus.VERIFIED
        ),
        memory_estimate=MemoryEstimate(
            weights_ram_gb=9.0,
            kv_cache_gb_per_8k_ctx=0.8,
            recommended_system_ram_gb=16.0,
        ),
        hardware_compatibility=HardwareCompatibility(
            min_system_ram_gb=16.0,
        ),
        availability=RuntimeAvailability(
            registered=True,
            status=(
                RuntimeAvailabilityStatus.AVAILABLE
                if available
                else RuntimeAvailabilityStatus.NOT_INSTALLED
            ),
        ),
    )


def _make_coding_suite(*, held_out: bool = True) -> SpecialistBenchmarkSuite:
    return SpecialistBenchmarkSuite(
        suite_id="suite-coding-implementation-v1",
        profile_id="coding_implementation",
        dataset_version="1.0.0",
        held_out=held_out,
        minimum_threshold=0.85,
        tasks=[
            BenchmarkTask(
                task_id="code-1",
                category=BenchmarkCategory.CODE_GENERATION,
                title="Write fib",
                prompt="Implement fibonacci in Python.",
                expected_keywords=["def", "return"],
            ),
            BenchmarkTask(
                task_id="code-2",
                category=BenchmarkCategory.CODE_GENERATION,
                title="Write test",
                prompt="Write pytest unit test.",
                expected_keywords=["pytest", "assert"],
            ),
        ],
    )


def test_seed_default_profiles_are_unqualified_and_complete() -> None:
    registry = SpecialistProfileRegistry()
    seeded = registry.seed_default_profiles()
    assert len(seeded) == 8
    ids = {p.profile_id for p in seeded}
    assert ids == {
        "coordinator_planning",
        "research_synthesis",
        "coding_implementation",
        "repo_architecture_analysis",
        "debugging_repair",
        "structured_extraction",
        "review_critique",
        "embedding_retrieval",
    }
    for profile in seeded:
        assert profile.qualification_status == QualificationStatus.CONFIGURED
        assert profile.primary_model_id is None


def test_duplicate_profile_version_rejected() -> None:
    registry = SpecialistProfileRegistry()
    registry.seed_default_profiles()
    existing = registry.get("coding_implementation")
    assert existing is not None
    with pytest.raises(ValueError, match="already registered"):
        registry.register(existing)


def test_unavailable_model_cannot_be_qualified() -> None:
    model_reg = QwenModelRegistry()
    model_reg.register(_make_qwen_model("qwen2.5-coder:14b", available=False))
    prof_reg = SpecialistProfileRegistry(model_registry=model_reg)
    prof_reg.seed_default_profiles()

    harness = SpecialistQualificationHarness(
        model_registry=model_reg, profile_registry=prof_reg
    )
    with pytest.raises(ValueError, match="not runtime-available"):
        harness.evaluate_model_for_profile(
            model_id="qwen2.5-coder:14b",
            profile_id="coding_implementation",
            suite=_make_coding_suite(),
            runner=lambda _m, _t: ("def f(): return 1; pytest assert", 100.0, 0.0),
        )


def test_non_held_out_suite_rejected_for_qualification() -> None:
    model_reg = QwenModelRegistry()
    model_reg.register(_make_qwen_model("qwen2.5-coder:14b", available=True))
    prof_reg = SpecialistProfileRegistry(model_registry=model_reg)
    prof_reg.seed_default_profiles()

    harness = SpecialistQualificationHarness(
        model_registry=model_reg, profile_registry=prof_reg
    )
    with pytest.raises(ValueError, match="held_out=True"):
        harness.evaluate_model_for_profile(
            model_id="qwen2.5-coder:14b",
            profile_id="coding_implementation",
            suite=_make_coding_suite(held_out=False),
            runner=lambda _m, _t: ("def f(): return 1; pytest assert", 100.0, 0.0),
        )


def test_embedding_profile_rejects_generative_only_model() -> None:
    model_reg = QwenModelRegistry()
    model_reg.register(_make_qwen_model("qwen2.5-coder:14b", available=True, embeddings=False))
    prof_reg = SpecialistProfileRegistry(model_registry=model_reg)
    prof_reg.seed_default_profiles()

    harness = SpecialistQualificationHarness(
        model_registry=model_reg, profile_registry=prof_reg
    )
    emb_suite = SpecialistBenchmarkSuite(
        suite_id="suite-embedding-retrieval-v1",
        profile_id="embedding_retrieval",
        held_out=True,
        minimum_threshold=0.85,
        tasks=[
            BenchmarkTask(
                task_id="emb-1",
                category=BenchmarkCategory.REPOSITORY_ANALYSIS,
                title="Embed query",
                prompt="Embed text",
                expected_keywords=["vector"],
            )
        ],
    )
    with pytest.raises(ValueError, match="lacks required capabilities"):
        harness.evaluate_model_for_profile(
            model_id="qwen2.5-coder:14b",
            profile_id="embedding_retrieval",
            suite=emb_suite,
            runner=lambda _m, _t: ("vector", 10.0, None),
        )


def test_failed_benchmark_prevents_qualification_and_primary_assignment() -> None:
    model_reg = QwenModelRegistry()
    model_reg.register(_make_qwen_model("qwen2.5-coder:7b", available=True))
    prof_reg = SpecialistProfileRegistry(model_registry=model_reg)
    prof_reg.seed_default_profiles()

    harness = SpecialistQualificationHarness(
        model_registry=model_reg, profile_registry=prof_reg
    )
    result, record = harness.evaluate_model_for_profile(
        model_id="qwen2.5-coder:7b",
        profile_id="coding_implementation",
        suite=_make_coding_suite(),
        runner=lambda _m, _t: ("irrelevant output", 150.0, 0.0),
    )
    assert result.passed_thresholds is False
    assert record.passed is False
    assert not prof_reg.is_model_qualified_for_profile(
        "qwen2.5-coder:7b", "coding_implementation"
    )
    updated = prof_reg.get("coding_implementation")
    assert updated is not None
    assert updated.primary_model_id is None
    assert updated.qualification_status == QualificationStatus.CONFIGURED


def test_passing_benchmark_qualifies_model_per_profile_and_supports_rollback() -> None:
    model_reg = QwenModelRegistry()
    model_reg.register(_make_qwen_model("qwen2.5-coder:7b", available=True))
    model_reg.register(_make_qwen_model("qwen2.5-coder:14b", available=True))
    prof_reg = SpecialistProfileRegistry(model_registry=model_reg)
    prof_reg.seed_default_profiles()

    harness = SpecialistQualificationHarness(
        model_registry=model_reg, profile_registry=prof_reg
    )

    def good_runner(_model: str, task: BenchmarkTask) -> tuple[str, float, float | None]:
        if task.task_id == "code-1":
            return ("def fib(n): return n", 220.0, 0.0)
        return ("import pytest\ndef test_ok(): assert True", 240.0, 0.0)

    res1, rec1 = harness.evaluate_model_for_profile(
        model_id="qwen2.5-coder:7b",
        profile_id="coding_implementation",
        suite=_make_coding_suite(),
        runner=good_runner,
    )
    assert res1.passed_thresholds is True
    assert rec1.passed is True
    assert prof_reg.is_model_qualified_for_profile(
        "qwen2.5-coder:7b", "coding_implementation"
    )
    # Qualification is profile-specific.
    assert not prof_reg.is_model_qualified_for_profile(
        "qwen2.5-coder:7b", "review_critique"
    )

    # Qualify 14b as new primary; 7b becomes fallback.
    harness.evaluate_model_for_profile(
        model_id="qwen2.5-coder:14b",
        profile_id="coding_implementation",
        suite=_make_coding_suite(),
        runner=good_runner,
    )
    current = prof_reg.get("coding_implementation")
    assert current is not None
    assert current.primary_model_id == "qwen2.5-coder:14b"
    assert "qwen2.5-coder:7b" in current.fallback_model_ids
    assert prof_reg.list_versions("coding_implementation") == ["1.0.0", "1.0.1", "1.0.2"]

    # Rollback restores 7b as primary with a bumped version.
    rolled_back = prof_reg.rollback_assignment("coding_implementation")
    assert rolled_back.primary_model_id == "qwen2.5-coder:7b"
    assert rolled_back.qualification_version == "1.0.3"
