"""Document extraction and full-text indexing for Discovery Core (PR 1.8)."""

from __future__ import annotations

import csv
import io
import json
import re
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


class ExtractionStatus(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class DocumentLocator(BaseModel):
    page: int | None = None
    section: str | None = None
    table: str | None = None
    row: int | None = None
    line_start: int | None = None
    line_end: int | None = None
    char_offset: int | None = None


class ExtractedChunk(BaseModel):
    chunk_id: str = Field(default_factory=lambda: f"chk_{uuid4().hex[:12]}")
    document_id: str
    source_id: str
    source_version: str
    chunk_type: str = "text"
    content: str
    locator: DocumentLocator = Field(default_factory=DocumentLocator)
    metadata: dict[str, Any] = Field(default_factory=dict)


class DocumentExtractionRecord(BaseModel):
    document_id: str = Field(default_factory=lambda: f"doc_{uuid4().hex[:12]}")
    project_id: str
    source_id: str
    source_version: str
    media_type: str
    filename: str | None = None
    status: ExtractionStatus
    metadata: dict[str, Any] = Field(default_factory=dict)
    chunks: list[ExtractedChunk] = Field(default_factory=list)
    error: str | None = None
    created_at: datetime = Field(default_factory=_utcnow)


class SearchHit(BaseModel):
    document_id: str
    chunk_id: str
    source_id: str
    source_version: str
    chunk_type: str
    score: float
    snippet: str
    locator: DocumentLocator


class DocumentIndexStore:
    """In-memory document extraction and full-text index store."""

    SUPPORTED_MEDIA_TYPES = frozenset(
        {"text/plain", "text/markdown", "text/csv", "application/json"}
    )

    def __init__(self) -> None:
        self._documents: dict[str, DocumentExtractionRecord] = {}
        self._inverted_index: dict[str, dict[str, int]] = {}
        self._chunks: dict[str, tuple[str, ExtractedChunk]] = {}

    def extract_and_index(
        self,
        *,
        project_id: str,
        source_id: str,
        source_version: str,
        media_type: str,
        content: str | bytes,
        filename: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> DocumentExtractionRecord:
        doc_id = f"doc_{uuid4().hex[:12]}"
        base_meta = dict(metadata or {})
        if filename:
            base_meta.setdefault("filename", filename)

        if media_type not in self.SUPPORTED_MEDIA_TYPES:
            record = DocumentExtractionRecord(
                document_id=doc_id,
                project_id=project_id,
                source_id=source_id,
                source_version=source_version,
                media_type=media_type,
                filename=filename,
                status=ExtractionStatus.FAILED,
                metadata=base_meta,
                error=f"Unsupported media_type: {media_type}",
            )
            self._documents[doc_id] = record
            return record

        try:
            text = content.decode("utf-8") if isinstance(content, bytes) else content
            chunks, extracted_meta = self._extract_by_type(
                doc_id=doc_id,
                source_id=source_id,
                source_version=source_version,
                media_type=media_type,
                text=text,
                filename=filename,
            )
        except Exception as exc:
            record = DocumentExtractionRecord(
                document_id=doc_id,
                project_id=project_id,
                source_id=source_id,
                source_version=source_version,
                media_type=media_type,
                filename=filename,
                status=ExtractionStatus.FAILED,
                metadata=base_meta,
                error=f"Extraction failed: {exc}",
            )
            self._documents[doc_id] = record
            return record

        merged_meta = {**base_meta, **extracted_meta, "chunk_count": len(chunks)}
        record = DocumentExtractionRecord(
            document_id=doc_id,
            project_id=project_id,
            source_id=source_id,
            source_version=source_version,
            media_type=media_type,
            filename=filename,
            status=ExtractionStatus.SUCCEEDED,
            metadata=merged_meta,
            chunks=chunks,
        )
        self._documents[doc_id] = record
        self._index_chunks(project_id, chunks)
        return record

    def _extract_by_type(
        self,
        *,
        doc_id: str,
        source_id: str,
        source_version: str,
        media_type: str,
        text: str,
        filename: str | None,
    ) -> tuple[list[ExtractedChunk], dict[str, Any]]:
        if media_type == "text/plain":
            return self._extract_plain(doc_id, source_id, source_version, text)
        if media_type == "text/markdown":
            return self._extract_markdown(doc_id, source_id, source_version, text)
        if media_type == "text/csv":
            return self._extract_csv(doc_id, source_id, source_version, text, filename)
        if media_type == "application/json":
            return self._extract_json(doc_id, source_id, source_version, text, filename)
        raise ValueError(f"Unsupported media_type: {media_type}")

    def _extract_plain(
        self, doc_id: str, source_id: str, source_version: str, text: str
    ) -> tuple[list[ExtractedChunk], dict[str, Any]]:
        chunks: list[ExtractedChunk] = []
        offset = 0
        for idx, line in enumerate(text.splitlines(), start=1):
            stripped = line.strip()
            if stripped:
                chunks.append(
                    ExtractedChunk(
                        document_id=doc_id,
                        source_id=source_id,
                        source_version=source_version,
                        chunk_type="text",
                        content=stripped,
                        locator=DocumentLocator(
                            line_start=idx, line_end=idx, char_offset=offset
                        ),
                    )
                )
            offset += len(line) + 1
        return chunks, {"line_count": len(text.splitlines())}

    def _extract_markdown(
        self, doc_id: str, source_id: str, source_version: str, text: str
    ) -> tuple[list[ExtractedChunk], dict[str, Any]]:
        chunks: list[ExtractedChunk] = []
        current_section: str | None = None
        sections: list[str] = []
        table_row_idx = 0
        in_table = False

        for idx, line in enumerate(text.splitlines(), start=1):
            stripped = line.strip()
            if not stripped:
                in_table = False
                table_row_idx = 0
                continue
            if stripped.startswith("#"):
                current_section = stripped.lstrip("#").strip()
                sections.append(current_section)
                in_table = False
                table_row_idx = 0
                chunks.append(
                    ExtractedChunk(
                        document_id=doc_id,
                        source_id=source_id,
                        source_version=source_version,
                        chunk_type="text",
                        content=current_section,
                        locator=DocumentLocator(
                            section=current_section, line_start=idx, line_end=idx
                        ),
                    )
                )
            elif stripped.startswith("|") and stripped.endswith("|"):
                if set(stripped.replace("|", "").replace("-", "").strip()) == set():
                    continue
                if not in_table:
                    in_table = True
                    table_row_idx = 1
                else:
                    table_row_idx += 1
                table_name = current_section or "markdown_table"
                chunks.append(
                    ExtractedChunk(
                        document_id=doc_id,
                        source_id=source_id,
                        source_version=source_version,
                        chunk_type="table_row",
                        content=stripped,
                        locator=DocumentLocator(
                            section=current_section,
                            table=table_name,
                            row=table_row_idx,
                            line_start=idx,
                            line_end=idx,
                        ),
                    )
                )
            else:
                in_table = False
                table_row_idx = 0
                chunks.append(
                    ExtractedChunk(
                        document_id=doc_id,
                        source_id=source_id,
                        source_version=source_version,
                        chunk_type="text",
                        content=stripped,
                        locator=DocumentLocator(
                            section=current_section, line_start=idx, line_end=idx
                        ),
                    )
                )
        return chunks, {"sections": sections}

    def _extract_csv(
        self,
        doc_id: str,
        source_id: str,
        source_version: str,
        text: str,
        filename: str | None,
    ) -> tuple[list[ExtractedChunk], dict[str, Any]]:
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames:
            raise ValueError("CSV has no header row")
        table_name = filename or "csv_table"
        chunks: list[ExtractedChunk] = []
        for row_idx, row in enumerate(reader, start=1):
            row_text = ", ".join(f"{k}: {v}" for k, v in row.items() if v is not None)
            chunks.append(
                ExtractedChunk(
                    document_id=doc_id,
                    source_id=source_id,
                    source_version=source_version,
                    chunk_type="table_row",
                    content=row_text,
                    locator=DocumentLocator(table=table_name, row=row_idx),
                    metadata={"columns": list(reader.fieldnames)},
                )
            )
        return chunks, {"columns": list(reader.fieldnames), "row_count": len(chunks)}

    def _extract_json(
        self,
        doc_id: str,
        source_id: str,
        source_version: str,
        text: str,
        filename: str | None,
    ) -> tuple[list[ExtractedChunk], dict[str, Any]]:
        data = json.loads(text)
        chunks: list[ExtractedChunk] = []
        if isinstance(data, list):
            table_name = filename or "json_array"
            for row_idx, item in enumerate(data, start=1):
                chunks.append(
                    ExtractedChunk(
                        document_id=doc_id,
                        source_id=source_id,
                        source_version=source_version,
                        chunk_type="table_row",
                        content=json.dumps(item, ensure_ascii=False),
                        locator=DocumentLocator(table=table_name, row=row_idx),
                    )
                )
            return chunks, {"json_type": "array", "row_count": len(chunks)}
        if isinstance(data, dict):
            for key, val in data.items():
                chunks.append(
                    ExtractedChunk(
                        document_id=doc_id,
                        source_id=source_id,
                        source_version=source_version,
                        chunk_type="text",
                        content=f"{key}: {json.dumps(val, ensure_ascii=False)}",
                        locator=DocumentLocator(section=str(key)),
                    )
                )
            return chunks, {"json_type": "object", "keys": list(data.keys())}
        chunks.append(
            ExtractedChunk(
                document_id=doc_id,
                source_id=source_id,
                source_version=source_version,
                chunk_type="text",
                content=str(data),
                locator=DocumentLocator(),
            )
        )
        return chunks, {"json_type": type(data).__name__}

    def _index_chunks(self, project_id: str, chunks: list[ExtractedChunk]) -> None:
        for chunk in chunks:
            self._chunks[chunk.chunk_id] = (project_id, chunk)
            for token in _tokenize(chunk.content):
                postings = self._inverted_index.setdefault(token, {})
                postings[chunk.chunk_id] = postings.get(chunk.chunk_id, 0) + 1

    def get_document(self, document_id: str) -> DocumentExtractionRecord | None:
        return self._documents.get(document_id)

    def list_documents(
        self,
        *,
        project_id: str | None = None,
        source_id: str | None = None,
        status: ExtractionStatus | None = None,
    ) -> list[DocumentExtractionRecord]:
        results = list(self._documents.values())
        if project_id is not None:
            results = [d for d in results if d.project_id == project_id]
        if source_id is not None:
            results = [d for d in results if d.source_id == source_id]
        if status is not None:
            results = [d for d in results if d.status == status]
        return results

    def search(
        self,
        *,
        project_id: str,
        query: str,
        limit: int = 10,
        source_id: str | None = None,
    ) -> list[SearchHit]:
        tokens = _tokenize(query)
        if not tokens:
            return []

        scores: dict[str, float] = {}
        for token in tokens:
            for chunk_id, tf in self._inverted_index.get(token, {}).items():
                chunk_proj, chunk = self._chunks[chunk_id]
                if chunk_proj != project_id:
                    continue
                if source_id is not None and chunk.source_id != source_id:
                    continue
                scores[chunk_id] = scores.get(chunk_id, 0.0) + float(tf)

        ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)[:limit]
        hits: list[SearchHit] = []
        for chunk_id, score in ranked:
            _, chunk = self._chunks[chunk_id]
            snippet = chunk.content[:200]
            hits.append(
                SearchHit(
                    document_id=chunk.document_id,
                    chunk_id=chunk.chunk_id,
                    source_id=chunk.source_id,
                    source_version=chunk.source_version,
                    chunk_type=chunk.chunk_type,
                    score=score,
                    snippet=snippet,
                    locator=chunk.locator,
                )
            )
        return hits
