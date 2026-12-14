"""Unified Command Registry for ENVIOR (PR 4.0)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from packages.common_models.rbac import Permission


class ExecutionClass(StrEnum):
    READ_ONLY = "read_only"
    BOUNDED_REVERSIBLE = "bounded_reversible"
    CONSEQUENTIAL = "consequential"


class ApprovalPolicy(StrEnum):
    AUTO = "auto"
    EXPLICIT_APPROVAL = "explicit_approval"


class IdempotencyBehavior(StrEnum):
    NONE = "none"
    KEYED = "keyed"
    CONTENT_HASH = "content_hash"


class CommandValidationError(ValueError):
    """Raised when a command is unknown or its parameters fail schema validation."""


class CommandDefinition(BaseModel):
    """Authoritative definition of a registered ENVIOR command."""

    name: str = Field(min_length=2, max_length=128)
    version: str = Field(default="1.0.0", min_length=1, max_length=32)
    description: str = Field(min_length=1, max_length=512)
    category: str = Field(default="general", min_length=1, max_length=64)
    input_schema: dict[str, Any] = Field(default_factory=dict)
    required_permission: Permission
    execution_class: ExecutionClass
    handler_target: str = Field(min_length=1, max_length=256)
    timeout_seconds: int = Field(default=300, ge=1, le=86400)
    resource_budget: dict[str, Any] = Field(
        default_factory=lambda: {"cpu_cores": 1, "memory_mb": 512, "max_cost_usd": 0.0}
    )
    approval_policy: ApprovalPolicy = ApprovalPolicy.AUTO
    idempotency_behavior: IdempotencyBehavior = IdempotencyBehavior.KEYED
    execution_preview_template: str = ""

    def requires_approval(self) -> bool:
        """Consequential commands always require explicit server-side approval."""
        return (
            self.execution_class == ExecutionClass.CONSEQUENTIAL
            or self.approval_policy == ApprovalPolicy.EXPLICIT_APPROVAL
        )


class CommandRegistry:
    """In-memory authoritative registry of typed ENVIOR commands."""

    def __init__(self) -> None:
        self._commands: dict[tuple[str, str], CommandDefinition] = {}
        self._latest: dict[str, CommandDefinition] = {}

    def register(self, cmd: CommandDefinition) -> None:
        if cmd.execution_class == ExecutionClass.CONSEQUENTIAL:
            cmd = cmd.model_copy(update={"approval_policy": ApprovalPolicy.EXPLICIT_APPROVAL})
        self._commands[(cmd.name, cmd.version)] = cmd
        self._latest[cmd.name] = cmd

    def get(self, name: str, version: str | None = None) -> CommandDefinition:
        if version:
            cmd = self._commands.get((name, version))
        else:
            cmd = self._latest.get(name)
        if cmd is None:
            raise CommandValidationError(f"Unknown command: {name!r} (version={version!r})")
        return cmd

    def list_commands(self, category: str | None = None) -> list[CommandDefinition]:
        cmds = list(self._latest.values())
        if category:
            cmds = [c for c in cmds if c.category == category]
        return sorted(cmds, key=lambda c: c.name)

    def validate_input(self, cmd: CommandDefinition, params: dict[str, Any]) -> dict[str, Any]:
        """Validate typed parameters against command input_schema (no arbitrary shell)."""
        if not isinstance(params, dict):
            raise CommandValidationError("Command parameters must be a JSON object.")

        schema = cmd.input_schema or {}
        required = schema.get("required", [])
        properties = schema.get("properties", {})

        for req_key in required:
            if req_key not in params or params[req_key] is None:
                raise CommandValidationError(
                    f"Missing required parameter {req_key!r} for command {cmd.name!r}."
                )

        if schema.get("additionalProperties", True) is False:
            unknown = set(params.keys()) - set(properties.keys())
            if unknown:
                raise CommandValidationError(
                    f"Unexpected parameters {sorted(unknown)} for command {cmd.name!r}."
                )

        type_map: dict[str, type | tuple[type, ...]] = {
            "string": str,
            "integer": int,
            "number": (int, float),
            "boolean": bool,
            "object": dict,
            "array": list,
        }
        for key, value in params.items():
            prop_spec = properties.get(key)
            if not prop_spec:
                continue
            expected_type = prop_spec.get("type")
            if expected_type in type_map:
                py_type = type_map[expected_type]
                # bool is a subclass of int in Python; guard integer/number checks
                if expected_type in ("integer", "number") and isinstance(value, bool):
                    raise CommandValidationError(
                        f"Parameter {key!r} must be {expected_type}, got boolean."
                    )
                if not isinstance(value, py_type):
                    raise CommandValidationError(
                        f"Parameter {key!r} must be {expected_type}, got {type(value).__name__}."
                    )
        return dict(params)


def build_default_registry() -> CommandRegistry:
    """Build the default ENVIOR command registry."""
    registry = CommandRegistry()
    registry.register(
        CommandDefinition(
            name="system.health",
            version="1.0.0",
            description="Inspect control-plane and worker health diagnostics.",
            category="diagnostics",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            required_permission=Permission.PROJECT_READ,
            execution_class=ExecutionClass.READ_ONLY,
            handler_target="handlers.system.health",
            timeout_seconds=30,
            approval_policy=ApprovalPolicy.AUTO,
            idempotency_behavior=IdempotencyBehavior.NONE,
        )
    )
    registry.register(
        CommandDefinition(
            name="lab.run_tests",
            version="1.0.0",
            description="Run isolated unit/integration tests in POC Lab sandbox.",
            category="lab",
            input_schema={
                "type": "object",
                "required": ["target"],
                "properties": {
                    "target": {"type": "string"},
                    "suite": {"type": "string"},
                },
                "additionalProperties": False,
            },
            required_permission=Permission.ENV_CREATE,
            execution_class=ExecutionClass.BOUNDED_REVERSIBLE,
            handler_target="handlers.lab.run_tests",
            timeout_seconds=600,
            resource_budget={"cpu_cores": 2, "memory_mb": 2048, "max_cost_usd": 0.10},
            approval_policy=ApprovalPolicy.AUTO,
            idempotency_behavior=IdempotencyBehavior.KEYED,
        )
    )
    registry.register(
        CommandDefinition(
            name="foundry.build_plan",
            version="1.0.0",
            description="Generate a draft composition plan for a target capability.",
            category="foundry",
            input_schema={
                "type": "object",
                "required": ["goal"],
                "properties": {
                    "goal": {"type": "string"},
                    "workspace": {"type": "string"},
                },
                "additionalProperties": False,
            },
            required_permission=Permission.PROJECT_CREATE,
            execution_class=ExecutionClass.BOUNDED_REVERSIBLE,
            handler_target="handlers.foundry.build_plan",
            timeout_seconds=300,
            approval_policy=ApprovalPolicy.AUTO,
            idempotency_behavior=IdempotencyBehavior.CONTENT_HASH,
        )
    )
    registry.register(
        CommandDefinition(
            name="deploy.promote_prod",
            version="1.0.0",
            description="Promote a verified build artifact to production environment.",
            category="deployment",
            input_schema={
                "type": "object",
                "required": ["artifact_id", "environment"],
                "properties": {
                    "artifact_id": {"type": "string"},
                    "environment": {"type": "string"},
                },
                "additionalProperties": False,
            },
            required_permission=Permission.ENV_DEPLOY,
            execution_class=ExecutionClass.CONSEQUENTIAL,
            handler_target="handlers.deploy.promote_prod",
            timeout_seconds=900,
            resource_budget={"cpu_cores": 2, "memory_mb": 1024, "max_cost_usd": 5.0},
            approval_policy=ApprovalPolicy.EXPLICIT_APPROVAL,
            idempotency_behavior=IdempotencyBehavior.KEYED,
            execution_preview_template="Promote artifact {artifact_id} to {environment}",
        )
    )
    return registry
