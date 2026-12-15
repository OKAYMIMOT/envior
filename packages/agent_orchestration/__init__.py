"""Agent orchestration package for bounded task assignment and execution control."""

from packages.agent_orchestration.agent_contracts import (
    L3_VERIFIED_CAPABILITIES,
    ROLE_REGISTRY,
    AgentContractEngine,
    FileConflictError,
    IndependentReviewError,
    validate_typed_payload,
)
from packages.agent_orchestration.agent_lifecycle import (
    AgentLifecycleManager,
    ExecutionCancelledError,
    ExecutionTimeoutError,
    InvalidStateTransitionError,
    normalize_execution_error,
)
from packages.agent_orchestration.agent_registry import (
    AgentContractRegistry,
    build_core_agent_contracts,
    build_default_agent_registry,
    build_discovery_specialist_contracts,
    validate_specialist_contribution,
)
from packages.agent_orchestration.task_assignment import (
    BudgetExceededError,
    ContractValidationError,
    ExecutionUsage,
    InputContract,
    OutputSchema,
    ScopeViolationError,
    TaskAssignment,
    TaskAssignmentManager,
    TaskBudget,
    TaskScope,
)

__all__ = [
    "AgentContractEngine",
    "AgentContractRegistry",
    "AgentLifecycleManager",
    "BudgetExceededError",
    "ContractValidationError",
    "ExecutionCancelledError",
    "ExecutionTimeoutError",
    "ExecutionUsage",
    "FileConflictError",
    "IndependentReviewError",
    "InputContract",
    "InvalidStateTransitionError",
    "L3_VERIFIED_CAPABILITIES",
    "OutputSchema",
    "ROLE_REGISTRY",
    "ScopeViolationError",
    "TaskAssignment",
    "TaskAssignmentManager",
    "TaskBudget",
    "TaskScope",
    "build_core_agent_contracts",
    "build_default_agent_registry",
    "build_discovery_specialist_contracts",
    "normalize_execution_error",
    "validate_specialist_contribution",
    "validate_typed_payload",
]
