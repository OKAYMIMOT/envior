"""Unit and API tests for Discovery Core research memory & learning records (PR 1.14)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from packages.discovery_core.app import create_app


def test_create_and_retrieve_memory_with_provenance() -> None:
    client = TestClient(create_app())
    headers = {"X-Tenant-Id": "tenant-a", "X-Actor-Id": "researcher-1"}

    # Document memory
    doc_resp = client.post(
        "/api/v1/research-memory/records",
        headers=headers,
        json={
            "kind": "document",
            "title": "Transformer attention scaling note",
            "summary": "Documented memory footprint of long-context attention.",
            "outcome_status": "validated",
            "document_id": "doc_101",
            "source_id": "src_arxiv_2026",
            "references": [
                {
                    "ref_type": "document",
                    "ref_id": "doc_101",
                    "uri": "https://example.org/papers/101",
                    "notes": "Section 4.2",
                }
            ],
            "context_of_validity": {
                "domain": "llm-inference",
                "conditions": {"seq_len_gt": 8192},
                "assumptions": ["fp16 weights"],
            },
            "tags": ["attention", "scaling"],
        },
    )
    assert doc_resp.status_code == 201
    doc_data = doc_resp.json()
    assert doc_data["kind"] == "document"
    assert doc_data["is_validated_rule"] is True
    assert doc_data["provenance"]["created_by"] == "researcher-1"
    assert doc_data["provenance"]["source_id"] == "src_arxiv_2026"
    assert doc_data["provenance"]["references"][0]["ref_id"] == "doc_101"
    assert doc_data["context_of_validity"]["domain"] == "llm-inference"

    # Knowledge memory
    kg_resp = client.post(
        "/api/v1/research-memory/records",
        headers=headers,
        json={
            "kind": "knowledge",
            "title": "KV-cache quantization link",
            "summary": "Unverified link between int4 KV-cache and recall drop.",
            "outcome_status": "unverified",
            "knowledge_node_id": "kg_node_42",
            "source_id": "src_internal_notes",
        },
    )
    assert kg_resp.status_code == 201
    assert kg_resp.json()["is_validated_rule"] is False

    # Retrieve single record with provenance
    get_resp = client.get(
        f"/api/v1/research-memory/records/{doc_data['record_id']}",
        headers=headers,
    )
    assert get_resp.status_code == 200
    assert get_resp.json()["provenance"]["created_at"]


def test_failed_hypotheses_and_null_results_not_treated_as_validated_rules() -> None:
    client = TestClient(create_app())
    headers = {"X-Tenant-Id": "tenant-b", "X-Actor-Id": "scientist-2"}

    # Failed hypothesis
    failed_resp = client.post(
        "/api/v1/research-memory/records",
        headers=headers,
        json={
            "kind": "experimental",
            "title": "Hypothesis H-9: Zero-shot pruning improves accuracy",
            "summary": "Pruning 50% of heads degraded accuracy by 12%.",
            "outcome_status": "failed",
            "hypothesis_id": "hyp_9",
            "experiment_id": "exp_9",
            "failure_reason": "Severe degradation on reasoning benchmarks",
            "tags": ["pruning"],
        },
    )
    assert failed_resp.status_code == 201
    assert failed_resp.json()["is_validated_rule"] is False

    # Null result
    null_resp = client.post(
        "/api/v1/research-memory/records",
        headers=headers,
        json={
            "kind": "experimental",
            "title": "Experiment E-12: Warmup schedule variance",
            "summary": "No statistically significant difference observed.",
            "outcome_status": "null_result",
            "experiment_id": "exp_12",
            "null_result_details": "p-value = 0.64 across 5 seeds",
            "tags": ["warmup"],
        },
    )
    assert null_resp.status_code == 201
    assert null_resp.json()["is_validated_rule"] is False

    # Validated rule
    val_resp = client.post(
        "/api/v1/research-memory/records",
        headers=headers,
        json={
            "kind": "experimental",
            "title": "Cosine decay stabilizes late-stage loss",
            "summary": "Consistent improvement across 10 runs.",
            "outcome_status": "validated",
            "experiment_id": "exp_15",
        },
    )
    assert val_resp.status_code == 201
    assert val_resp.json()["is_validated_rule"] is True

    # Querying validated_only=true must exclude failed, null_result, and unverified
    only_valid = client.get(
        "/api/v1/research-memory/records",
        headers=headers,
        params={"validated_only": "true"},
    )
    assert only_valid.status_code == 200
    items = only_valid.json()
    assert len(items) == 1
    assert items[0]["record_id"] == val_resp.json()["record_id"]

    # Querying all still returns failed & null_result with their statuses intact
    all_items = client.get("/api/v1/research-memory/records", headers=headers).json()
    assert len(all_items) == 3


def test_supersession_and_tenant_isolation() -> None:
    client = TestClient(create_app())
    headers = {"X-Tenant-Id": "tenant-c", "X-Actor-Id": "lead-1"}

    v1 = client.post(
        "/api/v1/research-memory/records",
        headers=headers,
        json={
            "kind": "knowledge",
            "title": "Batch size 64 is optimal",
            "summary": "Initial finding on small dataset.",
            "outcome_status": "validated",
            "context_of_validity": {"domain": "vision", "valid_until": "2026-06-01"},
        },
    ).json()
    assert v1["is_validated_rule"] is True

    sup_resp = client.post(
        f"/api/v1/research-memory/records/{v1['record_id']}/supersede",
        headers=headers,
        json={
            "reason": "Larger dataset showed batch size 256 is superior",
            "new_record": {
                "kind": "knowledge",
                "title": "Batch size 256 is optimal",
                "summary": "Updated finding on full dataset.",
                "outcome_status": "validated",
                "context_of_validity": {"domain": "vision", "valid_from": "2026-06-01"},
            },
        },
    )
    assert sup_resp.status_code == 200
    sup_data = sup_resp.json()
    assert sup_data["superseded_record"]["outcome_status"] == "superseded"
    assert sup_data["superseded_record"]["is_validated_rule"] is False
    assert (
        sup_data["superseded_record"]["superseded_by_id"]
        == sup_data["new_record"]["record_id"]
    )
    assert sup_data["new_record"]["supersedes_id"] == v1["record_id"]
    assert sup_data["new_record"]["is_validated_rule"] is True

    # Excluding superseded returns only the new record
    active = client.get(
        "/api/v1/research-memory/records",
        headers=headers,
        params={"include_superseded": "false"},
    ).json()
    assert len(active) == 1
    assert active[0]["record_id"] == sup_data["new_record"]["record_id"]

    # Tenant isolation: another tenant cannot read tenant-c's record
    other_get = client.get(
        f"/api/v1/research-memory/records/{v1['record_id']}",
        headers={"X-Tenant-Id": "other-tenant"},
    )
    assert other_get.status_code == 404
