"""PR 1.9 — Phase 2 — Efficient Model Execution Engine.

Unifies existing ENVIOR Phase 2 components without rebuilding them:
- LM-05: ModelSessionManager (shared sessions, reuse, idle eviction, queueing)
- LM-06: HardwareAwareResourceScheduler (RAM/accelerator awareness, headroom)
- LM-07: TaskBasedModelRouter + SpecialistProfileRegistry (specialist routing,
         deterministic-first execution, fallback, and privacy-gated escalation)
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from packages.common_models.efficient_model_execution import (
    EfficientExecutionRequest,
    EfficientExecutionResult,
    ExecutionOutcomeStatus,
    ExecutionTraceStep,
    Phase2ExecutionSummary,
    PrivacyClassification,
)
from packages.common_models.hardware_scheduler import (
    ScheduleDecisionStatus,
    ScheduledInferenceRequest,
)
from packages.common_models.task_model_routing import (
    ExecutionTier,
    ResourceAvailabilitySnapshot,
    TaskRoutingRequest,
)
from workers.intelligence.hardware_scheduler import HardwareAwareResourceScheduler
from workers.intelligence.model_routing import select_allowed_model
from workers.intelligence.model_session_manager import (
    ModelSessionManager,
    SessionCapacityError,
)
from workers.intelligence.specialist_profile_registry import SpecialistProfileRegistry
from workers.intelligence.task_model_routing import TaskBasedModelRouter

DeterministicHandler = Callable[[EfficientExecutionRequest], Any]
InferenceExecutor = Callable[[str, EfficientExecutionRequest], Any]
RemoteEscalationExecutor = Callable[[str, EfficientExecutionRequest], Any]

_SENSITIVE_PRIVACY = frozenset(
    {PrivacyClassification.CONFIDENTIAL, PrivacyClassification.RESTRICTED}
)


class EfficientModelExecutionEngine:
    """Coordinates deterministic-first routing, hardware scheduling, and shared sessions."""

    def __init__(
        self,
        *,
        session_manager: ModelSessionManager,
        hardware_scheduler: HardwareAwareResourceScheduler,
        router: TaskBasedModelRouter,
        profile_registry: SpecialistProfileRegistry | None = None,
        deterministic_handler: DeterministicHandler | None = None,
        inference_executor: InferenceExecutor | None = None,
        remote_escalation_executor: RemoteEscalationExecutor | None = None,
    ) -> None:
        self._session_manager = session_manager
        self._hardware_scheduler = hardware_scheduler
        self._router = router
        self._profile_registry = profile_registry
        self._deterministic_handler = deterministic_handler
        self._inference_executor = inference_executor
        self._remote_escalation_executor = remote_escalation_executor

        self._total_requests = 0
        self._completed_requests = 0
        self._deterministic_requests = 0
        self._queued_requests = 0
        self._fallback_requests = 0
        self._escalated_requests = 0
        self._failed_requests = 0
        self._session_reuses = 0

    def execute(self, request: EfficientExecutionRequest) -> EfficientExecutionResult:
        """Execute a task through the Phase 2 efficient execution pipeline."""
        start = time.perf_counter()
        self._total_requests += 1
        trace: list[ExecutionTraceStep] = []

        # 1. Deterministic-first execution (Tier 0)
        if request.allow_deterministic and self._deterministic_handler is not None:
            det_output = self._deterministic_handler(request)
            if det_output is not None:
                self._deterministic_requests += 1
                self._completed_requests += 1
                trace.append(
                    ExecutionTraceStep(
                        stage="deterministic_check",
                        status="hit",
                        detail="Solved deterministically without loading a local LLM.",
                    )
                )
                return EfficientExecutionResult(
                    request_id=request.request_id,
                    agent_id=request.agent_id,
                    status=ExecutionOutcomeStatus.DETERMINISTIC_COMPLETED,
                    selected_profile_id=request.profile_id,
                    execution_tier=ExecutionTier.TIER0_DETERMINISTIC,
                    backend="deterministic",
                    output=det_output,
                    latency_ms=round((time.perf_counter() - start) * 1000.0, 3),
                    trace=trace,
                )
            trace.append(
                ExecutionTraceStep(
                    stage="deterministic_check",
                    status="miss",
                    detail="No deterministic solution; proceeding to specialist routing.",
                )
            )

        # 2. Hardware snapshot & session manager pressure sync (LM-06 -> LM-05)
        hw_snapshot = self._hardware_scheduler.get_hardware_snapshot()
        self._session_manager.update_memory_pressure(
            total_ram_gb=hw_snapshot.total_ram_gb,
            available_ram_gb=hw_snapshot.available_ram_gb,
        )
        trace.append(
            ExecutionTraceStep(
                stage="hardware_snapshot",
                status=hw_snapshot.memory_pressure.value,
                detail=(
                    f"available_ram_gb={hw_snapshot.available_ram_gb:.2f}, "
                    f"total_ram_gb={hw_snapshot.total_ram_gb:.2f}"
                ),
            )
        )

        # 3. Resolve candidate models (SpecialistProfileRegistry + TaskBasedModelRouter)
        candidates, execution_tier, routing_reason = self._resolve_candidates(
            request, hw_snapshot
        )
        trace.append(
            ExecutionTraceStep(
                stage="routing",
                status="selected" if candidates else "empty",
                detail=f"candidates={candidates}; reason={routing_reason}",
            )
        )

        # 4. Attempt local execution across ordered candidates (primary -> fallbacks)
        last_error: str | None = None
        for idx, model_id in enumerate(candidates):
            is_fallback = idx > 0
            attempt = self._try_local_candidate(
                request=request,
                model_id=model_id,
                execution_tier=execution_tier,
                is_fallback=is_fallback,
                trace=trace,
                start_time=start,
            )
            if attempt.status in (
                ExecutionOutcomeStatus.COMPLETED,
                ExecutionOutcomeStatus.FALLBACK_COMPLETED,
                ExecutionOutcomeStatus.QUEUED,
            ):
                return attempt
            last_error = attempt.error

        # 5. Optional privacy-gated remote escalation (LM-07)
        if request.allow_remote_escalation:
            if request.privacy_classification in _SENSITIVE_PRIVACY:
                trace.append(
                    ExecutionTraceStep(
                        stage="escalation",
                        status="blocked_privacy",
                        detail=(
                            f"Remote escalation blocked for privacy="
                            f"{request.privacy_classification.value}."
                        ),
                    )
                )
            elif self._remote_escalation_executor is not None:
                remote_model = select_allowed_model("coding", tier="execution")
                try:
                    output = self._remote_escalation_executor(remote_model, request)
                    self._escalated_requests += 1
                    self._completed_requests += 1
                    trace.append(
                        ExecutionTraceStep(
                            stage="escalation",
                            status="completed",
                            detail=f"Escalated to allowed remote model {remote_model}.",
                        )
                    )
                    return EfficientExecutionResult(
                        request_id=request.request_id,
                        agent_id=request.agent_id,
                        status=ExecutionOutcomeStatus.ESCALATED,
                        selected_model_id=remote_model,
                        selected_profile_id=request.profile_id,
                        execution_tier=ExecutionTier.TIER3_ESCALATION,
                        backend="remote",
                        output=output,
                        escalated_remote=True,
                        latency_ms=round((time.perf_counter() - start) * 1000.0, 3),
                        trace=trace,
                    )
                except Exception as exc:  # noqa: BLE001
                    last_error = f"Remote escalation failed: {exc}"
                    trace.append(
                        ExecutionTraceStep(
                            stage="escalation",
                            status="failed",
                            detail=last_error,
                        )
                    )

        self._failed_requests += 1
        return EfficientExecutionResult(
            request_id=request.request_id,
            agent_id=request.agent_id,
            status=ExecutionOutcomeStatus.FAILED if candidates else ExecutionOutcomeStatus.REJECTED,
            selected_profile_id=request.profile_id,
            execution_tier=execution_tier,
            error=last_error or "No eligible local or remote model available.",
            latency_ms=round((time.perf_counter() - start) * 1000.0, 3),
            trace=trace,
        )

    def _resolve_candidates(
        self,
        request: EfficientExecutionRequest,
        hw_snapshot: Any,
    ) -> tuple[list[str], ExecutionTier | None, str]:
        """Determine ordered candidate local models from profile registry and router."""
        candidates: list[str] = []
        reason_parts: list[str] = []

        if request.profile_id and self._profile_registry is not None:
            eligible = self._profile_registry.get_eligible_models(request.profile_id)
            if eligible:
                candidates.extend(eligible)
                reason_parts.append(
                    f"profile {request.profile_id} eligible={eligible}"
                )

        resources = ResourceAvailabilitySnapshot(
            available_ram_gb=hw_snapshot.available_ram_gb,
            memory_pressure=hw_snapshot.memory_pressure.value,
            active_sessions=len(self._session_manager.list_sessions(active_only=True)),
        )
        routing_req = TaskRoutingRequest(
            task_id=request.request_id,
            task_category=request.task_category,
            complexity=request.complexity,
            estimated_input_tokens=request.context_tokens,
            latency_budget_ms=request.max_latency_ms,
            allow_escalation=False,
        )
        decision = self._router.route_task(routing_req, resources=resources)
        if decision.selected_model_id and decision.selected_model_id not in candidates:
            candidates.append(decision.selected_model_id)
        for cand in decision.candidate_evaluations:
            if cand.eligible and cand.model_id not in candidates:
                candidates.append(cand.model_id)
        reason_parts.append(decision.reason)
        return candidates, decision.selected_tier, "; ".join(reason_parts)

    def _try_local_candidate(
        self,
        *,
        request: EfficientExecutionRequest,
        model_id: str,
        execution_tier: ExecutionTier | None,
        is_fallback: bool,
        trace: list[ExecutionTraceStep],
        start_time: float,
    ) -> EfficientExecutionResult:
        """Schedule via LM-06, acquire/reuse session via LM-05, and execute."""
        sched_req = ScheduledInferenceRequest(
            request_id=f"{request.request_id}:{model_id}",
            model_id=model_id,
            agent_id=request.agent_id,
            context_tokens=request.context_tokens,
            priority=request.priority.value,
        )
        sched_decision = self._hardware_scheduler.schedule_request(sched_req)
        trace.append(
            ExecutionTraceStep(
                stage="hardware_schedule",
                status=sched_decision.status.value,
                detail=f"model={model_id}; reason={sched_decision.reason}",
            )
        )

        if sched_decision.status == ScheduleDecisionStatus.QUEUED:
            self._queued_requests += 1
            return EfficientExecutionResult(
                request_id=request.request_id,
                agent_id=request.agent_id,
                status=ExecutionOutcomeStatus.QUEUED,
                selected_model_id=model_id,
                selected_profile_id=request.profile_id,
                execution_tier=execution_tier,
                backend=getattr(sched_decision, "selected_backend", None).value
                if getattr(sched_decision, "selected_backend", None)
                else None,
                latency_ms=round((time.perf_counter() - start_time) * 1000.0, 3),
                trace=trace,
            )

        if sched_decision.status == ScheduleDecisionStatus.REJECTED:
            return EfficientExecutionResult(
                request_id=request.request_id,
                agent_id=request.agent_id,
                status=ExecutionOutcomeStatus.REJECTED,
                selected_model_id=model_id,
                selected_profile_id=request.profile_id,
                execution_tier=execution_tier,
                error=sched_decision.reason,
                latency_ms=round((time.perf_counter() - start_time) * 1000.0, 3),
                trace=trace,
            )

        # Acquire or reuse shared model session (LM-05)
        existing_session = self._session_manager.get_active_session_for_model(model_id)
        reused_session = existing_session is not None
        if not reused_session:
            est_gb = self._hardware_scheduler.estimate_model_memory_gb(
                model_id, context_tokens=request.context_tokens
            )
            try:
                active_session = self._session_manager.load_model(
                    model_id,
                    estimated_memory_mb=max(512, int(est_gb * 1024)),
                )
            except SessionCapacityError:
                # Evict idle sessions and retry once before failing
                self._session_manager.evict_idle_sessions()
                active_session = self._session_manager.load_model(
                    model_id,
                    estimated_memory_mb=max(512, int(est_gb * 1024)),
                )
        else:
            active_session = existing_session
            self._session_reuses += 1

        session_req = self._session_manager.submit_request(
            agent_id=request.agent_id,
            model_id=model_id,
            priority=request.priority,
            timeout_seconds=request.timeout_seconds,
            auto_dispatch=True,
        )
        trace.append(
            ExecutionTraceStep(
                stage="session_acquire",
                status="reused" if reused_session else "loaded",
                detail=f"session_id={active_session.session_id}; model={model_id}",
            )
        )

        # Execute inference
        try:
            if self._inference_executor is not None:
                output = self._inference_executor(model_id, request)
            else:
                output = {
                    "model_id": model_id,
                    "agent_id": request.agent_id,
                    "status": "ok",
                }
            latency_ms = round((time.perf_counter() - start_time) * 1000.0, 3)
            self._session_manager.complete_request(session_req.request_id)
            self._hardware_scheduler.complete_request(
                sched_req.request_id, success=True, latency_ms=latency_ms
            )
            self._router.record_success(model_id, request.task_category)
            self._completed_requests += 1
            if is_fallback:
                self._fallback_requests += 1
            trace.append(
                ExecutionTraceStep(
                    stage="fallback" if is_fallback else "inference",
                    status="completed",
                    detail=f"model={model_id}; latency_ms={latency_ms}",
                )
            )
            return EfficientExecutionResult(
                request_id=request.request_id,
                agent_id=request.agent_id,
                status=(
                    ExecutionOutcomeStatus.FALLBACK_COMPLETED
                    if is_fallback
                    else ExecutionOutcomeStatus.COMPLETED
                ),
                selected_model_id=model_id,
                selected_profile_id=request.profile_id,
                session_id=active_session.session_id,
                reused_session=reused_session,
                execution_tier=execution_tier,
                backend=getattr(sched_decision, "selected_backend", None).value
                if getattr(sched_decision, "selected_backend", None)
                else None,
                output=output,
                fallback_used=is_fallback,
                latency_ms=latency_ms,
                trace=trace,
            )
        except Exception as exc:  # noqa: BLE001
            err_msg = str(exc)
            latency_ms = round((time.perf_counter() - start_time) * 1000.0, 3)
            self._session_manager.complete_request(
                session_req.request_id, error=err_msg
            )
            self._hardware_scheduler.complete_request(
                sched_req.request_id,
                success=False,
                latency_ms=latency_ms,
                error=err_msg,
            )
            self._router.record_failure(model_id, request.task_category, error=err_msg)
            trace.append(
                ExecutionTraceStep(
                    stage="fallback" if is_fallback else "inference",
                    status="failed",
                    detail=f"model={model_id}; error={err_msg}",
                )
            )
            return EfficientExecutionResult(
                request_id=request.request_id,
                agent_id=request.agent_id,
                status=ExecutionOutcomeStatus.FAILED,
                selected_model_id=model_id,
                selected_profile_id=request.profile_id,
                session_id=active_session.session_id,
                reused_session=reused_session,
                execution_tier=execution_tier,
                error=err_msg,
                latency_ms=latency_ms,
                trace=trace,
            )

    def get_summary(self) -> Phase2ExecutionSummary:
        """Return operational telemetry summary for Phase 2 execution."""
        hw_snapshot = self._hardware_scheduler.get_hardware_snapshot()
        return Phase2ExecutionSummary(
            total_requests=self._total_requests,
            completed_requests=self._completed_requests,
            deterministic_requests=self._deterministic_requests,
            queued_requests=self._queued_requests,
            fallback_requests=self._fallback_requests,
            escalated_requests=self._escalated_requests,
            failed_requests=self._failed_requests,
            session_reuses=self._session_reuses,
            active_sessions=len(self._session_manager.list_sessions(active_only=True)),
            hardware_memory_pressure=hw_snapshot.memory_pressure.value,
            available_ram_gb=hw_snapshot.available_ram_gb,
        )
