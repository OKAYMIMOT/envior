"""GHOST: Workflow Archaeology — event model and process reconstruction."""

from packages.ghost.event_model import (
    ProcessInstance,
    RecordOrigin,
    WorkflowEvent,
    WorkflowEventLog,
)

__all__ = [
    "ProcessInstance",
    "RecordOrigin",
    "WorkflowEvent",
    "WorkflowEventLog",
]
