"""PR IA-05 — Qwen Model Registry and Capability Profiles.

Extends ENVIOR's existing ModelRegistry (`workers.intelligence.model_registry`) with
Qwen-specific versioned capability profiles, hardware compatibility checks,
distinction between registry presence and runtime availability, local capability
verification, benchmark tracking, and config-driven multi-variant loading.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from packages.common_models.qwen_model_registry import (
    BenchmarkRecord,
    CapabilitySupport,
    CapabilityVerificationStatus,
    HardwareCompatibility,
    HardwareProfile,
    MemoryEstimate,
    QwenModelProfile,
    RuntimeAvailability,
    RuntimeAvailabilityStatus,
)
from workers.intelligence.model_registry import (
    ModelCostMetadata,
    ModelEntry,
    ModelRegistry,
)

DEFAULT_HARDWARE_PROFILE = HardwareProfile(
    name="workstation-32gb-radeon-840m",
    total_ram_gb=32.0,
    available_ram_gb=24.0,
    gpu_name="AMD Radeon 840M (iGPU)",
    vram_gb=2.0,
    is_integrated_gpu=True,
    cpu_only=False,
)


def _parse_semver(version: str) -> tuple[int, int, int]:
    major, minor, patch = version.split(".")
    return (int(major), int(minor), int(patch))


class QwenModelRegistry:
    """Versioned registry for local Qwen model capability profiles and hardware fit."""

    def __init__(self, *, base_registry: ModelRegistry | None = None) -> None:
        self._versions: dict[str, dict[str, QwenModelProfile]] = {}
        self._latest_version: dict[str, str] = {}
        self._base_registry = base_registry

    def register(
        self,
        profile: QwenModelProfile,
        *,
        allow_overwrite_same_version: bool = False,
    ) -> QwenModelProfile:
        """Register a versioned QwenModelProfile.

        Rejects duplicate versions unless `allow_overwrite_same_version=True`.
        Updates the active latest pointer when the new version is >= current latest.
        """
        mid = profile.model_id
        ver = profile.profile_version
        stored = profile.model_copy(deep=True)
        stored.availability.registered = True

        versions = self._versions.setdefault(mid, {})
        if ver in versions and not allow_overwrite_same_version:
            raise ValueError(
                f"Profile '{mid}' version '{ver}' is already registered. "
                "Increment profile_version or pass allow_overwrite_same_version=True."
            )

        versions[ver] = stored
        current_latest = self._latest_version.get(mid)
        if current_latest is None or _parse_semver(ver) >= _parse_semver(current_latest):
            self._latest_version[mid] = ver

        if self._base_registry is not None:
            self._sync_profile_to_base(stored)
        return stored

    def get(self, model_id: str, *, version: str | None = None) -> QwenModelProfile | None:
        """Fetch a registered QwenModelProfile by model_id and optional exact version."""
        mid = model_id.strip()
        versions = self._versions.get(mid)
        if not versions:
            return None
        target_ver = version.strip() if version else self._latest_version.get(mid)
        if not target_ver:
            return None
        return versions.get(target_ver)

    def list_versions(self, model_id: str) -> list[str]:
        """List all registered profile versions for a model_id in semver order."""
        versions = self._versions.get(model_id.strip(), {})
        return sorted(versions.keys(), key=_parse_semver)

    def remove(self, model_id: str) -> bool:
        """Remove all versions of a model_id from the registry."""
        mid = model_id.strip()
        removed = self._versions.pop(mid, None) is not None
        self._latest_version.pop(mid, None)
        if removed and self._base_registry is not None:
            self._base_registry.remove("ollama", mid)
        return removed

    def list_all(self) -> list[QwenModelProfile]:
        """Return latest profile version for every registered Qwen model."""
        return [
            self._versions[mid][self._latest_version[mid]]
            for mid in sorted(self._latest_version.keys())
        ]

    def discover(
        self,
        *,
        qwen_family: str | None = None,
        quantization: str | None = None,
        runtime: str | None = None,
        tier: str | None = None,
        min_context_capacity: int | None = None,
        task_capability: str | None = None,
        require_verified_tool_calling: bool = False,
        require_verified_structured_output: bool = False,
        runtime_available_only: bool = False,
        hardware: HardwareProfile | None = None,
        context_tokens: int | None = None,
    ) -> list[QwenModelProfile]:
        """Discover registered Qwen models matching capability, runtime, and hardware filters."""
        fam_filter = qwen_family.strip().lower() if qwen_family else None
        quant_filter = quantization.strip().upper() if quantization else None
        rt_filter = runtime.strip().lower() if runtime else None
        tier_filter = tier.strip().lower() if tier else None
        cap_filter = task_capability.strip().lower() if task_capability else None

        results: list[QwenModelProfile] = []
        for profile in self.list_all():
            if fam_filter and profile.qwen_family != fam_filter:
                continue
            if quant_filter and profile.quantization != quant_filter:
                continue
            if rt_filter and rt_filter not in profile.supported_runtimes:
                continue
            if tier_filter and profile.tier != tier_filter:
                continue
            if min_context_capacity is not None and profile.context_capacity < min_context_capacity:
                continue
            if cap_filter and cap_filter not in profile.task_capabilities:
                continue
            if require_verified_tool_calling and not profile.tool_calling.is_working:
                continue
            if require_verified_structured_output and not profile.structured_output.is_working:
                continue
            if runtime_available_only and not profile.availability.is_runtime_available:
                continue
            if hardware is not None:
                compatible, _ = profile.check_hardware_compatibility(
                    hardware, context_tokens=context_tokens
                )
                if not compatible:
                    continue
            results.append(profile)
        return results

    def update_runtime_availability(
        self,
        model_id: str,
        *,
        runtime_reachable: bool,
        installed: bool,
        loaded: bool = False,
        runtime: str | None = None,
        error: str | None = None,
    ) -> QwenModelProfile:
        """Update live runtime availability for a registered model without altering registration."""
        profile = self.get(model_id)
        if profile is None:
            raise KeyError(f"Qwen model '{model_id}' is not registered.")

        rt_name = (runtime or profile.availability.runtime).strip().lower()
        if error and runtime_reachable:
            status = RuntimeAvailabilityStatus.UNHEALTHY
        elif not runtime_reachable:
            status = RuntimeAvailabilityStatus.RUNTIME_UNREACHABLE
        elif not installed:
            status = RuntimeAvailabilityStatus.NOT_INSTALLED
        else:
            status = RuntimeAvailabilityStatus.AVAILABLE

        profile.availability = RuntimeAvailability(
            registered=True,
            runtime=rt_name,
            runtime_reachable=runtime_reachable,
            installed=installed,
            loaded=loaded if (runtime_reachable and installed) else False,
            status=status,
            last_checked_at=datetime.now(UTC),
            error=error,
        )
        if self._base_registry is not None:
            self._sync_profile_to_base(profile)
        return profile

    def probe_runtime_availability(
        self,
        probe_fn: Callable[[str], set[str] | dict[str, bool]],
        *,
        runtime: str = "ollama",
    ) -> dict[str, RuntimeAvailability]:
        """Probe a local inference runtime and update availability for all matching models.

        `probe_fn(runtime)` returns either:
        - `set[str]`: installed model IDs
        - `dict[str, bool]`: mapping of installed model ID -> loaded flag
        """
        rt = runtime.strip().lower()
        updated: dict[str, RuntimeAvailability] = {}
        try:
            probed = probe_fn(rt)
        except Exception as exc:
            err_msg = str(exc) or exc.__class__.__name__
            for profile in self.list_all():
                if rt in profile.supported_runtimes:
                    self.update_runtime_availability(
                        profile.model_id,
                        runtime_reachable=False,
                        installed=False,
                        loaded=False,
                        runtime=rt,
                        error=err_msg,
                    )
                    updated[profile.model_id] = profile.availability
            return updated

        if isinstance(probed, dict):
            installed_map = {k.strip(): bool(v) for k, v in probed.items()}
        else:
            installed_map = {k.strip(): False for k in probed}

        for profile in self.list_all():
            if rt not in profile.supported_runtimes:
                continue
            is_installed = profile.model_id in installed_map
            is_loaded = installed_map.get(profile.model_id, False)
            self.update_runtime_availability(
                profile.model_id,
                runtime_reachable=True,
                installed=is_installed,
                loaded=is_loaded,
                runtime=rt,
                error=None,
            )
            updated[profile.model_id] = profile.availability
        return updated

    def validate_capabilities_locally(
        self,
        model_id: str,
        *,
        tool_calling_test: Callable[[str], bool] | None = None,
        structured_output_test: Callable[[str], bool] | None = None,
    ) -> dict[str, CapabilitySupport]:
        """Run local validation tests so advertised capabilities are proven before use.

        Unsupported/unadvertised capabilities are never promoted to VERIFIED.
        """
        profile = self.get(model_id)
        if profile is None:
            raise KeyError(f"Qwen model '{model_id}' is not registered.")

        now = datetime.now(UTC)

        if tool_calling_test is not None:
            if not profile.tool_calling.advertised:
                profile.tool_calling.status = CapabilityVerificationStatus.UNSUPPORTED
                profile.tool_calling.verified_at = now
                profile.tool_calling.evidence = (
                    "Skipped promotion: capability not advertised by model profile."
                )
            else:
                try:
                    passed = bool(tool_calling_test(profile.model_id))
                    profile.tool_calling.status = (
                        CapabilityVerificationStatus.VERIFIED
                        if passed
                        else CapabilityVerificationStatus.FAILED
                    )
                    profile.tool_calling.evidence = (
                        "Local tool-calling test passed."
                        if passed
                        else "Local tool-calling test failed."
                    )
                except Exception as exc:
                    profile.tool_calling.status = CapabilityVerificationStatus.FAILED
                    profile.tool_calling.evidence = f"Local tool-calling test error: {exc}"
                profile.tool_calling.verified_at = now

        if structured_output_test is not None:
            if not profile.structured_output.advertised:
                profile.structured_output.status = CapabilityVerificationStatus.UNSUPPORTED
                profile.structured_output.verified_at = now
                profile.structured_output.evidence = (
                    "Skipped promotion: capability not advertised by model profile."
                )
            else:
                try:
                    passed = bool(structured_output_test(profile.model_id))
                    profile.structured_output.status = (
                        CapabilityVerificationStatus.VERIFIED
                        if passed
                        else CapabilityVerificationStatus.FAILED
                    )
                    profile.structured_output.evidence = (
                        "Local structured-output test passed."
                        if passed
                        else "Local structured-output test failed."
                    )
                except Exception as exc:
                    profile.structured_output.status = CapabilityVerificationStatus.FAILED
                    profile.structured_output.evidence = (
                        f"Local structured-output test error: {exc}"
                    )
                profile.structured_output.verified_at = now

        if self._base_registry is not None:
            self._sync_profile_to_base(profile)

        return {
            "tool_calling": profile.tool_calling,
            "structured_output": profile.structured_output,
        }

    def record_benchmark(self, model_id: str, record: BenchmarkRecord) -> QwenModelProfile:
        """Attach a measured benchmark record to the latest profile of a Qwen model."""
        profile = self.get(model_id)
        if profile is None:
            raise KeyError(f"Qwen model '{model_id}' is not registered.")
        profile.benchmark_results.append(record)
        return profile

    def load_from_config(
        self,
        source: dict[str, Any] | list[dict[str, Any]] | str | Path,
        *,
        allow_overwrite_same_version: bool = True,
    ) -> list[QwenModelProfile]:
        """Load multiple Qwen variants and quantizations from dict, list, or JSON file."""
        raw: Any = source
        if isinstance(source, (str, Path)):
            raw = json.loads(Path(source).read_text(encoding="utf-8"))

        if isinstance(raw, dict):
            items = raw.get("models", [])
        elif isinstance(raw, list):
            items = raw
        else:
            raise ValueError("Config source must be a dict with 'models', a list, or a JSON path.")

        loaded: list[QwenModelProfile] = []
        for item in items:
            profile = QwenModelProfile.model_validate(item)
            loaded.append(
                self.register(
                    profile,
                    allow_overwrite_same_version=allow_overwrite_same_version,
                )
            )
        return loaded

    def export_config(self) -> dict[str, Any]:
        """Export all latest registered Qwen model profiles as a JSON-serializable config."""
        return {
            "schema_version": "1.0.0",
            "models": [p.model_dump(mode="json") for p in self.list_all()],
        }

    def sync_to_model_registry(self, registry: ModelRegistry) -> list[ModelEntry]:
        """Sync all registered Qwen profiles into ENVIOR's existing ModelRegistry."""
        entries: list[ModelEntry] = []
        for profile in self.list_all():
            entries.append(self._sync_profile_to_target(profile, registry))
        return entries

    def _sync_profile_to_base(self, profile: QwenModelProfile) -> None:
        if self._base_registry is not None:
            self._sync_profile_to_target(profile, self._base_registry)

    @staticmethod
    def _sync_profile_to_target(profile: QwenModelProfile, registry: ModelRegistry) -> ModelEntry:
        caps = set(profile.task_capabilities) | {"local", "qwen"}
        if profile.tool_calling.is_working:
            caps.add("tool_calling")
        if profile.structured_output.is_working:
            caps.add("structured_output")

        provider = profile.availability.runtime or profile.supported_runtimes[0]
        entry = ModelEntry(
            provider=provider,
            model_id=profile.model_id,
            capabilities=frozenset(caps),
            context_limit=profile.context_capacity,
            cost=ModelCostMetadata(input_cost_per_1k_usd=0.0, output_cost_per_1k_usd=0.0),
            available=profile.availability.is_runtime_available,
            is_local=True,
            metadata={
                "profile_version": profile.profile_version,
                "qwen_family": profile.qwen_family,
                "qwen_version": profile.qwen_version,
                "parameter_size_b": profile.parameter_size_b,
                "quantization": profile.quantization,
                "tier": profile.tier,
                "verified_working_capabilities": profile.working_capabilities(),
                "runtime_status": profile.availability.status.value,
            },
        )
        return registry.register(entry, enforce_policy=True)


def _default_qwen_profiles() -> list[QwenModelProfile]:
    """Conservative default Qwen catalog profiles (capabilities unverified until tested locally)."""
    return [
        QwenModelProfile(
            model_id="qwen2.5:3b",
            profile_version="1.0.0",
            qwen_family="qwen2.5",
            qwen_version="2.5",
            parameter_size_b=3.0,
            quantization="Q4_K_M",
            context_capacity=32_768,
            tier="tier1_small",
            task_capabilities=[
                "classification",
                "extraction",
                "metadata",
                "summarization",
                "tagging",
            ],
            tool_calling=CapabilitySupport(
                advertised=True,
                status=CapabilityVerificationStatus.UNVERIFIED,
                notes="Requires local validation before enabling tool calls.",
            ),
            structured_output=CapabilitySupport(
                advertised=True,
                status=CapabilityVerificationStatus.UNVERIFIED,
                notes="Requires local JSON schema validation.",
            ),
            supported_runtimes=["ollama", "llama.cpp"],
            memory_estimate=MemoryEstimate(
                weights_ram_gb=2.1,
                kv_cache_gb_per_8k_ctx=0.4,
                recommended_system_ram_gb=8.0,
                recommended_vram_gb=4.0,
            ),
            hardware_compatibility=HardwareCompatibility(
                min_system_ram_gb=8.0,
                min_vram_gb=0.0,
                supports_cpu_inference=True,
                supports_igpu=True,
                supports_discrete_gpu=True,
                conservative_ram_headroom_gb=4.0,
                notes="Fast Tier-1 routine model suitable for CPU or iGPU execution.",
            ),
            known_limitations=[
                "Limited multi-step architecture reasoning compared to 14B variants.",
                "Tool-calling and structured output unverified until local tests pass.",
            ],
        ),
        QwenModelProfile(
            model_id="qwen2.5-coder:7b",
            profile_version="1.0.0",
            qwen_family="qwen2.5-coder",
            qwen_version="2.5",
            parameter_size_b=7.0,
            quantization="Q4_K_M",
            context_capacity=32_768,
            tier="tier1_small",
            task_capabilities=[
                "classification",
                "coding",
                "extraction",
                "summarization",
            ],
            tool_calling=CapabilitySupport(
                advertised=True,
                status=CapabilityVerificationStatus.UNVERIFIED,
            ),
            structured_output=CapabilitySupport(
                advertised=True,
                status=CapabilityVerificationStatus.UNVERIFIED,
            ),
            supported_runtimes=["ollama", "llama.cpp"],
            memory_estimate=MemoryEstimate(
                weights_ram_gb=4.7,
                kv_cache_gb_per_8k_ctx=0.8,
                recommended_system_ram_gb=16.0,
                recommended_vram_gb=6.0,
            ),
            hardware_compatibility=HardwareCompatibility(
                min_system_ram_gb=12.0,
                min_vram_gb=0.0,
                supports_cpu_inference=True,
                supports_igpu=True,
                supports_discrete_gpu=True,
                conservative_ram_headroom_gb=4.0,
                notes="Balanced coding/extraction model for 16-32 GB RAM machines.",
            ),
            known_limitations=[
                "High context lengths (>16k) increase latency on CPU/iGPU.",
                "Capabilities are unverified until local benchmark tests pass.",
            ],
        ),
        QwenModelProfile(
            model_id="qwen2.5-coder:7b-q8_0",
            profile_version="1.0.0",
            qwen_family="qwen2.5-coder",
            qwen_version="2.5",
            parameter_size_b=7.0,
            quantization="Q8_0",
            context_capacity=32_768,
            tier="tier2_strong",
            task_capabilities=[
                "coding",
                "debugging",
                "extraction",
                "repo_analysis",
            ],
            tool_calling=CapabilitySupport(
                advertised=True,
                status=CapabilityVerificationStatus.UNVERIFIED,
            ),
            structured_output=CapabilitySupport(
                advertised=True,
                status=CapabilityVerificationStatus.UNVERIFIED,
            ),
            supported_runtimes=["ollama", "llama.cpp"],
            memory_estimate=MemoryEstimate(
                weights_ram_gb=8.1,
                kv_cache_gb_per_8k_ctx=1.0,
                recommended_system_ram_gb=16.0,
                recommended_vram_gb=10.0,
            ),
            hardware_compatibility=HardwareCompatibility(
                min_system_ram_gb=16.0,
                min_vram_gb=0.0,
                supports_cpu_inference=True,
                supports_igpu=True,
                supports_discrete_gpu=True,
                conservative_ram_headroom_gb=4.0,
                notes="Higher-precision 7B quantization for improved code accuracy.",
            ),
            known_limitations=[
                "Roughly 1.7x RAM footprint compared to Q4_K_M.",
                "Capabilities are unverified until local benchmark tests pass.",
            ],
        ),
        QwenModelProfile(
            model_id="qwen2.5-coder:14b",
            profile_version="1.0.0",
            qwen_family="qwen2.5-coder",
            qwen_version="2.5",
            parameter_size_b=14.0,
            quantization="Q4_K_M",
            context_capacity=32_768,
            tier="tier2_strong",
            task_capabilities=[
                "architecture",
                "coding",
                "debugging",
                "planning",
                "repo_analysis",
            ],
            tool_calling=CapabilitySupport(
                advertised=True,
                status=CapabilityVerificationStatus.UNVERIFIED,
            ),
            structured_output=CapabilitySupport(
                advertised=True,
                status=CapabilityVerificationStatus.UNVERIFIED,
            ),
            supported_runtimes=["ollama", "llama.cpp"],
            memory_estimate=MemoryEstimate(
                weights_ram_gb=9.0,
                kv_cache_gb_per_8k_ctx=1.4,
                recommended_system_ram_gb=24.0,
                recommended_vram_gb=12.0,
            ),
            hardware_compatibility=HardwareCompatibility(
                min_system_ram_gb=16.0,
                min_vram_gb=0.0,
                supports_cpu_inference=True,
                supports_igpu=True,
                supports_discrete_gpu=True,
                conservative_ram_headroom_gb=6.0,
                notes="Primary Tier-2 strong coding model for 32 GB RAM hosts (single loaded model policy).",
            ),
            known_limitations=[
                "Should not be co-loaded with another 14B model on 32 GB RAM machines.",
                "Slow tokens/sec on CPU/iGPU at >16k context.",
                "Capabilities are unverified until local benchmark tests pass.",
            ],
        ),
        QwenModelProfile(
            model_id="qwen2.5:14b",
            profile_version="1.0.0",
            qwen_family="qwen2.5",
            qwen_version="2.5",
            parameter_size_b=14.0,
            quantization="Q4_K_M",
            context_capacity=32_768,
            tier="tier2_strong",
            task_capabilities=[
                "architecture",
                "planning",
                "reasoning",
                "research_synthesis",
                "summarization",
            ],
            tool_calling=CapabilitySupport(
                advertised=True,
                status=CapabilityVerificationStatus.UNVERIFIED,
            ),
            structured_output=CapabilitySupport(
                advertised=True,
                status=CapabilityVerificationStatus.UNVERIFIED,
            ),
            supported_runtimes=["ollama", "llama.cpp"],
            memory_estimate=MemoryEstimate(
                weights_ram_gb=9.0,
                kv_cache_gb_per_8k_ctx=1.4,
                recommended_system_ram_gb=24.0,
                recommended_vram_gb=12.0,
            ),
            hardware_compatibility=HardwareCompatibility(
                min_system_ram_gb=16.0,
                min_vram_gb=0.0,
                supports_cpu_inference=True,
                supports_igpu=True,
                supports_discrete_gpu=True,
                conservative_ram_headroom_gb=6.0,
                notes="General reasoning and research synthesis Tier-2 model for 32 GB RAM hosts.",
            ),
            known_limitations=[
                "Should not be co-loaded with another 14B model on 32 GB RAM machines.",
                "Capabilities are unverified until local benchmark tests pass.",
            ],
        ),
    ]


def build_default_qwen_registry(
    *,
    config_path: str | Path | None = None,
    base_registry: ModelRegistry | None = None,
) -> QwenModelRegistry:
    """Build a QwenModelRegistry pre-populated with default profiles and optional config overrides."""
    registry = QwenModelRegistry(base_registry=base_registry)
    for profile in _default_qwen_profiles():
        registry.register(profile)
    if config_path is not None:
        registry.load_from_config(config_path, allow_overwrite_same_version=True)
    return registry
