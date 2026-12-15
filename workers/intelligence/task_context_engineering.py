"""LM-09 — Task-Specific Context Engineering service.

Assembles task-specific context packages from authorized sources with:
- Task-profile aware relevance ranking
- Scope & restricted-data authorization filtering
- Secret detection and redaction before prompt inclusion
- Repository-dump guardrail (max_repo_files)
- Token budgeting and non-destructive compression with authoritative links preserved
- Retrieval relevance and context-induced error telemetry
"""

from __future__ import annotations

import math
import re
import uuid
from datetime import UTC, datetime

from packages.common_models.task_context_engineering import (
    AuthorizedContextSource,
    CompressionStrategy,
    ContextEvaluationSummary,
    ContextOutcomeRequest,
    ContextQualityMetrics,
    ContextSourceKind,
    ExcludedContextSection,
    ExclusionReason,
    IncludedContextChunk,
    TaskContextPackage,
    TaskContextProfile,
    TaskContextRequest,
)

_TOKEN_RE = re.compile(r"[a-zA-Z0-9_]{2,}")

_SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("openai_key", re.compile(r"\bsk-[A-Za-z0-9]{16,}\b")),
    ("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("bearer_token", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]+=*")),
    (
        "private_key_block",
        re.compile(
            r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"
        ),
    ),
    (
        "kv_secret",
        re.compile(
            r"(?i)\b(api[_-]?key|secret[_-]?key|password|passwd|access[_-]?token)\s*[:=]\s*['\"]?([^\s'\",;]{6,})['\"]?"
        ),
    ),
]

# Task-profile affinity weights by source kind
_PROFILE_WEIGHTS: dict[TaskContextProfile, dict[ContextSourceKind, float]] = {
    TaskContextProfile.PLANNING: {
        ContextSourceKind.USER_OBJECTIVE: 1.0,
        ContextSourceKind.PROJECT_REQUIREMENTS: 0.95,
        ContextSourceKind.CAPABILITY_RECORD: 0.85,
        ContextSourceKind.RESEARCH_FINDING: 0.85,
        ContextSourceKind.ENGINEERING_MEMORY: 0.8,
        ContextSourceKind.PREVIOUS_TASK_RESULT: 0.75,
        ContextSourceKind.REPOSITORY_FILE: 0.55,
        ContextSourceKind.CODE_SYMBOL: 0.5,
        ContextSourceKind.TEST_OUTPUT: 0.45,
        ContextSourceKind.TOOL_OUTPUT: 0.45,
    },
    TaskContextProfile.CODING: {
        ContextSourceKind.USER_OBJECTIVE: 0.95,
        ContextSourceKind.PROJECT_REQUIREMENTS: 0.85,
        ContextSourceKind.REPOSITORY_FILE: 0.95,
        ContextSourceKind.CODE_SYMBOL: 0.95,
        ContextSourceKind.TEST_OUTPUT: 0.85,
        ContextSourceKind.CAPABILITY_RECORD: 0.75,
        ContextSourceKind.ENGINEERING_MEMORY: 0.75,
        ContextSourceKind.PREVIOUS_TASK_RESULT: 0.7,
        ContextSourceKind.TOOL_OUTPUT: 0.65,
        ContextSourceKind.RESEARCH_FINDING: 0.5,
    },
    TaskContextProfile.DEBUGGING: {
        ContextSourceKind.TEST_OUTPUT: 1.0,
        ContextSourceKind.TOOL_OUTPUT: 0.95,
        ContextSourceKind.CODE_SYMBOL: 0.9,
        ContextSourceKind.REPOSITORY_FILE: 0.9,
        ContextSourceKind.PREVIOUS_TASK_RESULT: 0.85,
        ContextSourceKind.ENGINEERING_MEMORY: 0.8,
        ContextSourceKind.USER_OBJECTIVE: 0.75,
        ContextSourceKind.PROJECT_REQUIREMENTS: 0.6,
        ContextSourceKind.CAPABILITY_RECORD: 0.5,
        ContextSourceKind.RESEARCH_FINDING: 0.45,
    },
    TaskContextProfile.REVIEW: {
        ContextSourceKind.REPOSITORY_FILE: 0.95,
        ContextSourceKind.CODE_SYMBOL: 0.95,
        ContextSourceKind.PROJECT_REQUIREMENTS: 0.9,
        ContextSourceKind.TEST_OUTPUT: 0.9,
        ContextSourceKind.ENGINEERING_MEMORY: 0.8,
        ContextSourceKind.USER_OBJECTIVE: 0.75,
        ContextSourceKind.CAPABILITY_RECORD: 0.65,
        ContextSourceKind.PREVIOUS_TASK_RESULT: 0.65,
        ContextSourceKind.TOOL_OUTPUT: 0.6,
        ContextSourceKind.RESEARCH_FINDING: 0.45,
    },
    TaskContextProfile.RESEARCH: {
        ContextSourceKind.RESEARCH_FINDING: 1.0,
        ContextSourceKind.USER_OBJECTIVE: 0.95,
        ContextSourceKind.CAPABILITY_RECORD: 0.9,
        ContextSourceKind.PROJECT_REQUIREMENTS: 0.85,
        ContextSourceKind.ENGINEERING_MEMORY: 0.8,
        ContextSourceKind.PREVIOUS_TASK_RESULT: 0.7,
        ContextSourceKind.TOOL_OUTPUT: 0.6,
        ContextSourceKind.REPOSITORY_FILE: 0.5,
        ContextSourceKind.CODE_SYMBOL: 0.45,
        ContextSourceKind.TEST_OUTPUT: 0.35,
    },
    TaskContextProfile.VERIFICATION: {
        ContextSourceKind.TEST_OUTPUT: 1.0,
        ContextSourceKind.PROJECT_REQUIREMENTS: 0.95,
        ContextSourceKind.TOOL_OUTPUT: 0.9,
        ContextSourceKind.PREVIOUS_TASK_RESULT: 0.85,
        ContextSourceKind.REPOSITORY_FILE: 0.8,
        ContextSourceKind.CODE_SYMBOL: 0.8,
        ContextSourceKind.USER_OBJECTIVE: 0.75,
        ContextSourceKind.ENGINEERING_MEMORY: 0.65,
        ContextSourceKind.CAPABILITY_RECORD: 0.55,
        ContextSourceKind.RESEARCH_FINDING: 0.4,
    },
}


def estimate_tokens(text: str) -> int:
    """Fast deterministic token estimator (~4 chars/token, minimum 1 for non-empty)."""
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 4))


def redact_secrets(text: str) -> tuple[str, int]:
    """Redact known secret patterns from text, returning (sanitized_text, redaction_count)."""
    redacted = text
    total_count = 0
    for name, pattern in _SECRET_PATTERNS:
        if name == "kv_secret":
            def _replace_kv(match: re.Match[str]) -> str:
                nonlocal total_count
                total_count += 1
                return f"{match.group(1)}=[REDACTED_SECRET]"

            redacted = pattern.sub(_replace_kv, redacted)
        else:
            redacted, count = pattern.subn("[REDACTED_SECRET]", redacted)
            total_count += count
    return redacted, total_count


def _tokenize(text: str) -> set[str]:
    return {tok.lower() for tok in _TOKEN_RE.findall(text)}


def _score_relevance(
    query_tokens: set[str],
    source: AuthorizedContextSource,
    profile: TaskContextProfile,
) -> float:
    """Compute a [0.0, 1.0] relevance score combining lexical overlap and profile weight."""
    profile_weight = _PROFILE_WEIGHTS.get(profile, {}).get(source.kind, 0.5)
    if not query_tokens:
        return round(profile_weight * 0.5, 4)

    doc_tokens = _tokenize(f"{source.title} {source.uri} {source.content}")
    if not doc_tokens:
        return 0.0

    overlap = len(query_tokens & doc_tokens)
    lexical_score = overlap / max(1, len(query_tokens))
    # Weighted blend: 70% lexical match, 30% profile affinity (when there is any lexical match
    # or when the source is USER_OBJECTIVE / PROJECT_REQUIREMENTS)
    if overlap == 0 and source.kind not in (
        ContextSourceKind.USER_OBJECTIVE,
        ContextSourceKind.PROJECT_REQUIREMENTS,
    ):
        score = lexical_score * 0.7 + profile_weight * 0.05
    else:
        score = lexical_score * 0.7 + profile_weight * 0.3
    return round(min(1.0, max(0.0, score)), 4)


def _compress_content(
    content: str,
    max_tokens: int,
    strategy: CompressionStrategy,
    query_tokens: set[str],
) -> tuple[str, bool]:
    """Compress content to fit within max_tokens. Returns (text, was_truncated)."""
    if max_tokens <= 0:
        return "", True
    max_chars = max_tokens * 4
    if len(content) <= max_chars:
        return content, False

    if strategy == CompressionStrategy.HEAD_TAIL_V1:
        marker = "\n...[TRUNCATED]...\n"
        usable = max(16, max_chars - len(marker))
        head_len = usable // 2
        tail_len = usable - head_len
        return f"{content[:head_len]}{marker}{content[-tail_len:]}", True

    if strategy == CompressionStrategy.EXTRACTIVE_SUMMARY_V1:
        lines = [ln.strip() for ln in content.splitlines() if ln.strip()]
        if not lines:
            return content[:max_chars], True
        # Rank lines by query token overlap while preserving original order
        scored_lines: list[tuple[int, int, str]] = []
        for idx, line in enumerate(lines):
            overlap = len(query_tokens & _tokenize(line))
            scored_lines.append((overlap, idx, line))
        scored_lines.sort(key=lambda item: (-item[0], item[1]))

        selected: list[tuple[int, str]] = []
        used_chars = 0
        for _, idx, line in scored_lines:
            addition = len(line) + (1 if selected else 0)
            if used_chars + addition <= max_chars:
                selected.append((idx, line))
                used_chars += addition
        if not selected:
            return content[:max_chars], True
        selected.sort(key=lambda item: item[0])
        return "\n".join(line for _, line in selected), True

    # CompressionStrategy.NONE -> hard truncate
    return content[:max_chars], True


class TaskContextEngineeringService:
    """Authoritative service for LM-09 Task-Specific Context Engineering."""

    def __init__(self) -> None:
        self._sources: dict[str, AuthorizedContextSource] = {}
        self._packages: dict[str, TaskContextPackage] = {}
        self._evaluations: list[ContextEvaluationSummary] = []

    def register_source(self, source: AuthorizedContextSource) -> AuthorizedContextSource:
        """Store an authoritative context source immutably (returns a deep copy)."""
        stored = source.model_copy(deep=True)
        self._sources[stored.source_id] = stored
        return stored.model_copy(deep=True)

    def register_sources(
        self, sources: list[AuthorizedContextSource]
    ) -> list[AuthorizedContextSource]:
        return [self.register_source(src) for src in sources]

    def get_original_source(self, source_id: str) -> AuthorizedContextSource | None:
        src = self._sources.get(source_id)
        return src.model_copy(deep=True) if src is not None else None

    def list_sources(self, project_id: str | None = None) -> list[AuthorizedContextSource]:
        items = list(self._sources.values())
        if project_id is not None:
            items = [s for s in items if s.project_id == project_id]
        return [s.model_copy(deep=True) for s in items]

    def assemble(self, request: TaskContextRequest) -> TaskContextPackage:
        """Assemble a task-specific context package with full provenance and guardrails."""
        query_tokens = _tokenize(request.query)
        caller_scope_set = set(request.caller_scopes)

        if request.candidate_source_ids is not None:
            candidates = [
                self._sources[sid]
                for sid in request.candidate_source_ids
                if sid in self._sources
            ]
        else:
            candidates = list(self._sources.values())

        excluded: list[ExcludedContextSection] = []
        authorized_scored: list[tuple[float, AuthorizedContextSource]] = []

        for src in candidates:
            # 1. Project isolation & scope authorization
            if src.project_id != request.project_id:
                excluded.append(
                    ExcludedContextSection(
                        source_id=src.source_id,
                        kind=src.kind,
                        original_record_ref=src.uri,
                        reason=ExclusionReason.UNAUTHORIZED_SCOPE,
                        detail=f"Source belongs to project '{src.project_id}', not '{request.project_id}'",
                    )
                )
                continue

            if src.restricted:
                excluded.append(
                    ExcludedContextSection(
                        source_id=src.source_id,
                        kind=src.kind,
                        original_record_ref=src.uri,
                        reason=ExclusionReason.RESTRICTED_DATA,
                        detail="Restricted source excluded from model prompt",
                    )
                )
                continue

            if not (caller_scope_set & set(src.authorized_scopes)):
                excluded.append(
                    ExcludedContextSection(
                        source_id=src.source_id,
                        kind=src.kind,
                        original_record_ref=src.uri,
                        reason=ExclusionReason.UNAUTHORIZED_SCOPE,
                        detail="Caller lacks required authorization scope",
                    )
                )
                continue

            score = _score_relevance(query_tokens, src, request.task_profile)
            if score < request.min_relevance:
                excluded.append(
                    ExcludedContextSection(
                        source_id=src.source_id,
                        kind=src.kind,
                        original_record_ref=src.uri,
                        reason=ExclusionReason.LOW_RELEVANCE,
                        relevance_score=score,
                        detail=f"Relevance {score:.3f} below threshold {request.min_relevance:.3f}",
                    )
                )
                continue

            authorized_scored.append((score, src))

        # Sort highest relevance first, deterministic tie-break by source_id
        authorized_scored.sort(key=lambda pair: (-pair[0], pair[1].source_id))

        included: list[IncludedContextChunk] = []
        used_tokens = 0
        repo_files_included = 0
        total_secrets_redacted = 0

        for score, src in authorized_scored:
            # 2. Repo-dump guardrail: avoid sending entire repositories by default
            if (
                src.kind == ContextSourceKind.REPOSITORY_FILE
                and repo_files_included >= request.max_repo_files
            ):
                excluded.append(
                    ExcludedContextSection(
                        source_id=src.source_id,
                        kind=src.kind,
                        original_record_ref=src.uri,
                        reason=ExclusionReason.REPO_DUMP_BLOCKED,
                        relevance_score=score,
                        detail=f"Exceeded max_repo_files cap ({request.max_repo_files})",
                    )
                )
                continue

            # 3. Secret redaction (never mutates authoritative record)
            sanitized_content, secret_count = redact_secrets(src.content)
            total_secrets_redacted += secret_count

            remaining_tokens = request.max_tokens - used_tokens
            if remaining_tokens <= 0:
                excluded.append(
                    ExcludedContextSection(
                        source_id=src.source_id,
                        kind=src.kind,
                        original_record_ref=src.uri,
                        reason=ExclusionReason.OVER_BUDGET,
                        relevance_score=score,
                        detail="Token budget exhausted",
                    )
                )
                continue

            raw_tokens = estimate_tokens(sanitized_content)
            compressed = False
            truncated = False
            applied_strategy = CompressionStrategy.NONE
            final_content = sanitized_content

            if raw_tokens > remaining_tokens:
                if remaining_tokens < 16:
                    excluded.append(
                        ExcludedContextSection(
                            source_id=src.source_id,
                            kind=src.kind,
                            original_record_ref=src.uri,
                            reason=ExclusionReason.OVER_BUDGET,
                            relevance_score=score,
                            detail="Insufficient remaining token budget",
                        )
                    )
                    continue
                final_content, truncated = _compress_content(
                    sanitized_content,
                    remaining_tokens,
                    request.compression_strategy,
                    query_tokens,
                )
                compressed = True
                applied_strategy = request.compression_strategy
                excluded.append(
                    ExcludedContextSection(
                        source_id=src.source_id,
                        kind=src.kind,
                        original_record_ref=src.uri,
                        reason=ExclusionReason.TRUNCATED,
                        relevance_score=score,
                        detail=f"Compressed from {raw_tokens} to {estimate_tokens(final_content)} tokens",
                    )
                )

            chunk_tokens = estimate_tokens(final_content)
            used_tokens += chunk_tokens
            if src.kind == ContextSourceKind.REPOSITORY_FILE:
                repo_files_included += 1

            included.append(
                IncludedContextChunk(
                    source_id=src.source_id,
                    kind=src.kind,
                    title=src.title,
                    original_record_ref=src.uri,
                    content=final_content,
                    relevance_score=score,
                    token_estimate=chunk_tokens,
                    compressed=compressed,
                    compression_method=applied_strategy,
                    truncated=truncated,
                    secrets_redacted=secret_count,
                )
            )

        avg_rel = (
            round(sum(c.relevance_score for c in included) / len(included), 4)
            if included
            else 0.0
        )
        utilization = round(used_tokens / request.max_tokens, 4)

        package = TaskContextPackage(
            package_id=f"ctxpkg-{uuid.uuid4().hex[:12]}",
            task_id=request.task_id,
            project_id=request.project_id,
            task_profile=request.task_profile,
            retrieval_timestamp=datetime.now(UTC),
            included_sources=included,
            excluded_sections=excluded,
            token_budget=request.max_tokens,
            token_estimate=used_tokens,
            budget_utilization=utilization,
            average_relevance=avg_rel,
            compression_method=request.compression_strategy,
            compression_version=request.compression_version,
            redacted_secret_count=total_secrets_redacted,
            authoritative_links_preserved=all(
                bool(chunk.original_record_ref) for chunk in included
            ),
        )
        self._packages[package.package_id] = package
        return package

    def get_package(self, package_id: str) -> TaskContextPackage | None:
        return self._packages.get(package_id)

    def list_packages(
        self,
        task_id: str | None = None,
        project_id: str | None = None,
    ) -> list[TaskContextPackage]:
        pkgs = list(self._packages.values())
        if task_id is not None:
            pkgs = [p for p in pkgs if p.task_id == task_id]
        if project_id is not None:
            pkgs = [p for p in pkgs if p.project_id == project_id]
        return pkgs

    def evaluate_package(
        self,
        package_id: str,
        outcome: ContextOutcomeRequest,
    ) -> ContextEvaluationSummary:
        pkg = self._packages.get(package_id)
        if pkg is None:
            raise KeyError(f"Context package '{package_id}' not found")

        included_ids = {c.source_id for c in pkg.included_sources}
        expected_ids = set(outcome.expected_source_ids)

        if expected_ids:
            hits = len(included_ids & expected_ids)
            recall = round(hits / len(expected_ids), 4)
            precision = round(hits / len(included_ids), 4) if included_ids else 0.0
            missing = sorted(expected_ids - included_ids)
        else:
            recall = 1.0
            precision = 1.0 if included_ids else 0.0
            missing = []

        summary = ContextEvaluationSummary(
            package_id=pkg.package_id,
            task_id=pkg.task_id,
            recall=recall,
            precision=precision,
            average_relevance=pkg.average_relevance,
            context_induced_error=outcome.context_induced_error,
            error_reason=outcome.error_reason,
            missing_expected_ids=missing,
        )
        self._evaluations.append(summary)
        return summary

    def get_metrics(self) -> ContextQualityMetrics:
        pkgs = list(self._packages.values())
        evals = self._evaluations

        total_secrets = sum(p.redacted_secret_count for p in pkgs)
        total_repo_blocked = sum(
            1
            for p in pkgs
            for ex in p.excluded_sections
            if ex.reason == ExclusionReason.REPO_DUMP_BLOCKED
        )
        mean_rel = (
            round(sum(p.average_relevance for p in pkgs) / len(pkgs), 4)
            if pkgs
            else 0.0
        )
        mean_recall = (
            round(sum(e.recall for e in evals) / len(evals), 4) if evals else 0.0
        )
        mean_precision = (
            round(sum(e.precision for e in evals) / len(evals), 4) if evals else 0.0
        )
        error_rate = (
            round(
                sum(1 for e in evals if e.context_induced_error) / len(evals),
                4,
            )
            if evals
            else 0.0
        )

        return ContextQualityMetrics(
            total_packages=len(pkgs),
            total_evaluations=len(evals),
            mean_relevance=mean_rel,
            mean_recall=mean_recall,
            mean_precision=mean_precision,
            context_induced_error_rate=error_rate,
            total_secrets_redacted=total_secrets,
            total_repo_dumps_blocked=total_repo_blocked,
        )
