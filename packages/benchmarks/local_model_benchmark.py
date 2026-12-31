"""PR IA-07 — Local Model Benchmark Harness.

Provides a repeatable benchmark suite across all 10 required workload categories:
1. Classification
2. Structured extraction
3. Summarization
4. Tool selection
5. Repository analysis
6. Code generation
7. Debugging
8. Architecture reasoning
9. Multi-step planning
10. JSON/schema compliance

Measures quality and speed separately, persists reports to disk, documents
hardware limitations, and selects an evidence-based starting Qwen configuration.
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from packages.common_models.local_model_benchmark import (
    BenchmarkCategory,
    BenchmarkRunReport,
    BenchmarkTask,
    HardwareLimitation,
    ModelBenchmarkConfig,
    ModelBenchmarkSummary,
    ModelRecommendation,
    QualitySummary,
    SpeedSummary,
    TaskBenchmarkResult,
    TaskExecutionMetrics,
)
from packages.common_models.qwen_model_registry import BenchmarkRecord, HardwareProfile
from workers.intelligence.qwen_model_registry import (
    DEFAULT_HARDWARE_PROFILE,
    QwenModelRegistry,
)

SUITE_VERSION = "1.0.0"


DEFAULT_BENCHMARK_TASKS: tuple[BenchmarkTask, ...] = (
    BenchmarkTask(
        task_id="ia07-01-classification",
        category=BenchmarkCategory.CLASSIFICATION,
        title="Incident Severity Classification",
        prompt=(
            "Classify the following production alert into one of [P0, P1, P2, P3] and "
            "explain briefly: 'Primary PostgreSQL control-plane database is unreachable "
            "and all API writes are returning 503.'"
        ),
        expected_keywords=["P0", "database", "503"],
        difficulty="easy",
        max_tokens=128,
    ),
    BenchmarkTask(
        task_id="ia07-02-structured-extraction",
        category=BenchmarkCategory.STRUCTURED_EXTRACTION,
        title="Release Metadata Extraction",
        prompt=(
            "Extract JSON with keys service, version, and owner from: "
            "'Deployment of envior-control-plane v2.4.1 approved by platform-team.'"
        ),
        expected_keywords=["envior-control-plane", "2.4.1", "platform-team"],
        expected_schema_keys=["service", "version", "owner"],
        difficulty="standard",
        max_tokens=192,
    ),
    BenchmarkTask(
        task_id="ia07-03-summarization",
        category=BenchmarkCategory.SUMMARIZATION,
        title="Architecture RFC Summarization",
        prompt=(
            "Summarize in 2 sentences: 'ENVIOR separates its FastAPI control plane from "
            "local Qwen inference workers so multiple agents can share a single loaded "
            "model without exceeding 32GB workstation RAM.'"
        ),
        expected_keywords=["control plane", "Qwen", "RAM"],
        difficulty="easy",
        max_tokens=160,
    ),
    BenchmarkTask(
        task_id="ia07-04-tool-selection",
        category=BenchmarkCategory.TOOL_SELECTION,
        title="Tool Selection for Repo Search",
        prompt=(
            "Select the best tool from [run_pytest, search_repository, deploy_container] "
            "to find where ModelRegistry is defined. Return JSON with keys tool and reason."
        ),
        expected_keywords=["search_repository", "ModelRegistry"],
        expected_schema_keys=["tool", "reason"],
        expected_tool="search_repository",
        difficulty="standard",
        max_tokens=160,
    ),
    BenchmarkTask(
        task_id="ia07-05-repository-analysis",
        category=BenchmarkCategory.REPOSITORY_ANALYSIS,
        title="Module Dependency Analysis",
        prompt=(
            "Given packages/common_models/qwen_model_registry.py and "
            "workers/intelligence/qwen_model_registry.py, explain the dependency direction "
            "and why FastAPI routes should remain thin clients."
        ),
        expected_keywords=["common_models", "thin", "control plane"],
        difficulty="standard",
        max_tokens=256,
    ),
    BenchmarkTask(
        task_id="ia07-06-code-generation",
        category=BenchmarkCategory.CODE_GENERATION,
        title="Python Retry Helper Generation",
        prompt=(
            "Write a Python function `retry_backoff(attempts: int, base_delay: float)` "
            "that returns exponential backoff delays using `def` and `return`."
        ),
        expected_keywords=["def retry_backoff", "return", "base_delay"],
        difficulty="standard",
        max_tokens=256,
    ),
    BenchmarkTask(
        task_id="ia07-07-debugging",
        category=BenchmarkCategory.DEBUGGING,
        title="Async Queue Deadlock Diagnosis",
        prompt=(
            "Identify the bug: a worker acquires a non-reentrant lock, calls a helper "
            "that acquires the same lock, and hangs. State the root cause and fix."
        ),
        expected_keywords=["deadlock", "lock", "reentrant"],
        difficulty="standard",
        max_tokens=256,
    ),
    BenchmarkTask(
        task_id="ia07-08-architecture-reasoning",
        category=BenchmarkCategory.ARCHITECTURE_REASONING,
        title="Single-Model Session Sharing Tradeoffs",
        prompt=(
            "Explain the tradeoffs of keeping one active local Qwen model loaded in RAM "
            "versus dynamically swapping 7B and 14B models per request."
        ),
        expected_keywords=["latency", "memory", "swap"],
        difficulty="hard",
        max_tokens=320,
    ),
    BenchmarkTask(
        task_id="ia07-09-multi-step-planning",
        category=BenchmarkCategory.MULTI_STEP_PLANNING,
        title="PR Implementation Plan",
        prompt=(
            "Produce a 3-step plan to add a new FastAPI endpoint with Pydantic models "
            "and pytest coverage."
        ),
        expected_keywords=["Pydantic", "FastAPI", "pytest"],
        difficulty="standard",
        max_tokens=256,
    ),
    BenchmarkTask(
        task_id="ia07-10-json-schema-compliance",
        category=BenchmarkCategory.JSON_SCHEMA_COMPLIANCE,
        title="Strict JSON Schema Output",
        prompt=(
            "Return ONLY valid JSON matching keys: model_id, status, latency_ms, "
            "and passed (boolean)."
        ),
        expected_keywords=["model_id", "status", "latency_ms", "passed"],
        expected_schema_keys=["model_id", "status", "latency_ms", "passed"],
        difficulty="standard",
        max_tokens=160,
    ),
)


@dataclass(frozen=True)
class ModelInferenceResponse:
    """Raw output and runtime telemetry from a single model invocation."""

    text: str
    latency_ms: float
    time_to_first_token_ms: float
    output_tokens: int
    memory_mb: float
    failed: bool = False
    error_message: str | None = None


InferenceCallable = Callable[[ModelBenchmarkConfig, BenchmarkTask], ModelInferenceResponse]


def _extract_json_payload(text: str) -> dict[str, Any] | None:
    """Attempt to parse a JSON object from raw model output (including fenced blocks)."""
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if len(lines) >= 3:
            stripped = "\n".join(lines[1:-1]).strip()
    try:
        parsed = json.loads(stripped)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        start = stripped.find("{")
        end = stripped.rfind("}")
        if start != -1 and end > start:
            try:
                parsed = json.loads(stripped[start : end + 1])
                return parsed if isinstance(parsed, dict) else None
            except json.JSONDecodeError:
                return None
        return None


def evaluate_task_output(
    task: BenchmarkTask,
    response: ModelInferenceResponse,
) -> TaskExecutionMetrics:
    """Evaluate a single task response, keeping quality and speed metrics separate."""
    if response.failed:
        return TaskExecutionMetrics(
            correctness_score=0.0,
            task_completed=False,
            schema_valid=False if task.expected_schema_keys else None,
            tool_call_accurate=False if task.expected_tool else None,
            latency_ms=max(0.0, response.latency_ms),
            time_to_first_token_ms=max(0.0, response.time_to_first_token_ms),
            tokens_per_second=0.0,
            output_tokens=max(0, response.output_tokens),
            memory_mb=max(0.0, response.memory_mb),
            failed=True,
            error_message=response.error_message or "inference failed",
        )

    text = response.text or ""
    lowered = text.lower()

    # Keyword correctness
    if task.expected_keywords:
        hits = sum(1 for kw in task.expected_keywords if kw.lower() in lowered)
        keyword_score = hits / len(task.expected_keywords)
    else:
        keyword_score = 1.0 if text.strip() else 0.0

    # Schema validity
    schema_valid: bool | None = None
    parsed_json: dict[str, Any] | None = None
    if task.expected_schema_keys:
        parsed_json = _extract_json_payload(text)
        schema_valid = parsed_json is not None and all(
            key in parsed_json for key in task.expected_schema_keys
        )

    # Tool-call accuracy
    tool_call_accurate: bool | None = None
    if task.expected_tool:
        if parsed_json is not None and isinstance(parsed_json.get("tool"), str):
            tool_call_accurate = parsed_json["tool"].strip() == task.expected_tool
        else:
            tool_call_accurate = task.expected_tool.lower() in lowered

    # Combine quality components
    quality_components = [keyword_score]
    if schema_valid is not None:
        quality_components.append(1.0 if schema_valid else 0.0)
    if tool_call_accurate is not None:
        quality_components.append(1.0 if tool_call_accurate else 0.0)
    correctness = round(sum(quality_components) / len(quality_components), 4)

    task_completed = bool(text.strip()) and correctness >= 0.6 and (schema_valid is not False)

    latency_sec = max(response.latency_ms / 1000.0, 1e-6)
    tps = round(response.output_tokens / latency_sec, 2) if response.output_tokens > 0 else 0.0

    return TaskExecutionMetrics(
        correctness_score=correctness,
        task_completed=task_completed,
        schema_valid=schema_valid,
        tool_call_accurate=tool_call_accurate,
        latency_ms=round(max(0.0, response.latency_ms), 2),
        time_to_first_token_ms=round(max(0.0, response.time_to_first_token_ms), 2),
        tokens_per_second=tps,
        output_tokens=max(0, response.output_tokens),
        memory_mb=round(max(0.0, response.memory_mb), 2),
        failed=False,
        error_message=None,
    )


def document_hardware_limitations(hardware: HardwareProfile) -> list[HardwareLimitation]:
    """Document explicit hardware limitations for local Qwen benchmarking."""
    limitations: list[HardwareLimitation] = []
    if hardware.is_integrated_gpu or hardware.vram_gb < 8.0:
        limitations.append(
            HardwareLimitation(
                component="GPU / VRAM",
                constraint=f"{hardware.gpu_name} ({hardware.vram_gb:.1f} GB VRAM)",
                impact="Large Qwen weights cannot stay fully in dedicated VRAM; inference relies heavily on system RAM bandwidth.",
                mitigation="Prefer Q4_K_M quantized 7B-14B models and keep only one active model loaded at a time.",
            )
        )
    if hardware.available_ram_gb < 32.0:
        limitations.append(
            HardwareLimitation(
                component="System RAM",
                constraint=f"{hardware.available_ram_gb:.1f} GB available of {hardware.total_ram_gb:.1f} GB total",
                impact="32B+ models or concurrent multi-model sessions risk memory pressure and OS swapping.",
                mitigation="Cap default session concurrency to 1 active local Qwen model and limit context size to 8192-16384 tokens.",
            )
        )
    limitations.append(
        HardwareLimitation(
            component="KV Cache & Context Window",
            constraint="Memory scales linearly with context_size",
            impact="32K+ context windows increase TTFT and reduce tokens/sec on CPU/iGPU.",
            mitigation="Use 8192 context by default and escalate context size only for repository analysis tasks.",
        )
    )
    return limitations


def default_simulated_inference(
    config: ModelBenchmarkConfig,
    task: BenchmarkTask,
) -> ModelInferenceResponse:
    """Deterministic local-profiled inference stub for repeatable offline/CI runs."""
    model_lower = config.model_id.lower()
    is_14b = "14b" in model_lower
    is_7b = "7b" in model_lower
    is_q8 = "q8" in config.quantization.lower()
    ctx_factor = max(1.0, config.context_size / 8192.0)

    base_mem_mb = 9800.0 if is_14b else (5200.0 if is_7b else 2600.0)
    if is_q8:
        base_mem_mb *= 1.45
    memory_mb = round(base_mem_mb + (ctx_factor - 1.0) * 650.0, 1)

    base_latency_ms = 1400.0 if is_14b else (680.0 if is_7b else 380.0)
    if is_q8:
        base_latency_ms *= 1.2
    latency_ms = round(base_latency_ms * (1.0 + 0.12 * (ctx_factor - 1.0)), 2)
    ttft_ms = round(latency_ms * 0.22, 2)
    output_tokens = 96 if is_14b else 80

    if task.expected_schema_keys:
        payload: dict[str, Any] = {}
        for key in task.expected_schema_keys:
            if key == "tool" and task.expected_tool:
                payload[key] = task.expected_tool
            elif key == "passed":
                payload[key] = True
            elif key == "latency_ms":
                payload[key] = latency_ms
            elif key == "model_id":
                payload[key] = config.model_id
            elif key == "status":
                payload[key] = "ok"
            elif key == "service":
                payload[key] = "envior-control-plane"
            elif key == "version":
                payload[key] = "2.4.1"
            elif key == "owner":
                payload[key] = "platform-team"
            else:
                payload[key] = " ".join(task.expected_keywords)
        text = json.dumps(payload)
    else:
        text = (
            f"[{config.model_id} {config.quantization}] "
            f"Completed {task.title}: " + ", ".join(task.expected_keywords) + "."
        )

    return ModelInferenceResponse(
        text=text,
        latency_ms=latency_ms,
        time_to_first_token_ms=ttft_ms,
        output_tokens=output_tokens,
        memory_mb=memory_mb,
        failed=False,
    )


class LocalModelBenchmarkHarness:
    """Repeatable benchmark harness for evaluating local Qwen model variants."""

    def __init__(
        self,
        *,
        tasks: list[BenchmarkTask] | tuple[BenchmarkTask, ...] | None = None,
        inference_fn: InferenceCallable | None = None,
        persist_dir: Path | str | None = None,
        qwen_registry: QwenModelRegistry | None = None,
    ) -> None:
        self._tasks: list[BenchmarkTask] = list(tasks or DEFAULT_BENCHMARK_TASKS)
        self._inference_fn: InferenceCallable = inference_fn or default_simulated_inference
        self._persist_dir: Path | None = Path(persist_dir) if persist_dir is not None else None
        self._qwen_registry = qwen_registry

    @property
    def tasks(self) -> list[BenchmarkTask]:
        return list(self._tasks)

    def select_tasks(
        self,
        categories: list[BenchmarkCategory] | None = None,
    ) -> list[BenchmarkTask]:
        if not categories:
            return list(self._tasks)
        allowed = set(categories)
        return [t for t in self._tasks if t.category in allowed]

    def run(
        self,
        models: list[ModelBenchmarkConfig],
        *,
        categories: list[BenchmarkCategory] | None = None,
        hardware_profile: HardwareProfile | None = None,
        persist: bool = True,
    ) -> BenchmarkRunReport:
        if not models:
            raise ValueError("At least one ModelBenchmarkConfig is required.")

        hardware = hardware_profile or DEFAULT_HARDWARE_PROFILE
        selected_tasks = self.select_tasks(categories)
        if not selected_tasks:
            raise ValueError("No benchmark tasks matched the requested categories.")

        run_id = f"ia07-{uuid.uuid4().hex[:12]}"
        all_results: list[TaskBenchmarkResult] = []
        summaries: list[ModelBenchmarkSummary] = []

        for config in models:
            model_results: list[TaskBenchmarkResult] = []
            for task in selected_tasks:
                started = time.perf_counter()
                try:
                    response = self._inference_fn(config, task)
                except Exception as exc:  # pragma: no cover - defensive runtime guard
                    elapsed_ms = (time.perf_counter() - started) * 1000.0
                    response = ModelInferenceResponse(
                        text="",
                        latency_ms=elapsed_ms,
                        time_to_first_token_ms=elapsed_ms,
                        output_tokens=0,
                        memory_mb=0.0,
                        failed=True,
                        error_message=str(exc),
                    )
                metrics = evaluate_task_output(task, response)
                result = TaskBenchmarkResult(
                    task_id=task.task_id,
                    category=task.category,
                    model_id=config.model_id,
                    quantization=config.quantization,
                    context_size=config.context_size,
                    raw_output=response.text,
                    metrics=metrics,
                )
                model_results.append(result)
                all_results.append(result)

            summary = self._summarize_model(config, model_results, hardware)
            summaries.append(summary)
            self._sync_to_registry(summary, run_id, hardware.name)

        limitations = document_hardware_limitations(hardware)
        recommendation = self._select_recommendation(summaries, run_id)

        report = BenchmarkRunReport(
            run_id=run_id,
            suite_version=SUITE_VERSION,
            hardware_profile=hardware,
            hardware_limitations=limitations,
            models_tested=list(models),
            task_count=len(selected_tasks),
            results=all_results,
            model_summaries=summaries,
            recommendation=recommendation,
        )

        if persist and self._persist_dir is not None:
            self.save_report(report)

        return report

    def _summarize_model(
        self,
        config: ModelBenchmarkConfig,
        results: list[TaskBenchmarkResult],
        hardware: HardwareProfile,
    ) -> ModelBenchmarkSummary:
        total = len(results)
        avg_correctness = round(sum(r.metrics.correctness_score for r in results) / total, 4)
        completion_rate = round(sum(1 for r in results if r.metrics.task_completed) / total, 4)
        failure_rate = round(sum(1 for r in results if r.metrics.failed) / total, 4)

        schema_checks = [
            r.metrics.schema_valid for r in results if r.metrics.schema_valid is not None
        ]
        schema_rate = (
            round(sum(1 for v in schema_checks if v) / len(schema_checks), 4)
            if schema_checks
            else 1.0
        )

        tool_checks = [
            r.metrics.tool_call_accurate
            for r in results
            if r.metrics.tool_call_accurate is not None
        ]
        tool_rate = (
            round(sum(1 for v in tool_checks if v) / len(tool_checks), 4) if tool_checks else 1.0
        )

        category_scores: dict[str, float] = {}
        for res in results:
            cat = res.category.value
            category_scores[cat] = res.metrics.correctness_score

        overall_quality = round(
            (0.45 * avg_correctness)
            + (0.25 * completion_rate)
            + (0.15 * schema_rate)
            + (0.15 * tool_rate)
            - (0.25 * failure_rate),
            4,
        )
        overall_quality = max(0.0, min(1.0, overall_quality))

        avg_latency = round(sum(r.metrics.latency_ms for r in results) / total, 2)
        avg_ttft = round(sum(r.metrics.time_to_first_token_ms for r in results) / total, 2)
        avg_tps = round(sum(r.metrics.tokens_per_second for r in results) / total, 2)
        peak_mem = round(max((r.metrics.memory_mb for r in results), default=0.0), 2)

        # Normalize speed score: higher tokens/sec and lower latency yield higher score
        tps_component = min(1.0, avg_tps / 100.0)
        latency_component = max(0.0, 1.0 - (avg_latency / 5000.0))
        overall_speed = round(
            max(0.0, min(1.0, 0.55 * tps_component + 0.45 * latency_component)), 4
        )

        max_safe_mb = hardware.available_ram_gb * 1024.0 * 0.8
        hardware_compatible = peak_mem <= max_safe_mb
        hardware_notes: list[str] = []
        if not hardware_compatible:
            hardware_notes.append(
                f"Peak memory ({peak_mem:.0f} MB) exceeds 80% safe RAM budget ({max_safe_mb:.0f} MB)."
            )
        else:
            hardware_notes.append(
                f"Peak memory ({peak_mem:.0f} MB) fits within safe RAM budget ({max_safe_mb:.0f} MB)."
            )

        return ModelBenchmarkSummary(
            config_key=config.config_key,
            model_id=config.model_id,
            quantization=config.quantization,
            context_size=config.context_size,
            total_tasks=total,
            quality=QualitySummary(
                avg_correctness=avg_correctness,
                task_completion_rate=completion_rate,
                schema_validity_rate=schema_rate,
                tool_call_accuracy_rate=tool_rate,
                failure_rate=failure_rate,
                overall_quality_score=overall_quality,
                category_scores=category_scores,
            ),
            speed=SpeedSummary(
                avg_latency_ms=avg_latency,
                avg_ttft_ms=avg_ttft,
                avg_tokens_per_second=avg_tps,
                peak_memory_mb=peak_mem,
                overall_speed_score=overall_speed,
            ),
            hardware_compatible=hardware_compatible,
            hardware_notes=hardware_notes,
        )

    def _select_recommendation(
        self,
        summaries: list[ModelBenchmarkSummary],
        run_id: str,
    ) -> ModelRecommendation | None:
        if not summaries:
            return None

        compatible = [s for s in summaries if s.hardware_compatible]
        candidates = compatible if compatible else summaries

        def _rank_key(s: ModelBenchmarkSummary) -> tuple[float, float, float]:
            composite = (0.7 * s.quality.overall_quality_score) + (
                0.3 * s.speed.overall_speed_score
            )
            return (composite, s.quality.overall_quality_score, -s.quality.failure_rate)

        ranked = sorted(candidates, key=_rank_key, reverse=True)
        best = ranked[0]
        fallback = ranked[1].model_id if len(ranked) > 1 else None

        rationale = (
            f"Selected {best.model_id} ({best.quantization}, ctx={best.context_size}) "
            f"based on quality={best.quality.overall_quality_score:.2f}, "
            f"speed={best.speed.overall_speed_score:.2f}, "
            f"failure_rate={best.quality.failure_rate:.2f}, "
            f"and hardware_compatible={best.hardware_compatible}."
        )
        return ModelRecommendation(
            recommended_model_id=best.model_id,
            quantization=best.quantization,
            context_size=best.context_size,
            rationale=rationale,
            quality_score=best.quality.overall_quality_score,
            speed_score=best.speed.overall_speed_score,
            evidence_run_id=run_id,
            fallback_model_id=fallback,
        )

    def _sync_to_registry(
        self,
        summary: ModelBenchmarkSummary,
        run_id: str,
        hardware_name: str,
    ) -> None:
        if self._qwen_registry is None:
            return
        if self._qwen_registry.get(summary.model_id) is None:
            return
        record = BenchmarkRecord(
            benchmark_id=f"{run_id}:{summary.config_key}",
            suite_name="ia07-local-model-benchmark-harness",
            hardware_profile=hardware_name,
            tokens_per_second=summary.speed.avg_tokens_per_second,
            ttft_ms=summary.speed.avg_ttft_ms,
            avg_latency_ms=summary.speed.avg_latency_ms,
            schema_validity_rate=summary.quality.schema_validity_rate,
            tool_call_accuracy=summary.quality.tool_call_accuracy_rate,
            task_success_rate=summary.quality.task_completion_rate,
            memory_peak_gb=round(summary.speed.peak_memory_mb / 1024.0, 3),
            passed=summary.hardware_compatible and summary.quality.failure_rate == 0.0,
            notes=f"quant={summary.quantization}, ctx={summary.context_size}",
        )
        self._qwen_registry.record_benchmark(summary.model_id, record)

    def save_report(self, report: BenchmarkRunReport) -> Path:
        if self._persist_dir is None:
            raise ValueError("persist_dir is not configured on this harness.")
        self._persist_dir.mkdir(parents=True, exist_ok=True)
        path = self._persist_dir / f"{report.run_id}.json"
        path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
        return path

    def load_report(self, run_id: str) -> BenchmarkRunReport | None:
        if self._persist_dir is None:
            return None
        path = self._persist_dir / f"{run_id}.json"
        if not path.exists():
            return None
        return BenchmarkRunReport.model_validate_json(path.read_text(encoding="utf-8"))

    def list_reports(self) -> list[BenchmarkRunReport]:
        if self._persist_dir is None or not self._persist_dir.exists():
            return []
        reports: list[BenchmarkRunReport] = []
        for path in sorted(self._persist_dir.glob("*.json"), reverse=True):
            reports.append(BenchmarkRunReport.model_validate_json(path.read_text(encoding="utf-8")))
        reports.sort(key=lambda r: r.created_at, reverse=True)
        return reports
