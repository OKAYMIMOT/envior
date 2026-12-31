"""PR IA-11 — Context Retrieval and Assembly Engine.

Prepares task-specific, provenance-backed, freshness-checked, deduplicated,
loss-aware compressed, and token-budgeted context packages for ENVIOR and
DscvrySrch agents without dumping entire repositories or conversation histories.

Reuses existing ENVIOR modules:
- `packages.common_models.context_pack` (PRIORITY_RANK, ContextPriority, ContextProvenance)
- `workers.intelligence.context_retrieval` (ContextBudget, estimate_tokens)
- `workers.intelligence.context_pack_builder` (extract_python_symbols)
- `workers.intelligence.durable_memory` (DurableEngineeringMemory)
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from packages.common_models.context_assembly_engine import (
    ContextAssemblyPackage,
    ContextAssemblyRequest,
    ContextDomain,
    ContextEvaluationReport,
    ContextSourceRecord,
    ExcludedContextRecord,
    FreshnessStatus,
    RetrievedContextRecord,
)
from packages.common_models.context_pack import (
    PRIORITY_RANK,
    ContextPriority,
    ContextProvenance,
)
from workers.intelligence.context_pack_builder import extract_python_symbols
from workers.intelligence.context_retrieval import ContextBudget, estimate_tokens
from workers.intelligence.durable_memory import DurableEngineeringMemory

_TOKEN_RE = re.compile(r"[a-z0-9_]+")
_PRESERVE_LINE_RE = re.compile(
    r"(must|shall|required|constraint|decision|decided|unresolved|todo|blocker|risk|limit|budget|sla)",
    re.IGNORECASE,
)


def _tokenize(text: str) -> set[str]:
    return set(_TOKEN_RE.findall(text.lower()))


def _normalize_for_hash(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def _content_fingerprint(text: str) -> str:
    return hashlib.sha256(_normalize_for_hash(text).encode("utf-8")).hexdigest()


def _jaccard_similarity(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    union = a | b
    return len(a & b) / len(union) if union else 0.0


def _parse_iso_timestamp(value: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt
    except ValueError:
        return None


def check_freshness(
    record: ContextSourceRecord,
    *,
    now: datetime | None = None,
    max_age_seconds: int | None = None,
) -> tuple[FreshnessStatus, float | None]:
    """Evaluate freshness of a context source record."""
    parsed = _parse_iso_timestamp(record.updated_at)
    if parsed is None:
        return FreshnessStatus.UNKNOWN, None

    current = now or datetime.now(UTC)
    age = max(0.0, (current - parsed).total_seconds())
    effective_ttl = record.ttl_seconds if record.ttl_seconds is not None else max_age_seconds
    if effective_ttl is None:
        return FreshnessStatus.FRESH, age

    if age > effective_ttl:
        return FreshnessStatus.STALE, age
    if age >= effective_ttl * 0.75:
        return FreshnessStatus.AGING, age
    return FreshnessStatus.FRESH, age


def compute_relevance(query: str, record: ContextSourceRecord) -> float:
    """Deterministic relevance scoring combining lexical overlap, tags, and verification."""
    query_tokens = _tokenize(query)
    if not query_tokens:
        return 0.0

    doc_tokens = _tokenize(f"{record.title} {record.content} {' '.join(record.tags)}")
    if not doc_tokens:
        return 0.0

    overlap = len(query_tokens & doc_tokens) / len(query_tokens)
    tag_tokens = _tokenize(" ".join(record.tags))
    tag_bonus = 0.12 if (query_tokens & tag_tokens) else 0.0
    verified_bonus = 0.08 if record.verified else 0.0
    priority_bonus = max(0.0, (4 - PRIORITY_RANK.get(record.priority, 3)) * 0.03)

    if overlap == 0.0 and tag_bonus == 0.0:
        return 0.0

    score = min(1.0, overlap * 0.75 + tag_bonus + verified_bonus + priority_bonus)
    return round(score, 4)


def compress_record_content(
    record: ContextSourceRecord,
    *,
    target_tokens: int,
) -> tuple[str, bool]:
    """Compress long content while preserving requirements, constraints, decisions,
    unresolved issues, and source reference.

    Compressed output is strictly a derived summary and never replaces the
    original authoritative record stored in the engine.
    """
    original_tokens = estimate_tokens(record.content)
    if original_tokens <= target_tokens:
        return record.content, False

    preserved_blocks: list[str] = [f"[Compressed Summary — Source: {record.source_ref}]"]
    if record.requirements:
        preserved_blocks.append("Requirements: " + "; ".join(record.requirements))
    if record.constraints:
        preserved_blocks.append("Constraints: " + "; ".join(record.constraints))
    if record.decisions:
        preserved_blocks.append("Decisions: " + "; ".join(record.decisions))
    if record.unresolved_issues:
        preserved_blocks.append("Unresolved: " + "; ".join(record.unresolved_issues))

    key_lines: list[str] = []
    for raw_line in record.content.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if _PRESERVE_LINE_RE.search(line) and line not in key_lines:
            key_lines.append(line)

    if not key_lines:
        first_line = next((ln.strip() for ln in record.content.splitlines() if ln.strip()), "")
        if first_line:
            key_lines.append(first_line)

    max_chars = max(120, target_tokens * 4)
    assembled = "\n".join(preserved_blocks)
    for line in key_lines:
        candidate = f"{assembled}\n- {line}"
        if len(candidate) <= max_chars:
            assembled = candidate
        else:
            break

    if len(assembled) > max_chars:
        assembled = assembled[: max(60, max_chars - 3)].rstrip() + "..."

    return assembled, True


class ContextAssemblyEngine:
    """Shared Context Retrieval and Assembly Engine (PR IA-11)."""

    def __init__(
        self,
        *,
        memory: DurableEngineeringMemory | None = None,
        storage_dir: Path | str | None = None,
        near_duplicate_threshold: float = 0.85,
    ) -> None:
        self._memory = memory
        self._storage_dir = Path(storage_dir) if storage_dir is not None else None
        if self._storage_dir is not None:
            self._storage_dir.mkdir(parents=True, exist_ok=True)
        self._near_duplicate_threshold = near_duplicate_threshold
        self._original_records: dict[str, ContextSourceRecord] = {}
        self._packages: dict[str, ContextAssemblyPackage] = {}

    # ------------------------------------------------------------------
    # Original record store (original records always remain accessible)
    # ------------------------------------------------------------------

    def register_record(self, record: ContextSourceRecord) -> ContextSourceRecord:
        self._original_records[record.record_id] = record
        return record

    def register_records(self, records: list[ContextSourceRecord]) -> list[ContextSourceRecord]:
        for rec in records:
            self.register_record(rec)
        return records

    def get_original_record(self, record_id: str) -> ContextSourceRecord | None:
        return self._original_records.get(record_id)

    def list_original_records(
        self,
        *,
        domain: ContextDomain | None = None,
        project_id: str | None = None,
    ) -> list[ContextSourceRecord]:
        results = list(self._original_records.values())
        if domain is not None:
            results = [r for r in results if r.domain == domain]
        if project_id is not None:
            results = [r for r in results if r.project_id in (None, project_id)]
        return results

    # ------------------------------------------------------------------
    # Domain-specific retrieval helpers
    # ------------------------------------------------------------------

    def retrieve_task_context(self, *, task_id: str, project_id: str) -> list[ContextSourceRecord]:
        return [
            r
            for r in self._original_records.values()
            if r.domain in (ContextDomain.TASK, ContextDomain.TASK_HISTORY)
            and (r.task_id == task_id or r.project_id == project_id)
        ]

    def retrieve_project_context(self, *, project_id: str) -> list[ContextSourceRecord]:
        return [
            r
            for r in self._original_records.values()
            if r.domain == ContextDomain.PROJECT and r.project_id in (None, project_id)
        ]

    def retrieve_repository_context(
        self,
        *,
        project_id: str,
        repo_files: list[str] | None = None,
    ) -> list[ContextSourceRecord]:
        records = [
            r
            for r in self._original_records.values()
            if r.domain == ContextDomain.REPOSITORY and r.project_id in (None, project_id)
        ]
        for file_path in repo_files or []:
            path = Path(file_path)
            if not path.exists() or not path.is_file():
                continue
            symbols = extract_python_symbols(str(path))
            for sym in symbols:
                rec_id = f"repo:{path.name}:{sym.symbol_name}:{sym.line_start}"
                rec = ContextSourceRecord(
                    record_id=rec_id,
                    domain=ContextDomain.REPOSITORY,
                    title=f"{path.name}::{sym.symbol_name}",
                    content=sym.content or sym.signature,
                    project_id=project_id,
                    source_ref=f"{file_path}:{sym.line_start}-{sym.line_end}",
                    tags=[path.stem, sym.symbol_name, sym.symbol_kind],
                    priority=ContextPriority.HIGH,
                    verified=True,
                    confidence=0.95,
                )
                self.register_record(rec)
                records.append(rec)
        return records

    def retrieve_research_evidence(self, *, project_id: str) -> list[ContextSourceRecord]:
        return [
            r
            for r in self._original_records.values()
            if r.domain == ContextDomain.RESEARCH_EVIDENCE and r.project_id in (None, project_id)
        ]

    def retrieve_engineering_memory(
        self,
        *,
        query: str,
        project_id: str,
    ) -> list[ContextSourceRecord]:
        records = [
            r
            for r in self._original_records.values()
            if r.domain == ContextDomain.ENGINEERING_MEMORY and r.project_id in (None, project_id)
        ]
        if self._memory is not None:
            lessons = self._memory.search_lessons(query=query, limit=10)
            for lesson in lessons:
                lesson_id = str(lesson.get("lesson_id", uuid.uuid4().hex[:10]))
                rec_id = f"memory:{lesson_id}"
                content_parts = [
                    f"Project: {lesson.get('project_name', '')}",
                    f"Requirement: {lesson.get('requirement', '')}",
                    f"Architecture: {lesson.get('architecture', '')}",
                ]
                fixes = lesson.get("successful_fixes") or []
                if fixes:
                    content_parts.append("Fixes: " + "; ".join(fixes))
                rec = ContextSourceRecord(
                    record_id=rec_id,
                    domain=ContextDomain.ENGINEERING_MEMORY,
                    title=f"Engineering Lesson: {lesson.get('project_name', lesson_id)}",
                    content="\n".join(content_parts),
                    project_id=project_id,
                    source_ref=f"engineering_memory/{lesson_id}",
                    tags=list(lesson.get("selected_capabilities") or []),
                    decisions=list(fixes),
                    unresolved_issues=list(lesson.get("known_failure_conditions") or []),
                    priority=ContextPriority.HIGH,
                    verified=bool(lesson.get("verified", False)),
                    confidence=float(lesson.get("confidence", 0.7)),
                )
                self.register_record(rec)
                records.append(rec)
        return records

    # ------------------------------------------------------------------
    # Main assembly pipeline
    # ------------------------------------------------------------------

    def assemble(
        self,
        request: ContextAssemblyRequest,
        *,
        now: datetime | None = None,
    ) -> ContextAssemblyPackage:
        """Retrieve, rank, deduplicate, freshness-check, compress, budget, and persist."""
        if request.records:
            self.register_records(request.records)

        budget = ContextBudget(
            max_tokens=request.max_tokens,
            reserved_tokens=request.reserved_tokens,
            min_relevance=request.min_relevance,
        )

        # Gather candidates from allowed domains
        allowed = set(request.allowed_domains) if request.allowed_domains else set(ContextDomain)
        candidates_by_id: dict[str, ContextSourceRecord] = {}

        if ContextDomain.TASK in allowed or ContextDomain.TASK_HISTORY in allowed:
            for r in self.retrieve_task_context(
                task_id=request.task_id, project_id=request.project_id
            ):
                if r.domain in allowed:
                    candidates_by_id[r.record_id] = r
        if ContextDomain.PROJECT in allowed:
            for r in self.retrieve_project_context(project_id=request.project_id):
                candidates_by_id[r.record_id] = r
        if ContextDomain.REPOSITORY in allowed:
            for r in self.retrieve_repository_context(
                project_id=request.project_id, repo_files=request.repo_files
            ):
                candidates_by_id[r.record_id] = r
        if ContextDomain.RESEARCH_EVIDENCE in allowed:
            for r in self.retrieve_research_evidence(project_id=request.project_id):
                candidates_by_id[r.record_id] = r
        if ContextDomain.ENGINEERING_MEMORY in allowed:
            for r in self.retrieve_engineering_memory(
                query=request.query, project_id=request.project_id
            ):
                candidates_by_id[r.record_id] = r
        if ContextDomain.CAPABILITY_CATALOG in allowed:
            for r in self.list_original_records(
                domain=ContextDomain.CAPABILITY_CATALOG, project_id=request.project_id
            ):
                candidates_by_id[r.record_id] = r

        excluded: list[ExcludedContextRecord] = []
        scored_candidates: list[
            tuple[ContextSourceRecord, float, FreshnessStatus, float | None]
        ] = []
        stale_excluded = 0

        for record in candidates_by_id.values():
            if record.project_id is not None and record.project_id != request.project_id:
                excluded.append(
                    ExcludedContextRecord(
                        record_id=record.record_id,
                        domain=record.domain,
                        title=record.title,
                        reason="project_mismatch",
                        relevance_score=0.0,
                        estimated_tokens=estimate_tokens(record.content),
                        source_ref=record.source_ref,
                    )
                )
                continue

            freshness, age_seconds = check_freshness(
                record, now=now, max_age_seconds=request.max_age_seconds
            )
            if freshness == FreshnessStatus.STALE and request.exclude_stale:
                stale_excluded += 1
                excluded.append(
                    ExcludedContextRecord(
                        record_id=record.record_id,
                        domain=record.domain,
                        title=record.title,
                        reason="stale",
                        relevance_score=compute_relevance(request.query, record),
                        estimated_tokens=estimate_tokens(record.content),
                        source_ref=record.source_ref,
                    )
                )
                continue

            relevance = compute_relevance(request.query, record)
            if relevance < budget.min_relevance:
                excluded.append(
                    ExcludedContextRecord(
                        record_id=record.record_id,
                        domain=record.domain,
                        title=record.title,
                        reason="irrelevant",
                        relevance_score=relevance,
                        estimated_tokens=estimate_tokens(record.content),
                        source_ref=record.source_ref,
                    )
                )
                continue

            scored_candidates.append((record, relevance, freshness, age_seconds))

        # Rank by relevance (desc), priority (asc), verified (desc), record_id (asc)
        scored_candidates.sort(
            key=lambda item: (
                -item[1],
                PRIORITY_RANK.get(item[0].priority, 3),
                0 if item[0].verified else 1,
                item[0].record_id,
            )
        )

        # Deduplicate + compress + enforce token budget
        seen_hashes: set[str] = set()
        seen_token_sets: list[set[str]] = []
        duplicates_removed = 0
        tokens_saved = 0
        total_tokens = 0
        retrieved: list[RetrievedContextRecord] = []
        source_refs: list[ContextProvenance] = []

        for record, relevance, freshness, age_seconds in scored_candidates:
            if request.top_k is not None and len(retrieved) >= request.top_k:
                excluded.append(
                    ExcludedContextRecord(
                        record_id=record.record_id,
                        domain=record.domain,
                        title=record.title,
                        reason="top_k_limit",
                        relevance_score=relevance,
                        estimated_tokens=estimate_tokens(record.content),
                        source_ref=record.source_ref,
                    )
                )
                continue

            if request.deduplicate:
                fp = _content_fingerprint(record.content)
                rec_tokens = _tokenize(record.content)
                is_dup = fp in seen_hashes or any(
                    _jaccard_similarity(rec_tokens, prev) >= self._near_duplicate_threshold
                    for prev in seen_token_sets
                )
                if is_dup:
                    duplicates_removed += 1
                    excluded.append(
                        ExcludedContextRecord(
                            record_id=record.record_id,
                            domain=record.domain,
                            title=record.title,
                            reason="duplicate",
                            relevance_score=relevance,
                            estimated_tokens=estimate_tokens(record.content),
                            source_ref=record.source_ref,
                        )
                    )
                    continue
                seen_hashes.add(fp)
                seen_token_sets.append(rec_tokens)

            orig_tokens = estimate_tokens(record.content)
            remaining = budget.available_tokens - total_tokens
            if remaining <= 0:
                excluded.append(
                    ExcludedContextRecord(
                        record_id=record.record_id,
                        domain=record.domain,
                        title=record.title,
                        reason="budget_exceeded",
                        relevance_score=relevance,
                        estimated_tokens=orig_tokens,
                        source_ref=record.source_ref,
                    )
                )
                continue

            content = record.content
            is_compressed = False
            if request.enable_compression and (
                orig_tokens > request.compression_threshold_tokens or orig_tokens > remaining
            ):
                target = min(request.compression_threshold_tokens, remaining)
                if target >= 20:
                    content, is_compressed = compress_record_content(record, target_tokens=target)

            assembled_tokens = estimate_tokens(content)
            if total_tokens + assembled_tokens > budget.available_tokens:
                excluded.append(
                    ExcludedContextRecord(
                        record_id=record.record_id,
                        domain=record.domain,
                        title=record.title,
                        reason="budget_exceeded",
                        relevance_score=relevance,
                        estimated_tokens=assembled_tokens,
                        source_ref=record.source_ref,
                    )
                )
                continue

            if is_compressed and orig_tokens > assembled_tokens:
                tokens_saved += orig_tokens - assembled_tokens

            provenance = ContextProvenance(
                source_id=record.record_id,
                source_type=record.domain.value,
                location=record.source_ref,
                commit_sha=record.commit_sha,
                verified=record.verified,
                confidence=record.confidence,
                timestamp=record.updated_at,
            )

            retrieved.append(
                RetrievedContextRecord(
                    record_id=record.record_id,
                    original_record_id=record.record_id,
                    domain=record.domain,
                    title=record.title,
                    content=content,
                    is_compressed=is_compressed,
                    original_tokens=orig_tokens,
                    assembled_tokens=assembled_tokens,
                    relevance_score=relevance,
                    freshness_status=freshness,
                    age_seconds=age_seconds,
                    source_reference=provenance,
                    preserved_requirements=list(record.requirements),
                    preserved_constraints=list(record.constraints),
                    preserved_decisions=list(record.decisions),
                    preserved_unresolved_issues=list(record.unresolved_issues),
                )
            )
            source_refs.append(provenance)
            total_tokens += assembled_tokens

        known_limitations: list[str] = []
        if any(r.is_compressed for r in retrieved):
            known_limitations.append(
                "One or more records were compressed to fit token budgets; "
                "original records remain authoritative and accessible via record_id."
            )
        if any(e.reason == "budget_exceeded" for e in excluded):
            known_limitations.append(
                "Additional relevant records were excluded due to token budget limits."
            )
        if stale_excluded > 0:
            known_limitations.append(
                f"{stale_excluded} stale record(s) excluded by freshness policy."
            )

        package_id = f"ctx-{uuid.uuid4().hex[:12]}"
        package = ContextAssemblyPackage(
            package_id=package_id,
            task_id=request.task_id,
            project_id=request.project_id,
            agent_role=request.agent_role,
            query=request.query,
            retrieved_records=retrieved,
            source_references=source_refs,
            excluded_records=excluded,
            total_tokens=total_tokens,
            budget_tokens=budget.available_tokens,
            reserved_tokens=budget.reserved_tokens,
            tokens_saved_by_compression=tokens_saved,
            duplicates_removed=duplicates_removed,
            stale_excluded=stale_excluded,
            known_limitations=known_limitations,
        )

        if request.persist:
            package = self.persist_package(package)
        else:
            self._packages[package.package_id] = package

        return package

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def persist_package(self, package: ContextAssemblyPackage) -> ContextAssemblyPackage:
        if self._storage_dir is not None:
            path = self._storage_dir / f"{package.package_id}.json"
            package = package.model_copy(update={"persisted_path": str(path)})
            path.write_text(
                json.dumps(package.model_dump(mode="json"), indent=2, sort_keys=True),
                encoding="utf-8",
            )
        self._packages[package.package_id] = package
        return package

    def get_package(self, package_id: str) -> ContextAssemblyPackage | None:
        if package_id in self._packages:
            return self._packages[package_id]
        if self._storage_dir is not None:
            path = self._storage_dir / f"{package_id}.json"
            if path.exists():
                data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
                pkg = ContextAssemblyPackage.model_validate(data)
                self._packages[package_id] = pkg
                return pkg
        return None

    def list_packages(self, *, task_id: str | None = None) -> list[ContextAssemblyPackage]:
        if self._storage_dir is not None:
            for path in sorted(self._storage_dir.glob("ctx-*.json")):
                pkg_id = path.stem
                if pkg_id not in self._packages:
                    self.get_package(pkg_id)
        pkgs = list(self._packages.values())
        if task_id is not None:
            pkgs = [p for p in pkgs if p.task_id == task_id]
        return pkgs

    # ------------------------------------------------------------------
    # Independent evaluation
    # ------------------------------------------------------------------

    def evaluate_package(
        self,
        package: ContextAssemblyPackage,
        *,
        expected_record_ids: list[str] | None = None,
        forbidden_record_ids: list[str] | None = None,
    ) -> ContextEvaluationReport:
        """Independently evaluate retrieval quality, provenance, and budget compliance."""
        retrieved_ids = {r.record_id for r in package.retrieved_records}
        expected = set(expected_record_ids or [])
        forbidden = set(forbidden_record_ids or [])

        if expected:
            hits = len(retrieved_ids & expected)
            precision = hits / len(retrieved_ids) if retrieved_ids else 0.0
            recall = hits / len(expected)
        else:
            precision = 1.0 if retrieved_ids else 0.0
            recall = 1.0 if retrieved_ids else 0.0

        budget_respected = package.total_tokens <= package.budget_tokens
        budget_utilization = (
            round(package.total_tokens / package.budget_tokens, 4)
            if package.budget_tokens > 0
            else 0.0
        )
        all_sources_attributed = all(
            bool(r.source_reference.source_id and r.source_reference.location)
            for r in package.retrieved_records
        )
        original_records_accessible = all(
            self.get_original_record(r.original_record_id) is not None
            for r in package.retrieved_records
        )
        forbidden_leak_count = len(retrieved_ids & forbidden)

        notes: list[str] = []
        if not budget_respected:
            notes.append("Token budget exceeded.")
        if not all_sources_attributed:
            notes.append("Missing source attribution on one or more retrieved records.")
        if not original_records_accessible:
            notes.append("One or more original records are not accessible.")
        if forbidden_leak_count > 0:
            notes.append(f"{forbidden_leak_count} forbidden/irrelevant record(s) leaked.")

        passed = (
            budget_respected
            and all_sources_attributed
            and original_records_accessible
            and forbidden_leak_count == 0
            and (not expected or recall > 0.0)
        )

        return ContextEvaluationReport(
            package_id=package.package_id,
            task_id=package.task_id,
            retrieved_count=len(package.retrieved_records),
            precision=round(precision, 4),
            recall=round(recall, 4),
            budget_utilization=budget_utilization,
            budget_respected=budget_respected,
            all_sources_attributed=all_sources_attributed,
            original_records_accessible=original_records_accessible,
            forbidden_leak_count=forbidden_leak_count,
            passed=passed,
            notes=notes,
        )
