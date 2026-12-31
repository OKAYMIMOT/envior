"""Unit tests for PR 1.6 (LM-02) — Model Registry and Specialist Profile Contracts."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from packages.common_models.qwen_model_registry import (
    HardwareCompatibility,
    MemoryEstimate,
    QwenModelProfile,
)
from packages.common_models.specialist_profiles import (
    ModelQualificationRecord,
    QualificationStatus,
    ResourceClass,
    SpecialistProfileContract,
    SpecialistProfileId,
)
from workers.intelligence.qwen_model_registry import QwenModelRegistry
from workers.intelligence.specialist_profile_registry import (
    create_default_specialist_profile_registry,
)


def _make_qwen_profile(
    model_id: str,
    *,
    task_capabilities: list[str] | None = None,
    qwen_family: str = "qwen2.5-coder",
    parameter_billions: float = 14.0,
) -> QwenModelProfile:
    return QwenModelProfile(
        model_id=model_id,
        profile_version="1.0.0",
        qwen_family=qwen_family,
        qwen_version="2.5",
        parameter_size_b=parameter_billions,
        quantization="Q4_K_M",
        context_capacity=32768,
        supported_runtimes=["ollama"],
        task_capabilities=task_capabilities or ["coding", "structured_output", "reasoning"],
        memory_estimate=MemoryEstimate(
            weights_ram_gb=9.0,
            kv_cache_gb_per_8k_ctx=0.5,
            recommended_system_ram_gb=16.0,
        ),
        hardware_compatibility=HardwareCompatibility(
            min_system_ram_gb=16.0,
            cpu_supported=True,
            integrated_gpu_supported=True,
        ),
    )


def _setup_registry_with_models() -> tuple[QwenModelRegistry, object]:
    qwen_reg = QwenModelRegistry()
    qwen_reg.register(_make_qwen_profile("qwen2.5-coder:14b"))
    qwen_reg.update_runtime_availability(
        "qwen2.5-coder:14b",
        runtime_reachable=True,
        installed=True,
        loaded=True,
    )
    qwen_reg.register(_make_qwen_profile("qwen2.5-coder:7b", parameter_billions=7.0))
    qwen_reg.update_runtime_availability(
        "qwen2.5-coder:7b",
        runtime_reachable=True,
        installed=True,
        loaded=False,
    )
    qwen_reg.register(
        _make_qwen_profile("qwen2.5:32b", qwen_family="qwen2.5", parameter_billions=32.0)
    )
    # Leave qwen2.5:32b NOT installed / unavailable
    qwen_reg.update_runtime_availability(
        "qwen2.5:32b",
        runtime_reachable=True,
        installed=False,
    )
    qwen_reg.register(
        _make_qwen_profile(
            "qwen3-embedding:0.6b",
            qwen_family="qwen3-embedding",
            parameter_billions=0.6,
            task_capabilities=["embedding"],
        )
    )
    qwen_reg.update_runtime_availability(
        "qwen3-embedding:0.6b",
        runtime_reachable=True,
        installed=True,
    )
    spec_reg = create_default_specialist_profile_registry(qwen_registry=qwen_reg)
    return qwen_reg, spec_reg


def test_default_registry_contains_all_eight_profiles_unqualified() -> None:
    _, spec_reg = _setup_registry_with_models()
    profiles = spec_reg.list_profiles()
    profile_ids = {p.profile_id for p in profiles}
    expected_ids = {member.value for member in SpecialistProfileId}
    assert profile_ids == expected_ids

    for profile in profiles:
        assert profile.qualification_status == QualificationStatus.CONFIGURED
        assert profile.primary_model_id is None
        assert profile.fallback_model_ids == []
        assert profile.enabled is True


def test_invalid_profile_contract_metadata_rejected() -> None:
    with pytest.raises(ValidationError):
        SpecialistProfileContract(
            profile_id="bad_semver",
            display_name="Bad",
            description="Invalid semver",
            task_categories=["coding"],
            evaluation_suite_id="suite-1",
            minimum_quality_threshold=0.8,
            maximum_context_requirement=8192,
            qualification_version="v1",
        )

    with pytest.raises(ValidationError):
        SpecialistProfileContract(
            profile_id="dup_primary_fallback",
            display_name="Dup",
            description="Primary also in fallbacks",
            task_categories=["coding"],
            evaluation_suite_id="suite-1",
            minimum_quality_threshold=0.8,
            maximum_context_requirement=8192,
            primary_model_id="qwen2.5-coder:14b",
            fallback_model_ids=["qwen2.5-coder:14b"],
        )


def test_unavailable_model_cannot_be_marked_qualified() -> None:
    _, spec_reg = _setup_registry_with_models()
    record = ModelQualificationRecord(
        model_id="qwen2.5:32b",
        model_version_tag="qwen2.5:32b-q4_K_M",
        profile_id=SpecialistProfileId.CODING_IMPLEMENTATION,
        qualification_status=QualificationStatus.QUALIFIED,
        qualification_version="1.0.0",
        benchmark_run_id="bench-001",
        quality_score=0.92,
        unsupported_claim_rate=0.01,
        latency_ms=4000.0,
        evaluated_at=datetime.now(UTC),
    )
    with pytest.raises(ValueError, match="not runtime-available"):
        spec_reg.record_qualification(record)


def test_failed_benchmark_prevents_qualification_and_routing() -> None:
    _, spec_reg = _setup_registry_with_models()

    # Quality below minimum_quality_threshold (0.85 for coding_implementation)
    low_quality = ModelQualificationRecord(
        model_id="qwen2.5-coder:7b",
        model_version_tag="qwen2.5-coder:7b-q4_K_M",
        profile_id=SpecialistProfileId.CODING_IMPLEMENTATION,
        qualification_status=QualificationStatus.QUALIFIED,
        qualification_version="1.0.0",
        benchmark_run_id="bench-002",
        quality_score=0.72,
        unsupported_claim_rate=0.02,
        latency_ms=3000.0,
        evaluated_at=datetime.now(UTC),
    )
    with pytest.raises(ValueError, match="minimum_quality_threshold"):
        spec_reg.record_qualification(low_quality)

    # Record as degraded instead -> excluded from eligible models and assign_models
    degraded = low_quality.model_copy(update={"qualification_status": QualificationStatus.DEGRADED})
    spec_reg.record_qualification(degraded)
    assert "qwen2.5-coder:7b" not in spec_reg.get_eligible_models(
        SpecialistProfileId.CODING_IMPLEMENTATION
    )
    with pytest.raises(ValueError, match="not qualified"):
        spec_reg.assign_models(
            SpecialistProfileId.CODING_IMPLEMENTATION,
            primary_model_id="qwen2.5-coder:7b",
            reason="should fail",
        )


def test_profile_qualification_is_model_specific() -> None:
    _, spec_reg = _setup_registry_with_models()
    now = datetime.now(UTC)

    spec_reg.record_qualification(
        ModelQualificationRecord(
            model_id="qwen2.5-coder:14b",
            model_version_tag="qwen2.5-coder:14b-q4_K_M",
            profile_id=SpecialistProfileId.CODING_IMPLEMENTATION,
            qualification_status=QualificationStatus.QUALIFIED,
            qualification_version="1.0.0",
            benchmark_run_id="bench-coding-1",
            quality_score=0.91,
            unsupported_claim_rate=0.02,
            latency_ms=5200.0,
            evaluated_at=now,
        )
    )

    assert spec_reg.get_eligible_models(SpecialistProfileId.CODING_IMPLEMENTATION) == [
        "qwen2.5-coder:14b"
    ]
    assert spec_reg.get_eligible_models(SpecialistProfileId.REVIEW_CRITIQUE) == []


def test_versioned_assignment_and_rollback() -> None:
    _, spec_reg = _setup_registry_with_models()
    now = datetime.now(UTC)

    for mid in ("qwen2.5-coder:14b", "qwen2.5-coder:7b"):
        spec_reg.record_qualification(
            ModelQualificationRecord(
                model_id=mid,
                model_version_tag=f"{mid}-q4_K_M",
                profile_id=SpecialistProfileId.CODING_IMPLEMENTATION,
                qualification_status=QualificationStatus.QUALIFIED,
                qualification_version="1.0.0",
                benchmark_run_id=f"bench-{mid}",
                quality_score=0.90,
                unsupported_claim_rate=0.02,
                latency_ms=4500.0,
                evaluated_at=now,
            )
        )

    v1_0_1 = spec_reg.assign_models(
        SpecialistProfileId.CODING_IMPLEMENTATION,
        primary_model_id="qwen2.5-coder:14b",
        fallback_model_ids=["qwen2.5-coder:7b"],
        reason="initial benchmark qualification",
        benchmark_run_id="bench-qwen2.5-coder:14b",
    )
    assert v1_0_1.qualification_version == "1.0.1"
    assert v1_0_1.primary_model_id == "qwen2.5-coder:14b"
    assert v1_0_1.fallback_model_ids == ["qwen2.5-coder:7b"]
    assert v1_0_1.qualification_status == QualificationStatus.QUALIFIED

    v1_0_2 = spec_reg.assign_models(
        SpecialistProfileId.CODING_IMPLEMENTATION,
        primary_model_id="qwen2.5-coder:7b",
        fallback_model_ids=["qwen2.5-coder:14b"],
        reason="canary switch to faster 7b",
    )
    assert v1_0_2.qualification_version == "1.0.2"
    assert v1_0_2.primary_model_id == "qwen2.5-coder:7b"

    v1_0_3 = spec_reg.rollback_assignment(
        SpecialistProfileId.CODING_IMPLEMENTATION,
        target_version="1.0.1",
        reason="regression detected in canary",
    )
    assert v1_0_3.qualification_version == "1.0.3"
    assert v1_0_3.primary_model_id == "qwen2.5-coder:14b"
    assert v1_0_3.fallback_model_ids == ["qwen2.5-coder:7b"]
    assert spec_reg.list_versions(SpecialistProfileId.CODING_IMPLEMENTATION) == [
        "1.0.0",
        "1.0.1",
        "1.0.2",
        "1.0.3",
    ]
    assert len(spec_reg.get_assignment_history(SpecialistProfileId.CODING_IMPLEMENTATION)) == 4


def test_embedding_profile_rejects_generative_only_model() -> None:
    _, spec_reg = _setup_registry_with_models()
    now = datetime.now(UTC)

    with pytest.raises(ValueError, match="embedding"):
        spec_reg.record_qualification(
            ModelQualificationRecord(
                model_id="qwen2.5-coder:14b",
                model_version_tag="qwen2.5-coder:14b-q4_K_M",
                profile_id=SpecialistProfileId.EMBEDDING_RETRIEVAL,
                qualification_status=QualificationStatus.QUALIFIED,
                qualification_version="1.0.0",
                benchmark_run_id="bench-emb-bad",
                quality_score=0.95,
                latency_ms=500.0,
                evaluated_at=now,
            )
        )

    valid_emb = spec_reg.record_qualification(
        ModelQualificationRecord(
            model_id="qwen3-embedding:0.6b",
            model_version_tag="qwen3-embedding:0.6b-q4_K_M",
            profile_id=SpecialistProfileId.EMBEDDING_RETRIEVAL,
            qualification_status=QualificationStatus.QUALIFIED,
            qualification_version="1.0.0",
            benchmark_run_id="bench-emb-good",
            quality_score=0.89,
            latency_ms=120.0,
            evaluated_at=now,
        )
    )
    assert valid_emb.qualification_status == QualificationStatus.QUALIFIED
    assert (
        spec_reg.get_profile(SpecialistProfileId.EMBEDDING_RETRIEVAL).resource_class
        == ResourceClass.EMBEDDING
    )
