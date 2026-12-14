"""Unit tests for PR 20.2 — Task classification."""

from workers.intelligence.model_routing import ALLOWED_PLANNING_MODEL, ALLOWED_TASK_MODEL
from workers.intelligence.task_classification import TaskClassifier


def test_classify_coding_task() -> None:
    classifier = TaskClassifier()
    result = classifier.classify(
        task_type="code_fix",
        prompt="Implement pytest unit tests and fix the API endpoint bug.",
        task_id="t-1",
    )
    assert result.task_id == "t-1"
    assert result.primary_capability == "coding"
    assert result.coding_need == "high"
    assert "coding" in result.capabilities_needed
    assert result.recommended_tier == "advanced_reasoning"
    assert result.recommended_model == ALLOWED_TASK_MODEL
    assert result.confidence > 0.7


def test_classify_planning_reasoning_task() -> None:
    classifier = TaskClassifier()
    result = classifier.classify(
        task_type="planning",
        prompt="Architect and design the migration strategy and compare tradeoffs.",
    )
    assert result.primary_capability == "reasoning"
    assert result.reasoning_need == "high"
    assert result.reliability_need == "high"
    assert result.recommended_tier == "advanced_reasoning"
    assert result.recommended_model == ALLOWED_PLANNING_MODEL


def test_classify_extraction_routes_to_local_intelligence() -> None:
    classifier = TaskClassifier()
    result = classifier.classify(
        task_type="extract",
        prompt="Extract fields from this log.",
    )
    assert result.primary_capability == "extraction"
    assert result.extraction_need == "medium"
    assert result.recommended_tier == "local_intelligence"
    assert result.recommended_model == "local-ollama"


def test_classify_vision_with_images_and_context_latency_reliability() -> None:
    classifier = TaskClassifier()
    result = classifier.classify(
        task_type="inspect_ui",
        prompt="Check this screenshot for layout issues.",
        context_tokens=70_000,
        has_images=True,
        latency_sla_ms=300,
        reliability_critical=True,
    )
    assert result.primary_capability == "vision"
    assert result.vision_need == "high"
    assert result.context_need == "xl"
    assert result.latency_need == "realtime"
    assert result.reliability_need == "critical"
    assert "images_attached" in result.reasons


def test_classify_indexed_and_deterministic_tiers() -> None:
    classifier = TaskClassifier()
    search_res = classifier.classify(task_type="search", prompt="find capability")
    assert search_res.recommended_tier == "indexed_retrieval"
    assert search_res.recommended_model == "none"
    assert search_res.latency_need == "realtime"

    schema_res = classifier.classify(task_type="schema_validate", prompt="validate")
    assert schema_res.recommended_tier == "deterministic_analysis"
    assert schema_res.recommended_model == "none"


def test_classify_batch() -> None:
    classifier = TaskClassifier()
    results = classifier.classify_batch(
        [
            {"task_id": "a", "task_type": "search", "prompt": "lookup"},
            {
                "task_id": "b",
                "task_type": "batch_eval",
                "prompt": "implement test",
                "context_tokens": 20_000,
            },
        ]
    )
    assert len(results) == 2
    assert results[0].task_id == "a"
    assert results[0].recommended_tier == "indexed_retrieval"
    assert results[1].task_id == "b"
    assert results[1].context_need == "large"
    assert results[1].latency_need == "batch"
