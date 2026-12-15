"""PR 1.5 — Phase 1 — Model Specialization Foundations.

Implements:
- SpecialistProfileRegistry: versioned, reversible specialist profile contracts
  and model-to-profile qualification assignments.
- SpecialistQualificationHarness: held-out benchmark evaluation and threshold-gated
  qualification connecting QwenModelRegistry and LocalInferenceAdapter.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from packages.common_models.local_inference import InferenceRequest
from packages.common_models.local_model_benchmark import BenchmarkTask
from packages.common_models.model_specialization import (
    QualificationRecord,
    QualificationStatus,
    SpecialistBenchmarkResult,
    SpecialistBenchmarkSuite,
    SpecialistProfile,
    build_default_specialist_profiles,
)
from packages.common_models.qwen_model_registry import (
    QwenModelProfile,
    RuntimeAvailabilityStatus,
)
from workers.intelligence.qwen_inference_adapter import LocalInferenceAdapter
from workers.intelligence.qwen_model_registry import QwenModelRegistry


def _parse_semver(version: str) -> tuple[int, int, int]:
    major, minor, patch = version.split(".")
    return (int(major), int(minor), int(patch))


def _bump_patch(version: str) -> str:
    major, minor, patch = _parse_semver(version)
    return f"{major}.{minor}.{patch + 1}"


def _model_supports_capability(model: QwenModelProfile, capability: str) -> bool:
    cap = capability.strip().lower()
    if cap in ("tool_use", "tool_calling"):
        return model.tool_calling.advertised or "tool_calling" in model.task_capabilities
    if cap == "structured_output":
        return (
            model.structured_output.advertised
            or "structured_output" in model.task_capabilities
        )
    if cap == "embeddings":
        return "embeddings" in model.task_capabilities or "embedding" in model.model_id.lower()
    return cap in model.task_capabilities


class SpecialistProfileRegistry:
    """Versioned registry for SpecialistProfile contracts and reversible assignments."""

    def __init__(self, *, model_registry: QwenModelRegistry | None = None) -> None:
        self._model_registry = model_registry
        self._versions: dict[str, dict[str, SpecialistProfile]] = {}
        self._latest_version: dict[str, str] = {}
        self._qualification_history: dict[str, list[QualificationRecord]] = {}

    def seed_default_profiles(self) -> list[SpecialistProfile]:
        """Register the 8 required initial specialist profiles (all unqualified)."""
        seeded: list[SpecialistProfile] = []
        for profile in build_default_specialist_profiles():
            if self.get(profile.profile_id) is None:
                seeded.append(self.register(profile))
        return seeded

    def register(
        self,
        profile: SpecialistProfile,
        *,
        allow_overwrite_same_version: bool = False,
    ) -> SpecialistProfile:
        """Register a versioned SpecialistProfile contract."""
        pid = profile.profile_id.strip()
        ver = profile.qualification_version
        stored = profile.model_copy(deep=True)

        versions = self._versions.setdefault(pid, {})
        if ver in versions and not allow_overwrite_same_version:
            raise ValueError(
                f"SpecialistProfile '{pid}' version '{ver}' is already registered. "
                "Increment qualification_version or pass allow_overwrite_same_version=True."
            )

        versions[ver] = stored
        current_latest = self._latest_version.get(pid)
        if current_latest is None or _parse_semver(ver) >= _parse_semver(current_latest):
            self._latest_version[pid] = ver
        return stored

    def get(
        self, profile_id: str, *, version: str | None = None
    ) -> SpecialistProfile | None:
        """Fetch a SpecialistProfile by ID and optional exact version."""
        pid = profile_id.strip()
        versions = self._versions.get(pid)
        if not versions:
            return None
        target_ver = version.strip() if version else self._latest_version.get(pid)
        if not target_ver:
            return None
        return versions.get(target_ver)

    def list_versions(self, profile_id: str) -> list[str]:
        """Return all registered qualification versions for a profile in semver order."""
        versions = self._versions.get(profile_id.strip(), {})
        return sorted(versions.keys(), key=_parse_semver)

    def list_all(self) -> list[SpecialistProfile]:
        """Return the latest version of every registered specialist profile."""
        return [
            self._versions[pid][self._latest_version[pid]]
            for pid in sorted(self._latest_version.keys())
        ]

    def get_qualification_history(self, profile_id: str) -> list[QualificationRecord]:
        """Return chronological qualification records for a profile."""
        return list(self._qualification_history.get(profile_id.strip(), []))

    def is_model_qualified_for_profile(self, model_id: str, profile_id: str) -> bool:
        """Return True iff the model has a passing qualification record for this profile."""
        records = self._qualification_history.get(profile_id.strip(), [])
        for rec in reversed(records):
            if rec.model_id == model_id:
                return rec.passed and rec.status == QualificationStatus.QUALIFIED
        return False

    def record_qualification(
        self,
        record: QualificationRecord,
        *,
        promote_as_primary: bool = True,
    ) -> SpecialistProfile:
        """Persist a qualification record and update the profile version atomically."""
        profile = self.get(record.profile_id)
        if profile is None:
            raise KeyError(f"SpecialistProfile '{record.profile_id}' is not registered.")

        self._qualification_history.setdefault(record.profile_id, []).append(record)

        updated = profile.model_copy(deep=True)
        updated.qualification_version = _bump_patch(profile.qualification_version)
        updated.last_evaluated_at = record.evaluated_at

        if record.passed:
            updated.qualification_status = QualificationStatus.QUALIFIED
            if promote_as_primary:
                if (
                    profile.primary_model_id
                    and profile.primary_model_id != record.model_id
                    and profile.primary_model_id not in updated.fallback_model_ids
                ):
                    updated.fallback_model_ids.insert(0, profile.primary_model_id)
                updated.primary_model_id = record.model_id
        else:
            # Failed benchmark never promotes a model to production primary.
            if updated.primary_model_id == record.model_id:
                updated.qualification_status = QualificationStatus.DEGRADED
            elif updated.primary_model_id is None:
                updated.qualification_status = QualificationStatus.CONFIGURED

        return self.register(updated)

    def rollback_assignment(self, profile_id: str) -> SpecialistProfile:
        """Revert a specialist profile to its previous versioned assignment."""
        versions = self.list_versions(profile_id)
        if len(versions) < 2:
            raise ValueError(
                f"SpecialistProfile '{profile_id}' has no previous version to roll back to."
            )
        prev_ver = versions[-2]
        prev_profile = self._versions[profile_id][prev_ver]
        restored = prev_profile.model_copy(deep=True)
        restored.qualification_version = _bump_patch(versions[-1])
        restored.last_evaluated_at = datetime.now(UTC)
        return self.register(restored)


TaskRunner = Callable[[str, BenchmarkTask], tuple[str, float, float | None]]


def _default_score_task(task: BenchmarkTask, output: str) -> bool:
    """Deterministic scoring for benchmark task outputs."""
    text = output.strip().lower()
    if not text:
        return False
    for kw in task.expected_keywords:
        if kw.lower() not in text:
            return False
    for key in task.expected_schema_keys:
        if f'"{key.lower()}"' not in text and key.lower() not in text:
            return False
    return not (task.expected_tool and task.expected_tool.lower() not in text)


class SpecialistQualificationHarness:
    """Runs held-out benchmark suites to qualify Qwen models for specialist profiles."""

    def __init__(
        self,
        *,
        model_registry: QwenModelRegistry,
        profile_registry: SpecialistProfileRegistry,
        adapter: LocalInferenceAdapter | None = None,
    ) -> None:
        self._model_registry = model_registry
        self._profile_registry = profile_registry
        self._adapter = adapter

    def _run_via_adapter(
        self, model_id: str, task: BenchmarkTask
    ) -> tuple[str, float, float | None]:
        if self._adapter is None:
            raise RuntimeError(
                "No LocalInferenceAdapter or custom task runner configured."
            )
        start = time.perf_counter()
        resp = self._adapter.infer(
            InferenceRequest(
                model=model_id,
                prompt=task.prompt,
                max_tokens=task.max_tokens,
            )
        )
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        return resp.output, elapsed_ms, None

    def evaluate_model_for_profile(
        self,
        *,
        model_id: str,
        profile_id: str,
        suite: SpecialistBenchmarkSuite,
        runner: TaskRunner | None = None,
        promote_on_pass: bool = True,
    ) -> tuple[SpecialistBenchmarkResult, QualificationRecord]:
        """Evaluate a registered, available Qwen model against a held-out profile suite."""
        model = self._model_registry.get(model_id)
        if model is None:
            raise ValueError(f"Model '{model_id}' is not registered in QwenModelRegistry.")

        if model.availability.status != RuntimeAvailabilityStatus.AVAILABLE:
            raise ValueError(
                f"Model '{model_id}' is not runtime-available "
                f"(status={model.availability.status}); unavailable models cannot be qualified."
            )

        profile = self._profile_registry.get(profile_id)
        if profile is None:
            raise KeyError(f"SpecialistProfile '{profile_id}' is not registered.")

        if suite.profile_id != profile_id:
            raise ValueError(
                f"Suite '{suite.suite_id}' targets profile '{suite.profile_id}', "
                f"not '{profile_id}'."
            )

        if not suite.held_out:
            raise ValueError(
                f"Suite '{suite.suite_id}' is not marked held_out=True; "
                "qualification requires held-out evaluation cases."
            )

        missing_caps = [
            cap
            for cap in profile.required_capabilities
            if not _model_supports_capability(model, cap)
        ]
        if missing_caps:
            raise ValueError(
                f"Model '{model_id}' lacks required capabilities for profile "
                f"'{profile_id}': {', '.join(missing_caps)}."
            )

        execute_task = runner or self._run_via_adapter
        tasks_passed = 0
        latencies_ms: list[float] = []
        claim_rates: list[float] = []

        for task in suite.tasks:
            output, latency_ms, claim_rate = execute_task(model_id, task)
            latencies_ms.append(max(0.0, latency_ms))
            if claim_rate is not None:
                claim_rates.append(claim_rate)
            if _default_score_task(task, output):
                tasks_passed += 1

        total = len(suite.tasks)
        quality_score = round(tasks_passed / total, 4)
        avg_latency_ms = round(sum(latencies_ms) / total, 2)
        unsupported_claim_rate = (
            round(sum(claim_rates) / len(claim_rates), 4) if claim_rates else None
        )

        failure_reasons: list[str] = []
        min_threshold = max(profile.minimum_quality_threshold, suite.minimum_threshold)
        if quality_score < min_threshold:
            failure_reasons.append(
                f"quality_score {quality_score:.4f} < minimum_threshold {min_threshold:.4f}"
            )
        if (
            profile.maximum_unsupported_claim_rate is not None
            and unsupported_claim_rate is not None
            and unsupported_claim_rate > profile.maximum_unsupported_claim_rate
        ):
            failure_reasons.append(
                f"unsupported_claim_rate {unsupported_claim_rate:.4f} > "
                f"max {profile.maximum_unsupported_claim_rate:.4f}"
            )
        if (
            profile.maximum_latency_target is not None
            and avg_latency_ms > profile.maximum_latency_target
        ):
            failure_reasons.append(
                f"avg_latency_ms {avg_latency_ms:.2f} > "
                f"target {profile.maximum_latency_target:.2f}"
            )

        passed = len(failure_reasons) == 0
        run_id = f"bench-{uuid.uuid4().hex[:12]}"
        now = datetime.now(UTC)

        result = SpecialistBenchmarkResult(
            run_id=run_id,
            suite_id=suite.suite_id,
            profile_id=profile_id,
            model_id=model_id,
            dataset_version=suite.dataset_version,
            tasks_total=total,
            tasks_passed=tasks_passed,
            quality_score=quality_score,
            unsupported_claim_rate=unsupported_claim_rate,
            avg_latency_ms=avg_latency_ms,
            passed_thresholds=passed,
            failure_reasons=failure_reasons,
            evaluated_at=now,
        )

        record = QualificationRecord(
            record_id=f"qual-{uuid.uuid4().hex[:12]}",
            profile_id=profile_id,
            model_id=model_id,
            benchmark_run_id=run_id,
            suite_id=suite.suite_id,
            dataset_version=suite.dataset_version,
            qualification_version=_bump_patch(profile.qualification_version),
            quality_score=quality_score,
            unsupported_claim_rate=unsupported_claim_rate,
            avg_latency_ms=avg_latency_ms,
            passed=passed,
            status=(
                QualificationStatus.QUALIFIED if passed else QualificationStatus.DEGRADED
            ),
            previous_primary_model_id=profile.primary_model_id,
            evaluated_at=now,
            notes="; ".join(failure_reasons) if failure_reasons else "Passed all thresholds.",
        )

        self._profile_registry.record_qualification(
            record, promote_as_primary=promote_on_pass
        )
        return result, record
