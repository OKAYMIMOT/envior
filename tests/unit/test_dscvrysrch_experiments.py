"""Unit and API tests for experiment registry and protocol model (PR 1.11)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from packages.dscvrysrch.app import create_app
from packages.dscvrysrch.experiments import (
    ExperimentRegistryStore,
    ExperimentStatus,
    ExperimentValidationError,
    ProtocolMeasure,
    ProtocolStatus,
    ProtocolVariable,
    SuccessCriterion,
)


def _valid_protocol_kwargs() -> dict:
    return {
        "title": "Prompt compression ablation",
        "dataset_version": "ds-v1.2.0",
        "baseline": "uncompressed-prompt-v1",
        "variables": [ProtocolVariable(name="compression_ratio", kind="independent", unit="ratio")],
        "measures": [ProtocolMeasure(name="accuracy", unit="fraction", aggregation="mean")],
        "success_criteria": [
            SuccessCriterion(measure_name="accuracy", operator=">=", threshold=0.95)
        ],
        "scope": "dscvrysrch-eval",
        "approval_metadata": {"approved_by": "lead-researcher", "approved": True},
    }


def test_protocol_versioning_preserves_prior_versions() -> None:
    store = ExperimentRegistryStore()
    v1 = store.register_protocol(**_valid_protocol_kwargs())
    assert v1.version == 1

    v2 = store.create_protocol_version(
        v1.protocol_id,
        dataset_version="ds-v1.3.0",
        baseline="uncompressed-prompt-v2",
    )
    assert v2.version == 2
    assert v2.dataset_version == "ds-v1.3.0"

    # Prior version is preserved untouched.
    fetched_v1 = store.get_protocol(v1.protocol_id, version=1)
    assert fetched_v1.dataset_version == "ds-v1.2.0"
    assert len(store.list_protocol_versions(v1.protocol_id)) == 2


def test_experiment_cannot_start_without_valid_protocol_or_approval() -> None:
    store = ExperimentRegistryStore()

    # Missing dataset_version, baseline, variables, measures, success_criteria.
    incomplete_proto = store.register_protocol(
        title="Incomplete",
        scope="eval",
        approval_metadata={"approved_by": "lead", "approved": True},
    )
    exp_incomplete = store.create_experiment(
        title="Should fail validation",
        protocol_id=incomplete_proto.protocol_id,
    )
    with pytest.raises(ExperimentValidationError):
        store.start_experiment(exp_incomplete.experiment_id)
    assert store.get_experiment(exp_incomplete.experiment_id).status == ExperimentStatus.CREATED

    # Valid protocol fields, but missing scope.
    no_scope_kwargs = _valid_protocol_kwargs()
    no_scope_kwargs["scope"] = ""
    no_scope_proto = store.register_protocol(**no_scope_kwargs)
    exp_no_scope = store.create_experiment(
        title="Missing scope",
        protocol_id=no_scope_proto.protocol_id,
    )
    with pytest.raises(ExperimentValidationError, match="scope"):
        store.start_experiment(exp_no_scope.experiment_id)

    # Valid protocol fields and scope, but missing approval_metadata.
    no_approval_kwargs = _valid_protocol_kwargs()
    no_approval_kwargs["approval_metadata"] = {}
    no_approval_proto = store.register_protocol(**no_approval_kwargs)
    exp_no_approval = store.create_experiment(
        title="Missing approval",
        protocol_id=no_approval_proto.protocol_id,
    )
    with pytest.raises(ExperimentValidationError, match="approval_metadata"):
        store.start_experiment(exp_no_approval.experiment_id)


def test_experiment_lifecycle_via_api() -> None:
    client = TestClient(create_app())

    proto_resp = client.post(
        "/api/v1/protocols",
        json={
            "tenant_id": "t1",
            "title": "Latency benchmark",
            "dataset_version": "bench-2026-12",
            "baseline": "v1-baseline",
            "variables": [{"name": "batch_size", "kind": "independent"}],
            "measures": [{"name": "p95_ms", "unit": "ms", "aggregation": "p95"}],
            "success_criteria": [{"measure_name": "p95_ms", "operator": "<=", "threshold": 120.0}],
            "scope": "staging-cluster",
            "approval_metadata": {"approved_by": "qa-lead", "status": "approved"},
            "status": ProtocolStatus.REGISTERED.value,
        },
    )
    assert proto_resp.status_code == 201
    protocol_id = proto_resp.json()["protocol_id"]

    exp_resp = client.post(
        "/api/v1/experiments",
        json={
            "tenant_id": "t1",
            "title": "Run 1",
            "protocol_id": protocol_id,
        },
    )
    assert exp_resp.status_code == 201
    exp_id = exp_resp.json()["experiment_id"]
    assert exp_resp.json()["status"] == "created"

    start_resp = client.post(f"/api/v1/experiments/{exp_id}/start", json={"actor": "runner"})
    assert start_resp.status_code == 200
    assert start_resp.json()["status"] == "running"
    assert len(start_resp.json()["audit_trail"]) == 2

    complete_resp = client.post(
        f"/api/v1/experiments/{exp_id}/complete",
        json={"to_status": "completed", "actor": "runner", "reason": "Finished cleanly"},
    )
    assert complete_resp.status_code == 200
    assert complete_resp.json()["status"] == "completed"
    assert len(complete_resp.json()["audit_trail"]) == 3
