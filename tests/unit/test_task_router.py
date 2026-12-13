"""Unit tests for cross-system task routing (PR 10.3)."""

from __future__ import annotations

import pytest

from packages.network_orchestration import (
    CapabilityContract,
    CapabilityRegistry,
    ContractMismatchError,
    CrossSystemTask,
    SystemRegistration,
    TaskNotFoundError,
    TaskProvenance,
    TaskRouter,
    TaskStatus,
    TaskType,
)


def _build_registry() -> CapabilityRegistry:
    registry = CapabilityRegistry()
    registry.register(
        SystemRegistration(
            system_id="evidence-engine",
            name="Evidence Engine",
            version="1.2.0",
            capabilities=[
                CapabilityContract(
                    capability=TaskType.EVIDENCE_REVIEW.value,
                    version="1.2.0",
                    input_schema={"required": ["artifact_id"]},
                    output_schema={"properties": {"verdict": {"type": "string"}}},
                    cost_estimate=1.0,
                ),
                CapabilityContract(
                    capability=TaskType.PATTERN_SEARCH.value,
                    version="1.1.0",
                    input_schema={"required": ["query"]},
                    cost_estimate=0.5,
                ),
            ],
        )
    )
    registry.register(
        SystemRegistration(
            system_id="envior-foundry",
            name="ENVIOR Foundry",
            version="2.0.0",
            capabilities=[
                CapabilityContract(
                    capability=TaskType.WORKFLOW_ANALYSIS.value,
                    version="2.0.0",
                    input_schema={"required": ["workflow_id"]},
                    cost_estimate=1.5,
                ),
                CapabilityContract(
                    capability=TaskType.SIMULATION.value,
                    version="2.0.0",
                    input_schema={"required": ["scenario"]},
                    cost_estimate=2.5,
                ),
                CapabilityContract(
                    capability=TaskType.ENGINEERING_REQUEST.value,
                    version="2.0.0",
                    input_schema={"required": ["spec"]},
                    cost_estimate=3.0,
                ),
            ],
        )
    )
    return registry


@pytest.mark.parametrize(
    ("task_type", "payload", "expected_system"),
    [
        (TaskType.EVIDENCE_REVIEW, {"artifact_id": "art-1"}, "evidence-engine"),
        (TaskType.WORKFLOW_ANALYSIS, {"workflow_id": "wf-1"}, "envior-foundry"),
        (TaskType.PATTERN_SEARCH, {"query": "retry-loop"}, "evidence-engine"),
        (TaskType.SIMULATION, {"scenario": "load-spike"}, "envior-foundry"),
        (TaskType.ENGINEERING_REQUEST, {"spec": "add-cache"}, "envior-foundry"),
    ],
)
def test_route_all_task_types(
    task_type: TaskType,
    payload: dict[str, str],
    expected_system: str,
) -> None:
    router = TaskRouter(_build_registry())
    provenance = TaskProvenance(
        correlation_id="corr-123",
        investigation_id="inv-456",
        workflow_id="wf-789",
        step_id="step-1",
    )
    task = CrossSystemTask(task_type=task_type, payload=payload, provenance=provenance)

    system = router.route(task)

    assert system.system_id == expected_system
    assert task.status == TaskStatus.ROUTED
    assert task.routed_system_id == expected_system
    assert router.get_task(task.task_id) is task


def test_dispatch_retains_correlation_and_provenance() -> None:
    router = TaskRouter(_build_registry())
    provenance = TaskProvenance(
        correlation_id="corr-abc",
        investigation_id="inv-def",
        workflow_id="wf-ghi",
        step_id="step-review",
        parent_task_id="task-parent-0",
        source_system="planner",
    )
    task = CrossSystemTask(
        task_type=TaskType.EVIDENCE_REVIEW,
        payload={"artifact_id": "art-42"},
        provenance=provenance,
        required_output_fields={"verdict"},
    )

    result = router.dispatch(
        task,
        lambda t, s: {
            "verdict": "supported",
            "reviewed_by": s.system_id,
            "corr": t.provenance.correlation_id,
        },
    )

    assert result.status == TaskStatus.COMPLETED
    assert result.task_id == task.task_id
    assert result.system_id == "evidence-engine"
    assert result.contract_version == "1.2.0"
    assert result.provenance == provenance
    assert result.provenance.correlation_id == "corr-abc"
    assert result.provenance.parent_task_id == "task-parent-0"
    assert result.output["verdict"] == "supported"
    assert router.get_result(task.task_id) == result


def test_route_raises_on_contract_mismatch() -> None:
    router = TaskRouter(_build_registry())
    task = CrossSystemTask(
        task_type=TaskType.EVIDENCE_REVIEW,
        payload={},  # missing required artifact_id
        provenance=TaskProvenance(correlation_id="corr-1", investigation_id="inv-1"),
    )

    with pytest.raises(ContractMismatchError):
        router.route(task)


def test_dispatch_preserves_provenance_on_handler_failure() -> None:
    router = TaskRouter(_build_registry())
    provenance = TaskProvenance(correlation_id="corr-err", investigation_id="inv-err")
    task = CrossSystemTask(
        task_type=TaskType.SIMULATION,
        payload={"scenario": "timeout"},
        provenance=provenance,
    )

    def failing_handler(_task: CrossSystemTask, _system: SystemRegistration) -> dict[str, object]:
        raise RuntimeError("simulation crashed")

    result = router.dispatch(task, failing_handler)

    assert result.status == TaskStatus.FAILED
    assert result.error == "simulation crashed"
    assert result.provenance == provenance
    assert task.status == TaskStatus.FAILED


def test_lookup_unknown_task_or_result_raises() -> None:
    router = TaskRouter(_build_registry())
    with pytest.raises(TaskNotFoundError):
        router.get_task("missing-task")
    with pytest.raises(TaskNotFoundError):
        router.get_result("missing-task")
