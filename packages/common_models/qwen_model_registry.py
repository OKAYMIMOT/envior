"""PR IA-05 — Qwen Model Registry & Capability Profiles Pydantic data models.

Reuses ENVIOR L3-verified data-model and API patterns:
- instructor-data-models / instructor-api-subsystem / instructor-container-blueprint
- openai-swarm-data-models / qdrant-client-data-models
- resend-python-container-blueprint / unleash-client-python-container-blueprint
- stripe-python-api-subsystem
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Validated Pydantic v2 capability profile, hardware, and benchmark schemas",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI control-plane registration, discovery, and compatibility endpoints",
    },
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Containerized runtime compatibility contract for local Qwen model workers",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Typed capability-profile handoff payloads shared by orchestrator and subagents",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Structured filterable metadata schemas for model profile discovery",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Configuration-driven variant and quantization profile toggles",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Resource/memory accounting and cost-metadata alignment with ModelRegistry",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Structured runtime-availability and probe error reporting contracts",
    },
}

_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")
_QUANTIZATION_RE = re.compile(
    r"^(?:Q[2-8]_(?:0|1|K(?:_[SML])?)|IQ[1-4]_(?:XS|XXS|NL|S|M)|FP16|BF16|FP32|INT4|INT8|AWQ|GPTQ|GGUF)$",
    re.IGNORECASE,
)


class CapabilityVerificationStatus(StrEnum):
    """Verification state for a model capability (advertised != proven)."""

    UNVERIFIED = "unverified"
    VERIFIED = "verified"
    FAILED = "failed"
    UNSUPPORTED = "unsupported"


class RuntimeAvailabilityStatus(StrEnum):
    """Runtime availability state, distinct from registry presence."""

    UNKNOWN = "unknown"
    AVAILABLE = "available"
    NOT_INSTALLED = "not_installed"
    RUNTIME_UNREACHABLE = "runtime_unreachable"
    UNHEALTHY = "unhealthy"


class CapabilitySupport(BaseModel):
    """Tracks whether a capability is advertised AND locally verified as working."""

    advertised: bool = False
    status: CapabilityVerificationStatus = CapabilityVerificationStatus.UNVERIFIED
    verified_at: datetime | None = None
    evidence: str | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def _enforce_unsupported_invariant(self) -> CapabilitySupport:
        if not self.advertised:
            if self.status == CapabilityVerificationStatus.VERIFIED:
                raise ValueError(
                    "An unadvertised/unsupported capability cannot be marked as verified."
                )
            self.status = CapabilityVerificationStatus.UNSUPPORTED
        return self

    @property
    def is_working(self) -> bool:
        """True only when advertised AND locally verified."""
        return self.advertised and self.status == CapabilityVerificationStatus.VERIFIED


class MemoryEstimate(BaseModel):
    """Memory footprint estimate for a Qwen model variant and quantization."""

    weights_ram_gb: float = Field(gt=0.0)
    kv_cache_gb_per_8k_ctx: float = Field(default=0.5, ge=0.0)
    recommended_system_ram_gb: float = Field(gt=0.0)
    recommended_vram_gb: float | None = Field(default=None, ge=0.0)

    def estimate_total_ram_gb(self, context_tokens: int) -> float:
        """Estimate total RAM (weights + KV cache) required at a given context length."""
        if context_tokens <= 0:
            raise ValueError("context_tokens must be positive.")
        kv_gb = (context_tokens / 8192.0) * self.kv_cache_gb_per_8k_ctx
        return round(self.weights_ram_gb + kv_gb, 3)


class HardwareProfile(BaseModel):
    """Host machine hardware profile for compatibility checks."""

    name: str = Field(default="local-workstation", min_length=1)
    total_ram_gb: float = Field(gt=0.0)
    available_ram_gb: float = Field(gt=0.0)
    gpu_name: str | None = None
    vram_gb: float = Field(default=0.0, ge=0.0)
    is_integrated_gpu: bool = False
    cpu_only: bool = False

    @model_validator(mode="after")
    def _validate_ram_bounds(self) -> HardwareProfile:
        if self.available_ram_gb > self.total_ram_gb:
            raise ValueError("available_ram_gb cannot exceed total_ram_gb.")
        return self


class HardwareCompatibility(BaseModel):
    """Hardware compatibility requirements for running a Qwen variant safely."""

    min_system_ram_gb: float = Field(gt=0.0)
    min_vram_gb: float = Field(default=0.0, ge=0.0)
    supports_cpu_inference: bool = True
    supports_igpu: bool = True
    supports_discrete_gpu: bool = True
    conservative_ram_headroom_gb: float = Field(default=4.0, ge=0.0)
    notes: str = ""


class BenchmarkRecord(BaseModel):
    """Measured benchmark result for a Qwen model on specific hardware."""

    benchmark_id: str = Field(min_length=1)
    suite_name: str = Field(default="local-qwen-baseline", min_length=1)
    hardware_profile: str = Field(min_length=1)
    measured_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    tokens_per_second: float | None = Field(default=None, ge=0.0)
    ttft_ms: float | None = Field(default=None, ge=0.0)
    avg_latency_ms: float | None = Field(default=None, ge=0.0)
    schema_validity_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    tool_call_accuracy: float | None = Field(default=None, ge=0.0, le=1.0)
    task_success_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    memory_peak_gb: float | None = Field(default=None, ge=0.0)
    passed: bool = False
    notes: str = ""


class RuntimeAvailability(BaseModel):
    """Distinguishes registry presence from live runtime availability."""

    registered: bool = True
    runtime: str = Field(default="ollama", min_length=1)
    runtime_reachable: bool = False
    installed: bool = False
    loaded: bool = False
    status: RuntimeAvailabilityStatus = RuntimeAvailabilityStatus.UNKNOWN
    last_checked_at: datetime | None = None
    error: str | None = None

    @property
    def is_runtime_available(self) -> bool:
        """True only when runtime is reachable, model is installed, and status is available."""
        return (
            self.runtime_reachable
            and self.installed
            and self.status == RuntimeAvailabilityStatus.AVAILABLE
        )


class QwenModelProfile(BaseModel):
    """Versioned capability and hardware profile for a local Qwen model variant."""

    model_id: str = Field(min_length=1)
    profile_version: str = Field(default="1.0.0")
    qwen_family: str = Field(min_length=1)
    qwen_version: str = Field(min_length=1)
    parameter_size_b: float = Field(gt=0.0)
    quantization: str = Field(min_length=1)
    context_capacity: int = Field(gt=0)
    tier: Literal["tier1_small", "tier2_strong", "tier3_escalation"] = "tier1_small"
    task_capabilities: list[str] = Field(default_factory=list)
    tool_calling: CapabilitySupport = Field(default_factory=CapabilitySupport)
    structured_output: CapabilitySupport = Field(default_factory=CapabilitySupport)
    supported_runtimes: list[str] = Field(default_factory=lambda: ["ollama"], min_length=1)
    memory_estimate: MemoryEstimate
    hardware_compatibility: HardwareCompatibility
    benchmark_results: list[BenchmarkRecord] = Field(default_factory=list)
    availability: RuntimeAvailability = Field(default_factory=RuntimeAvailability)
    known_limitations: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("model_id")
    @classmethod
    def _validate_qwen_model_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("model_id must be non-empty.")
        if "qwen" not in cleaned.lower():
            raise ValueError(
                f"Model '{cleaned}' is not a Qwen model. Only the Qwen local model family is permitted."
            )
        return cleaned

    @field_validator("qwen_family")
    @classmethod
    def _validate_qwen_family(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not cleaned.startswith("qwen"):
            raise ValueError(
                f"qwen_family '{value}' must belong to the Qwen family (start with 'qwen')."
            )
        return cleaned

    @field_validator("profile_version")
    @classmethod
    def _validate_semver(cls, value: str) -> str:
        cleaned = value.strip()
        if not _SEMVER_RE.match(cleaned):
            raise ValueError(f"profile_version '{value}' must follow MAJOR.MINOR.PATCH semver.")
        return cleaned

    @field_validator("quantization")
    @classmethod
    def _validate_quantization(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not _QUANTIZATION_RE.match(cleaned):
            raise ValueError(
                f"Unsupported quantization '{value}'. Expected formats like Q4_K_M, Q5_K_M, Q8_0, FP16, BF16."
            )
        return cleaned

    @field_validator("supported_runtimes")
    @classmethod
    def _normalize_runtimes(cls, value: list[str]) -> list[str]:
        normalized = sorted({r.strip().lower() for r in value if r and r.strip()})
        if not normalized:
            raise ValueError("supported_runtimes must contain at least one runtime.")
        return normalized

    @field_validator("task_capabilities")
    @classmethod
    def _normalize_task_capabilities(cls, value: list[str]) -> list[str]:
        return sorted({c.strip().lower() for c in value if c and c.strip()})

    def working_capabilities(self) -> dict[str, bool]:
        """Return only proven, locally verified capability flags."""
        return {
            "tool_calling": self.tool_calling.is_working,
            "structured_output": self.structured_output.is_working,
        }

    def to_public_capability_summary(self) -> dict[str, Any]:
        """Serialize capability state without advertising unsupported or unverified features as working."""
        caps = {
            "tool_calling": self.tool_calling,
            "structured_output": self.structured_output,
        }
        verified_working = sorted(name for name, cap in caps.items() if cap.is_working)
        unverified = sorted(
            name
            for name, cap in caps.items()
            if cap.advertised and cap.status == CapabilityVerificationStatus.UNVERIFIED
        )
        failed = sorted(
            name
            for name, cap in caps.items()
            if cap.status == CapabilityVerificationStatus.FAILED
        )
        unsupported = sorted(
            name
            for name, cap in caps.items()
            if not cap.advertised or cap.status == CapabilityVerificationStatus.UNSUPPORTED
        )
        return {
            "model_id": self.model_id,
            "profile_version": self.profile_version,
            "registered": self.availability.registered,
            "runtime_available": self.availability.is_runtime_available,
            "runtime_status": self.availability.status.value,
            "verified_working_capabilities": verified_working,
            "unverified_capabilities": unverified,
            "failed_capabilities": failed,
            "unsupported_capabilities": unsupported,
            "known_limitations": list(self.known_limitations),
        }

    def check_hardware_compatibility(
        self,
        hardware: HardwareProfile,
        *,
        context_tokens: int | None = None,
    ) -> tuple[bool, list[str]]:
        """Evaluate whether this Qwen model can run safely on the given hardware profile."""
        reasons: list[str] = []
        ctx = context_tokens if context_tokens is not None else min(self.context_capacity, 8192)
        if ctx > self.context_capacity:
            reasons.append(
                f"Requested context ({ctx}) exceeds model context_capacity ({self.context_capacity})."
            )

        estimated_ram = self.memory_estimate.estimate_total_ram_gb(max(1, ctx))
        required_ram = max(
            self.hardware_compatibility.min_system_ram_gb,
            estimated_ram + self.hardware_compatibility.conservative_ram_headroom_gb,
        )
        if hardware.total_ram_gb < self.hardware_compatibility.min_system_ram_gb:
            reasons.append(
                f"System RAM ({hardware.total_ram_gb} GB) is below minimum ({self.hardware_compatibility.min_system_ram_gb} GB)."
            )
        if hardware.available_ram_gb < required_ram:
            reasons.append(
                f"Available RAM ({hardware.available_ram_gb} GB) is below safe requirement "
                f"({round(required_ram, 2)} GB including {self.hardware_compatibility.conservative_ram_headroom_gb} GB headroom)."
            )

        if hardware.cpu_only and not self.hardware_compatibility.supports_cpu_inference:
            reasons.append("Model profile does not support CPU-only inference.")
        elif hardware.is_integrated_gpu and not self.hardware_compatibility.supports_igpu:
            reasons.append("Model profile does not support integrated GPU execution.")
        elif (
            not hardware.cpu_only
            and not hardware.is_integrated_gpu
            and hardware.vram_gb < self.hardware_compatibility.min_vram_gb
        ):
            reasons.append(
                f"GPU VRAM ({hardware.vram_gb} GB) is below minimum ({self.hardware_compatibility.min_vram_gb} GB)."
            )

        return (len(reasons) == 0, reasons)


class AvailabilityUpdateRequest(BaseModel):
    """API request payload for updating runtime availability of a registered Qwen model."""

    runtime: str = Field(default="ollama", min_length=1)
    runtime_reachable: bool
    installed: bool
    loaded: bool = False
    error: str | None = None


class HardwareCompatibilityRequest(BaseModel):
    """API request payload for checking compatibility against host hardware."""

    hardware: HardwareProfile
    context_tokens: int | None = Field(default=None, gt=0)
