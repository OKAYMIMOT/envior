"""P7-03 — Context engineering and retrieval pack builder.

Builds task-specific, provenance-backed, budget-enforced context packs for
ENVIOR agents by reusing existing ENVIOR modules:
- `workers.intelligence.context_retrieval` (ContextBudget, ContextSourceType, estimate_tokens)
- `workers.intelligence.durable_memory` (DurableEngineeringMemory)
"""

from __future__ import annotations

import ast
import json
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from packages.common_models.context_pack import (
    L3_VERIFIED_CAPABILITIES,
    PRIORITY_RANK,
    CandidateEvidenceInput,
    ContextBenchmarkComparison,
    ContextBenchmarkRequest,
    ContextPack,
    ContextPackInspection,
    ContextPackItem,
    ContextPackRequest,
    ContextPriority,
    ContextProvenance,
    ContextSectionType,
    ExcludedContextItem,
    PriorAttemptInput,
    PriorAttemptSummary,
    RetrievalQualityMetrics,
    SourceSymbolMatch,
    TaskContractSpec,
)
from workers.intelligence.context_retrieval import (
    ContextBudget,
    ContextSourceType,
    estimate_tokens,
)
from workers.intelligence.durable_memory import DurableEngineeringMemory

_TOKEN_RE = re.compile(r"[a-z0-9_]+")
_FAILURE_LINE_RE = re.compile(
    r"(error|exception|failed|failure|traceback|assertionerror|timeout|denied|refused)",
    re.IGNORECASE,
)


def _tokenize(text: str) -> set[str]:
    return set(_TOKEN_RE.findall(text.lower()))


def _format_function_signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    prefix = "async def " if isinstance(node, ast.AsyncFunctionDef) else "def "
    args = [arg.arg for arg in node.args.args]
    if node.args.vararg:
        args.append(f"*{node.args.vararg.arg}")
    if node.args.kwarg:
        args.append(f"**{node.args.kwarg.arg}")
    returns = ""
    if node.returns is not None:
        try:
            returns = f" -> {ast.unparse(node.returns)}"
        except Exception:
            returns = ""
    return f"{prefix}{node.name}({', '.join(args)}){returns}"


def extract_python_symbols(
    file_path: str,
    source_text: str | None = None,
    *,
    commit_sha: str | None = None,
) -> list[SourceSymbolMatch]:
    """Deterministically extract functions, classes, and methods via Python AST."""
    if source_text is None:
        source_text = Path(file_path).read_text(encoding="utf-8", errors="replace")

    lines = source_text.splitlines()
    if not lines:
        return []

    matches: list[SourceSymbolMatch] = []
    try:
        tree = ast.parse(source_text, filename=file_path)
    except SyntaxError:
        snippet = "\n".join(lines[: min(len(lines), 80)])
        prov = ContextProvenance(
            source_id=f"file:{file_path}",
            source_type=ContextSourceType.CODEBASE.value,
            location=f"{file_path}:1-{min(len(lines), 80)}",
            symbol_name=Path(file_path).stem,
            line_start=1,
            line_end=min(len(lines), 80),
            commit_sha=commit_sha,
            verified=True,
            confidence=0.6,
        )
        return [
            SourceSymbolMatch(
                file_path=file_path,
                symbol_name=Path(file_path).stem,
                symbol_kind="file_excerpt",
                line_start=1,
                line_end=min(len(lines), 80),
                signature=Path(file_path).name,
                content=snippet,
                token_count=estimate_tokens(snippet),
                relevance_score=0.5,
                provenance=prov,
            )
        ]

    def _add_node(
        symbol_name: str,
        symbol_kind: str,
        signature: str,
        node: ast.AST,
    ) -> None:
        start = max(1, int(getattr(node, "lineno", 1)))
        end = max(start, int(getattr(node, "end_lineno", start)))
        content = "\n".join(lines[start - 1 : end])
        prov = ContextProvenance(
            source_id=f"sym:{file_path}::{symbol_name}",
            source_type=ContextSourceType.CODEBASE.value,
            location=f"{file_path}:{start}-{end}",
            symbol_name=symbol_name,
            line_start=start,
            line_end=end,
            commit_sha=commit_sha,
            verified=True,
            confidence=0.95,
        )
        matches.append(
            SourceSymbolMatch(
                file_path=file_path,
                symbol_name=symbol_name,
                symbol_kind=symbol_kind,
                line_start=start,
                line_end=end,
                signature=signature,
                content=content,
                token_count=estimate_tokens(content),
                relevance_score=0.5,
                provenance=prov,
            )
        )

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _add_node(node.name, "function", _format_function_signature(node), node)
        elif isinstance(node, ast.ClassDef):
            bases = [ast.unparse(b) for b in node.bases] if node.bases else []
            sig = f"class {node.name}({', '.join(bases)})" if bases else f"class {node.name}"
            _add_node(node.name, "class", sig, node)
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    _add_node(
                        f"{node.name}.{child.name}",
                        "method",
                        _format_function_signature(child),
                        child,
                    )

    return matches


def _score_text_relevance(
    text: str,
    query_tokens: set[str],
    *,
    tags: list[str] | None = None,
    confidence: float = 0.5,
    verified: bool = False,
) -> float:
    """Deterministic lexical relevance score in [0.0, 1.0]."""
    if not query_tokens:
        overlap = 0.0
    else:
        combined = text if not tags else f"{text} {' '.join(tags)}"
        doc_tokens = _tokenize(combined)
        overlap = len(query_tokens & doc_tokens) / len(query_tokens)
    verified_bonus = 0.08 if verified else 0.0
    score = (0.72 * overlap) + (0.20 * confidence) + verified_bonus
    return round(min(1.0, max(0.0, score)), 4)


def retrieve_exact_symbols(
    *,
    query: str,
    workspace_files: dict[str, str] | None = None,
    file_paths: list[str] | None = None,
    target_symbols: list[str] | None = None,
    max_symbols: int = 12,
    commit_sha: str | None = None,
) -> list[SourceSymbolMatch]:
    """Retrieve exact source symbols ranked by explicit target match and query overlap."""
    files_map: dict[str, str] = dict(workspace_files or {})
    for path_str in file_paths or []:
        path = Path(path_str)
        if path.is_file() and path_str not in files_map:
            files_map[path_str] = path.read_text(encoding="utf-8", errors="replace")

    query_tokens = _tokenize(query)
    targets_lower = {s.strip().lower() for s in (target_symbols or []) if s.strip()}
    all_matches: list[SourceSymbolMatch] = []

    for fpath, content in files_map.items():
        if fpath.endswith(".py") or "def " in content or "class " in content:
            extracted = extract_python_symbols(fpath, content, commit_sha=commit_sha)
        else:
            lines = content.splitlines()
            excerpt = "\n".join(lines[: min(len(lines), 60)])
            prov = ContextProvenance(
                source_id=f"file:{fpath}",
                source_type=ContextSourceType.DOCUMENTATION.value,
                location=f"{fpath}:1-{max(1, min(len(lines), 60))}",
                symbol_name=Path(fpath).name,
                line_start=1,
                line_end=max(1, min(len(lines), 60)),
                commit_sha=commit_sha,
                verified=True,
                confidence=0.8,
            )
            extracted = [
                SourceSymbolMatch(
                    file_path=fpath,
                    symbol_name=Path(fpath).name,
                    symbol_kind="file_excerpt",
                    line_start=1,
                    line_end=max(1, min(len(lines), 60)),
                    signature=Path(fpath).name,
                    content=excerpt,
                    token_count=estimate_tokens(excerpt),
                    relevance_score=0.5,
                    provenance=prov,
                )
            ]

        for sym in extracted:
            sym_lower = sym.symbol_name.lower()
            short_lower = sym_lower.split(".")[-1]
            if sym_lower in targets_lower or short_lower in targets_lower:
                score = 1.0
            else:
                score = _score_text_relevance(
                    f"{sym.file_path} {sym.symbol_name} {sym.signature} {sym.content}",
                    query_tokens,
                    confidence=sym.provenance.confidence,
                    verified=sym.provenance.verified,
                )
            all_matches.append(sym.model_copy(update={"relevance_score": score}))

    all_matches.sort(
        key=lambda m: (-m.relevance_score, m.token_count, m.file_path, m.line_start)
    )
    return all_matches[:max_symbols]


def summarize_prior_attempts(
    attempts: list[PriorAttemptInput],
    *,
    max_evidence_lines: int = 3,
) -> list[PriorAttemptSummary]:
    """Compress verbose prior attempt logs into structured failure summaries."""
    summaries: list[PriorAttemptSummary] = []
    for attempt in sorted(attempts, key=lambda a: a.attempt_number):
        raw_text_parts = [attempt.approach, attempt.raw_log, *attempt.failure_reasons]
        raw_tokens = estimate_tokens("\n".join(p for p in raw_text_parts if p))

        evidence_lines: list[str] = list(attempt.failure_reasons[:max_evidence_lines])
        if len(evidence_lines) < max_evidence_lines and attempt.raw_log:
            for line in attempt.raw_log.splitlines():
                stripped = line.strip()
                if (
                    stripped
                    and _FAILURE_LINE_RE.search(stripped)
                    and stripped not in evidence_lines
                ):
                    evidence_lines.append(stripped[:200])
                if len(evidence_lines) >= max_evidence_lines:
                    break
            if not evidence_lines:
                tail = [ln.strip() for ln in attempt.raw_log.splitlines() if ln.strip()][-2:]
                evidence_lines.extend(t[:200] for t in tail)

        approach_text = attempt.approach.strip() or "unspecified approach"
        summary_line = (
            f"Attempt #{attempt.attempt_number} ({attempt.status}): {approach_text[:180]}"
        )
        if evidence_lines:
            summary_line += f" | Evidence: {'; '.join(evidence_lines)}"

        avoid = [f.strip()[:160] for f in attempt.fixes_attempted if f.strip()]
        if not avoid and attempt.status.lower() in {"failed", "error", "blocked"}:
            avoid = [approach_text[:160]]

        summary_tokens = estimate_tokens(
            summary_line + " " + " ".join(evidence_lines) + " " + " ".join(avoid)
        )
        summaries.append(
            PriorAttemptSummary(
                attempt_number=attempt.attempt_number,
                status=attempt.status,
                summary=summary_line,
                failure_evidence=evidence_lines,
                avoid_repeating=avoid,
                raw_tokens=raw_tokens,
                summary_tokens=summary_tokens,
                tokens_saved=max(0, raw_tokens - summary_tokens),
                timestamp=attempt.timestamp,
            )
        )
    return summaries


def _build_contract_items(contract: TaskContractSpec, task_id: str) -> list[ContextPackItem]:
    """Convert mandatory task contract sections into REQUIRED_CONTRACT pack items."""
    items: list[ContextPackItem] = []

    dod_lines = [f"Objective: {contract.objective}"]
    if contract.definition_of_done:
        dod_lines.append("Definition of Done:")
        dod_lines.extend(f"- {d}" for d in contract.definition_of_done)
    dod_content = "\n".join(dod_lines)
    items.append(
        ContextPackItem(
            item_id=f"contract-{task_id}-objective",
            section=ContextSectionType.OBJECTIVE_DOD,
            priority=ContextPriority.REQUIRED_CONTRACT,
            title="Task Objective & Definition of Done",
            content=dod_content,
            token_count=estimate_tokens(dod_content),
            relevance_score=1.0,
            provenance=ContextProvenance(
                source_id=f"contract:{task_id}:objective",
                source_type=ContextSourceType.USER_INPUT.value,
                location=f"task_contract/{task_id}/objective",
                verified=True,
                confidence=1.0,
            ),
            inclusion_reason="required_contract: task objective and definition of done",
        )
    )

    if contract.requirements or contract.acceptance_criteria:
        req_lines: list[str] = []
        if contract.requirements:
            req_lines.append("Requirements:")
            req_lines.extend(f"- {r}" for r in contract.requirements)
        if contract.acceptance_criteria:
            req_lines.append("Acceptance Criteria:")
            req_lines.extend(f"- {a}" for a in contract.acceptance_criteria)
        req_content = "\n".join(req_lines)
        items.append(
            ContextPackItem(
                item_id=f"contract-{task_id}-requirements",
                section=ContextSectionType.REQUIREMENTS,
                priority=ContextPriority.REQUIRED_CONTRACT,
                title="Requirements & Acceptance Criteria",
                content=req_content,
                token_count=estimate_tokens(req_content),
                relevance_score=1.0,
                provenance=ContextProvenance(
                    source_id=f"contract:{task_id}:requirements",
                    source_type=ContextSourceType.USER_INPUT.value,
                    location=f"task_contract/{task_id}/requirements",
                    verified=True,
                    confidence=1.0,
                ),
                inclusion_reason="required_contract: task requirements and acceptance criteria",
            )
        )

    if contract.output_schema:
        schema_content = "Required Output Schema:\n" + json.dumps(
            contract.output_schema, indent=2, sort_keys=True
        )
        items.append(
            ContextPackItem(
                item_id=f"contract-{task_id}-output-schema",
                section=ContextSectionType.OUTPUT_SCHEMA,
                priority=ContextPriority.REQUIRED_CONTRACT,
                title="Required Output Schema",
                content=schema_content,
                token_count=estimate_tokens(schema_content),
                relevance_score=1.0,
                provenance=ContextProvenance(
                    source_id=f"contract:{task_id}:output_schema",
                    source_type=ContextSourceType.USER_INPUT.value,
                    location=f"task_contract/{task_id}/output_schema",
                    verified=True,
                    confidence=1.0,
                ),
                inclusion_reason="required_contract: structured output schema",
            )
        )

    constraint_lines: list[str] = []
    if contract.constraints:
        constraint_lines.append("Constraints: " + "; ".join(contract.constraints))
    if contract.permissions:
        constraint_lines.append("Permissions: " + ", ".join(contract.permissions))
    if contract.budget_usd is not None:
        constraint_lines.append(f"Budget USD: {contract.budget_usd:.4f}")
    if contract.deadline_iso:
        constraint_lines.append(f"Deadline: {contract.deadline_iso}")

    if constraint_lines:
        constraints_content = "\n".join(constraint_lines)
        items.append(
            ContextPackItem(
                item_id=f"contract-{task_id}-constraints",
                section=ContextSectionType.CONSTRAINTS_BUDGET,
                priority=ContextPriority.REQUIRED_CONTRACT,
                title="Constraints, Permissions & Budget",
                content=constraints_content,
                token_count=estimate_tokens(constraints_content),
                relevance_score=1.0,
                provenance=ContextProvenance(
                    source_id=f"contract:{task_id}:constraints",
                    source_type=ContextSourceType.USER_INPUT.value,
                    location=f"task_contract/{task_id}/constraints",
                    verified=True,
                    confidence=1.0,
                ),
                inclusion_reason="required_contract: execution constraints and budget",
            )
        )

    return items


class ContextPackBuilder:
    """Assembles inspectable, priority-ordered, budget-enforced agent context packs."""

    def __init__(self, memory: DurableEngineeringMemory | None = None) -> None:
        self._memory = memory

    def build(
        self,
        request: ContextPackRequest,
        *,
        memory: DurableEngineeringMemory | None = None,
        verified_memory_only: bool = True,
    ) -> ContextPack:
        """Build a task-specific ContextPack respecting budget, priority, and provenance."""
        pack_id = f"cpack-{uuid.uuid4().hex[:12]}"
        budget = ContextBudget(
            max_tokens=request.max_tokens,
            reserved_tokens=request.reserved_tokens,
            min_relevance=request.min_relevance,
        )
        available_tokens = budget.available_tokens
        query_tokens = _tokenize(
            f"{request.query} {request.contract.objective} {' '.join(request.target_symbols)}"
        )

        # 1. Required contract items
        contract_items = _build_contract_items(request.contract, request.task_id)

        # 2. Candidate items across all non-contract sections
        candidates: list[ContextPackItem] = []

        # 2a. Exact source/symbol retrieval
        target_set = {s.strip().lower() for s in request.target_symbols if s.strip()}
        symbols = retrieve_exact_symbols(
            query=request.query,
            workspace_files=request.workspace_files,
            file_paths=request.file_paths,
            target_symbols=request.target_symbols,
            max_symbols=request.max_symbols,
        )
        for sym in symbols:
            is_exact_target = (
                sym.symbol_name.lower() in target_set
                or sym.symbol_name.lower().split(".")[-1] in target_set
            )
            priority = ContextPriority.CRITICAL if is_exact_target else ContextPriority.HIGH
            reason = (
                f"exact_symbol_target: matched requested symbol '{sym.symbol_name}'"
                if is_exact_target
                else f"symbol_relevance: score={sym.relevance_score:.2f} at {sym.provenance.location}"
            )
            content = f"# {sym.provenance.location} ({sym.signature})\n{sym.content}"
            candidates.append(
                ContextPackItem(
                    item_id=f"sym-{sym.file_path}::{sym.symbol_name}:{sym.line_start}",
                    section=ContextSectionType.SOURCE_SYMBOL,
                    priority=priority,
                    title=f"{sym.symbol_name} ({sym.file_path}:{sym.line_start}-{sym.line_end})",
                    content=content,
                    token_count=estimate_tokens(content),
                    relevance_score=sym.relevance_score,
                    provenance=sym.provenance,
                    inclusion_reason=reason,
                    tags=[sym.symbol_kind, sym.symbol_name],
                )
            )

        # 2b. Prior attempt summaries
        prior_summaries = summarize_prior_attempts(request.prior_attempts)
        for summary in prior_summaries:
            body = summary.summary
            if summary.avoid_repeating:
                body += "\nAvoid repeating: " + "; ".join(summary.avoid_repeating)
            candidates.append(
                ContextPackItem(
                    item_id=f"attempt-{request.task_id}-{summary.attempt_number}",
                    section=ContextSectionType.PRIOR_ATTEMPT,
                    priority=ContextPriority.CRITICAL,
                    title=f"Prior Attempt #{summary.attempt_number} ({summary.status})",
                    content=body,
                    token_count=estimate_tokens(body),
                    relevance_score=0.95,
                    provenance=ContextProvenance(
                        source_id=f"attempt:{request.task_id}:{summary.attempt_number}",
                        source_type="prior_attempt",
                        location=f"attempts/{request.task_id}/attempt_{summary.attempt_number}",
                        verified=True,
                        confidence=0.95,
                        timestamp=summary.timestamp,
                    ),
                    inclusion_reason=(
                        f"prior_attempt_summary: saved {summary.tokens_saved} tokens from raw logs"
                    ),
                    tags=["prior_attempt", summary.status],
                )
            )

        # 2c. Catalog candidates, architecture decisions, memory entries, evidence items
        def _add_candidate_group(
            entries: list[CandidateEvidenceInput],
            section: ContextSectionType,
            default_source_type: str,
        ) -> None:
            for entry in entries:
                score = _score_text_relevance(
                    f"{entry.title} {entry.content}",
                    query_tokens,
                    tags=entry.tags,
                    confidence=entry.confidence,
                    verified=entry.verified,
                )
                candidates.append(
                    ContextPackItem(
                        item_id=entry.item_id,
                        section=section,
                        priority=entry.priority,
                        title=entry.title,
                        content=entry.content,
                        token_count=estimate_tokens(entry.content),
                        relevance_score=score,
                        provenance=ContextProvenance(
                            source_id=entry.item_id,
                            source_type=entry.source_type or default_source_type,
                            location=entry.location,
                            commit_sha=entry.commit_sha,
                            verified=entry.verified,
                            confidence=entry.confidence,
                            timestamp=entry.timestamp,
                        ),
                        inclusion_reason=(
                            f"{section.value}_selected: relevance={score:.2f}, "
                            f"confidence={entry.confidence:.2f}"
                        ),
                        tags=list(entry.tags),
                    )
                )

        _add_candidate_group(
            request.catalog_candidates,
            ContextSectionType.CATALOG_CANDIDATE,
            ContextSourceType.CAPABILITY_CATALOG.value,
        )
        _add_candidate_group(
            request.architecture_decisions,
            ContextSectionType.ARCHITECTURE_DECISION,
            ContextSourceType.DOCUMENTATION.value,
        )
        _add_candidate_group(
            request.memory_entries,
            ContextSectionType.ENGINEERING_MEMORY,
            ContextSourceType.ENGINEERING_MEMORY.value,
        )
        _add_candidate_group(
            request.evidence_items,
            ContextSectionType.EVIDENCE,
            ContextSourceType.DOCUMENTATION.value,
        )

        # 2d. Optional DurableEngineeringMemory integration (reusing existing ENVIOR memory store)
        active_memory = memory or self._memory
        if active_memory is not None:
            lessons = active_memory.query_lessons(
                query=request.query,
                verified_only=verified_memory_only,
            )[:10]
            for lesson in lessons:
                lesson_id = str(lesson["lesson_id"])
                parts = [
                    f"Project: {lesson.get('project_name', '')}",
                    f"Requirement: {lesson.get('requirement', '')}",
                    f"Architecture: {lesson.get('architecture', '')}",
                ]
                fixes = lesson.get("successful_fixes") or []
                if fixes:
                    parts.append(f"Successful Fixes: {'; '.join(fixes)}")
                pitfalls = lesson.get("known_failure_conditions") or []
                if pitfalls:
                    parts.append(f"Pitfalls: {'; '.join(pitfalls)}")
                content = "\n".join(parts)
                confidence = float(lesson.get("confidence", 0.5))
                verified = bool(lesson.get("verified", False))
                caps = [str(c) for c in (lesson.get("selected_capabilities") or [])]
                score = _score_text_relevance(
                    content,
                    query_tokens,
                    tags=caps,
                    confidence=confidence,
                    verified=verified,
                )
                candidates.append(
                    ContextPackItem(
                        item_id=f"mem-{lesson_id}",
                        section=ContextSectionType.ENGINEERING_MEMORY,
                        priority=ContextPriority.HIGH if verified else ContextPriority.NORMAL,
                        title=f"Engineering Memory: {lesson.get('project_name', lesson_id)}",
                        content=content,
                        token_count=estimate_tokens(content),
                        relevance_score=score,
                        provenance=ContextProvenance(
                            source_id=lesson_id,
                            source_type=ContextSourceType.ENGINEERING_MEMORY.value,
                            location=f"engineering_lessons/{lesson_id}",
                            verified=verified,
                            confidence=confidence,
                            timestamp=str(
                                lesson.get("created_at") or datetime.now(UTC).isoformat()
                            ),
                        ),
                        inclusion_reason=(
                            f"durable_memory_match: relevance={score:.2f}, "
                            f"confidence={confidence:.2f}, verified={verified}"
                        ),
                        tags=caps,
                    )
                )

        # 3. Priority + relevance ranking and strict budget packing
        selected: list[ContextPackItem] = []
        excluded: list[ExcludedContextItem] = []
        total_tokens = 0
        required_preserved = True

        # Always evaluate REQUIRED_CONTRACT items first
        for item in contract_items:
            if total_tokens + item.token_count <= available_tokens:
                selected.append(item)
                total_tokens += item.token_count
            else:
                required_preserved = False
                excluded.append(
                    ExcludedContextItem(
                        item_id=item.item_id,
                        section=item.section,
                        priority=item.priority,
                        title=item.title,
                        token_count=item.token_count,
                        relevance_score=item.relevance_score,
                        provenance=item.provenance,
                        exclusion_reason="exceeds_token_budget_even_for_required_contract",
                    )
                )

        candidates.sort(
            key=lambda c: (
                PRIORITY_RANK[c.priority],
                -c.relevance_score,
                c.token_count,
                c.item_id,
            )
        )

        for item in candidates:
            if item.relevance_score < budget.min_relevance:
                excluded.append(
                    ExcludedContextItem(
                        item_id=item.item_id,
                        section=item.section,
                        priority=item.priority,
                        title=item.title,
                        token_count=item.token_count,
                        relevance_score=item.relevance_score,
                        provenance=item.provenance,
                        exclusion_reason=(
                            f"below_min_relevance ({item.relevance_score:.2f} < "
                            f"{budget.min_relevance:.2f})"
                        ),
                    )
                )
                continue

            if total_tokens + item.token_count <= available_tokens:
                selected.append(item)
                total_tokens += item.token_count
            else:
                excluded.append(
                    ExcludedContextItem(
                        item_id=item.item_id,
                        section=item.section,
                        priority=item.priority,
                        title=item.title,
                        token_count=item.token_count,
                        relevance_score=item.relevance_score,
                        provenance=item.provenance,
                        exclusion_reason=(
                            f"exceeds_token_budget (need {item.token_count}, "
                            f"remaining {max(0, available_tokens - total_tokens)})"
                        ),
                    )
                )

        tokens_by_section: dict[str, int] = {}
        tokens_by_priority: dict[str, int] = {}
        for item in selected:
            sec = item.section.value
            pri = item.priority.value
            tokens_by_section[sec] = tokens_by_section.get(sec, 0) + item.token_count
            tokens_by_priority[pri] = tokens_by_priority.get(pri, 0) + item.token_count

        utilization = round(total_tokens / available_tokens, 4) if available_tokens > 0 else 0.0
        inspection = ContextPackInspection(
            pack_id=pack_id,
            task_id=request.task_id,
            included_count=len(selected),
            excluded_count=len(excluded),
            total_tokens=total_tokens,
            budget_tokens=available_tokens,
            utilization_ratio=utilization,
            tokens_by_section=tokens_by_section,
            tokens_by_priority=tokens_by_priority,
            required_contracts_preserved=required_preserved,
            provenance_entries=[item.provenance for item in selected],
            inclusion_report=[
                {
                    "item_id": item.item_id,
                    "section": item.section.value,
                    "priority": item.priority.value,
                    "token_count": item.token_count,
                    "relevance_score": item.relevance_score,
                    "reason": item.inclusion_reason,
                    "location": item.provenance.location,
                }
                for item in selected
            ],
            exclusion_report=[
                {
                    "item_id": item.item_id,
                    "section": item.section.value,
                    "priority": item.priority.value,
                    "token_count": item.token_count,
                    "relevance_score": item.relevance_score,
                    "reason": item.exclusion_reason,
                    "location": item.provenance.location,
                }
                for item in excluded
            ],
        )

        return ContextPack(
            pack_id=pack_id,
            task_id=request.task_id,
            task_type=request.task_type,
            query=request.query,
            contract=request.contract,
            items=selected,
            excluded_items=excluded,
            prior_attempts=prior_summaries,
            total_tokens=total_tokens,
            budget_tokens=available_tokens,
            inspection=inspection,
            l3_capabilities_used=list(L3_VERIFIED_CAPABILITIES.keys()),
        )

    @staticmethod
    def render_for_agent(pack: ContextPack) -> str:
        """Render an assembled ContextPack into a structured prompt string."""
        blocks: list[str] = [
            f"# Context Pack {pack.pack_id} (Task: {pack.task_id} | Type: {pack.task_type})",
            f"Budget: {pack.total_tokens}/{pack.budget_tokens} tokens",
        ]
        for item in pack.items:
            blocks.append(
                f"\n## [{item.priority.value.upper()} | {item.section.value}] {item.title}\n"
                f"Provenance: {item.provenance.location} "
                f"(verified={item.provenance.verified}, confidence={item.provenance.confidence:.2f})\n"
                f"{item.content}"
            )
        return "\n".join(blocks)


def _compute_retrieval_metrics(
    text: str,
    total_tokens: int,
    expected_signals: list[str],
    distractor_signals: list[str],
    required_contract_coverage: float,
) -> RetrievalQualityMetrics:
    text_lower = text.lower()
    matched_expected = sum(1 for sig in expected_signals if sig.lower() in text_lower)
    recall = matched_expected / len(expected_signals) if expected_signals else 1.0

    matched_distractors = sum(1 for sig in distractor_signals if sig.lower() in text_lower)
    denom = matched_expected + matched_distractors
    precision = (
        matched_expected / denom if denom > 0 else (1.0 if matched_expected > 0 else 0.0)
    )

    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    density = (matched_expected / max(1, total_tokens)) * 1000.0
    return RetrievalQualityMetrics(
        precision=round(precision, 4),
        recall=round(recall, 4),
        f1=round(f1, 4),
        required_contract_coverage=round(required_contract_coverage, 4),
        signal_density_per_1k_tokens=round(density, 4),
    )


def evaluate_context_pack_vs_baseline(
    benchmark_request: ContextBenchmarkRequest,
    *,
    builder: ContextPackBuilder | None = None,
) -> tuple[ContextPack, ContextBenchmarkComparison]:
    """Benchmark a P7-03 context pack against a naive full-context baseline."""
    active_builder = builder or ContextPackBuilder()
    req = benchmark_request.pack_request
    pack = active_builder.build(req)

    # Construct naive baseline: all contract items + all workspace files + all candidates + raw logs
    contract_items = _build_contract_items(req.contract, req.task_id)
    baseline_parts: list[str] = [item.content for item in contract_items]
    for path, content in req.workspace_files.items():
        baseline_parts.append(f"# {path}\n{content}")
    for path_str in req.file_paths:
        path = Path(path_str)
        if path.is_file() and path_str not in req.workspace_files:
            baseline_parts.append(
                f"# {path_str}\n{path.read_text(encoding='utf-8', errors='replace')}"
            )
    for group in (
        req.catalog_candidates,
        req.architecture_decisions,
        req.memory_entries,
        req.evidence_items,
    ):
        for entry in group:
            baseline_parts.append(f"{entry.title}\n{entry.content}")
    for attempt in req.prior_attempts:
        baseline_parts.append(
            f"Attempt {attempt.attempt_number}: {attempt.approach}\n{attempt.raw_log}\n"
            + "\n".join(attempt.failure_reasons)
        )

    baseline_text = "\n\n".join(baseline_parts)
    baseline_tokens = estimate_tokens(baseline_text)

    pack_text = ContextPackBuilder.render_for_agent(pack)
    pack_tokens = pack.total_tokens

    expected_contract_count = len(contract_items)
    included_contract_count = sum(
        1 for item in pack.items if item.priority == ContextPriority.REQUIRED_CONTRACT
    )
    pack_contract_coverage = (
        included_contract_count / expected_contract_count if expected_contract_count > 0 else 1.0
    )

    baseline_metrics = _compute_retrieval_metrics(
        baseline_text,
        baseline_tokens,
        benchmark_request.expected_signals,
        benchmark_request.distractor_signals,
        required_contract_coverage=1.0,
    )
    pack_metrics = _compute_retrieval_metrics(
        pack_text,
        max(1, pack_tokens),
        benchmark_request.expected_signals,
        benchmark_request.distractor_signals,
        required_contract_coverage=pack_contract_coverage,
    )

    tokens_saved = baseline_tokens - pack_tokens
    token_reduction_pct = (
        round((tokens_saved / baseline_tokens) * 100.0, 2) if baseline_tokens > 0 else 0.0
    )
    quality_delta = round(pack_metrics.f1 - baseline_metrics.f1, 4)
    quality_retained = (
        pack_metrics.recall >= (baseline_metrics.recall - 0.05)
        and pack_metrics.required_contract_coverage >= 1.0
    )

    if quality_retained and (tokens_saved > 0 or quality_delta > 0):
        verdict = "improved"
    elif quality_retained:
        verdict = "retained"
    else:
        verdict = "regressed"

    comparison = ContextBenchmarkComparison(
        task_id=req.task_id,
        pack_id=pack.pack_id,
        baseline_tokens=baseline_tokens,
        pack_tokens=pack_tokens,
        tokens_saved=tokens_saved,
        token_reduction_pct=token_reduction_pct,
        baseline_metrics=baseline_metrics,
        pack_metrics=pack_metrics,
        quality_delta=quality_delta,
        quality_retained=quality_retained,
        verdict=verdict,
    )
    return pack, comparison


class ContextPackRegistry:
    """In-memory registry for built context packs and benchmark comparisons."""

    def __init__(self, builder: ContextPackBuilder | None = None) -> None:
        self._builder = builder or ContextPackBuilder()
        self._packs: dict[str, ContextPack] = {}
        self._benchmarks: list[ContextBenchmarkComparison] = []

    def build_and_store(self, request: ContextPackRequest) -> ContextPack:
        pack = self._builder.build(request)
        self._packs[pack.pack_id] = pack
        return pack

    def get_pack(self, pack_id: str) -> ContextPack | None:
        return self._packs.get(pack_id)

    def list_packs(self) -> list[dict[str, Any]]:
        return [
            {
                "pack_id": p.pack_id,
                "task_id": p.task_id,
                "task_type": p.task_type,
                "total_tokens": p.total_tokens,
                "budget_tokens": p.budget_tokens,
                "included_count": p.inspection.included_count,
                "excluded_count": p.inspection.excluded_count,
                "required_contracts_preserved": p.inspection.required_contracts_preserved,
                "created_at": p.created_at,
            }
            for p in self._packs.values()
        ]

    def benchmark_and_store(
        self, benchmark_request: ContextBenchmarkRequest
    ) -> ContextBenchmarkComparison:
        pack, comparison = evaluate_context_pack_vs_baseline(
            benchmark_request, builder=self._builder
        )
        self._packs[pack.pack_id] = pack
        self._benchmarks.append(comparison)
        return comparison

    def list_benchmarks(self) -> list[ContextBenchmarkComparison]:
        return list(self._benchmarks)
