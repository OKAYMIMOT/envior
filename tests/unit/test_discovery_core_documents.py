"""Unit and API tests for Discovery Core document extraction & indexing (PR 1.8)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from packages.discovery_core.app import create_app
from packages.discovery_core.document_index import (
    DocumentIndexStore,
    ExtractionStatus,
)


def test_extract_markdown_preserves_sections_tables_and_search_locators() -> None:
    store = DocumentIndexStore()
    md = (
        "# Introduction\n"
        "Alpha benchmark measures retrieval accuracy.\n"
        "\n"
        "## Results\n"
        "| Model | Score |\n"
        "| --- | --- |\n"
        "| Baseline | 0.72 |\n"
        "| Proposed | 0.91 |\n"
    )
    record = store.extract_and_index(
        project_id="proj_1",
        source_id="src_md",
        source_version="v1",
        media_type="text/markdown",
        content=md,
        filename="report.md",
    )

    assert record.status == ExtractionStatus.SUCCEEDED
    assert record.metadata["sections"] == ["Introduction", "Results"]
    assert len(record.chunks) >= 4

    hits = store.search(project_id="proj_1", query="retrieval accuracy")
    assert len(hits) == 1
    assert hits[0].source_id == "src_md"
    assert hits[0].source_version == "v1"
    assert hits[0].locator.section == "Introduction"
    assert hits[0].locator.line_start == 2

    table_hits = store.search(project_id="proj_1", query="Proposed 0.91")
    assert len(table_hits) >= 1
    assert table_hits[0].chunk_type == "table_row"
    assert table_hits[0].locator.section == "Results"
    assert table_hits[0].locator.table == "Results"
    assert table_hits[0].locator.row == 3


def test_extract_csv_and_json_preserve_table_row_locators() -> None:
    store = DocumentIndexStore()
    csv_data = "gene,effect\nBRCA1,high\nTP53,medium\n"
    csv_rec = store.extract_and_index(
        project_id="proj_1",
        source_id="src_csv",
        source_version="v2",
        media_type="text/csv",
        content=csv_data,
        filename="variants.csv",
    )
    assert csv_rec.status == ExtractionStatus.SUCCEEDED
    assert csv_rec.metadata["row_count"] == 2

    csv_hits = store.search(project_id="proj_1", query="BRCA1")
    assert len(csv_hits) == 1
    assert csv_hits[0].locator.table == "variants.csv"
    assert csv_hits[0].locator.row == 1

    json_rec = store.extract_and_index(
        project_id="proj_1",
        source_id="src_json",
        source_version="v1",
        media_type="application/json",
        content='{"summary": "Catalyst stability improved by 15%"}',
    )
    assert json_rec.status == ExtractionStatus.SUCCEEDED
    json_hits = store.search(project_id="proj_1", query="catalyst stability")
    assert len(json_hits) == 1
    assert json_hits[0].locator.section == "summary"


def test_extraction_failures_are_visible() -> None:
    store = DocumentIndexStore()
    unsupported = store.extract_and_index(
        project_id="proj_1",
        source_id="src_bin",
        source_version="v1",
        media_type="application/octet-stream",
        content=b"\x00\x01\x02",
    )
    assert unsupported.status == ExtractionStatus.FAILED
    assert unsupported.error is not None
    assert "Unsupported media_type" in unsupported.error

    malformed_json = store.extract_and_index(
        project_id="proj_1",
        source_id="src_bad_json",
        source_version="v1",
        media_type="application/json",
        content="{not valid json",
    )
    assert malformed_json.status == ExtractionStatus.FAILED
    assert malformed_json.error is not None
    assert "Extraction failed" in malformed_json.error

    failed_docs = store.list_documents(
        project_id="proj_1", status=ExtractionStatus.FAILED
    )
    assert len(failed_docs) == 2


def test_document_api_endpoints() -> None:
    app = create_app()
    client = TestClient(app)

    extract_resp = client.post(
        "/api/v1/documents/extract",
        json={
            "project_id": "proj_api",
            "source_id": "src_txt",
            "source_version": "v1",
            "media_type": "text/plain",
            "content": "Line one\nQuantum error correction threshold\n",
            "filename": "notes.txt",
        },
    )
    assert extract_resp.status_code == 201
    doc = extract_resp.json()
    assert doc["status"] == "succeeded"

    search_resp = client.get(
        "/api/v1/documents/search",
        params={"project_id": "proj_api", "q": "quantum threshold"},
    )
    assert search_resp.status_code == 200
    hits = search_resp.json()
    assert len(hits) == 1
    assert hits[0]["source_id"] == "src_txt"
    assert hits[0]["locator"]["line_start"] == 2

    get_resp = client.get(f"/api/v1/documents/{doc['document_id']}")
    assert get_resp.status_code == 200
    assert get_resp.json()["document_id"] == doc["document_id"]

    missing_resp = client.get("/api/v1/documents/doc_missing")
    assert missing_resp.status_code == 404
