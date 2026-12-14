"""PR 20.2 — Task classification.

Classify tasks by reasoning, extraction, coding, vision, context, latency,
and reliability needs, reusing Envior's model_routing policy and tiers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from workers.intelligence.model_routing import RoutingTier, select_allowed_model

NeedLevel = Literal["none", "low", "medium", "high"]
ContextNeed = Literal["small", "medium", "large", "xl"]
LatencyNeed = Literal["realtime", "interactive", "batch"]
ReliabilityNeed = Literal["best_effort", "standard", "high", "critical"]
PrimaryCapability = Literal["reasoning", "extraction", "coding", "vision", "general"]

_CODING_KEYWORDS = re.compile(
    r"\b(code|implement|refactor|bug|fix|test|pytest|function|class|api|endpoint|sql|script|compile|lint)\b",
    re.IGNORECASE,
)
_EXTRACTION_KEYWORDS = re.compile(
    r"\b(extract|parse|schema|json|csv|entity|entities|ner|classify|tag|summarize|metadata)\b",
    re.IGNORECASE,
)
_REASONING_KEYWORDS = re.compile(
    r"\b(plan|architect|design|evaluate|analyze|compare|tradeoff|strategy|root cause|diagnose|prove)\b",
    re.IGNORECASE,
)
_VISION_KEYWORDS = re.compile(
    r"\b(image|screenshot|diagram|chart|ocr|photo|visual|ui|mockup|frame)\b",
    re.IGNORECASE,
)
_HIGH_RELIABILITY_KEYWORDS = re.compile(
    r"\b(production|security|auth|billing|payment|compliance|audit|migration|deploy|secret)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class TaskClassification:
    """Structured classification of a task across capability and operational dimensions."""

    task_type: str
    primary_capability: PrimaryCapability
    capabilities_needed: tuple[str, ...]
    reasoning_need: NeedLevel
    extraction_need: NeedLevel
    coding_need: NeedLevel
    vision_need: NeedLevel
    context_need: ContextNeed
    latency_need: LatencyNeed
    reliability_need: ReliabilityNeed
    recommended_tier: RoutingTier
    recommended_model: str
    confidence: float
    reasons: tuple[str, ...]
    task_id: str | None = None


class TaskClassifier:
    """Deterministic task classifier for routing, budgeting, and model selection."""

    def classify(
        self,
        task_type: str,
        prompt: str = "",
        *,
        task_id: str | None = None,
        context_tokens: int | None = None,
        has_images: bool = False,
        latency_sla_ms: int | None = None,
        reliability_critical: bool = False,
    ) -> TaskClassification:
        """Classify a task by reasoning, extraction, coding, vision, context, latency, and reliability."""
        text = f"{task_type} {prompt}".strip()
        reasons: list[str] = []

        coding_hits = len(_CODING_KEYWORDS.findall(text))
        extraction_hits = len(_EXTRACTION_KEYWORDS.findall(text))
        reasoning_hits = len(_REASONING_KEYWORDS.findall(text))
        vision_hits = len(_VISION_KEYWORDS.findall(text)) + (2 if has_images else 0)

        coding_need = _score_to_level(coding_hits)
        extraction_need = _score_to_level(extraction_hits)
        reasoning_need = _score_to_level(reasoning_hits)
        vision_need = _score_to_level(vision_hits)

        if has_images:
            reasons.append("images_attached")
        if coding_hits:
            reasons.append(f"coding_signals={coding_hits}")
        if extraction_hits:
            reasons.append(f"extraction_signals={extraction_hits}")
        if reasoning_hits:
            reasons.append(f"reasoning_signals={reasoning_hits}")
        if vision_hits and not has_images:
            reasons.append(f"vision_signals={vision_hits}")

        capabilities: list[str] = []
        if reasoning_need != "none":
            capabilities.append("reasoning")
        if extraction_need != "none":
            capabilities.append("extraction")
        if coding_need != "none":
            capabilities.append("coding")
        if vision_need != "none":
            capabilities.append("vision")

        scores: dict[PrimaryCapability, int] = {
            "coding": coding_hits,
            "extraction": extraction_hits,
            "reasoning": reasoning_hits,
            "vision": vision_hits,
        }
        best_cap: PrimaryCapability = "general"
        best_score = 0
        for cap, score in scores.items():
            if score > best_score:
                best_score = score
                best_cap = cap

        estimated_tokens = (
            context_tokens if context_tokens is not None else max(1, len(prompt) // 4)
        )
        context_need = _classify_context(estimated_tokens)
        latency_need = _classify_latency(latency_sla_ms, task_type)
        reliability_need = _classify_reliability(reliability_critical, text)

        recommended_tier = _recommend_tier(
            task_type=task_type,
            primary_capability=best_cap,
            reasoning_need=reasoning_need,
            extraction_need=extraction_need,
            coding_need=coding_need,
            vision_need=vision_need,
        )
        recommended_model = select_allowed_model(task_type, tier=recommended_tier)

        total_signals = coding_hits + extraction_hits + reasoning_hits + vision_hits
        confidence = min(0.98, 0.55 + 0.08 * total_signals) if total_signals > 0 else 0.50

        return TaskClassification(
            task_id=task_id,
            task_type=task_type,
            primary_capability=best_cap,
            capabilities_needed=tuple(capabilities),
            reasoning_need=reasoning_need,
            extraction_need=extraction_need,
            coding_need=coding_need,
            vision_need=vision_need,
            context_need=context_need,
            latency_need=latency_need,
            reliability_need=reliability_need,
            recommended_tier=recommended_tier,
            recommended_model=recommended_model,
            confidence=round(confidence, 2),
            reasons=tuple(reasons) if reasons else ("default_heuristic",),
        )

    def classify_batch(self, tasks: list[dict[str, object]]) -> list[TaskClassification]:
        """Classify a list of task dicts with keys matching `classify` arguments."""
        results: list[TaskClassification] = []
        for item in tasks:
            results.append(
                self.classify(
                    task_type=str(item.get("task_type", "general")),
                    prompt=str(item.get("prompt", "")),
                    task_id=str(item["task_id"]) if item.get("task_id") is not None else None,
                    context_tokens=int(item["context_tokens"])
                    if item.get("context_tokens") is not None
                    else None,
                    has_images=bool(item.get("has_images", False)),
                    latency_sla_ms=int(item["latency_sla_ms"])
                    if item.get("latency_sla_ms") is not None
                    else None,
                    reliability_critical=bool(item.get("reliability_critical", False)),
                )
            )
        return results


def _score_to_level(score: int) -> NeedLevel:
    if score <= 0:
        return "none"
    if score == 1:
        return "low"
    if score == 2:
        return "medium"
    return "high"


def _classify_context(tokens: int) -> ContextNeed:
    if tokens < 2_000:
        return "small"
    if tokens < 16_000:
        return "medium"
    if tokens < 64_000:
        return "large"
    return "xl"


def _classify_latency(latency_sla_ms: int | None, task_type: str) -> LatencyNeed:
    if latency_sla_ms is not None:
        if latency_sla_ms <= 500:
            return "realtime"
        if latency_sla_ms <= 5_000:
            return "interactive"
        return "batch"
    t = task_type.lower().strip()
    if t in {"search", "lookup", "autocomplete"}:
        return "realtime"
    if t in {"batch_eval", "ingestion", "index_build"}:
        return "batch"
    return "interactive"


def _classify_reliability(reliability_critical: bool, text: str) -> ReliabilityNeed:
    if reliability_critical:
        return "critical"
    if _HIGH_RELIABILITY_KEYWORDS.search(text):
        return "high"
    return "standard"


def _recommend_tier(
    *,
    task_type: str,
    primary_capability: PrimaryCapability,
    reasoning_need: NeedLevel,
    extraction_need: NeedLevel,
    coding_need: NeedLevel,
    vision_need: NeedLevel,
) -> RoutingTier:
    t = task_type.lower().strip()
    if t in {"search", "lookup", "memory_query", "catalog_index"}:
        return "indexed_retrieval"
    if t in {"ast_parse", "compatibility", "schema_validate", "run_tests"}:
        return "deterministic_analysis"
    if (
        primary_capability == "extraction"
        and reasoning_need in {"none", "low"}
        and coding_need == "none"
        and vision_need == "none"
        and extraction_need in {"low", "medium"}
    ):
        return "local_intelligence"
    return "advanced_reasoning"
