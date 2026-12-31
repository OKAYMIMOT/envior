"""Phase 5 PR W: 4-tier Model Gateway & Intelligent Routing with budgets, caching, and redaction."""

from __future__ import annotations

import hashlib
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

RoutingTier = Literal[
    "indexed_retrieval",
    "deterministic_analysis",
    "local_intelligence",
    "advanced_reasoning",
]

ALLOWED_PLANNING_MODEL = "gemini-neon-low"
ALLOWED_TASK_MODEL = "gemini-hydrogen-low"
ALLOWED_REMOTE_MODELS: frozenset[str] = frozenset({ALLOWED_PLANNING_MODEL, ALLOWED_TASK_MODEL})


def select_allowed_model(task_type: str, *, tier: RoutingTier) -> str:
    """Enforce strict Envior model policy: Neon Low (planning), Hydrogen Low (tasks), or local."""
    if tier in {"indexed_retrieval", "deterministic_analysis"}:
        return "none"
    if tier == "local_intelligence":
        return "local-ollama"
    t = task_type.lower().strip()
    if t in {"plan", "planning", "architecture", "design"}:
        return ALLOWED_PLANNING_MODEL
    return ALLOWED_TASK_MODEL


def validate_remote_model(model_name: str) -> str:
    """Reject any remote model outside the approved Neon Low / Hydrogen Low allowlist."""
    if model_name not in ALLOWED_REMOTE_MODELS:
        raise ValueError(
            f"Model '{model_name}' is not allowed. Permitted remote models: "
            f"{sorted(ALLOWED_REMOTE_MODELS)} (plus local Ollama models)."
        )
    return model_name


_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"),
    re.compile(r"\bghp_[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._-]{10,}"),
    re.compile(r"(?i)(?:password|secret|api_key|token)\s*[:=]\s*\S+"),
)


def redact_secrets(text: str) -> tuple[str, bool]:
    """Redact credentials/secrets before prompts or logs leave the boundary."""
    redacted = text
    changed = False
    for pat in _SECRET_PATTERNS:
        new_text = pat.sub("[REDACTED]", redacted)
        if new_text != redacted:
            changed = True
            redacted = new_text
    return redacted, changed


@dataclass
class RoutingBudget:
    max_calls: int = 25
    max_cost_usd: float = 1.0
    max_concurrency: int = 4
    calls_used: int = 0
    cost_used_usd: float = 0.0


@dataclass
class LocalBenchmarkResult:
    model_name: str
    hardware: str
    avg_latency_ms: float
    passed: bool
    samples: int
    recommended: bool = False


@dataclass
class TieredModelRouter:
    """4-tier router: indexed -> deterministic -> local -> advanced reasoning."""

    local_provider: Callable[[str], str] | None = None
    advanced_provider: Callable[[str], str] | None = None
    budget: RoutingBudget = field(default_factory=RoutingBudget)
    local_benchmark: LocalBenchmarkResult | None = None
    _cache: dict[str, dict[str, Any]] = field(default_factory=dict)
    _history: list[dict[str, Any]] = field(default_factory=list)
    _sem: threading.Semaphore = field(init=False)

    def __post_init__(self) -> None:
        self._sem = threading.Semaphore(max(1, self.budget.max_concurrency))

    def select_tier(self, task_type: str) -> RoutingTier:
        t = task_type.lower().strip()
        if t in {"search", "lookup", "memory_query", "catalog_index"}:
            return "indexed_retrieval"
        if t in {"ast_parse", "compatibility", "schema_validate", "run_tests"}:
            return "deterministic_analysis"
        if t in {"classify", "summarize", "rank"} and (
            self.local_provider is not None
            and (self.local_benchmark is None or self.local_benchmark.recommended)
        ):
            return "local_intelligence"
        return "advanced_reasoning"

    def route(
        self,
        *,
        task_type: str,
        prompt: str,
        deterministic_fn: Callable[[], Any] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> dict[str, Any]:
        """Execute a task at the lowest sufficient tier with caching, budgets, and redaction."""
        if cancel_event is not None and cancel_event.is_set():
            return {"status": "cancelled", "tier": "none", "output": None}

        tier = self.select_tier(task_type)
        clean_prompt, was_redacted = redact_secrets(prompt)
        t0 = time.perf_counter()

        # Tiers 1 & 2: Zero-inference deterministic / indexed paths
        if tier in {"indexed_retrieval", "deterministic_analysis"}:
            output = deterministic_fn() if deterministic_fn is not None else clean_prompt
            record = {
                "status": "ok",
                "tier": tier,
                "provider": "deterministic",
                "output": output,
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                "cost_usd": 0.0,
                "cached": False,
                "redacted": was_redacted,
            }
            self._history.append(record)
            return record

        cache_key = hashlib.sha256(f"{tier}:{task_type}:{clean_prompt}".encode()).hexdigest()
        if cache_key in self._cache:
            cached = dict(self._cache[cache_key])
            cached["cached"] = True
            return cached

        if self.budget.calls_used >= self.budget.max_calls:
            return {"status": "budget_exceeded", "tier": tier, "output": None, "cost_usd": 0.0}
        if self.budget.cost_used_usd >= self.budget.max_cost_usd:
            return {"status": "budget_exceeded", "tier": tier, "output": None, "cost_usd": 0.0}

        provider_fn = (
            self.local_provider if tier == "local_intelligence" else self.advanced_provider
        )
        est_cost = 0.0 if tier == "local_intelligence" else 0.01
        if provider_fn is None:
            return {
                "status": "provider_unavailable",
                "tier": tier,
                "provider": "none",
                "output": None,
                "cost_usd": 0.0,
                "redacted": was_redacted,
            }

        with self._sem:
            try:
                raw_out = provider_fn(clean_prompt)
            except Exception as exc:
                return {
                    "status": "provider_error",
                    "tier": tier,
                    "error": str(exc),
                    "output": None,
                    "cost_usd": 0.0,
                    "redacted": was_redacted,
                }

        self.budget.calls_used += 1
        self.budget.cost_used_usd = round(self.budget.cost_used_usd + est_cost, 6)
        selected_model = select_allowed_model(task_type, tier=tier)
        record = {
            "status": "ok",
            "tier": tier,
            "provider": "local" if tier == "local_intelligence" else "advanced",
            "model": selected_model,
            "output": raw_out,
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "cost_usd": est_cost,
            "cached": False,
            "redacted": was_redacted,
        }
        self._cache[cache_key] = record
        self._history.append(record)
        return record


def benchmark_local_model(
    model_name: str,
    provider: Callable[[str], str],
    *,
    hardware: str = "local-cpu",
    max_avg_latency_ms: float = 2000.0,
    samples: int = 3,
) -> LocalBenchmarkResult:
    """Measure local model latency on actual hardware to decide recommendation."""
    timings: list[float] = []
    passed = True
    for i in range(max(1, samples)):
        t0 = time.perf_counter()
        try:
            out = provider(f"benchmark sample {i}")
            if not out:
                passed = False
        except Exception:
            passed = False
        timings.append((time.perf_counter() - t0) * 1000.0)
    avg_ms = round(sum(timings) / len(timings), 2)
    return LocalBenchmarkResult(
        model_name=model_name,
        hardware=hardware,
        avg_latency_ms=avg_ms,
        passed=passed,
        samples=len(timings),
        recommended=passed and avg_ms <= max_avg_latency_ms,
    )
