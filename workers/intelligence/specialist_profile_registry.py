"""PR 1.6 (LM-02) — Specialist Profile Registry and Model Qualification Contracts.

Composes with ENVIOR's existing `QwenModelRegistry` (`workers.intelligence.qwen_model_registry`)
to manage versioned specialist profile contracts, per-model/per-profile qualification
records, threshold enforcement, eligible-model lookup, and reversible assignments.
"""

from __future__ import annotations

from datetime import UTC, datetime

from packages.common_models.specialist_profiles import (
    ModelQualificationRecord,
    ProfileAssignmentHistoryEntry,
    QualificationStatus,
    ResourceClass,
    SpecialistProfileContract,
    SpecialistProfileId,
)
from workers.intelligence.qwen_model_registry import QwenModelRegistry


def _parse_semver(version: str) -> tuple[int, int, int]:
    major, minor, patch = version.split(".")
    return (int(major), int(minor), int(patch))


def _bump_patch(version: str) -> str:
    major, minor, patch = _parse_semver(version)
    return f"{major}.{minor}.{patch + 1}"


class SpecialistProfileRegistry:
    """Versioned registry for specialist profile contracts and model qualifications."""

    def __init__(self, *, qwen_registry: QwenModelRegistry | None = None) -> None:
        self._qwen_registry = qwen_registry or QwenModelRegistry()
        self._profiles: dict[str, dict[str, SpecialistProfileContract]] = {}
        self._latest_version: dict[str, str] = {}
        self._qualifications: dict[tuple[str, str], list[ModelQualificationRecord]] = {}
        self._assignment_history: dict[str, list[ProfileAssignmentHistoryEntry]] = {}

    @property
    def qwen_registry(self) -> QwenModelRegistry:
        return self._qwen_registry

    def register_profile(
        self,
        contract: SpecialistProfileContract,
        *,
        allow_overwrite_same_version: bool = False,
        reason: str = "initial registration",
    ) -> SpecialistProfileContract:
        """Register a versioned SpecialistProfileContract."""
        pid = contract.profile_id
        ver = contract.qualification_version
        stored = contract.model_copy(deep=True)

        versions = self._profiles.setdefault(pid, {})
        if ver in versions and not allow_overwrite_same_version:
            raise ValueError(
                f"Specialist profile '{pid}' version '{ver}' is already registered. "
                "Increment qualification_version or pass allow_overwrite_same_version=True."
            )

        versions[ver] = stored
        current_latest = self._latest_version.get(pid)
        if current_latest is None or _parse_semver(ver) >= _parse_semver(current_latest):
            self._latest_version[pid] = ver

        self._assignment_history.setdefault(pid, []).append(
            ProfileAssignmentHistoryEntry(
                version=ver,
                profile_id=pid,
                primary_model_id=stored.primary_model_id,
                fallback_model_ids=list(stored.fallback_model_ids),
                qualification_status=stored.qualification_status,
                reason=reason,
            )
        )
        return stored

    def get_profile(
        self, profile_id: str, *, version: str | None = None
    ) -> SpecialistProfileContract | None:
        """Retrieve a specialist profile contract by ID and optional exact version."""
        pid = profile_id.strip()
        versions = self._profiles.get(pid)
        if not versions:
            return None
        target_ver = version.strip() if version else self._latest_version.get(pid)
        if not target_ver:
            return None
        return versions.get(target_ver)

    def list_profiles(self, *, enabled_only: bool = False) -> list[SpecialistProfileContract]:
        """Return the latest version of every registered specialist profile."""
        profiles = [
            self._profiles[pid][self._latest_version[pid]]
            for pid in sorted(self._latest_version.keys())
        ]
        if enabled_only:
            return [p for p in profiles if p.enabled]
        return profiles

    def list_versions(self, profile_id: str) -> list[str]:
        """List all registered versions for a profile_id in semver order."""
        versions = self._profiles.get(profile_id.strip(), {})
        return sorted(versions.keys(), key=_parse_semver)

    def record_qualification(
        self,
        record: ModelQualificationRecord,
    ) -> ModelQualificationRecord:
        """Record a versioned, model-specific qualification outcome for a profile.

        Enforces:
        - Profile must exist.
        - Model must be registered in `QwenModelRegistry`.
        - Unavailable models cannot be marked `qualified`.
        - Embedding profiles reject generative-only models without embedding capability.
        - Benchmark results failing profile thresholds cannot be marked `qualified`.
        """
        profile = self.get_profile(record.profile_id)
        if profile is None:
            raise KeyError(f"Specialist profile '{record.profile_id}' is not registered.")

        model_profile = self._qwen_registry.get(record.model_id)
        if model_profile is None:
            raise KeyError(
                f"Model '{record.model_id}' is not registered in QwenModelRegistry."
            )

        if record.qualification_status == QualificationStatus.QUALIFIED:
            if not model_profile.availability.is_runtime_available:
                raise ValueError(
                    f"Model '{record.model_id}' is not runtime-available "
                    f"(status={model_profile.availability.status}) and cannot be marked qualified."
                )

            if profile.is_embedding_profile and "embedding" not in model_profile.task_capabilities:
                raise ValueError(
                    f"Model '{record.model_id}' does not declare 'embedding' capability "
                    f"and cannot be qualified for embedding profile '{profile.profile_id}'."
                )

            if (
                record.quality_score is None
                or record.quality_score < profile.minimum_quality_threshold
            ):
                raise ValueError(
                    f"Model '{record.model_id}' quality_score={record.quality_score} is below "
                    f"profile '{profile.profile_id}' minimum_quality_threshold="
                    f"{profile.minimum_quality_threshold}."
                )

            if (
                profile.maximum_unsupported_claim_rate is not None
                and record.unsupported_claim_rate is not None
                and record.unsupported_claim_rate > profile.maximum_unsupported_claim_rate
            ):
                raise ValueError(
                    f"Model '{record.model_id}' unsupported_claim_rate="
                    f"{record.unsupported_claim_rate} exceeds profile "
                    f"'{profile.profile_id}' maximum_unsupported_claim_rate="
                    f"{profile.maximum_unsupported_claim_rate}."
                )

            if (
                profile.maximum_latency_target_ms is not None
                and record.latency_ms is not None
                and record.latency_ms > profile.maximum_latency_target_ms
            ):
                raise ValueError(
                    f"Model '{record.model_id}' latency_ms={record.latency_ms} exceeds profile "
                    f"'{profile.profile_id}' maximum_latency_target_ms="
                    f"{profile.maximum_latency_target_ms}."
                )

        stored = record.model_copy(deep=True)
        key = (stored.model_id, stored.profile_id)
        history = self._qualifications.setdefault(key, [])
        if any(existing.qualification_version == stored.qualification_version for existing in history):
            raise ValueError(
                f"Qualification version '{stored.qualification_version}' already exists for "
                f"model '{stored.model_id}' on profile '{stored.profile_id}'."
            )
        history.append(stored)
        return stored

    def get_qualification(
        self, model_id: str, profile_id: str
    ) -> ModelQualificationRecord | None:
        """Return the latest qualification record for a (model_id, profile_id) pair."""
        records = self._qualifications.get((model_id.strip(), profile_id.strip()))
        if not records:
            return None
        return records[-1]

    def list_qualifications_for_profile(self, profile_id: str) -> list[ModelQualificationRecord]:
        """Return the latest qualification record for every model evaluated on a profile."""
        pid = profile_id.strip()
        results: list[ModelQualificationRecord] = []
        for (_, rec_pid), history in sorted(self._qualifications.items()):
            if rec_pid == pid and history:
                results.append(history[-1])
        return results

    def list_qualifications_for_model(self, model_id: str) -> list[ModelQualificationRecord]:
        """Return the latest qualification record for a model across all profiles."""
        mid = model_id.strip()
        results: list[ModelQualificationRecord] = []
        for (rec_mid, _), history in sorted(self._qualifications.items()):
            if rec_mid == mid and history:
                results.append(history[-1])
        return results

    def get_eligible_models(self, profile_id: str) -> list[str]:
        """Return model IDs that are BOTH qualified for `profile_id` AND runtime-available."""
        profile = self.get_profile(profile_id)
        if profile is None or not profile.enabled:
            return []

        eligible: list[str] = []
        for record in self.list_qualifications_for_profile(profile_id):
            if record.qualification_status != QualificationStatus.QUALIFIED:
                continue
            model_profile = self._qwen_registry.get(record.model_id)
            if model_profile is None or not model_profile.availability.is_runtime_available:
                continue
            eligible.append(record.model_id)
        return eligible

    def assign_models(
        self,
        profile_id: str,
        *,
        primary_model_id: str | None,
        fallback_model_ids: list[str] | None = None,
        reason: str,
        benchmark_run_id: str | None = None,
    ) -> SpecialistProfileContract:
        """Create a new versioned profile contract assigning qualified primary/fallback models."""
        current = self.get_profile(profile_id)
        if current is None:
            raise KeyError(f"Specialist profile '{profile_id}' is not registered.")

        fallbacks = list(fallback_model_ids or [])
        eligible = set(self.get_eligible_models(profile_id))

        for candidate in ([primary_model_id] if primary_model_id else []) + fallbacks:
            if candidate not in eligible:
                raise ValueError(
                    f"Model '{candidate}' is not qualified and runtime-available for "
                    f"specialist profile '{profile_id}'."
                )

        new_version = _bump_patch(current.qualification_version)
        new_status = (
            QualificationStatus.QUALIFIED
            if primary_model_id is not None
            else QualificationStatus.CONFIGURED
        )
        updated = current.model_copy(
            update={
                "primary_model_id": primary_model_id,
                "fallback_model_ids": fallbacks,
                "qualification_status": new_status,
                "qualification_version": new_version,
                "last_evaluated_at": datetime.now(UTC),
            }
        )
        # Validate invariants (e.g. primary not in fallbacks)
        validated = SpecialistProfileContract.model_validate(updated.model_dump())

        self._profiles[profile_id][new_version] = validated
        self._latest_version[profile_id] = new_version
        self._assignment_history.setdefault(profile_id, []).append(
            ProfileAssignmentHistoryEntry(
                version=new_version,
                profile_id=profile_id,
                primary_model_id=validated.primary_model_id,
                fallback_model_ids=list(validated.fallback_model_ids),
                qualification_status=validated.qualification_status,
                benchmark_run_id=benchmark_run_id,
                reason=reason,
            )
        )
        return validated

    def rollback_assignment(
        self,
        profile_id: str,
        *,
        target_version: str,
        reason: str = "rollback to previous verified version",
    ) -> SpecialistProfileContract:
        """Roll back a specialist profile's model assignment to a prior registered version."""
        current = self.get_profile(profile_id)
        if current is None:
            raise KeyError(f"Specialist profile '{profile_id}' is not registered.")

        target = self.get_profile(profile_id, version=target_version)
        if target is None:
            raise KeyError(
                f"Version '{target_version}' not found for specialist profile '{profile_id}'."
            )

        new_version = _bump_patch(current.qualification_version)
        restored = target.model_copy(
            update={
                "qualification_version": new_version,
                "last_evaluated_at": datetime.now(UTC),
            }
        )
        self._profiles[profile_id][new_version] = restored
        self._latest_version[profile_id] = new_version
        self._assignment_history.setdefault(profile_id, []).append(
            ProfileAssignmentHistoryEntry(
                version=new_version,
                profile_id=profile_id,
                primary_model_id=restored.primary_model_id,
                fallback_model_ids=list(restored.fallback_model_ids),
                qualification_status=restored.qualification_status,
                reason=f"{reason} (restored from {target_version})",
            )
        )
        return restored

    def get_assignment_history(self, profile_id: str) -> list[ProfileAssignmentHistoryEntry]:
        """Return the ordered assignment history for a specialist profile."""
        return list(self._assignment_history.get(profile_id.strip(), []))


def build_default_specialist_profiles() -> list[SpecialistProfileContract]:
    """Return the eight initial specialist profile contracts (unqualified until benchmarked)."""
    return [
        SpecialistProfileContract(
            profile_id=SpecialistProfileId.COORDINATOR_TASK_PLANNING,
            display_name="Coordinator / Task Planning",
            description=(
                "Classify user intent, propose task decomposition, identify dependencies, "
                "produce structured routing hints, and summarize task status."
            ),
            task_categories=["intent_classification", "task_decomposition", "routing_hints"],
            required_capabilities=["structured_output", "reasoning"],
            input_schema={"type": "object", "required": ["objective"]},
            output_schema={"type": "object", "required": ["intent", "tasks", "dependencies"]},
            evaluation_suite_id="suite-coordinator-v1",
            minimum_quality_threshold=0.80,
            maximum_unsupported_claim_rate=0.05,
            maximum_latency_target_ms=8000,
            maximum_context_requirement=16384,
            resource_class=ResourceClass.LIGHTWEIGHT,
            known_limitations=[
                "Must not independently authorize sensitive actions or replace deterministic workflow validation."
            ],
        ),
        SpecialistProfileContract(
            profile_id=SpecialistProfileId.RESEARCH_SYNTHESIS,
            display_name="Research and Synthesis",
            description=(
                "Summarize retrieved research, compare sources, identify agreement and "
                "contradictions, extract evidence-backed findings, and preserve source attribution."
            ),
            task_categories=["research_synthesis", "source_comparison", "contradiction_detection"],
            required_capabilities=["long_context", "citation_attribution"],
            input_schema={"type": "object", "required": ["query", "sources"]},
            output_schema={"type": "object", "required": ["findings", "citations"]},
            evaluation_suite_id="suite-research-synthesis-v1",
            minimum_quality_threshold=0.82,
            maximum_unsupported_claim_rate=0.03,
            maximum_latency_target_ms=15000,
            maximum_context_requirement=32768,
            resource_class=ResourceClass.STANDARD,
            known_limitations=[
                "Must not invent sources or treat search snippets as verified facts."
            ],
        ),
        SpecialistProfileContract(
            profile_id=SpecialistProfileId.CODING_IMPLEMENTATION,
            display_name="Coding and Implementation",
            description=(
                "Generate code changes, implement defined requirements, refactor within "
                "assigned scope, produce implementation notes, and suggest tests."
            ),
            task_categories=["code_generation", "refactoring", "test_authoring"],
            required_capabilities=["coding", "structured_output"],
            input_schema={"type": "object", "required": ["specification", "context_files"]},
            output_schema={"type": "object", "required": ["changes", "tests"]},
            evaluation_suite_id="suite-coding-implementation-v1",
            minimum_quality_threshold=0.85,
            maximum_unsupported_claim_rate=0.05,
            maximum_latency_target_ms=25000,
            maximum_context_requirement=32768,
            resource_class=ResourceClass.HEAVY,
            known_limitations=[
                "A successful generation response is not equivalent to a verified implementation; tests must pass."
            ],
        ),
        SpecialistProfileContract(
            profile_id=SpecialistProfileId.REPO_ARCHITECTURE_ANALYSIS,
            display_name="Repository and Architecture Analysis",
            description=(
                "Explain repository structure, identify dependencies and interfaces, map data "
                "and control flow, extract architecture and capabilities, and identify integration points."
            ),
            task_categories=["repo_analysis", "dependency_mapping", "architecture_extraction"],
            required_capabilities=["long_context", "code_comprehension"],
            input_schema={"type": "object", "required": ["repo_manifest", "question"]},
            output_schema={"type": "object", "required": ["components", "dependencies"]},
            evaluation_suite_id="suite-repo-architecture-v1",
            minimum_quality_threshold=0.82,
            maximum_unsupported_claim_rate=0.03,
            maximum_latency_target_ms=20000,
            maximum_context_requirement=32768,
            resource_class=ResourceClass.STANDARD,
            known_limitations=[
                "File and symbol references must be grounded in actual repository artifacts."
            ],
        ),
        SpecialistProfileContract(
            profile_id=SpecialistProfileId.DEBUGGING_REPAIR,
            display_name="Debugging and Repair",
            description=(
                "Interpret logs and stack traces, localize defects, propose minimal repairs, "
                "analyze failed tests, and explain likely root causes."
            ),
            task_categories=["defect_localization", "patch_repair", "test_failure_analysis"],
            required_capabilities=["coding", "debugging"],
            input_schema={"type": "object", "required": ["error_trace", "relevant_code"]},
            output_schema={"type": "object", "required": ["root_cause", "minimal_patch"]},
            evaluation_suite_id="suite-debugging-repair-v1",
            minimum_quality_threshold=0.85,
            maximum_unsupported_claim_rate=0.05,
            maximum_latency_target_ms=20000,
            maximum_context_requirement=32768,
            resource_class=ResourceClass.HEAVY,
            known_limitations=[
                "Proposed repairs must be validated by deterministic test execution."
            ],
        ),
        SpecialistProfileContract(
            profile_id=SpecialistProfileId.STRUCTURED_EXTRACTION,
            display_name="Structured Extraction and Classification",
            description=(
                "Extract entities and metadata, normalize fields, classify records, produce "
                "strict JSON/schema outputs, and identify missing or ambiguous fields."
            ),
            task_categories=["entity_extraction", "classification", "normalization"],
            required_capabilities=["structured_output"],
            input_schema={"type": "object", "required": ["text", "target_schema"]},
            output_schema={"type": "object", "required": ["extracted", "missing_fields"]},
            evaluation_suite_id="suite-structured-extraction-v1",
            minimum_quality_threshold=0.88,
            maximum_unsupported_claim_rate=0.02,
            maximum_latency_target_ms=5000,
            maximum_context_requirement=8192,
            resource_class=ResourceClass.LIGHTWEIGHT,
            known_limitations=[
                "Must report missing or ambiguous fields rather than hallucinating values."
            ],
        ),
        SpecialistProfileContract(
            profile_id=SpecialistProfileId.REVIEW_CRITIQUE,
            display_name="Review and Critique",
            description=(
                "Review implementation against requirements, identify defects and missing "
                "behavior, review architecture and security boundaries, and produce prioritized findings."
            ),
            task_categories=["code_review", "security_review", "requirement_verification"],
            required_capabilities=["coding", "reasoning", "structured_output"],
            input_schema={"type": "object", "required": ["requirements", "diff"]},
            output_schema={"type": "object", "required": ["findings", "severity_summary"]},
            evaluation_suite_id="suite-review-critique-v1",
            minimum_quality_threshold=0.85,
            maximum_unsupported_claim_rate=0.03,
            maximum_latency_target_ms=20000,
            maximum_context_requirement=32768,
            resource_class=ResourceClass.STANDARD,
            known_limitations=[
                "Using the same model weights as the implementation author is not fully independent verification."
            ],
        ),
        SpecialistProfileContract(
            profile_id=SpecialistProfileId.EMBEDDING_RETRIEVAL,
            display_name="Embedding and Retrieval",
            description=(
                "Generate embeddings and support semantic retrieval, ranking, and similarity search."
            ),
            task_categories=["embedding_generation", "semantic_retrieval", "ranking"],
            required_capabilities=["embedding"],
            input_schema={"type": "object", "required": ["texts"]},
            output_schema={"type": "object", "required": ["vectors", "dimensions"]},
            evaluation_suite_id="suite-embedding-retrieval-v1",
            minimum_quality_threshold=0.80,
            maximum_unsupported_claim_rate=None,
            maximum_latency_target_ms=2000,
            maximum_context_requirement=8192,
            resource_class=ResourceClass.EMBEDDING,
            is_embedding_profile=True,
            known_limitations=[
                "Distinct inference task, not a chat-agent persona; generative models must not be mislabeled as embedding specialists."
            ],
        ),
    ]


def create_default_specialist_profile_registry(
    qwen_registry: QwenModelRegistry | None = None,
) -> SpecialistProfileRegistry:
    """Build a SpecialistProfileRegistry pre-populated with the 8 default profile contracts."""
    registry = SpecialistProfileRegistry(qwen_registry=qwen_registry)
    for contract in build_default_specialist_profiles():
        registry.register_profile(contract, reason="default LM-02 specialist profile contract")
    return registry
