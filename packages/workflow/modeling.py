"""PR 4.2 — Workflow modeling.

Represents workflow states, transitions, ownership, and dependencies.
Models validate structurally and preserve alternate paths and exceptions.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, model_validator


class StateKind(StrEnum):
    """Classification of a workflow state."""

    INITIAL = "initial"
    INTERMEDIATE = "intermediate"
    DECISION = "decision"
    TERMINAL = "terminal"
    EXCEPTION = "exception"


class TransitionKind(StrEnum):
    """Classification of a transition between workflow states."""

    NORMAL = "normal"
    ALTERNATE = "alternate"
    EXCEPTION = "exception"
    ROLLBACK = "rollback"


class OwnershipRole(BaseModel):
    """Defines an actor or team owning part of a workflow."""

    owner_id: str = Field(..., min_length=1)
    role: str = Field(..., min_length=1)
    team: str | None = None
    responsibilities: list[str] = Field(default_factory=list)


class WorkflowState(BaseModel):
    """A single state within a modeled workflow."""

    state_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    kind: StateKind
    owner_id: str | None = None
    description: str | None = None
    is_blocking: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)


class WorkflowTransition(BaseModel):
    """A directed transition between two workflow states."""

    transition_id: str = Field(..., min_length=1)
    from_state: str = Field(..., min_length=1)
    to_state: str = Field(..., min_length=1)
    kind: TransitionKind = TransitionKind.NORMAL
    condition: str | None = None
    exception_type: str | None = None
    owner_id: str | None = None

    @model_validator(mode="after")
    def validate_exception_metadata(self) -> WorkflowTransition:
        if self.kind == TransitionKind.EXCEPTION and not self.exception_type:
            raise ValueError("Exception transitions must specify 'exception_type'.")
        return self


class WorkflowDependency(BaseModel):
    """A structural dependency between two workflow states."""

    dependency_id: str = Field(..., min_length=1)
    source_state: str = Field(..., min_length=1)
    target_state: str = Field(..., min_length=1)
    dependency_type: str = Field(..., min_length=1)
    required: bool = True

    @model_validator(mode="after")
    def validate_no_self_dependency(self) -> WorkflowDependency:
        if self.source_state == self.target_state:
            raise ValueError("A state cannot depend on itself.")
        return self


class WorkflowModel(BaseModel):
    """Complete structural model of a workflow."""

    workflow_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    version: str = "1.0.0"
    owners: list[OwnershipRole] = Field(default_factory=list)
    states: list[WorkflowState] = Field(..., min_length=2)
    transitions: list[WorkflowTransition] = Field(..., min_length=1)
    dependencies: list[WorkflowDependency] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_structure(self) -> WorkflowModel:
        state_ids = [s.state_id for s in self.states]
        if len(state_ids) != len(set(state_ids)):
            raise ValueError("Duplicate state_id found in workflow states.")
        state_id_set = set(state_ids)

        if not any(s.kind == StateKind.INITIAL for s in self.states):
            raise ValueError("Workflow must contain at least one INITIAL state.")
        if not any(s.kind == StateKind.TERMINAL for s in self.states):
            raise ValueError("Workflow must contain at least one TERMINAL state.")

        transition_ids = [t.transition_id for t in self.transitions]
        if len(transition_ids) != len(set(transition_ids)):
            raise ValueError("Duplicate transition_id found in workflow transitions.")

        for t in self.transitions:
            if t.from_state not in state_id_set:
                raise ValueError(
                    f"Transition '{t.transition_id}' references unknown "
                    f"from_state '{t.from_state}'."
                )
            if t.to_state not in state_id_set:
                raise ValueError(
                    f"Transition '{t.transition_id}' references unknown to_state '{t.to_state}'."
                )

        dep_ids = [d.dependency_id for d in self.dependencies]
        if len(dep_ids) != len(set(dep_ids)):
            raise ValueError("Duplicate dependency_id found in workflow dependencies.")

        for d in self.dependencies:
            if d.source_state not in state_id_set:
                raise ValueError(
                    f"Dependency '{d.dependency_id}' references unknown "
                    f"source_state '{d.source_state}'."
                )
            if d.target_state not in state_id_set:
                raise ValueError(
                    f"Dependency '{d.dependency_id}' references unknown "
                    f"target_state '{d.target_state}'."
                )

        if self.owners:
            owner_ids = {o.owner_id for o in self.owners}
            for s in self.states:
                if s.owner_id and s.owner_id not in owner_ids:
                    raise ValueError(
                        f"State '{s.state_id}' references unknown owner_id '{s.owner_id}'."
                    )
            for t in self.transitions:
                if t.owner_id and t.owner_id not in owner_ids:
                    raise ValueError(
                        f"Transition '{t.transition_id}' references unknown "
                        f"owner_id '{t.owner_id}'."
                    )

        return self

    def get_alternate_paths(self) -> list[WorkflowTransition]:
        """Return all alternate-path transitions."""
        return [t for t in self.transitions if t.kind == TransitionKind.ALTERNATE]

    def get_exception_paths(self) -> list[WorkflowTransition]:
        """Return all exception-handling transitions."""
        return [t for t in self.transitions if t.kind == TransitionKind.EXCEPTION]

    def get_transitions_from(self, state_id: str) -> list[WorkflowTransition]:
        """Return all outgoing transitions from a given state."""
        return [t for t in self.transitions if t.from_state == state_id]

    def get_dependencies_for(self, state_id: str) -> list[WorkflowDependency]:
        """Return all dependencies where state_id is the target."""
        return [d for d in self.dependencies if d.target_state == state_id]

    def get_unowned_states(self) -> list[WorkflowState]:
        """Return states that do not have an assigned owner_id."""
        return [s for s in self.states if not s.owner_id]
