"""Unit tests for PR IA-10 — Task-Based Model Routing."""

from __future__ import annotations

from packages.common_models.model_session_manager import MemoryPressureLevel
from packages.common_models.qwen_model_registry import (
    BenchmarkRecord,
    CapabilitySupport,
    CapabilityVerificationStatus,
    HardwareCompatibility,
    MemoryEstimate,
    QwenModelProfile,
    RuntimeAvailability,
    RuntimeAvailabilityStatus,
)
from packages.common_models.task_model_routing import (
    L3_VERIFIED_CAPABILITIES,
    EscalationRule,
    ExecutionTier,
    ResourceAvailabilitySnapshot,
    RoutingPolicy,
    TaskCategory,
    TaskComplexity,
    TaskRoutingRequest,
)
from workers.intelligence.qwen_model_registry import QwenModelRegistry
from workers.intelligence.task_model_routing import TaskBasedModelRouter


def _make_profile(
    *,
    model_id: str,
    tier: str = "tier1_small",
    param_b: float = 3.0,
    context_capacity: int = 32768,
    weights_ram_gb: float = 2.5,
    available: bool = True,
    tool_calling_verified: bool = True,
    structured_output_verified: bool = True,
    avg_latency_ms: float = 300.0,
    task_success_rate: float = 0.88,
    tokens_per_second: float = 35.0,
    bench_passed: bool = True,
    task_capabilities: list[str] | None = None,
) -> QwenModelProfile:
    return QwenModelProfile(
        model_id=model_id,
        profile_version="1.0.0",
        qwen_family="qwen2.5",
        qwen_version="2.5",
        parameter_size_b=param_b,
        quantization="Q4_K_M",
        context_capacity=context_capacity,
        tier=tier,  # type: ignore[arg-type]
        task_capabilities=task_capabilities or ["classification", "summarization", "extraction"],
        tool_calling=CapabilitySupport(
            advertised=True,
            status=(
                CapabilityVerificationStatus.VERIFIED
                if tool_calling_verified
                else CapabilityVerificationStatus.UNVERIFIED
            ),
        ),
        structured_output=CapabilitySupport(
            advertised=True,
            status=(
                CapabilityVerificationStatus.VERIFIED
                if structured_output_verified
                else CapabilityVerificationStatus.UNVERIFIED
            ),
        ),
        memory_estimate=MemoryEstimate(
            weights_ram_gb=weights_ram_gb,
            kv_cache_gb_per_8k_ctx=0.5,
            recommended_system_ram_gb=weights_ram_gb + 4.0,
        ),
        hardware_compatibility=HardwareCompatibility(min_system_ram_gb=8.0),
        benchmark_results=[
            BenchmarkRecord(
                benchmark_id=f"bench-{model_id}",
                hardware_profile="workstation-32gb-radeon-840m",
                tokens_per_second=tokens_per_second,
                avg_latency_ms=avg_latency_ms,
                schema_validity_rate=0.92,
                task_success_rate=task_success_rate,
                passed=bench_passed,
            )
        ],
        availability=RuntimeAvailability(
            registered=True,
            runtime="ollama",
            runtime_reachable=available,
            installed=available,
            status=(
                RuntimeAvailabilityStatus.AVAILABLE
                if available
                else RuntimeAvailabilityStatus.NOT_INSTALLED
            ),
        ),
    )


def _build_registry() -> QwenModelRegistry:
    reg = QwenModelRegistry()
    reg.register(
        _make_profile(
            model_id="qwen2.5:3b-instruct-q4_k_m",
            tier="tier1_small",
            param_b=3.0,
            weights_ram_gb=2.4,
            avg_latency_ms=220.0,
            task_success_rate=0.84,
            tokens_per_second=48.0,
            task_capabilities=["classification", "summarization", "extraction", "tool_selection"],
        )
    )
    reg.register(
        _make_profile(
            model_id="qwen2.5-coder:14b-instruct-q4_k_m",
            tier="tier2_strong",
            param_b=14.0,
            weights_ram_gb=9.5,
            avg_latency_ms=1100.0,
            task_success_rate=0.94,
            tokens_per_second=18.0,
            task_capabilities=[
                "code_generation",
                "debugging",
                "repo_analysis",
                "architecture",
                "planning",
            ],
        )
    )
    return reg


def test_l3_capabilities_declared() -> None:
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


def test_tier0_deterministic_avoids_llm() -> None:
    router = TaskBasedModelRouter(_build_registry())
    decision = router.route_task(
        TaskRoutingRequest(
            task_id="t-det-1",
            task_category=TaskCategory.DETERMINISTIC,
            complexity=TaskComplexity.LOW,
        )
    )
    assert decision.selected_tier == ExecutionTier.TIER0_DETERMINISTIC
    assert decision.selected_model_id == "deterministic"
    assert decision.provider == "deterministic"
    assert not decision.fallback_used
    assert "deterministic" in decision.reason.lower()


def test_tier1_routine_routes_to_small_qwen() -> None:
    router = TaskBasedModelRouter(_build_registry())
    decision = router.route_task(
        TaskRoutingRequest(
            task_id="t-cls-1",
            task_category=TaskCategory.CLASSIFICATION,
            complexity=TaskComplexity.LOW,
            required_capabilities=["structured_output"],
        )
    )
    assert decision.selected_tier == ExecutionTier.TIER1_SMALL_QWEN
    assert decision.selected_model_id == "qwen2.5:3b-instruct-q4_k_m"
    assert decision.provider == "local_qwen"
    assert not decision.fallback_used


def test_tier2_complex_routes_to_strong_qwen() -> None:
    router = TaskBasedModelRouter(_build_registry())
    decision = router.route_task(
        TaskRoutingRequest(
            task_id="t-code-1",
            task_category=TaskCategory.CODE_GENERATION,
            complexity=TaskComplexity.HIGH,
            required_capabilities=["tool_calling"],
        )
    )
    assert decision.selected_tier == ExecutionTier.TIER2_STRONG_QWEN
    assert decision.selected_model_id == "qwen2.5-coder:14b-instruct-q4_k_m"
    assert decision.provider == "local_qwen"
    assert not decision.fallback_used


def test_unavailable_tier2_triggers_controlled_fallback_to_tier1() -> None:
    reg = QwenModelRegistry()
    reg.register(_make_profile(model_id="qwen2.5:3b", tier="tier1_small", available=True))
    reg.register(_make_profile(model_id="qwen2.5:14b", tier="tier2_strong", available=False))
    router = TaskBasedModelRouter(reg)

    decision = router.route_task(
        TaskRoutingRequest(
            task_id="t-fb-1",
            task_category=TaskCategory.DEBUGGING,
            complexity=TaskComplexity.HIGH,
        )
    )
    assert decision.target_tier == ExecutionTier.TIER2_STRONG_QWEN
    assert decision.selected_tier == ExecutionTier.TIER1_SMALL_QWEN
    assert decision.selected_model_id == "qwen2.5:3b"
    assert decision.fallback_used is True
    assert decision.escalated is False


def test_ram_and_latency_budget_constraints() -> None:
    router = TaskBasedModelRouter(_build_registry())
    # Tight RAM (only 6 GB available) cannot load 14B (9.5 GB + headroom), falls back to 3B
    decision = router.route_task(
        TaskRoutingRequest(
            task_id="t-ram-1",
            task_category=TaskCategory.CODE_GENERATION,
            complexity=TaskComplexity.HIGH,
            latency_budget_ms=500.0,
        ),
        resources=ResourceAvailabilitySnapshot(
            available_ram_gb=6.0,
            memory_pressure=MemoryPressureLevel.ELEVATED,
        ),
    )
    assert decision.selected_tier == ExecutionTier.TIER1_SMALL_QWEN
    assert decision.selected_model_id == "qwen2.5:3b-instruct-q4_k_m"
    assert decision.fallback_used is True


def test_failure_circuit_breaker_and_approved_escalation() -> None:
    reg = QwenModelRegistry()
    reg.register(_make_profile(model_id="qwen2.5:14b", tier="tier2_strong", available=True))
    router = TaskBasedModelRouter(
        reg,
        policy=RoutingPolicy(
            max_consecutive_failures=2,
            escalation_rule=EscalationRule(enabled=True),
        ),
    )
    router.record_failure("qwen2.5:14b", TaskCategory.PLANNING, "timeout")
    router.record_failure("qwen2.5:14b", TaskCategory.PLANNING, "timeout")

    decision = router.route_task(
        TaskRoutingRequest(
            task_id="t-esc-1",
            task_category=TaskCategory.PLANNING,
            complexity=TaskComplexity.CRITICAL,
            allow_escalation=True,
        )
    )
    assert decision.selected_tier == ExecutionTier.TIER3_ESCALATION
    assert decision.selected_model_id == "gemini-neon-low"
    assert decision.escalated is True
    assert decision.provider == "remote_escalation"


def test_escalation_disallowed_fails_closed_and_records_history() -> None:
    reg = QwenModelRegistry()
    reg.register(_make_profile(model_id="qwen2.5:14b", tier="tier2_strong", available=False))
    router = TaskBasedModelRouter(reg)

    decision = router.route_task(
        TaskRoutingRequest(
            task_id="t-no-esc",
            task_category=TaskCategory.CODE_GENERATION,
            complexity=TaskComplexity.HIGH,
            allow_escalation=False,
        )
    )
    assert decision.selected_model_id is None
    assert decision.provider == "none"
    assert decision.escalated is False
    assert "no_route_available" in decision.reasons

    history = router.get_history()
    assert len(history) == 1
    assert history[0].decision_id == decision.decision_id
    summary = router.get_summary()
    assert summary["total_decisions"] == 1
