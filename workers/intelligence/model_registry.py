"""PR 20.1: Model registry tracking providers, models, capabilities, context limits, cost metadata, and availability."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from workers.intelligence.model_routing import (
    ALLOWED_PLANNING_MODEL,
    ALLOWED_TASK_MODEL,
    validate_remote_model,
)


@dataclass(frozen=True)
class ModelCostMetadata:
    """Token pricing metadata for a registered model."""

    input_cost_per_1k_usd: float = 0.0
    output_cost_per_1k_usd: float = 0.0
    currency: str = "USD"

    def estimate_cost(self, input_tokens: int, output_tokens: int) -> float:
        """Estimate total USD cost for given input and output token counts."""
        if input_tokens < 0 or output_tokens < 0:
            raise ValueError("Token counts must be non-negative.")
        return (
            (input_tokens / 1000.0) * self.input_cost_per_1k_usd
            + (output_tokens / 1000.0) * self.output_cost_per_1k_usd
        )


@dataclass
class ModelEntry:
    """Registry record for a single provider/model pair."""

    provider: str
    model_id: str
    capabilities: frozenset[str] = field(default_factory=frozenset)
    context_limit: int = 8192
    cost: ModelCostMetadata = field(default_factory=ModelCostMetadata)
    available: bool = True
    is_local: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.provider or not self.provider.strip():
            raise ValueError("provider must be non-empty.")
        if not self.model_id or not self.model_id.strip():
            raise ValueError("model_id must be non-empty.")
        if self.context_limit <= 0:
            raise ValueError("context_limit must be positive.")
        if not isinstance(self.capabilities, frozenset):
            self.capabilities = frozenset(c.strip().lower() for c in self.capabilities if c.strip())

    def to_dict(self) -> dict[str, Any]:
        """Serialize model entry to a JSON-friendly dictionary."""
        return {
            "provider": self.provider,
            "model_id": self.model_id,
            "capabilities": sorted(self.capabilities),
            "context_limit": self.context_limit,
            "cost": {
                "input_cost_per_1k_usd": self.cost.input_cost_per_1k_usd,
                "output_cost_per_1k_usd": self.cost.output_cost_per_1k_usd,
                "currency": self.cost.currency,
            },
            "available": self.available,
            "is_local": self.is_local,
            "metadata": dict(self.metadata),
        }


class ModelRegistry:
    """In-memory registry for tracking model providers, capabilities, limits, cost, and availability."""

    def __init__(self) -> None:
        self._entries: dict[tuple[str, str], ModelEntry] = {}

    def register(self, entry: ModelEntry, *, enforce_policy: bool = True) -> ModelEntry:
        """Register or update a model entry, enforcing remote model policy by default."""
        if enforce_policy and not entry.is_local:
            validate_remote_model(entry.model_id)
        key = (entry.provider.strip().lower(), entry.model_id.strip())
        self._entries[key] = entry
        return entry

    def get(self, provider: str, model_id: str) -> ModelEntry | None:
        """Fetch a model entry by provider and model_id."""
        return self._entries.get((provider.strip().lower(), model_id.strip()))

    def get_by_id(self, model_id: str) -> list[ModelEntry]:
        """Fetch all entries matching a model_id across providers."""
        target = model_id.strip()
        return [entry for (_, mid), entry in self._entries.items() if mid == target]

    def set_availability(self, provider: str, model_id: str, available: bool) -> ModelEntry:
        """Update availability status for a registered model."""
        entry = self.get(provider, model_id)
        if entry is None:
            raise KeyError(f"Model '{provider}/{model_id}' is not registered.")
        entry.available = available
        return entry

    def remove(self, provider: str, model_id: str) -> bool:
        """Remove a model entry from the registry."""
        key = (provider.strip().lower(), model_id.strip())
        return self._entries.pop(key, None) is not None

    def list_providers(self) -> list[str]:
        """Return sorted unique provider names."""
        return sorted({entry.provider for entry in self._entries.values()})

    def list_models(
        self,
        *,
        provider: str | None = None,
        capability: str | None = None,
        available_only: bool = False,
        min_context_limit: int | None = None,
        local_only: bool | None = None,
    ) -> list[ModelEntry]:
        """Query registered models with optional filters."""
        prov_filter = provider.strip().lower() if provider else None
        cap_filter = capability.strip().lower() if capability else None

        results: list[ModelEntry] = []
        for entry in self._entries.values():
            if prov_filter and entry.provider.lower() != prov_filter:
                continue
            if cap_filter and cap_filter not in entry.capabilities:
                continue
            if available_only and not entry.available:
                continue
            if min_context_limit is not None and entry.context_limit < min_context_limit:
                continue
            if local_only is not None and entry.is_local != local_only:
                continue
            results.append(entry)
        return results


def build_default_model_registry() -> ModelRegistry:
    """Create a ModelRegistry pre-populated with Envior-approved remote and local models."""
    registry = ModelRegistry()
    registry.register(
        ModelEntry(
            provider="google",
            model_id=ALLOWED_PLANNING_MODEL,
            capabilities=frozenset({"planning", "architecture", "reasoning"}),
            context_limit=1_000_000,
            cost=ModelCostMetadata(input_cost_per_1k_usd=0.0001, output_cost_per_1k_usd=0.0004),
            available=True,
            is_local=False,
        )
    )
    registry.register(
        ModelEntry(
            provider="google",
            model_id=ALLOWED_TASK_MODEL,
            capabilities=frozenset({"coding", "extraction", "execution", "repair"}),
            context_limit=1_000_000,
            cost=ModelCostMetadata(input_cost_per_1k_usd=0.00005, output_cost_per_1k_usd=0.0002),
            available=True,
            is_local=False,
        )
    )
    registry.register(
        ModelEntry(
            provider="ollama",
            model_id="qwen2.5-coder:7b",
            capabilities=frozenset({"coding", "extraction", "local"}),
            context_limit=32_768,
            cost=ModelCostMetadata(input_cost_per_1k_usd=0.0, output_cost_per_1k_usd=0.0),
            available=True,
            is_local=True,
        )
    )
    return registry
