"""Phase 7-8: Software Foundry Composition Planner & Run Orchestration API routes."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.auth import require_permission
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from packages.common_models.evolution import (
    BehaviorInventory,
    EvolutionScope,
    ProposedFileChange,
    RepositoryBaseline,
    RollbackPlan,
    TestExecutionEvidence,
)
from packages.common_models.rbac import Permission, Role
from workers.foundry.assembler import (
    assemble_workspace,
    get_approved_workspace_roots,
    resolve_approved_path,
    validate_project_name,
)
from workers.foundry.constraint_solver import TargetConstraints, solve_constraints
from workers.foundry.evolution import ExistingProjectEvolutionEngine, plan_project_evolution
from workers.foundry.intake import parse_requirements
from workers.foundry.planner import build_composition_manifest
from workers.foundry.run_orchestrator import FoundryRunStore, start_foundry_run

router = APIRouter(prefix="/api/v1/compositions", tags=["software-foundry"])
_REQUIRE_COMPOSITION_AUTH = Depends(require_permission(Permission.ENV_CREATE, require_auth=True))


class PlanRequest(BaseModel):
    project_name: str = Field(min_length=2, max_length=128)
    requirements: str = Field(min_length=3)
    target_stack: dict[str, str]
    candidates: list[dict[str, Any]] = Field(default_factory=list)


@router.post("/plan")
def create_composition_plan(
    body: PlanRequest,
    _role: Role = _REQUIRE_COMPOSITION_AUTH,
) -> dict[str, Any]:
    """Generate a reuse-first, provenance-tracked Composition Manifest."""
    try:
        safe_name = validate_project_name(body.project_name)
        return build_composition_manifest(
            project_name=safe_name,
            requirements=body.requirements,
            target_stack=body.target_stack,
            candidates=body.candidates,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc


class AssembleRequest(BaseModel):
    manifest: dict[str, Any]
    output_root: str = Field(min_length=1)
    run_harness: bool = False


@router.post("/assemble")
def assemble_composition_workspace(
    body: AssembleRequest,
    _role: Role = _REQUIRE_COMPOSITION_AUTH,
) -> dict[str, Any]:
    """Assemble an isolated workspace from a Composition Manifest within approved directories."""
    if body.run_harness:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Executing generated code inside the control plane is disabled. "
                "Run integration validation in an isolated worker environment."
            ),
        )
    try:
        return assemble_workspace(
            manifest=body.manifest,
            output_root=Path(body.output_root),
            approved_roots=get_approved_workspace_roots(),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc


class EvolutionRequest(BaseModel):
    repo_path: str = Field(min_length=1)
    project_name: str = Field(min_length=1)
    scope: EvolutionScope | None = None


class EvolutionValidateRequest(BaseModel):
    baseline: RepositoryBaseline
    behavior_inventory: BehaviorInventory
    scope: EvolutionScope
    proposed_changes: list[ProposedFileChange] = Field(default_factory=list)
    after_security_finding_count: int | None = None


class EvolutionEvidenceRequest(BaseModel):
    project_name: str = Field(min_length=1)
    after_repo_path: str = Field(min_length=1)
    before_baseline: RepositoryBaseline
    before_inventory: BehaviorInventory
    scope: EvolutionScope
    rollback_plan: RollbackPlan | None = None
    test_execution: TestExecutionEvidence | None = None


@router.post("/evolution/plan")
def create_evolution_plan(
    body: EvolutionRequest,
    _role: Role = _REQUIRE_COMPOSITION_AUTH,
) -> dict[str, Any]:
    """Generate a safe, evidence-backed evolution plan for an existing project."""
    try:
        safe_name = validate_project_name(body.project_name)
        safe_repo_path = resolve_approved_path(Path(body.repo_path))
        return plan_project_evolution(safe_repo_path, project_name=safe_name, scope=body.scope)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc


@router.post("/evolution/validate")
def validate_evolution_changes(
    body: EvolutionValidateRequest,
    _role: Role = _REQUIRE_COMPOSITION_AUTH,
) -> dict[str, Any]:
    """Validate proposed evolution changes for scope, test preservation, and new-test coverage."""
    engine = ExistingProjectEvolutionEngine()
    report = engine.validate_changes(
        baseline=body.baseline,
        inventory=body.behavior_inventory,
        scope=body.scope,
        proposed_changes=body.proposed_changes,
        after_security_finding_count=body.after_security_finding_count,
    )
    return report.model_dump()


@router.post("/evolution/evidence")
def collect_evolution_evidence(
    body: EvolutionEvidenceRequest,
    _role: Role = _REQUIRE_COMPOSITION_AUTH,
) -> dict[str, Any]:
    """Collect verifiable before/after evidence for an evolved repository."""
    try:
        safe_name = validate_project_name(body.project_name)
        safe_repo_path = resolve_approved_path(Path(body.after_repo_path))
        engine = ExistingProjectEvolutionEngine()
        evidence = engine.collect_before_after_evidence(
            before_baseline=body.before_baseline,
            before_inventory=body.before_inventory,
            after_repo_path=safe_repo_path,
            project_name=safe_name,
            scope=body.scope,
            rollback_plan=body.rollback_plan,
            test_execution=body.test_execution,
        )
        return evidence.model_dump()
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc


class IntakeRequest(BaseModel):
    project_name: str = Field(min_length=2, max_length=128)
    prompt: str = Field(min_length=5)


@router.post("/intake")
def intake_requirements(
    body: IntakeRequest,
    _role: Role = _REQUIRE_COMPOSITION_AUTH,
) -> dict[str, Any]:
    """Convert a natural-language application request into a structured Requirements Spec."""
    try:
        safe_name = validate_project_name(body.project_name)
        return parse_requirements(safe_name, body.prompt)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc


class StartRunRequest(BaseModel):
    project_name: str = Field(min_length=2, max_length=128)
    idea_prompt: str = Field(min_length=5)
    target_stack: dict[str, Any] = Field(
        default_factory=lambda: {"language": "python", "runtime": "python3.12"}
    )
    catalog: list[dict[str, Any]] = Field(default_factory=list)


def _get_run_store() -> FoundryRunStore:
    return FoundryRunStore(Path(".envior") / "foundry_runs.db")


@router.post("/runs", status_code=status.HTTP_201_CREATED)
def create_foundry_run(
    body: StartRunRequest,
    _role: Role = _REQUIRE_COMPOSITION_AUTH,
) -> dict[str, Any]:
    """Start a durable Idea-to-Plan Foundry run awaiting human approval."""
    try:
        return start_foundry_run(
            _get_run_store(),
            project_name=body.project_name,
            idea_prompt=body.idea_prompt,
            target_stack=body.target_stack,
            catalog=body.catalog,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc


@router.get("/runs/{run_id}")
def get_foundry_run(
    run_id: str,
    _role: Role = _REQUIRE_COMPOSITION_AUTH,
) -> dict[str, Any]:
    """Inspect a persisted Foundry run by run_id."""
    try:
        return _get_run_store().get(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


class SolveConstraintsRequest(BaseModel):
    components: list[dict[str, Any]] = Field(min_length=1)
    target: TargetConstraints = Field(default_factory=TargetConstraints)


@router.post("/solve-constraints")
def solve_composition_constraints(
    body: SolveConstraintsRequest,
    _role: Role = _REQUIRE_COMPOSITION_AUTH,
) -> dict[str, Any]:
    """Run the P3-02 deterministic constraint and compatibility solver."""
    try:
        result = solve_constraints(components=body.components, target=body.target)
        return result.model_dump(mode="json")
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
