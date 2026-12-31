"""PR IA-09 — Hardware-Aware Resource Scheduler.

Schedules local Qwen inference requests based on actual host hardware resources:
- System RAM & available memory monitoring
- GPU / accelerator detection and CPU fallback
- Runtime utilization monitoring
- Model memory estimates
- Queue capacity, concurrency control, and priority-based scheduling
- Configurable resource thresholds and safe model unloading
- Performance telemetry exposed to the Model Gateway
"""

from __future__ import annotations

import ctypes
import os
import platform
import shutil
import subprocess
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from packages.common_models.hardware_scheduler import (
    PRIORITY_RANK,
    AcceleratorInfo,
    AcceleratorType,
    ExecutionBackend,
    HardwareSnapshot,
    HardwareThresholds,
    InferenceTelemetryRecord,
    LoadedModelRecord,
    MemoryEstimate,
    MemoryPressureLevel,
    ResourceHeadroomConfig,
    ScheduleDecision,
    ScheduleDecisionStatus,
    ScheduledInferenceRequest,
    SchedulerPerformanceTelemetry,
    UnloadResult,
)

# Default conservative Qwen memory estimates (weights + KV cache per 8k context)
DEFAULT_MODEL_MEMORY_ESTIMATES: dict[str, MemoryEstimate] = {
    "qwen2.5:3b": MemoryEstimate(
        weights_ram_gb=2.2,
        kv_cache_gb_per_8k_ctx=0.3,
        recommended_system_ram_gb=8.0,
        recommended_vram_gb=4.0,
    ),
    "qwen2.5:7b": MemoryEstimate(
        weights_ram_gb=4.8,
        kv_cache_gb_per_8k_ctx=0.5,
        recommended_system_ram_gb=16.0,
        recommended_vram_gb=6.0,
    ),
    "qwen2.5-coder:7b": MemoryEstimate(
        weights_ram_gb=4.8,
        kv_cache_gb_per_8k_ctx=0.5,
        recommended_system_ram_gb=16.0,
        recommended_vram_gb=6.0,
    ),
    "qwen2.5:14b": MemoryEstimate(
        weights_ram_gb=9.2,
        kv_cache_gb_per_8k_ctx=0.8,
        recommended_system_ram_gb=24.0,
        recommended_vram_gb=12.0,
    ),
    "qwen2.5-coder:14b": MemoryEstimate(
        weights_ram_gb=9.2,
        kv_cache_gb_per_8k_ctx=0.8,
        recommended_system_ram_gb=24.0,
        recommended_vram_gb=12.0,
    ),
    "qwen2.5:32b": MemoryEstimate(
        weights_ram_gb=19.8,
        kv_cache_gb_per_8k_ctx=1.4,
        recommended_system_ram_gb=32.0,
        recommended_vram_gb=24.0,
    ),
}

_FALLBACK_MEMORY_ESTIMATE = MemoryEstimate(
    weights_ram_gb=5.0,
    kv_cache_gb_per_8k_ctx=0.5,
    recommended_system_ram_gb=16.0,
    recommended_vram_gb=8.0,
)


def classify_memory_pressure(
    used_ratio: float,
    available_ram_gb: float,
    thresholds: HardwareThresholds,
) -> MemoryPressureLevel:
    """Classify host memory pressure from utilization ratio and available RAM."""
    if (
        used_ratio >= thresholds.critical_memory_ratio
        or available_ram_gb < thresholds.min_available_ram_gb * 0.5
    ):
        return MemoryPressureLevel.CRITICAL
    if (
        used_ratio >= thresholds.high_memory_ratio
        or available_ram_gb < thresholds.min_available_ram_gb
    ):
        return MemoryPressureLevel.HIGH
    if used_ratio >= thresholds.elevated_memory_ratio:
        return MemoryPressureLevel.ELEVATED
    return MemoryPressureLevel.NORMAL


def _probe_system_memory() -> tuple[float, float, float | None]:
    """Return (total_ram_gb, available_ram_gb, cpu_utilization_percent)."""
    try:
        import psutil  # type: ignore[import-untyped]

        vm = psutil.virtual_memory()
        total_gb = round(vm.total / (1024**3), 3)
        avail_gb = round(vm.available / (1024**3), 3)
        cpu_pct = float(psutil.cpu_percent(interval=None))
        return max(total_gb, 0.1), max(avail_gb, 0.0), min(max(cpu_pct, 0.0), 100.0)
    except Exception:
        pass

    # Windows native fallback via GlobalMemoryStatusEx
    if platform.system() == "Windows":
        try:

            class _MemoryStatusEx(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = _MemoryStatusEx()
            stat.dwLength = ctypes.sizeof(_MemoryStatusEx)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):  # type: ignore[attr-defined]
                total_gb = round(stat.ullTotalPhys / (1024**3), 3)
                avail_gb = round(stat.ullAvailPhys / (1024**3), 3)
                return max(total_gb, 0.1), max(avail_gb, 0.0), None
        except Exception:
            pass

    # Linux /proc/meminfo fallback
    if os.path.exists("/proc/meminfo"):
        try:
            mem: dict[str, int] = {}
            with open("/proc/meminfo", encoding="utf-8") as fh:
                for line in fh:
                    parts = line.split(":")
                    if len(parts) == 2:
                        val = parts[1].strip().split()[0]
                        if val.isdigit():
                            mem[parts[0].strip()] = int(val)
            total_kb = mem.get("MemTotal", 0)
            avail_kb = mem.get("MemAvailable", mem.get("MemFree", 0))
            if total_kb > 0:
                return (
                    round(total_kb / (1024**2), 3),
                    round(avail_kb / (1024**2), 3),
                    None,
                )
        except Exception:
            pass

    # Conservative safe fallback
    return 16.0, 8.0, None


def _probe_accelerator() -> AcceleratorInfo:
    """Detect GPU/accelerator availability without blocking or crashing."""
    nvidia_smi = shutil.which("nvidia-smi")
    if nvidia_smi:
        try:
            out = subprocess.check_output(
                [
                    nvidia_smi,
                    "--query-gpu=name,memory.total,memory.free,utilization.gpu",
                    "--format=csv,noheader,nounits",
                ],
                stderr=subprocess.DEVNULL,
                timeout=2,
                text=True,
            ).strip()
            if out:
                first = [part.strip() for part in out.splitlines()[0].split(",")]
                if len(first) >= 4:
                    name = first[0]
                    total_vram_gb = round(float(first[1]) / 1024.0, 3)
                    avail_vram_gb = round(float(first[2]) / 1024.0, 3)
                    util = float(first[3]) if first[3].replace(".", "", 1).isdigit() else None
                    return AcceleratorInfo(
                        accelerator_type=AcceleratorType.CUDA,
                        name=name,
                        available=True,
                        total_vram_gb=max(total_vram_gb, 0.0),
                        available_vram_gb=max(avail_vram_gb, 0.0),
                        utilization_percent=util,
                        supports_offload=True,
                    )
        except Exception:
            pass

    if platform.system() == "Darwin" and platform.machine() == "arm64":
        return AcceleratorInfo(
            accelerator_type=AcceleratorType.METAL,
            name="Apple Silicon Unified GPU",
            available=True,
            total_vram_gb=0.0,
            available_vram_gb=0.0,
            utilization_percent=None,
            supports_offload=True,
        )

    return AcceleratorInfo(
        accelerator_type=AcceleratorType.NONE,
        name="CPU-only",
        available=False,
        total_vram_gb=0.0,
        available_vram_gb=0.0,
        utilization_percent=None,
        supports_offload=False,
    )


class HardwareProbe:
    """Probes host RAM, CPU, and GPU/accelerator metrics."""

    def __init__(
        self,
        memory_probe: Callable[[], tuple[float, float, float | None]] | None = None,
        accelerator_probe: Callable[[], AcceleratorInfo] | None = None,
    ) -> None:
        self._memory_probe = memory_probe or _probe_system_memory
        self._accelerator_probe = accelerator_probe or _probe_accelerator

    def snapshot(self, thresholds: HardwareThresholds) -> HardwareSnapshot:
        """Capture a current HardwareSnapshot classified against thresholds."""
        total_gb, avail_gb, cpu_pct = self._memory_probe()
        avail_gb = min(avail_gb, total_gb)
        used_gb = round(max(total_gb - avail_gb, 0.0), 3)
        used_ratio = round(min(max(used_gb / total_gb, 0.0), 1.0), 4)
        pressure = classify_memory_pressure(used_ratio, avail_gb, thresholds)
        accel = self._accelerator_probe()
        return HardwareSnapshot(
            total_ram_gb=total_gb,
            available_ram_gb=avail_gb,
            used_ram_gb=used_gb,
            memory_used_ratio=used_ratio,
            memory_pressure=pressure,
            cpu_cores=os.cpu_count() or 1,
            cpu_utilization_percent=cpu_pct,
            accelerator=accel,
        )


class HardwareAwareResourceScheduler:
    """Schedules local model inference based on actual available hardware."""

    def __init__(
        self,
        thresholds: HardwareThresholds | None = None,
        probe: HardwareProbe | None = None,
        model_estimates: dict[str, MemoryEstimate] | None = None,
        unload_callback: Callable[[str], None] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._thresholds = thresholds or HardwareThresholds()
        self._probe = probe or HardwareProbe()
        self._model_estimates: dict[str, MemoryEstimate] = dict(DEFAULT_MODEL_MEMORY_ESTIMATES)
        if model_estimates:
            self._model_estimates.update(model_estimates)
        self._unload_callback = unload_callback

        self._loaded_models: dict[str, LoadedModelRecord] = {}
        self._loading_models: set[str] = set()
        self._measured_memory_gb: dict[str, float] = {}
        self._active_sessions: dict[str, set[str]] = {}
        self._queue: list[ScheduledInferenceRequest] = []
        self._active_requests: dict[str, tuple[str, ExecutionBackend, str, str | None]] = {}
        self._telemetry_history: list[InferenceTelemetryRecord] = []

        self._total_dispatched = 0
        self._total_queued = 0
        self._total_completed = 0
        self._total_failed = 0
        self._gpu_executions = 0
        self._hybrid_executions = 0
        self._cpu_executions = 0
        self._cpu_fallback_count = 0

    @property
    def thresholds(self) -> HardwareThresholds:
        return self._thresholds

    def update_thresholds(self, thresholds: HardwareThresholds) -> HardwareThresholds:
        with self._lock:
            self._thresholds = thresholds
            return self._thresholds

    def update_headroom(self, headroom: ResourceHeadroomConfig) -> ResourceHeadroomConfig:
        """Update configurable OS/app/VRAM resource headroom."""
        with self._lock:
            self._thresholds = self._thresholds.model_copy(update={"headroom": headroom})
            return self._thresholds.headroom

    def effective_ram_headroom_gb(self) -> float:
        """Return effective RAM reserve combining min_available_ram_gb and OS/app headroom."""
        return max(
            self._thresholds.min_available_ram_gb,
            self._thresholds.headroom.total_ram_headroom_gb,
        )

    def record_measured_memory(self, model_id: str, measured_gb: float) -> float:
        """Record actual measured memory usage in GB for a model."""
        if measured_gb <= 0.0:
            raise ValueError("measured_gb must be positive.")
        with self._lock:
            rounded = round(measured_gb, 3)
            self._measured_memory_gb[model_id] = rounded
            if model_id in self._loaded_models:
                self._loaded_models[model_id].estimated_memory_gb = rounded
            return rounded

    def begin_model_load(self, model_id: str) -> bool:
        """Acquire an in-flight load slot to prevent unsafe concurrent model loading."""
        with self._lock:
            if model_id in self._loading_models:
                return True
            if len(self._loading_models) >= self._thresholds.max_concurrent_model_loads:
                return False
            self._loading_models.add(model_id)
            return True

    def finish_model_load(
        self,
        model_id: str,
        *,
        measured_memory_gb: float | None = None,
    ) -> None:
        """Release an in-flight model load slot and optionally record measured memory."""
        with self._lock:
            self._loading_models.discard(model_id)
            if measured_memory_gb is not None and measured_memory_gb > 0.0:
                self.record_measured_memory(model_id, measured_memory_gb)

    def register_model_memory_estimate(self, model_id: str, estimate: MemoryEstimate) -> None:
        with self._lock:
            self._model_estimates[model_id] = estimate

    def estimate_model_memory_gb(self, model_id: str, context_tokens: int = 8192) -> float:
        """Estimate RAM/VRAM footprint in GB, preferring measured memory when available."""
        if model_id in self._measured_memory_gb:
            return self._measured_memory_gb[model_id]
        estimate = self._model_estimates.get(model_id, _FALLBACK_MEMORY_ESTIMATE)
        return estimate.estimate_total_ram_gb(context_tokens)

    def get_hardware_snapshot(self) -> HardwareSnapshot:
        """Return a fresh hardware snapshot."""
        return self._probe.snapshot(self._thresholds)

    def compute_effective_concurrency(self, snapshot: HardwareSnapshot) -> int:
        """Adapt allowed concurrency based on current memory pressure."""
        configured = self._thresholds.max_concurrent_requests
        if snapshot.memory_pressure == MemoryPressureLevel.CRITICAL:
            return 0
        if snapshot.memory_pressure == MemoryPressureLevel.HIGH:
            return 1
        if snapshot.memory_pressure == MemoryPressureLevel.ELEVATED:
            return max(1, configured // 2)
        return configured

    def _select_execution_backend(
        self,
        snapshot: HardwareSnapshot,
        estimated_gb: float,
        require_gpu: bool,
    ) -> tuple[ExecutionBackend | None, bool, str | None]:
        """Select GPU, HYBRID, or CPU backend and report CPU fallback accurately."""
        accel = snapshot.accelerator
        if self._thresholds.prefer_gpu_when_available and accel.available:
            if accel.available_vram_gb >= estimated_gb:
                return ExecutionBackend.GPU, False, None
            if accel.supports_offload and accel.available_vram_gb >= estimated_gb * 0.4:
                return ExecutionBackend.HYBRID, False, None
            if require_gpu:
                return (
                    None,
                    False,
                    (
                        f"Insufficient GPU VRAM ({accel.available_vram_gb:.2f} GB available, "
                        f"{estimated_gb:.2f} GB required) and require_gpu=True."
                    ),
                )
            if self._thresholds.allow_cpu_fallback:
                return (
                    ExecutionBackend.CPU,
                    True,
                    f"GPU VRAM ({accel.available_vram_gb:.2f} GB) below model estimate "
                    f"({estimated_gb:.2f} GB); falling back to CPU.",
                )
            return None, False, "GPU VRAM insufficient and CPU fallback disabled."

        # No usable GPU detected
        if require_gpu:
            return None, False, "No GPU/accelerator available and require_gpu=True."
        if self._thresholds.allow_cpu_fallback:
            return (
                ExecutionBackend.CPU,
                True,
                f"No dedicated GPU available ({accel.name}); executing on CPU.",
            )
        return None, False, "No GPU available and CPU fallback disabled."

    def _projected_memory_ok(
        self,
        snapshot: HardwareSnapshot,
        additional_gb: float,
    ) -> bool:
        """Check whether loading additional_gb respects configured memory limits and headroom."""
        projected_avail = snapshot.available_ram_gb - additional_gb
        projected_used_ratio = (snapshot.used_ram_gb + additional_gb) / snapshot.total_ram_gb
        required_headroom = self.effective_ram_headroom_gb()
        return (
            projected_avail >= required_headroom
            and projected_used_ratio <= self._thresholds.max_memory_utilization_ratio
        )

    def _enqueue(self, request: ScheduledInferenceRequest) -> int:
        """Insert request into priority queue (highest priority first, FIFO within tier)."""
        self._queue.append(request)
        self._queue.sort(key=lambda r: (PRIORITY_RANK[r.priority], r.enqueued_at))
        self._total_queued += 1
        for idx, item in enumerate(self._queue, start=1):
            if item.request_id == request.request_id:
                return idx
        return len(self._queue)

    def unload_idle_models(
        self,
        target_free_gb: float | None = None,
        reason: str = "resource_reclaim",
    ) -> UnloadResult:
        """Safely unload idle (LRU) models without interrupting active requests."""
        with self._lock:
            unloaded: list[str] = []
            skipped: list[str] = []
            freed_gb = 0.0

            ordered = sorted(
                self._loaded_models.values(),
                key=lambda rec: rec.last_used_at,
            )
            for record in ordered:
                if not record.is_idle:
                    skipped.append(record.model_id)
                    continue
                if self._unload_callback is not None:
                    self._unload_callback(record.model_id)
                del self._loaded_models[record.model_id]
                unloaded.append(record.model_id)
                freed_gb = round(freed_gb + record.estimated_memory_gb, 3)
                if target_free_gb is not None and freed_gb >= target_free_gb:
                    break

            return UnloadResult(
                unloaded_models=unloaded,
                skipped_active_models=skipped,
                freed_estimated_gb=freed_gb,
                reason=reason,
            )

    def unload_model(self, model_id: str, force: bool = False) -> UnloadResult:
        """Unload a specific model if idle (or if force=True)."""
        with self._lock:
            record = self._loaded_models.get(model_id)
            if record is None:
                return UnloadResult(reason=f"Model '{model_id}' is not loaded.")
            if not record.is_idle and not force:
                return UnloadResult(
                    skipped_active_models=[model_id],
                    reason=f"Model '{model_id}' has active requests; safe unload skipped.",
                )
            if self._unload_callback is not None:
                self._unload_callback(model_id)
            del self._loaded_models[model_id]
            return UnloadResult(
                unloaded_models=[model_id],
                freed_estimated_gb=record.estimated_memory_gb,
                reason="forced_unload" if force else "safe_unload",
            )

    def schedule_request(self, request: ScheduledInferenceRequest) -> ScheduleDecision:
        """Evaluate hardware resources and either dispatch, queue, or reject a request."""
        with self._lock:
            snapshot = self.get_hardware_snapshot()
            estimated_gb = (
                request.estimated_memory_gb
                if request.estimated_memory_gb is not None
                else self.estimate_model_memory_gb(request.model_id, request.context_tokens)
            )
            effective_concurrency = self.compute_effective_concurrency(snapshot)

            backend, cpu_fallback_used, fallback_reason = self._select_execution_backend(
                snapshot, estimated_gb, request.require_gpu
            )
            if backend is None:
                return ScheduleDecision(
                    request_id=request.request_id,
                    model_id=request.model_id,
                    status=ScheduleDecisionStatus.REJECTED,
                    estimated_memory_gb=estimated_gb,
                    effective_max_concurrency=effective_concurrency,
                    memory_pressure=snapshot.memory_pressure,
                    reason=fallback_reason or "No compatible execution backend.",
                )

            # Under CRITICAL memory pressure, attempt safe idle unload first, then queue.
            unloaded_models: list[str] = []
            if snapshot.memory_pressure == MemoryPressureLevel.CRITICAL:
                unload_res = self.unload_idle_models(reason="critical_memory_pressure")
                unloaded_models.extend(unload_res.unloaded_models)
                return self._queue_or_reject(
                    request=request,
                    estimated_gb=estimated_gb,
                    effective_concurrency=effective_concurrency,
                    pressure=snapshot.memory_pressure,
                    unloaded_models=unloaded_models,
                    reason="Critical memory pressure detected; request queued safely.",
                )

            # Concurrency gate
            if len(self._active_requests) >= effective_concurrency:
                return self._queue_or_reject(
                    request=request,
                    estimated_gb=estimated_gb,
                    effective_concurrency=effective_concurrency,
                    pressure=snapshot.memory_pressure,
                    unloaded_models=unloaded_models,
                    reason=(
                        f"Active concurrency ({len(self._active_requests)}) reached "
                        f"effective limit ({effective_concurrency}); request queued."
                    ),
                )

            already_loaded = request.model_id in self._loaded_models
            if not already_loaded:
                # Prevent unsafe concurrent model loading
                if (
                    request.model_id not in self._loading_models
                    and len(self._loading_models) >= self._thresholds.max_concurrent_model_loads
                ):
                    return self._queue_or_reject(
                        request=request,
                        estimated_gb=estimated_gb,
                        effective_concurrency=effective_concurrency,
                        pressure=snapshot.memory_pressure,
                        unloaded_models=unloaded_models,
                        reason=(
                            "Unsafe concurrent model loading prevented "
                            f"(loading={sorted(self._loading_models)}, "
                            f"limit={self._thresholds.max_concurrent_model_loads}); "
                            "request queued."
                        ),
                    )

                # Check loaded-model cap: safely unload idle models if needed
                if len(self._loaded_models) >= self._thresholds.max_loaded_models:
                    unload_res = self.unload_idle_models(
                        target_free_gb=estimated_gb,
                        reason="model_slot_reclaim",
                    )
                    unloaded_models.extend(unload_res.unloaded_models)
                    if len(self._loaded_models) >= self._thresholds.max_loaded_models:
                        return self._queue_or_reject(
                            request=request,
                            estimated_gb=estimated_gb,
                            effective_concurrency=effective_concurrency,
                            pressure=snapshot.memory_pressure,
                            unloaded_models=unloaded_models,
                            reason=(
                                "Loaded model limit reached and active models cannot be "
                                "safely unloaded; request queued."
                            ),
                        )

                # Check memory headroom (accounting for any freed idle models)
                freed_estimate = sum(self.estimate_model_memory_gb(mid) for mid in unloaded_models)
                effective_snapshot = snapshot.model_copy(
                    update={
                        "available_ram_gb": min(
                            snapshot.total_ram_gb,
                            round(snapshot.available_ram_gb + freed_estimate, 3),
                        ),
                        "used_ram_gb": max(
                            0.0,
                            round(snapshot.used_ram_gb - freed_estimate, 3),
                        ),
                    }
                )
                if not self._projected_memory_ok(effective_snapshot, estimated_gb):
                    return self._queue_or_reject(
                        request=request,
                        estimated_gb=estimated_gb,
                        effective_concurrency=effective_concurrency,
                        pressure=snapshot.memory_pressure,
                        unloaded_models=unloaded_models,
                        reason=(
                            f"Loading '{request.model_id}' (~{estimated_gb:.2f} GB) would "
                            f"exceed configured memory thresholds; request queued."
                        ),
                    )

                self._loaded_models[request.model_id] = LoadedModelRecord(
                    model_id=request.model_id,
                    estimated_memory_gb=estimated_gb,
                    execution_backend=backend,
                )

            # Dispatch onto loaded model
            device_name = (
                snapshot.accelerator.name
                if backend in (ExecutionBackend.GPU, ExecutionBackend.HYBRID)
                else "CPU"
            )
            session_reused = already_loaded or (
                request.session_id is not None and request.session_id in self._active_sessions
            )
            model_rec = self._loaded_models[request.model_id]
            model_rec.active_request_ids.append(request.request_id)
            model_rec.last_used_at = datetime.now(UTC)
            self._active_requests[request.request_id] = (
                request.model_id,
                backend,
                device_name,
                request.session_id,
            )
            if request.session_id is not None:
                self._active_sessions.setdefault(request.session_id, set()).add(request.request_id)
            self._total_dispatched += 1

            if backend == ExecutionBackend.GPU:
                self._gpu_executions += 1
            elif backend == ExecutionBackend.HYBRID:
                self._hybrid_executions += 1
            else:
                self._cpu_executions += 1
            if cpu_fallback_used:
                self._cpu_fallback_count += 1

            return ScheduleDecision(
                request_id=request.request_id,
                model_id=request.model_id,
                status=ScheduleDecisionStatus.DISPATCHED,
                execution_backend=backend,
                device_name=device_name,
                session_reused=session_reused,
                cpu_fallback_used=cpu_fallback_used,
                cpu_fallback_reason=fallback_reason,
                estimated_memory_gb=estimated_gb,
                effective_max_concurrency=effective_concurrency,
                memory_pressure=snapshot.memory_pressure,
                unloaded_models=unloaded_models,
                reason="Dispatched within hardware limits.",
            )

    def _queue_or_reject(
        self,
        *,
        request: ScheduledInferenceRequest,
        estimated_gb: float,
        effective_concurrency: int,
        pressure: MemoryPressureLevel,
        unloaded_models: list[str],
        reason: str,
    ) -> ScheduleDecision:
        if len(self._queue) >= self._thresholds.max_queue_size:
            return ScheduleDecision(
                request_id=request.request_id,
                model_id=request.model_id,
                status=ScheduleDecisionStatus.REJECTED,
                estimated_memory_gb=estimated_gb,
                effective_max_concurrency=effective_concurrency,
                memory_pressure=pressure,
                unloaded_models=unloaded_models,
                reason=f"Queue capacity ({self._thresholds.max_queue_size}) reached.",
            )
        pos = self._enqueue(request)
        return ScheduleDecision(
            request_id=request.request_id,
            model_id=request.model_id,
            status=ScheduleDecisionStatus.QUEUED,
            queue_position=pos,
            estimated_memory_gb=estimated_gb,
            effective_max_concurrency=effective_concurrency,
            memory_pressure=pressure,
            unloaded_models=unloaded_models,
            reason=reason,
        )

    def complete_request(
        self,
        request_id: str,
        *,
        success: bool = True,
        latency_ms: float = 0.0,
        load_time_ms: float = 0.0,
        tokens_generated: int = 0,
        error: str | None = None,
    ) -> InferenceTelemetryRecord | None:
        """Mark an active request complete, record telemetry, and release its slot."""
        with self._lock:
            entry = self._active_requests.pop(request_id, None)
            if entry is None:
                return None
            model_id, backend, device_name, session_id = entry
            if session_id is not None and session_id in self._active_sessions:
                self._active_sessions[session_id].discard(request_id)
                if not self._active_sessions[session_id]:
                    self._active_sessions.pop(session_id, None)
            model_rec = self._loaded_models.get(model_id)
            if model_rec is not None:
                if request_id in model_rec.active_request_ids:
                    model_rec.active_request_ids.remove(request_id)
                model_rec.last_used_at = datetime.now(UTC)
                if load_time_ms > 0.0:
                    model_rec.load_time_ms = load_time_ms

            tps = (
                round(tokens_generated / (latency_ms / 1000.0), 2)
                if latency_ms > 0.0 and tokens_generated > 0
                else 0.0
            )
            record = InferenceTelemetryRecord(
                request_id=request_id,
                model_id=model_id,
                execution_backend=backend,
                device_name=device_name,
                success=success,
                latency_ms=latency_ms,
                load_time_ms=load_time_ms,
                tokens_generated=tokens_generated,
                tokens_per_second=tps,
                error=error,
            )
            self._telemetry_history.append(record)
            if success:
                self._total_completed += 1
            else:
                self._total_failed += 1
            return record

    def drain_queue(self) -> list[ScheduleDecision]:
        """Attempt to dispatch queued requests in priority order."""
        with self._lock:
            dispatched: list[ScheduleDecision] = []
            remaining: list[ScheduledInferenceRequest] = []
            pending = list(self._queue)
            self._queue.clear()

            for req in pending:
                decision = self.schedule_request(req)
                if decision.status == ScheduleDecisionStatus.DISPATCHED:
                    dispatched.append(decision)
                elif decision.status == ScheduleDecisionStatus.QUEUED:
                    # schedule_request already re-enqueued it; keep track
                    continue
                else:
                    remaining.append(req)

            for req in remaining:
                self._enqueue(req)
            return dispatched

    def list_queue(self) -> list[ScheduledInferenceRequest]:
        with self._lock:
            return list(self._queue)

    def list_loaded_models(self) -> list[LoadedModelRecord]:
        with self._lock:
            return list(self._loaded_models.values())

    def get_performance_telemetry(self) -> SchedulerPerformanceTelemetry:
        """Return aggregated hardware and inference performance telemetry."""
        with self._lock:
            snapshot = self.get_hardware_snapshot()
            effective_concurrency = self.compute_effective_concurrency(snapshot)

            load_times = [r.load_time_ms for r in self._telemetry_history if r.load_time_ms > 0.0]
            latencies = [r.latency_ms for r in self._telemetry_history if r.latency_ms > 0.0]
            tps_vals = [
                r.tokens_per_second for r in self._telemetry_history if r.tokens_per_second > 0.0
            ]

            return SchedulerPerformanceTelemetry(
                hardware=snapshot,
                effective_max_concurrency=effective_concurrency,
                active_sessions=max(len(self._active_sessions), len(self._loaded_models)),
                loaded_models=list(self._loaded_models.keys()),
                loading_models=sorted(self._loading_models),
                reserved_ram_headroom_gb=self.effective_ram_headroom_gb(),
                measured_memory_models=dict(self._measured_memory_gb),
                active_requests=len(self._active_requests),
                queue_depth=len(self._queue),
                max_queue_size=self._thresholds.max_queue_size,
                total_dispatched=self._total_dispatched,
                total_queued=self._total_queued,
                total_completed=self._total_completed,
                total_failed=self._total_failed,
                gpu_executions=self._gpu_executions,
                hybrid_executions=self._hybrid_executions,
                cpu_executions=self._cpu_executions,
                cpu_fallback_count=self._cpu_fallback_count,
                avg_load_time_ms=round(sum(load_times) / len(load_times), 2) if load_times else 0.0,
                avg_inference_latency_ms=(
                    round(sum(latencies) / len(latencies), 2) if latencies else 0.0
                ),
                avg_tokens_per_second=round(sum(tps_vals) / len(tps_vals), 2) if tps_vals else 0.0,
            )

    def gateway_telemetry_snapshot(self) -> dict[str, Any]:
        """Return a JSON-serializable telemetry dict for ModelGateway consumption."""
        return self.get_performance_telemetry().model_dump(mode="json")


_DEFAULT_SCHEDULER: HardwareAwareResourceScheduler | None = None
_DEFAULT_LOCK = threading.Lock()


def get_default_hardware_scheduler() -> HardwareAwareResourceScheduler:
    """Return process-wide default HardwareAwareResourceScheduler singleton."""
    global _DEFAULT_SCHEDULER
    with _DEFAULT_LOCK:
        if _DEFAULT_SCHEDULER is None:
            _DEFAULT_SCHEDULER = HardwareAwareResourceScheduler()
        return _DEFAULT_SCHEDULER


def reset_default_hardware_scheduler() -> None:
    """Reset the process-wide scheduler singleton (primarily for testing)."""
    global _DEFAULT_SCHEDULER
    with _DEFAULT_LOCK:
        _DEFAULT_SCHEDULER = None
