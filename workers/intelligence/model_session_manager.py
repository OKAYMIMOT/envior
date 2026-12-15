"""PR IA-08 — Model Session Manager.

Allows multiple logical agents to share a small number of loaded local Qwen
models with:
- Model session registry & load/unload lifecycle (duplicate-load prevention)
- Default single-active-model policy (multi-model only when benchmark-verified)
- Multi-agent session reuse
- Priority request queue & concurrency limits
- Idle eviction & memory-pressure handling
- Request timeouts & cancellation
- Session recovery & model health monitoring
"""

from __future__ import annotations

import heapq
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from packages.common_models.model_session_manager import (
    PRIORITY_RANK,
    MemoryPressureLevel,
    MemoryPressureSnapshot,
    ModelSession,
    QueuedRequestState,
    RequestPriority,
    SessionHealthReport,
    SessionManagerMetrics,
    SessionManagerPolicy,
    SessionRequest,
    SessionState,
)


class SessionManagerError(RuntimeError):
    """Base error raised by ModelSessionManager."""


class SessionCapacityError(SessionManagerError):
    """Raised when no model slot or queue capacity is available."""


class MemoryPressureError(SessionManagerError):
    """Raised when memory pressure prevents loading a new model."""


class SessionNotFoundError(SessionManagerError):
    """Raised when a requested session or request ID does not exist."""


LoaderHook = Callable[[str, str], bool]
UnloaderHook = Callable[[str, str], None]
HealthProbeHook = Callable[[ModelSession], bool]
WarmupHook = Callable[[ModelSession], bool]


class ModelSessionManager:
    """Thread-safe manager for shared local Qwen model sessions."""

    def __init__(
        self,
        policy: SessionManagerPolicy | None = None,
        *,
        loader_hook: LoaderHook | None = None,
        unloader_hook: UnloaderHook | None = None,
        health_probe: HealthProbeHook | None = None,
        warmup_hook: WarmupHook | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._policy = policy or SessionManagerPolicy()
        self._loader_hook = loader_hook
        self._unloader_hook = unloader_hook
        self._health_probe = health_probe
        self._warmup_hook = warmup_hook
        self._clock = clock or (lambda: datetime.now(UTC))
        self._lock = threading.RLock()

        self._sessions: dict[str, ModelSession] = {}
        self._model_to_session_id: dict[str, str] = {}
        self._requests: dict[str, SessionRequest] = {}
        # Heap items: (priority_rank, sequence_no, request_id)
        self._queue: list[tuple[int, int, str]] = []
        self._seq: int = 0

        self._memory_pressure = MemoryPressureLevel.NORMAL
        self._last_memory_snapshot: MemoryPressureSnapshot | None = None
        self._duplicate_loads_prevented: int = 0

    @property
    def policy(self) -> SessionManagerPolicy:
        """Return active session manager policy."""
        return self._policy

    def update_policy(self, policy: SessionManagerPolicy) -> SessionManagerPolicy:
        """Replace active session manager policy."""
        with self._lock:
            self._policy = policy
            return self._policy

    # ------------------------------------------------------------------
    # Model Session Registry & Load/Unload Lifecycle
    # ------------------------------------------------------------------

    def list_sessions(self, *, active_only: bool = False) -> list[ModelSession]:
        """List registered model sessions."""
        with self._lock:
            sessions = list(self._sessions.values())
            if active_only:
                sessions = [
                    s
                    for s in sessions
                    if s.state
                    in (
                        SessionState.LOADING,
                        SessionState.READY,
                        SessionState.BUSY,
                        SessionState.DEGRADED,
                        SessionState.RECOVERING,
                    )
                ]
            return [s.model_copy(deep=True) for s in sessions]

    def get_session(self, session_id: str) -> ModelSession:
        """Return a session by ID or raise SessionNotFoundError."""
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                raise SessionNotFoundError(f"Session not found: {session_id}")
            return session.model_copy(deep=True)

    def get_active_session_for_model(self, model_id: str) -> ModelSession | None:
        """Return the active loaded session for ``model_id``, if any."""
        with self._lock:
            sid = self._model_to_session_id.get(model_id)
            if sid is None:
                return None
            session = self._sessions.get(sid)
            if session is None or session.state in (
                SessionState.UNLOADED,
                SessionState.FAILED,
            ):
                return None
            return session.model_copy(deep=True)

    def _active_loaded_sessions(self) -> list[ModelSession]:
        return [
            s
            for s in self._sessions.values()
            if s.state
            in (
                SessionState.LOADING,
                SessionState.READY,
                SessionState.BUSY,
                SessionState.DEGRADED,
                SessionState.RECOVERING,
            )
        ]

    def load_model(
        self,
        model_id: str,
        *,
        runtime: str = "ollama",
        backend: str | None = None,
        device: str = "cpu",
        estimated_memory_mb: int = 4096,
        warm_up: bool = False,
        metadata: dict[str, Any] | None = None,
    ) -> ModelSession:
        """Load a model session or reuse the already-loaded session for ``model_id``.

        Prevents duplicate model loading, enforces configured memory headroom,
        and enforces the effective ``max_loaded_models`` cap (1 by default
        unless benchmark-verified).
        """
        with self._lock:
            existing_sid = self._model_to_session_id.get(model_id)
            if existing_sid is not None:
                existing = self._sessions.get(existing_sid)
                if existing is not None and existing.state in (
                    SessionState.READY,
                    SessionState.BUSY,
                    SessionState.LOADING,
                ):
                    self._duplicate_loads_prevented += 1
                    existing.reuse_count += 1
                    existing.last_used_at = self._clock()
                    if warm_up and not existing.warmed_up:
                        return self.warm_up_session(existing.session_id)
                    return existing.model_copy(deep=True)

            if self._memory_pressure in (
                MemoryPressureLevel.HIGH,
                MemoryPressureLevel.CRITICAL,
            ):
                raise MemoryPressureError(
                    f"Cannot load model '{model_id}' under {self._memory_pressure.value} memory pressure"
                )

            max_models = self._policy.effective_max_loaded_models()
            active = self._active_loaded_sessions()
            if len(active) >= max_models:
                # Try evicting an idle session (LRU) to make room.
                evicted = self._evict_lru_idle_session_locked()
                if not evicted:
                    raise SessionCapacityError(
                        f"Loaded model limit reached ({max_models}); all active sessions are busy"
                    )

            # Enforce configurable OS/application memory headroom.
            budget_mb = self._policy.available_model_memory_mb()
            while True:
                used_mb = sum(
                    s.estimated_memory_mb for s in self._active_loaded_sessions()
                )
                if used_mb + estimated_memory_mb <= budget_mb:
                    break
                evicted = self._evict_lru_idle_session_locked()
                if not evicted:
                    raise MemoryPressureError(
                        f"Model '{model_id}' ({estimated_memory_mb} MB) exceeds "
                        f"available memory headroom ({budget_mb - used_mb} MB free of {budget_mb} MB)"
                    )

            now = self._clock()
            session_id = f"sess-{uuid.uuid4().hex[:12]}"
            resolved_backend = backend or runtime
            session = ModelSession(
                session_id=session_id,
                model_id=model_id,
                runtime=runtime,
                backend=resolved_backend,
                device=device,
                state=SessionState.LOADING,
                max_concurrency=self._policy.max_concurrent_requests_per_session,
                estimated_memory_mb=estimated_memory_mb,
                load_count=1,
                reuse_count=0,
                healthy=True,
                created_at=now,
                last_used_at=now,
                last_health_check_at=now,
                metadata=dict(metadata or {}),
            )

            if self._loader_hook is not None:
                try:
                    ok = self._loader_hook(model_id, runtime)
                except Exception as exc:  # noqa: BLE001
                    session.state = SessionState.FAILED
                    session.healthy = False
                    session.failure_count += 1
                    session.last_error = str(exc)
                    self._sessions[session_id] = session
                    raise SessionManagerError(
                        f"Failed to load model '{model_id}': {exc}"
                    ) from exc
                if not ok:
                    session.state = SessionState.FAILED
                    session.healthy = False
                    session.failure_count += 1
                    session.last_error = "Loader hook returned False"
                    self._sessions[session_id] = session
                    raise SessionManagerError(
                        f"Failed to load model '{model_id}': loader returned False"
                    )

            session.state = SessionState.READY
            self._sessions[session_id] = session
            self._model_to_session_id[model_id] = session_id
            if warm_up:
                return self.warm_up_session(session_id)
            return session.model_copy(deep=True)

    def warm_up_session(self, session_id: str) -> ModelSession:
        """Run optional warm-up on a loaded session to reduce first-token latency."""
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                raise SessionNotFoundError(f"Session not found: {session_id}")
            if session.state not in (SessionState.READY, SessionState.BUSY):
                raise SessionManagerError(
                    f"Cannot warm up session '{session_id}' in state '{session.state.value}'"
                )
            ok = True
            if self._warmup_hook is not None:
                try:
                    ok = bool(self._warmup_hook(session))
                except Exception as exc:  # noqa: BLE001
                    session.last_error = str(exc)
                    raise SessionManagerError(
                        f"Warm-up failed for session '{session_id}': {exc}"
                    ) from exc
            if not ok:
                session.last_error = "Warm-up hook returned False"
                raise SessionManagerError(
                    f"Warm-up failed for session '{session_id}': hook returned False"
                )
            now = self._clock()
            session.warmed_up = True
            session.last_warmed_up_at = now
            session.last_used_at = now
            return session.model_copy(deep=True)

    def unload_model(self, session_id: str, *, force: bool = False) -> ModelSession:
        """Unload a loaded model session."""
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                raise SessionNotFoundError(f"Session not found: {session_id}")
            if session.active_request_ids and not force:
                raise SessionCapacityError(
                    f"Session '{session_id}' has {len(session.active_request_ids)} active requests"
                )
            session.state = SessionState.EVICTING
            if force and session.active_request_ids:
                now = self._clock()
                for req_id in list(session.active_request_ids):
                    req = self._requests.get(req_id)
                    if req is not None and req.state == QueuedRequestState.RUNNING:
                        req.state = QueuedRequestState.CANCELLED
                        req.completed_at = now
                        req.error = "Session force-unloaded"
                session.active_request_ids.clear()

            if self._unloader_hook is not None:
                self._unloader_hook(session.model_id, session.runtime)

            session.state = SessionState.UNLOADED
            session.active_agents.clear()
            if self._model_to_session_id.get(session.model_id) == session_id:
                self._model_to_session_id.pop(session.model_id, None)
            return session.model_copy(deep=True)

    def _evict_lru_idle_session_locked(self) -> str | None:
        idle_sessions = [
            s
            for s in self._active_loaded_sessions()
            if not s.active_request_ids and s.state == SessionState.READY
        ]
        if not idle_sessions:
            return None
        idle_sessions.sort(key=lambda s: s.last_used_at)
        victim = idle_sessions[0]
        self.unload_model(victim.session_id)
        return victim.session_id

    # ------------------------------------------------------------------
    # Request Queue, Priority Scheduling, Session Reuse & Concurrency
    # ------------------------------------------------------------------

    def submit_request(
        self,
        agent_id: str,
        model_id: str,
        *,
        priority: RequestPriority = RequestPriority.NORMAL,
        timeout_seconds: float | None = None,
        auto_dispatch: bool = True,
        metadata: dict[str, Any] | None = None,
    ) -> SessionRequest:
        """Submit an agent inference request.

        Queues the request by priority and immediately dispatches it onto a
        reused or newly-loaded session if capacity and memory allow.
        """
        with self._lock:
            queued_count = sum(
                1 for r in self._requests.values() if r.state == QueuedRequestState.QUEUED
            )
            if queued_count >= self._policy.max_queue_size:
                raise SessionCapacityError(
                    f"Request queue full ({self._policy.max_queue_size})"
                )

            now = self._clock()
            req_id = f"req-{uuid.uuid4().hex[:12]}"
            req = SessionRequest(
                request_id=req_id,
                agent_id=agent_id,
                model_id=model_id,
                priority=priority,
                state=QueuedRequestState.QUEUED,
                timeout_seconds=timeout_seconds or self._policy.request_timeout_seconds,
                enqueued_at=now,
                metadata=dict(metadata or {}),
            )
            self._requests[req_id] = req
            self._seq += 1
            heapq.heappush(self._queue, (PRIORITY_RANK[priority], self._seq, req_id))

            if auto_dispatch:
                self.dispatch_pending()

            return self._requests[req_id].model_copy(deep=True)

    def _effective_priority_rank(self, req: SessionRequest, now: datetime) -> int:
        """Compute fairness-adjusted priority rank using wait-time aging."""
        base_rank = PRIORITY_RANK[req.priority]
        waited_seconds = max(0.0, (now - req.enqueued_at).total_seconds())
        aging_boost = int(waited_seconds // self._policy.fairness_aging_seconds)
        return max(0, base_rank - aging_boost)

    def dispatch_pending(self) -> list[SessionRequest]:
        """Dispatch as many queued requests as sessions/concurrency allow.

        Uses priority with wait-time aging so lower-priority requests cannot
        starve indefinitely.
        """
        with self._lock:
            dispatched: list[SessionRequest] = []
            deferred: list[tuple[int, int, str]] = []
            now = self._clock()

            # Re-score queued items with fairness aging before popping.
            rescored: list[tuple[int, int, str]] = []
            while self._queue:
                _rank, seq, req_id = heapq.heappop(self._queue)
                req = self._requests.get(req_id)
                if req is None or req.state != QueuedRequestState.QUEUED:
                    continue
                eff_rank = self._effective_priority_rank(req, now)
                heapq.heappush(rescored, (eff_rank, seq, req_id))

            while rescored:
                rank, seq, req_id = heapq.heappop(rescored)
                req = self._requests.get(req_id)
                if req is None or req.state != QueuedRequestState.QUEUED:
                    continue

                session = self._find_or_load_session_for_request_locked(req)
                if session is None:
                    deferred.append((rank, seq, req_id))
                    continue

                now = self._clock()
                req.state = QueuedRequestState.RUNNING
                req.assigned_session_id = session.session_id
                req.backend = session.backend
                req.device = session.device
                req.started_at = now

                session.active_request_ids.append(req.request_id)
                if req.agent_id not in session.active_agents:
                    session.active_agents.append(req.agent_id)
                session.reuse_count += 1
                session.last_used_at = now
                session.state = (
                    SessionState.BUSY
                    if session.active_concurrency >= session.max_concurrency
                    else SessionState.READY
                )
                dispatched.append(req.model_copy(deep=True))

            for item in deferred:
                heapq.heappush(self._queue, item)

            return dispatched

    def _find_or_load_session_for_request_locked(
        self, req: SessionRequest
    ) -> ModelSession | None:
        existing_sid = self._model_to_session_id.get(req.model_id)
        if existing_sid is not None:
            session = self._sessions.get(existing_sid)
            if session is not None and session.has_capacity:
                return session
            # Session for this model exists but is at concurrency limit or unhealthy;
            # never load a duplicate model instance.
            return None

        # No session loaded for this model_id yet: attempt to load if allowed.
        if self._memory_pressure in (
            MemoryPressureLevel.HIGH,
            MemoryPressureLevel.CRITICAL,
        ):
            return None

        try:
            loaded = self.load_model(req.model_id)
        except SessionManagerError:
            return None
        return self._sessions.get(loaded.session_id)

    def complete_request(
        self,
        request_id: str,
        *,
        error: str | None = None,
    ) -> SessionRequest:
        """Mark a running request as completed (or failed) and dispatch next."""
        with self._lock:
            req = self._requests.get(request_id)
            if req is None:
                raise SessionNotFoundError(f"Request not found: {request_id}")
            if req.state != QueuedRequestState.RUNNING:
                return req.model_copy(deep=True)

            now = self._clock()
            req.completed_at = now
            if error is not None:
                req.state = QueuedRequestState.FAILED
                req.error = error
            else:
                req.state = QueuedRequestState.COMPLETED

            self._release_request_from_session_locked(req, completed_ok=error is None)
            self.dispatch_pending()
            return req.model_copy(deep=True)

    def cancel_request(
        self, request_id: str, *, reason: str = "Cancelled by caller"
    ) -> SessionRequest:
        """Cancel a queued or running request cleanly."""
        with self._lock:
            req = self._requests.get(request_id)
            if req is None:
                raise SessionNotFoundError(f"Request not found: {request_id}")
            if req.state in (
                QueuedRequestState.COMPLETED,
                QueuedRequestState.TIMED_OUT,
                QueuedRequestState.CANCELLED,
                QueuedRequestState.FAILED,
            ):
                return req.model_copy(deep=True)

            was_running = req.state == QueuedRequestState.RUNNING
            req.state = QueuedRequestState.CANCELLED
            req.completed_at = self._clock()
            req.error = reason

            if was_running:
                self._release_request_from_session_locked(req, completed_ok=False)
                self.dispatch_pending()
            return req.model_copy(deep=True)

    def _release_request_from_session_locked(
        self, req: SessionRequest, *, completed_ok: bool
    ) -> None:
        if req.assigned_session_id is None:
            return
        session = self._sessions.get(req.assigned_session_id)
        if session is None:
            return
        if req.request_id in session.active_request_ids:
            session.active_request_ids.remove(req.request_id)
        if completed_ok:
            session.completed_requests += 1
        session.last_used_at = self._clock()
        if session.state == SessionState.BUSY and session.active_concurrency < session.max_concurrency:
            session.state = SessionState.READY

    def get_request(self, request_id: str) -> SessionRequest:
        """Return a request by ID."""
        with self._lock:
            req = self._requests.get(request_id)
            if req is None:
                raise SessionNotFoundError(f"Request not found: {request_id}")
            return req.model_copy(deep=True)

    def list_requests(
        self, *, state: QueuedRequestState | None = None
    ) -> list[SessionRequest]:
        """List tracked requests, optionally filtered by state."""
        with self._lock:
            reqs = list(self._requests.values())
            if state is not None:
                reqs = [r for r in reqs if r.state == state]
            return [r.model_copy(deep=True) for r in reqs]

    # ------------------------------------------------------------------
    # Timeouts, Idle Eviction & Memory-Pressure Handling
    # ------------------------------------------------------------------

    def enforce_timeouts(self, *, now: datetime | None = None) -> list[str]:
        """Expire queued or running requests that exceeded ``timeout_seconds``."""
        with self._lock:
            current = now or self._clock()
            timed_out: list[str] = []
            for req in self._requests.values():
                if req.state not in (
                    QueuedRequestState.QUEUED,
                    QueuedRequestState.RUNNING,
                ):
                    continue
                ref_time = req.started_at or req.enqueued_at
                if current - ref_time >= timedelta(seconds=req.timeout_seconds):
                    was_running = req.state == QueuedRequestState.RUNNING
                    req.state = QueuedRequestState.TIMED_OUT
                    req.completed_at = current
                    req.error = f"Timed out after {req.timeout_seconds}s"
                    timed_out.append(req.request_id)
                    if was_running:
                        self._release_request_from_session_locked(
                            req, completed_ok=False
                        )
            if timed_out:
                self.dispatch_pending()
            return timed_out

    def evict_idle_sessions(self, *, now: datetime | None = None) -> list[str]:
        """Unload idle sessions whose idle time exceeds ``idle_eviction_seconds``."""
        with self._lock:
            current = now or self._clock()
            threshold = timedelta(seconds=self._policy.idle_eviction_seconds)
            evicted: list[str] = []
            for session in list(self._active_loaded_sessions()):
                if session.active_request_ids:
                    continue
                if session.state != SessionState.READY:
                    continue
                if current - session.last_used_at >= threshold:
                    self.unload_model(session.session_id)
                    evicted.append(session.session_id)
            return evicted

    def update_memory_pressure(
        self, total_ram_gb: float, available_ram_gb: float
    ) -> MemoryPressureSnapshot:
        """Update host memory telemetry and apply safe scheduling behavior."""
        with self._lock:
            clamped_avail = max(0.0, min(available_ram_gb, total_ram_gb))
            used_ratio = 1.0 - (clamped_avail / total_ram_gb)

            if used_ratio >= self._policy.critical_memory_ratio:
                level = MemoryPressureLevel.CRITICAL
            elif used_ratio >= self._policy.high_memory_ratio:
                level = MemoryPressureLevel.HIGH
            elif used_ratio >= self._policy.elevated_memory_ratio:
                level = MemoryPressureLevel.ELEVATED
            else:
                level = MemoryPressureLevel.NORMAL

            self._memory_pressure = level
            evicted_ids: list[str] = []
            cancelled_ids: list[str] = []

            if level in (MemoryPressureLevel.HIGH, MemoryPressureLevel.CRITICAL):
                # Evict all idle sessions to reclaim RAM immediately.
                for session in list(self._active_loaded_sessions()):
                    if not session.active_request_ids and session.state == SessionState.READY:
                        self.unload_model(session.session_id)
                        evicted_ids.append(session.session_id)

            if level == MemoryPressureLevel.CRITICAL:
                # Shed LOW and BACKGROUND queued requests to protect critical work.
                now = self._clock()
                for req in self._requests.values():
                    if req.state == QueuedRequestState.QUEUED and req.priority in (
                        RequestPriority.LOW,
                        RequestPriority.BACKGROUND,
                    ):
                        req.state = QueuedRequestState.CANCELLED
                        req.completed_at = now
                        req.error = "Shed due to critical memory pressure"
                        cancelled_ids.append(req.request_id)

            snapshot = MemoryPressureSnapshot(
                total_ram_gb=total_ram_gb,
                available_ram_gb=clamped_avail,
                used_ratio=round(used_ratio, 4),
                level=level,
                evicted_session_ids=evicted_ids,
                cancelled_request_ids=cancelled_ids,
                recorded_at=self._clock(),
            )
            self._last_memory_snapshot = snapshot
            return snapshot

    # ------------------------------------------------------------------
    # Health Monitoring & Session Recovery
    # ------------------------------------------------------------------

    def record_session_failure(
        self,
        session_id: str,
        error: str,
        *,
        auto_recover: bool = True,
    ) -> ModelSession:
        """Record a session failure and either recover or fail cleanly."""
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                raise SessionNotFoundError(f"Session not found: {session_id}")

            session.failure_count += 1
            session.healthy = False
            session.last_error = error
            session.state = SessionState.DEGRADED

            # Fail any currently running requests on the broken session.
            now = self._clock()
            for req_id in list(session.active_request_ids):
                req = self._requests.get(req_id)
                if req is not None and req.state == QueuedRequestState.RUNNING:
                    req.state = QueuedRequestState.FAILED
                    req.completed_at = now
                    req.error = f"Session failure: {error}"
            session.active_request_ids.clear()

            if auto_recover and session.recovery_attempts < self._policy.max_recovery_attempts:
                return self.recover_session(session_id)

            session.state = SessionState.FAILED
            if self._model_to_session_id.get(session.model_id) == session_id:
                self._model_to_session_id.pop(session.model_id, None)
            return session.model_copy(deep=True)

    def recover_session(self, session_id: str) -> ModelSession:
        """Attempt to recover a degraded or failed model session."""
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                raise SessionNotFoundError(f"Session not found: {session_id}")

            if session.recovery_attempts >= self._policy.max_recovery_attempts:
                session.state = SessionState.FAILED
                session.healthy = False
                if self._model_to_session_id.get(session.model_id) == session_id:
                    self._model_to_session_id.pop(session.model_id, None)
                return session.model_copy(deep=True)

            session.state = SessionState.RECOVERING
            session.recovery_attempts += 1

            recovered = True
            if self._loader_hook is not None:
                try:
                    recovered = bool(self._loader_hook(session.model_id, session.runtime))
                except Exception as exc:  # noqa: BLE001
                    recovered = False
                    session.last_error = str(exc)

            if recovered:
                session.state = SessionState.READY
                session.healthy = True
                session.load_count += 1
                session.last_used_at = self._clock()
                session.last_health_check_at = self._clock()
                self._model_to_session_id[session.model_id] = session.session_id
                self.dispatch_pending()
            else:
                session.state = SessionState.FAILED
                session.healthy = False
                if self._model_to_session_id.get(session.model_id) == session_id:
                    self._model_to_session_id.pop(session.model_id, None)

            return session.model_copy(deep=True)

    def check_session_health(self, session_id: str) -> SessionHealthReport:
        """Run health check on a single session."""
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                raise SessionNotFoundError(f"Session not found: {session_id}")

            now = self._clock()
            if (
                self._health_probe is not None
                and session.state in (SessionState.READY, SessionState.BUSY)
            ):
                try:
                    probe_ok = bool(self._health_probe(session))
                except Exception as exc:  # noqa: BLE001
                    probe_ok = False
                    session.last_error = str(exc)
                session.healthy = probe_ok
                if not probe_ok:
                    session.state = SessionState.DEGRADED
            session.last_health_check_at = now
            return SessionHealthReport(
                session_id=session.session_id,
                model_id=session.model_id,
                state=session.state,
                healthy=session.healthy,
                active_concurrency=session.active_concurrency,
                max_concurrency=session.max_concurrency,
                failure_count=session.failure_count,
                recovery_attempts=session.recovery_attempts,
                last_error=session.last_error,
                checked_at=now,
            )

    def check_all_health(self) -> list[SessionHealthReport]:
        """Run health checks across all active sessions."""
        with self._lock:
            return [
                self.check_session_health(s.session_id)
                for s in self._active_loaded_sessions()
            ]

    def get_per_model_queue_depth(self) -> dict[str, int]:
        """Return count of queued requests grouped by model_id."""
        with self._lock:
            depths: dict[str, int] = {}
            for req in self._requests.values():
                if req.state == QueuedRequestState.QUEUED:
                    depths[req.model_id] = depths.get(req.model_id, 0) + 1
            return depths

    def get_metrics(self) -> SessionManagerMetrics:
        """Return aggregate operational metrics."""
        with self._lock:
            reqs = list(self._requests.values())
            active_sessions = self._active_loaded_sessions()
            return SessionManagerMetrics(
                loaded_sessions=len(active_sessions),
                effective_max_loaded_models=self._policy.effective_max_loaded_models(),
                queued_requests=sum(
                    1 for r in reqs if r.state == QueuedRequestState.QUEUED
                ),
                running_requests=sum(
                    1 for r in reqs if r.state == QueuedRequestState.RUNNING
                ),
                completed_requests=sum(
                    1 for r in reqs if r.state == QueuedRequestState.COMPLETED
                ),
                timed_out_requests=sum(
                    1 for r in reqs if r.state == QueuedRequestState.TIMED_OUT
                ),
                cancelled_requests=sum(
                    1 for r in reqs if r.state == QueuedRequestState.CANCELLED
                ),
                failed_requests=sum(
                    1 for r in reqs if r.state == QueuedRequestState.FAILED
                ),
                total_session_reuses=sum(
                    s.reuse_count for s in self._sessions.values()
                ),
                duplicate_loads_prevented=self._duplicate_loads_prevented,
                warmed_up_sessions=sum(1 for s in active_sessions if s.warmed_up),
                per_model_queue_depth=self.get_per_model_queue_depth(),
                memory_pressure_level=self._memory_pressure,
            )
