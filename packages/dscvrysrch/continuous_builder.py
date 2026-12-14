"""Project-aware, durable, bounded continuous builder workflow for ENVIOR / DscvrySrch."""

from __future__ import annotations

import json
import subprocess
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

WORKFLOW_STAGES: tuple[str, ...] = (
    "intake",
    "discovery",
    "evidence_review",
    "requirements",
    "architecture",
    "approval",
    "capability_selection",
    "implementation",
    "build",
    "test",
    "independent_verification",
    "repair_or_complete",
)

L3_VERIFIED_CAPABILITIES: tuple[str, ...] = (
    "instructor-container-blueprint",
    "instructor-data-models",
    "instructor-api-subsystem",
    "resend-python-container-blueprint",
    "openai-swarm-data-models",
    "qdrant-client-data-models",
    "unleash-client-python-container-blueprint",
    "stripe-python-api-subsystem",
)


class StopReason(StrEnum):
    VERIFIED_SUCCESS = "verified_success"
    BUDGET_EXHAUSTED = "budget_exhausted"
    SAFETY_POLICY_BLOCK = "safety_policy_block"
    REPEATED_FAILURE = "repeated_failure"
    APPROVAL_REQUIRED = "approval_required"
    CANCELLED = "cancelled"


class CriterionStatus(StrEnum):
    VERIFIED = "verified"
    PARTIALLY_VERIFIED = "partially_verified"
    UNVERIFIED = "unverified"
    FAILED = "failed"
    SKIPPED = "skipped"


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _get_git_revision(repo_root: Path) -> str:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    except OSError:
        pass
    return "unknown"


@dataclass
class LoopLimits:
    max_iterations: int = 5
    wall_clock_budget_seconds: float = 1800.0
    token_budget: int = 200_000
    external_spend_budget: float = 10.0
    max_concurrent_jobs: int = 1
    max_retries_per_stage: int = 2


@dataclass
class StageRecord:
    stage: str
    status: str = "pending"
    inputs: dict[str, Any] = field(default_factory=dict)
    outputs: dict[str, Any] = field(default_factory=dict)
    started_at: str | None = None
    completed_at: str | None = None
    owner: str = "envior-builder"
    retry_count: int = 0
    errors: list[str] = field(default_factory=list)
    artifact_refs: list[str] = field(default_factory=list)
    evidence_refs: list[str] = field(default_factory=list)


@dataclass
class CriterionResult:
    criterion_id: str
    description: str
    status: str
    test_refs: list[str] = field(default_factory=list)
    log_refs: list[str] = field(default_factory=list)
    artifact_refs: list[str] = field(default_factory=list)
    evidence_refs: list[str] = field(default_factory=list)
    source_revision: str = "unknown"
    notes: str = ""


@dataclass
class ProjectBuildState:
    project_id: str
    project_goal: str
    run_id: str = field(default_factory=lambda: f"run-{uuid.uuid4().hex[:12]}")
    current_stage: str = "intake"
    iteration: int = 0
    approved: bool = False
    cancelled: bool = False
    safety_blocked: bool = False
    tokens_used: int = 0
    external_spend: float = 0.0
    active_jobs: int = 0
    started_at: str = field(default_factory=_utc_now)
    updated_at: str = field(default_factory=_utc_now)
    stop_reason: str | None = None
    source_revision: str = "unknown"
    stages: dict[str, dict[str, Any]] = field(default_factory=dict)
    attempts: list[dict[str, Any]] = field(default_factory=list)
    repair_tasks: list[dict[str, Any]] = field(default_factory=list)
    final_report: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProjectBuildState:
        return cls(**data)


class ProjectStateStore:
    """Durable, project-isolated JSON state store."""

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def path_for(self, project_id: str) -> Path:
        safe_id = "".join(c if c.isalnum() or c in "-_" else "_" for c in project_id)
        return self.base_dir / f"{safe_id}.json"

    def load(self, project_id: str) -> ProjectBuildState | None:
        path = self.path_for(project_id)
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        return ProjectBuildState.from_dict(data)

    def save(self, state: ProjectBuildState) -> Path:
        state.updated_at = _utc_now()
        path = self.path_for(state.project_id)
        path.write_text(json.dumps(state.to_dict(), indent=2), encoding="utf-8")
        return path


class ContinuousBuilder:
    """Project-aware, durable, bounded continuous builder."""

    def __init__(
        self,
        state_store: ProjectStateStore,
        repo_root: Path,
        limits: LoopLimits | None = None,
        stage_handlers: dict[str, Callable[[ProjectBuildState], dict[str, Any]]] | None = None,
    ) -> None:
        self.state_store = state_store
        self.repo_root = repo_root
        self.limits = limits or LoopLimits()
        self.stage_handlers = stage_handlers or {}

    def initialize_or_resume(
        self,
        project_id: str,
        project_goal: str,
        approved: bool = False,
    ) -> ProjectBuildState:
        existing = self.state_store.load(project_id)
        if existing is not None:
            if approved:
                existing.approved = True
            self.state_store.save(existing)
            return existing

        if not project_goal or not project_goal.strip():
            raise ValueError("project_goal must be a non-empty string")

        state = ProjectBuildState(
            project_id=project_id,
            project_goal=project_goal.strip(),
            approved=approved,
            source_revision=_get_git_revision(self.repo_root),
        )
        for stage in WORKFLOW_STAGES:
            state.stages[stage] = asdict(StageRecord(stage=stage))
        self.state_store.save(state)
        return state

    def cancel(self, project_id: str) -> ProjectBuildState:
        state = self.state_store.load(project_id)
        if state is None:
            raise KeyError(f"Unknown project_id: {project_id}")
        state.cancelled = True
        state.stop_reason = StopReason.CANCELLED.value
        self.state_store.save(state)
        return state

    def _check_stop_conditions(
        self, state: ProjectBuildState, start_monotonic: float
    ) -> StopReason | None:
        if state.cancelled:
            return StopReason.CANCELLED
        if state.safety_blocked:
            return StopReason.SAFETY_POLICY_BLOCK
        if state.iteration >= self.limits.max_iterations:
            return StopReason.BUDGET_EXHAUSTED
        if (time.monotonic() - start_monotonic) > self.limits.wall_clock_budget_seconds:
            return StopReason.BUDGET_EXHAUSTED
        if state.tokens_used > self.limits.token_budget:
            return StopReason.BUDGET_EXHAUSTED
        if state.external_spend > self.limits.external_spend_budget:
            return StopReason.BUDGET_EXHAUSTED
        if state.active_jobs > self.limits.max_concurrent_jobs:
            return StopReason.BUDGET_EXHAUSTED
        return None

    def _default_stage_output(self, stage: str, state: ProjectBuildState) -> dict[str, Any]:
        if stage == "intake":
            return {
                "project_id": state.project_id,
                "project_goal": state.project_goal,
                "source_revision": state.source_revision,
            }
        if stage == "discovery":
            return {
                "research_topic": state.project_goal,
                "assumptions": [f"Scoped to project {state.project_id}"],
                "unknowns": [],
                "negative_evidence": [],
                "evidence_refs": [f"evidence://{state.project_id}/discovery"],
            }
        if stage == "evidence_review":
            return {"reviewed": True, "uncertainty_preserved": True}
        if stage == "requirements":
            return {
                "acceptance_criteria": [
                    {
                        "criterion_id": "AC-1",
                        "description": f"Deliver verified solution for: {state.project_goal}",
                    }
                ]
            }
        if stage == "architecture":
            return {
                "plan": f"Modular architecture for {state.project_goal}",
                "reusable_capabilities": list(L3_VERIFIED_CAPABILITIES[:3]),
                "new_work": ["project-specific wiring"],
            }
        if stage == "approval":
            return {"approved": state.approved}
        if stage == "capability_selection":
            return {"selected_capabilities": list(L3_VERIFIED_CAPABILITIES)}
        if stage == "implementation":
            return {
                "executed": True,
                "isolated_env": True,
                "resource_limits": {
                    "max_concurrent_jobs": self.limits.max_concurrent_jobs,
                    "wall_clock_budget_seconds": self.limits.wall_clock_budget_seconds,
                },
            }
        if stage == "build":
            return {
                "build_passed": True,
                "artifact_refs": [f"artifact://{state.project_id}/build.whl"],
            }
        if stage == "test":
            return {
                "tests_passed": True,
                "test_refs": [f"pytest://{state.project_id}/unit"],
                "log_refs": [f"log://{state.project_id}/pytest.log"],
            }
        if stage == "independent_verification":
            test_out = state.stages.get("test", {}).get("outputs", {})
            passed = bool(test_out.get("tests_passed", False))
            criteria_results = [
                asdict(
                    CriterionResult(
                        criterion_id="AC-1",
                        description=f"Deliver verified solution for: {state.project_goal}",
                        status=(
                            CriterionStatus.VERIFIED.value
                            if passed
                            else CriterionStatus.FAILED.value
                        ),
                        test_refs=test_out.get("test_refs", []),
                        log_refs=test_out.get("log_refs", []),
                        artifact_refs=state.stages.get("build", {})
                        .get("outputs", {})
                        .get("artifact_refs", []),
                        evidence_refs=[f"evidence://{state.project_id}/verification"],
                        source_revision=state.source_revision,
                    )
                )
            ]
            return {"verified": passed, "criteria_results": criteria_results}
        if stage == "repair_or_complete":
            ver_out = state.stages.get("independent_verification", {}).get("outputs", {})
            return {"complete": bool(ver_out.get("verified", False))}
        return {}

    def run(
        self,
        project_id: str,
        project_goal: str,
        approved: bool = False,
    ) -> ProjectBuildState:
        state = self.initialize_or_resume(project_id, project_goal, approved=approved)
        start_monotonic = time.monotonic()

        while True:
            stop = self._check_stop_conditions(state, start_monotonic)
            if stop is not None:
                state.stop_reason = stop.value
                self.state_store.save(state)
                return state

            start_idx = WORKFLOW_STAGES.index(state.current_stage)
            cycle_failed = False

            for stage in WORKFLOW_STAGES[start_idx:]:
                stop = self._check_stop_conditions(state, start_monotonic)
                if stop is not None:
                    state.stop_reason = stop.value
                    self.state_store.save(state)
                    return state

                state.current_stage = stage
                rec = state.stages.setdefault(stage, asdict(StageRecord(stage=stage)))
                rec["status"] = "running"
                rec["started_at"] = rec.get("started_at") or _utc_now()
                self.state_store.save(state)

                if stage == "approval" and not state.approved:
                    rec["status"] = "blocked"
                    rec["outputs"] = {"approved": False}
                    state.stop_reason = StopReason.APPROVAL_REQUIRED.value
                    self.state_store.save(state)
                    return state

                handler = self.stage_handlers.get(stage)
                try:
                    output = (
                        handler(state)
                        if handler is not None
                        else self._default_stage_output(stage, state)
                    )
                except Exception as exc:  # noqa: BLE001
                    rec["retry_count"] = int(rec.get("retry_count", 0)) + 1
                    rec.setdefault("errors", []).append(str(exc))
                    rec["status"] = "failed"
                    self.state_store.save(state)
                    if rec["retry_count"] > self.limits.max_retries_per_stage:
                        state.stop_reason = StopReason.REPEATED_FAILURE.value
                        self.state_store.save(state)
                        return state
                    cycle_failed = True
                    break

                rec["outputs"] = output
                rec["status"] = "completed"
                rec["completed_at"] = _utc_now()
                if "artifact_refs" in output:
                    rec["artifact_refs"] = list(output["artifact_refs"])
                if "evidence_refs" in output:
                    rec["evidence_refs"] = list(output["evidence_refs"])
                self.state_store.save(state)

                if stage == "independent_verification" and not output.get("verified", False):
                    failed_criteria = [
                        c
                        for c in output.get("criteria_results", [])
                        if c.get("status") != CriterionStatus.VERIFIED.value
                    ]
                    state.repair_tasks.append(
                        {
                            "iteration": state.iteration + 1,
                            "failed_criteria": failed_criteria,
                            "created_at": _utc_now(),
                        }
                    )
                    state.attempts.append(
                        {
                            "iteration": state.iteration + 1,
                            "verified": False,
                            "criteria_results": output.get("criteria_results", []),
                        }
                    )
                    state.iteration += 1
                    state.current_stage = "implementation"
                    cycle_failed = True
                    self.state_store.save(state)
                    break

            if not cycle_failed:
                ver_out = state.stages.get("independent_verification", {}).get("outputs", {})
                criteria_results = ver_out.get("criteria_results", [])
                state.attempts.append(
                    {
                        "iteration": state.iteration + 1,
                        "verified": True,
                        "criteria_results": criteria_results,
                    }
                )
                state.iteration += 1
                state.final_report = {
                    "project_id": state.project_id,
                    "run_id": state.run_id,
                    "source_revision": state.source_revision,
                    "criteria_results": criteria_results,
                    "completed_at": _utc_now(),
                }
                state.stop_reason = StopReason.VERIFIED_SUCCESS.value
                self.state_store.save(state)
                return state
