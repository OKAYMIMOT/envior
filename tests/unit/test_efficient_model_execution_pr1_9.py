"""PR 1.9 — Phase 2 — Efficient Model Execution unit & integration tests.

Verifies the Phase 2 exit gate:
- Deterministic-first execution (Tier 0)
- Shared model session reuse across multiple logical agents (LM-05)
- Hardware-aware scheduling and memory-pressure enforcement (LM-06)
- Specialist profile routing, fallback, and privacy-gated remote escalation (LM-07)
"""

from __future__ import annotations

from datetime import UTC, datetime

from packages.common_models.efficient_model_execution import (
    EfficientExecutionRequest,
    ExecutionOutcomeStatus,
    PrivacyClassification,
)
from packages.common_models.hardware_scheduler import (
    AcceleratorInfo,
    AcceleratorType,
    HardwareSnapshot,
    HardwareThresholds,
    MemoryPressureLevel,
)
from packages.common_models.model_session_manager import (
    RequestPriority,
    SessionManagerPolicy,
)
from packages.common_models.specialist_profiles import (
    ModelQualificationRecord,
    QualificationStatus,
    SpecialistProfileContract,
)
from packages.common_models.task_model_routing import (
    ExecutionTier,
    TaskCategory,
    TaskComplexity,
)
from workers.intelligence.efficient_model_execution import EfficientModelExecutionEngine
from workers.intelligence.hardware_scheduler import (
    HardwareAwareResourceScheduler,
    HardwareProbe,
)
from workers.intelligence.model_session_manager import ModelSessionManager
from workers.intelligence.qwen_model_registry import (
    QwenModelRegistry,
    build_default_qwen_registry,
)
from workers.intelligence.specialist_profile_registry import SpecialistProfileRegistry
from workers.intelligence.task_model_routing import TaskBasedModelRouter


class _FakeHardwareProbe(HardwareProbe):
    """Deterministic hardware probe for testing 32 GB RAM / constrained scenarios."""

    def __init__(
        self,
        *,
        total_ram_gb: float = 32.0,
        available_ram_gb: float = 20.0,
        pressure: MemoryPressureLevel = MemoryPressureLevel.NORMAL,
    ) -> None:
        self.total_ram_gb = total_ram_gb
        self.available_ram_gb = available_ram_gb
        self.pressure = pressure

    def snapshot(self, thresholds: HardwareThresholds) -> HardwareSnapshot:
        used_gb = max(0.0, self.total_ram_gb - self.available_ram_gb)
        return HardwareSnapshot(
            total_ram_gb=self.total_ram_gb,
            available_ram_gb=self.available_ram_gb,
            used_ram_gb=used_gb,
            memory_used_ratio=round(used_gb / self.total_ram_gb, 3),
            cpu_utilization_percent=25.0,
            memory_pressure=self.pressure,
            accelerators=[],
        )


def _build_registry() -> QwenModelRegistry:
    registry = build_default_qwen_registry()
    for profile in registry.list_all():
        registry.update_runtime_availability(
            profile.model_id,
            runtime_reachable=True,
            installed=True,
            runtime="ollama",
        )
    return registry


def _build_profile_registry(
    qwen_registry: QwenModelRegistry,
) -> SpecialistProfileRegistry:
    profiles = SpecialistProfileRegistry(qwen_registry=qwen_registry)
    profiles.register_profile(
        SpecialistProfileContract(
            profile_id="coding-impl",
            display_name="Coding & Implementation",
            description="Generates and refactors code.",
            task_categories=["code_generation"],
            required_capabilities=["code_generation"],
            evaluation_suite_id="suite-coding-v1",
            minimum_quality_threshold=0.8,
            maximum_context_requirement=32768,
            primary_model_id="qwen2.5-coder:7b",
            fallback_model_ids=["qwen2.5:3b"],
            qualification_status=QualificationStatus.QUALIFIED,
        )
    )
    profiles.record_qualification(
        ModelQualificationRecord(
            model_id="qwen2.5-coder:7b",
            model_version_tag="Q4_K_M",
            profile_id="coding-impl",
            status=QualificationStatus.QUALIFIED,
            quality_score=0.88,
            benchmark_run_id="run-coding-01",
        )
    )
    profiles.record_qualification(
        ModelQualificationRecord(
            model_id="qwen2.5:3b",
            model_version_tag="Q4_K_M",
            profile_id="coding-impl",
            status=QualificationStatus.QUALIFIED,
            quality_score=0.81,
            benchmark_run_id="run-coding-02",
        )
    )
    return profiles


def _build_engine(
    *,
    probe: _FakeHardwareProbe | None = None,
    deterministic_handler=None,
    inference_executor=None,
    remote_escalation_executor=None,
    max_active_models: int = 1,
) -> EfficientModelExecutionEngine:
    hw_probe = probe or _FakeHardwareProbe()
    scheduler = HardwareAwareResourceScheduler(
        thresholds=HardwareThresholds(
            max_concurrent_models=max_active_models,
            min_available_ram_gb=4.0,
        ),
        probe=hw_probe,
    )
    session_mgr = ModelSessionManager(
        policy=SessionManagerPolicy(
            max_active_models=max_active_models,
            allow_multi_model=max_active_models > 1,
        )
    )
    registry = _build_registry()
    router = TaskBasedModelRouter(registry)
    return EfficientModelExecutionEngine(
        session_manager=session_mgr,
        hardware_scheduler=scheduler,
        router=router,
        profile_registry=_build_profile_registry(registry),
        deterministic_handler=deterministic_handler,
        inference_executor=inference_executor,
        remote_escalation_executor=remote_escalation_executor,
    )


def test_deterministic_first_skips_model_loading() -> None:
    """Tier 0 deterministic tasks complete with zero model loads."""
    engine = _build_engine(
        deterministic_handler=lambda req: {"parsed": True}
        if req.task_category == TaskCategory.EXTRACTION
        else None
    )
    res = engine.execute(
        EfficientExecutionRequest(
            request_id="req-det-1",
            agent_id="agent-extractor",
            task_category=TaskCategory.EXTRACTION,
            prompt="extract version=1.2.3",
        )
    )
    assert res.status == ExecutionOutcomeStatus.DETERMINISTIC_COMPLETED
    assert res.execution_tier == ExecutionTier.TIER0_DETERMINISTIC
    assert res.backend == "deterministic"
    assert res.output == {"parsed": True}
    summary = engine.get_summary()
    assert summary.deterministic_requests == 1
    assert summary.active_sessions == 0


def test_multi_agent_shared_session_reuse() -> None:
    """Two logical agents share the same loaded Qwen session without duplicate loads."""
    engine = _build_engine(
        inference_executor=lambda model_id, req: f"{model_id}:{req.agent_id}"
    )

    res1 = engine.execute(
        EfficientExecutionRequest(
            request_id="req-1",
            agent_id="agent-builder-1",
            task_category=TaskCategory.CODE_GENERATION,
            profile_id="coding-impl",
            prompt="implement helper",
        )
    )
    res2 = engine.execute(
        EfficientExecutionRequest(
            request_id="req-2",
            agent_id="agent-builder-2",
            task_category=TaskCategory.CODE_GENERATION,
            profile_id="coding-impl",
            prompt="implement test",
        )
    )

    assert res1.status == ExecutionOutcomeStatus.COMPLETED
    assert res1.selected_model_id is not None
    assert res1.reused_session is False

    assert res2.status == ExecutionOutcomeStatus.COMPLETED
    assert res2.selected_model_id == res1.selected_model_id
    assert res2.reused_session is True
    assert res2.session_id == res1.session_id

    summary = engine.get_summary()
    assert summary.session_reuses == 1
    assert summary.active_sessions == 1


def test_fallback_on_primary_model_failure() -> None:
    """When primary model fails, engine falls back to qualified secondary model."""

    failed_first: list[str] = []

    def _flaky_executor(model_id: str, req: EfficientExecutionRequest) -> str:
        if not failed_first:
            failed_first.append(model_id)
            raise RuntimeError("simulated primary OOM")
        return f"recovered-by-{model_id}"

    engine = _build_engine(
        inference_executor=_flaky_executor,
        max_active_models=2,
    )
    res = engine.execute(
        EfficientExecutionRequest(
            request_id="req-fb-1",
            agent_id="agent-coder",
            task_category=TaskCategory.CODE_GENERATION,
            profile_id="coding-impl",
            prompt="refactor module",
        )
    )

    assert res.status == ExecutionOutcomeStatus.FALLBACK_COMPLETED
    assert res.fallback_used is True
    assert res.selected_model_id != failed_first[0]
    assert res.output == f"recovered-by-{res.selected_model_id}"
    assert engine.get_summary().fallback_requests == 1


def test_privacy_gates_remote_escalation() -> None:
    """Confidential tasks are never escalated remotely; internal tasks may escalate."""

    def _always_fail(model_id: str, req: EfficientExecutionRequest) -> str:
        raise RuntimeError(f"{model_id} unavailable")

    engine = _build_engine(
        inference_executor=_always_fail,
        remote_escalation_executor=lambda remote_model, req: f"remote:{remote_model}",
        max_active_models=2,
    )

    # Confidential task must NOT escalate
    confidential_res = engine.execute(
        EfficientExecutionRequest(
            request_id="req-priv-1",
            agent_id="agent-sec",
            task_category=TaskCategory.CODE_GENERATION,
            profile_id="coding-impl",
            privacy_classification=PrivacyClassification.CONFIDENTIAL,
            allow_remote_escalation=True,
        )
    )
    assert confidential_res.status == ExecutionOutcomeStatus.FAILED
    assert confidential_res.escalated_remote is False
    assert any(
        step.stage == "escalation" and step.status == "blocked_privacy"
        for step in confidential_res.trace
    )

    # Internal task with opt-in escalation succeeds via allowed remote model
    internal_res = engine.execute(
        EfficientExecutionRequest(
            request_id="req-priv-2",
            agent_id="agent-coder",
            task_category=TaskCategory.CODE_GENERATION,
            profile_id="coding-impl",
            privacy_classification=PrivacyClassification.INTERNAL,
            allow_remote_escalation=True,
        )
    )
    assert internal_res.status == ExecutionOutcomeStatus.ESCALATED
    assert internal_res.escalated_remote is True
    assert internal_res.selected_model_id == "gemini-hydrogen-low"
    assert internal_res.output == "remote:gemini-hydrogen-low"


def test_hardware_constrained_mixed_workload_summary() -> None:
    """Phase 2 exit gate: mixed workload routes, reuses sessions, and respects RAM limits."""
    probe = _FakeHardwareProbe(
        total_ram_gb=32.0,
        available_ram_gb=2.0,
        pressure=MemoryPressureLevel.CRITICAL,
    )
    engine = _build_engine(
        probe=probe,
        deterministic_handler=lambda req: "det-ok"
        if req.task_category == TaskCategory.CLASSIFICATION
        else None,
        inference_executor=lambda model_id, req: f"ok:{model_id}",
    )

    # Deterministic task still succeeds even under critical memory pressure
    det = engine.execute(
        EfficientExecutionRequest(
            request_id="req-mix-1",
            agent_id="agent-coord",
            task_category=TaskCategory.CLASSIFICATION,
            complexity=TaskComplexity.LOW,
            priority=RequestPriority.HIGH,
        )
    )
    assert det.status == ExecutionOutcomeStatus.DETERMINISTIC_COMPLETED

    # Heavy local model under critical RAM pressure is queued or rejected safely
    heavy = engine.execute(
        EfficientExecutionRequest(
            request_id="req-mix-2",
            agent_id="agent-coder",
            task_category=TaskCategory.CODE_GENERATION,
            profile_id="coding-impl",
        )
    )
    assert heavy.status in (
        ExecutionOutcomeStatus.QUEUED,
        ExecutionOutcomeStatus.REJECTED,
        ExecutionOutcomeStatus.FAILED,
    )
    summary = engine.get_summary()
    assert summary.total_requests == 2
    assert summary.deterministic_requests == 1
    assert summary.hardware_memory_pressure == MemoryPressureLevel.CRITICAL.value
    assert summary.active_sessions == 0
