"""PR 17.3 — Bounded task assignment with input contracts, budgets, deadlines, and output schemas."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class ScopeViolationError(PermissionError):
    """Raised when a worker attempts an action outside its assigned scope or permissions."""


class BudgetExceededError(RuntimeError):
    """Raised when a worker exceeds its assigned resource or time budget."""


class ContractValidationError(ValueError):
    """Raised when task input or output fails contract/schema validation."""


class InputContract(BaseModel):
    """Defines required input fields and constraints for a bounded task."""

    required_fields: list[str] = Field(default_factory=list)
    schema_version: str = "1.0"
    constraints: dict[str, Any] = Field(default_factory=dict)


class OutputSchema(BaseModel):
    """Defines required output fields and validation mode for a bounded task."""

    required_fields: list[str] = Field(default_factory=list)
    schema_version: str = "1.0"
    strict: bool = True


class TaskBudget(BaseModel):
    """Resource and execution limits for a bounded task."""

    max_tokens: int = Field(gt=0)
    max_cost_usd: float = Field(gt=0.0)
    max_steps: int = Field(gt=0)
    max_duration_seconds: float = Field(gt=0.0)


class TaskScope(BaseModel):
    """Explicit permission boundaries for a worker executing a task."""

    allowed_actions: list[str] = Field(default_factory=list)
    allowed_tools: list[str] = Field(default_factory=list)
    allowed_resources: list[str] = Field(default_factory=list)
    allow_write: bool = False
    allow_network: bool = False


class ExecutionUsage(BaseModel):
    """Observed resource consumption for a task execution."""

    tokens_used: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0.0)
    steps_taken: int = Field(default=0, ge=0)
    elapsed_seconds: float = Field(default=0.0, ge=0.0)


class TaskAssignment(BaseModel):
    """A bounded task assigned to a worker with contracts, budget, deadline, and scope."""

    task_id: str = Field(min_length=1)
    worker_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    input_contract: InputContract
    input_payload: dict[str, Any] = Field(default_factory=dict)
    budget: TaskBudget
    deadline: datetime
    output_schema: OutputSchema
    scope: TaskScope
    status: Literal["assigned", "running", "completed", "failed", "rejected"] = "assigned"
    assigned_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("deadline", "assigned_at", mode="before")
    @classmethod
    def _ensure_utc(cls, value: datetime) -> datetime:
        if isinstance(value, datetime) and value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value


class TaskAssignmentManager:
    """Assigns bounded tasks and enforces scope, permission, budget, deadline, and schema contracts."""

    def assign_task(
        self,
        *,
        task_id: str,
        worker_id: str,
        title: str,
        input_contract: InputContract,
        input_payload: dict[str, Any],
        budget: TaskBudget,
        deadline: datetime,
        output_schema: OutputSchema,
        scope: TaskScope,
        assigned_at: datetime | None = None,
    ) -> TaskAssignment:
        now = assigned_at or datetime.now(UTC)
        if now.tzinfo is None:
            now = now.replace(tzinfo=UTC)
        dl = deadline if deadline.tzinfo is not None else deadline.replace(tzinfo=UTC)

        if dl <= now:
            raise ContractValidationError(
                "Task deadline must be in the future relative to assigned_at."
            )

        missing_inputs = [f for f in input_contract.required_fields if f not in input_payload]
        if missing_inputs:
            raise ContractValidationError(
                f"Input payload missing required fields: {missing_inputs}"
            )

        return TaskAssignment(
            task_id=task_id,
            worker_id=worker_id,
            title=title,
            input_contract=input_contract,
            input_payload=input_payload,
            budget=budget,
            deadline=dl,
            output_schema=output_schema,
            scope=scope,
            status="assigned",
            assigned_at=now,
        )

    def authorize_action(
        self,
        assignment: TaskAssignment,
        *,
        action: str,
        tool: str | None = None,
        resource: str | None = None,
        is_write: bool = False,
        uses_network: bool = False,
        now: datetime | None = None,
    ) -> bool:
        current = now or datetime.now(UTC)
        if current.tzinfo is None:
            current = current.replace(tzinfo=UTC)

        if current > assignment.deadline:
            raise ScopeViolationError(f"Task {assignment.task_id} has exceeded its deadline.")

        if is_write and not assignment.scope.allow_write:
            raise ScopeViolationError(
                f"Worker {assignment.worker_id} is not permitted to perform write actions."
            )

        if uses_network and not assignment.scope.allow_network:
            raise ScopeViolationError(
                f"Worker {assignment.worker_id} is not permitted to use network access."
            )

        if action not in assignment.scope.allowed_actions:
            raise ScopeViolationError(
                f"Action '{action}' is outside allowed actions {assignment.scope.allowed_actions}."
            )

        if tool is not None and tool not in assignment.scope.allowed_tools:
            raise ScopeViolationError(
                f"Tool '{tool}' is outside allowed tools {assignment.scope.allowed_tools}."
            )

        if resource is not None and not any(
            resource == allowed or resource.startswith(allowed.rstrip("*"))
            for allowed in assignment.scope.allowed_resources
        ):
            raise ScopeViolationError(
                f"Resource '{resource}' is outside allowed resources {assignment.scope.allowed_resources}."
            )

        return True

    def check_budget(self, assignment: TaskAssignment, usage: ExecutionUsage) -> bool:
        if usage.tokens_used > assignment.budget.max_tokens:
            raise BudgetExceededError(
                f"Token usage {usage.tokens_used} exceeds max_tokens {assignment.budget.max_tokens}."
            )
        if usage.cost_usd > assignment.budget.max_cost_usd:
            raise BudgetExceededError(
                f"Cost {usage.cost_usd} exceeds max_cost_usd {assignment.budget.max_cost_usd}."
            )
        if usage.steps_taken > assignment.budget.max_steps:
            raise BudgetExceededError(
                f"Steps {usage.steps_taken} exceeds max_steps {assignment.budget.max_steps}."
            )
        if usage.elapsed_seconds > assignment.budget.max_duration_seconds:
            raise BudgetExceededError(
                f"Elapsed {usage.elapsed_seconds}s exceeds max_duration_seconds {assignment.budget.max_duration_seconds}."
            )
        return True

    def complete_task(
        self,
        assignment: TaskAssignment,
        *,
        output_payload: dict[str, Any],
        usage: ExecutionUsage,
        now: datetime | None = None,
    ) -> TaskAssignment:
        current = now or datetime.now(UTC)
        if current.tzinfo is None:
            current = current.replace(tzinfo=UTC)

        if current > assignment.deadline:
            raise ScopeViolationError(f"Task {assignment.task_id} completed after deadline.")

        self.check_budget(assignment, usage)

        missing_outputs = [
            f for f in assignment.output_schema.required_fields if f not in output_payload
        ]
        if missing_outputs:
            raise ContractValidationError(
                f"Output payload missing required fields: {missing_outputs}"
            )

        return assignment.model_copy(update={"status": "completed"})
