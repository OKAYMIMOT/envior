"""Failure diagnosis for build and test verification (PR 14.6).

Classifies failures and links them to logs, traces, code locations,
requirements, and likely causes, explicitly distinguishing a confirmed
root cause from candidate explanations.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class FailureCategory(str, Enum):
    """Classification of a build, test, or runtime failure."""

    SYNTAX_OR_IMPORT = "syntax_or_import"
    ASSERTION_OR_LOGIC = "assertion_or_logic"
    RUNTIME_EXCEPTION = "runtime_exception"
    TIMEOUT_OR_RESOURCE = "timeout_or_resource"
    DEPENDENCY_OR_ENV = "dependency_or_env"
    SECURITY_OR_POLICY = "security_or_policy"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class CodeLocation:
    """A source code location linked to a failure."""

    file_path: str
    line_number: Optional[int] = None
    symbol: Optional[str] = None


@dataclass(frozen=True)
class CauseHypothesis:
    """A root-cause hypothesis, either confirmed or candidate."""

    description: str
    confidence: float
    is_confirmed: bool
    supporting_evidence: list[str] = field(default_factory=list)


@dataclass
class DiagnosisReport:
    """Structured failure diagnosis linking evidence and cause."""

    failure_id: str
    category: FailureCategory
    summary: str
    logs: list[str] = field(default_factory=list)
    traces: list[str] = field(default_factory=list)
    code_locations: list[CodeLocation] = field(default_factory=list)
    requirement_ids: list[str] = field(default_factory=list)
    build_revision: Optional[str] = None
    confirmed_cause: Optional[CauseHypothesis] = None
    candidate_explanations: list[CauseHypothesis] = field(default_factory=list)

    @property
    def has_confirmed_cause(self) -> bool:
        """Return True when a confirmed root cause was identified."""
        return self.confirmed_cause is not None and self.confirmed_cause.is_confirmed


_TRACE_FILE_RE = re.compile(
    r'File "(?P<file>[^"]+)", line (?P<line>\d+)(?:, in (?P<symbol>[^\s]+))?'
)

_CATEGORY_RULES: list[tuple[FailureCategory, tuple[str, ...]]] = [
    (
        FailureCategory.SECURITY_OR_POLICY,
        ("policy", "security", "unauthorized", "forbidden", "secret", "vulnerability"),
    ),
    (
        FailureCategory.SYNTAX_OR_IMPORT,
        ("syntaxerror", "importerror", "modulenotfounderror", "indentationerror"),
    ),
    (
        FailureCategory.ASSERTION_OR_LOGIC,
        ("assertionerror", "assert ", "expected ", "mismatch"),
    ),
    (
        FailureCategory.TIMEOUT_OR_RESOURCE,
        ("timeouterror", "timed out", "timeout", "memoryerror", "out of memory", "oom"),
    ),
    (
        FailureCategory.DEPENDENCY_OR_ENV,
        (
            "connectionerror",
            "connection refused",
            "filenotfounderror",
            "permissionerror",
            "environment variable",
            "econnrefused",
        ),
    ),
    (
        FailureCategory.RUNTIME_EXCEPTION,
        (
            "typeerror",
            "valueerror",
            "keyerror",
            "attributeerror",
            "zerodivisionerror",
            "indexerror",
            "runtimeerror",
        ),
    ),
]


def classify_failure(
    error_message: str,
    stack_trace: str = "",
    logs: Optional[list[str]] = None,
) -> FailureCategory:
    """Classify a failure into a FailureCategory from error text, trace, and logs."""
    combined = "\n".join([error_message, stack_trace, *(logs or [])]).lower()
    for category, keywords in _CATEGORY_RULES:
        if any(kw in combined for kw in keywords):
            return category
    return FailureCategory.UNKNOWN


def extract_code_locations(stack_trace: str) -> list[CodeLocation]:
    """Extract CodeLocation entries from a Python-style stack trace."""
    locations: list[CodeLocation] = []
    for match in _TRACE_FILE_RE.finditer(stack_trace):
        locations.append(
            CodeLocation(
                file_path=match.group("file"),
                line_number=int(match.group("line")),
                symbol=match.group("symbol"),
            )
        )
    return locations


class FailureDiagnoser:
    """Diagnoses failures and links them to logs, traces, code, and requirements."""

    def diagnose(
        self,
        failure_id: str,
        error_message: str,
        *,
        stack_trace: str = "",
        logs: Optional[list[str]] = None,
        traces: Optional[list[str]] = None,
        requirement_ids: Optional[list[str]] = None,
        build_revision: Optional[str] = None,
    ) -> DiagnosisReport:
        """Produce a DiagnosisReport distinguishing confirmed cause from candidates."""
        log_list = list(logs or [])
        trace_list = list(traces or [])
        if stack_trace and stack_trace not in trace_list:
            trace_list.insert(0, stack_trace)

        category = classify_failure(error_message, stack_trace, log_list)
        code_locations = extract_code_locations(stack_trace)
        req_ids = list(requirement_ids or [])

        confirmed_cause: Optional[CauseHypothesis] = None
        candidates: list[CauseHypothesis] = []

        # A cause is confirmed only when we have direct, unambiguous evidence:
        # a concrete code location from a stack trace + a deterministic category.
        deterministic_categories = {
            FailureCategory.SYNTAX_OR_IMPORT,
            FailureCategory.ASSERTION_OR_LOGIC,
            FailureCategory.RUNTIME_EXCEPTION,
            FailureCategory.SECURITY_OR_POLICY,
        }
        if code_locations and category in deterministic_categories:
            top_loc = code_locations[-1]
            loc_str = f"{top_loc.file_path}:{top_loc.line_number}"
            confirmed_cause = CauseHypothesis(
                description=f"{category.value} at {loc_str}: {error_message}",
                confidence=0.95,
                is_confirmed=True,
                supporting_evidence=[loc_str, error_message],
            )
        else:
            candidates = self._build_candidates(
                category, error_message, log_list, code_locations
            )

        return DiagnosisReport(
            failure_id=failure_id,
            category=category,
            summary=f"[{category.value}] {error_message}",
            logs=log_list,
            traces=trace_list,
            code_locations=code_locations,
            requirement_ids=req_ids,
            build_revision=build_revision,
            confirmed_cause=confirmed_cause,
            candidate_explanations=candidates,
        )

    def _build_candidates(
        self,
        category: FailureCategory,
        error_message: str,
        logs: list[str],
        code_locations: list[CodeLocation],
    ) -> list[CauseHypothesis]:
        evidence = [error_message] + logs[:2]
        if category == FailureCategory.TIMEOUT_OR_RESOURCE:
            return [
                CauseHypothesis(
                    description="Operation exceeded time or memory budget.",
                    confidence=0.65,
                    is_confirmed=False,
                    supporting_evidence=evidence,
                ),
                CauseHypothesis(
                    description="Downstream dependency or I/O stall caused hang.",
                    confidence=0.45,
                    is_confirmed=False,
                    supporting_evidence=evidence,
                ),
            ]
        if category == FailureCategory.DEPENDENCY_OR_ENV:
            return [
                CauseHypothesis(
                    description="Missing or misconfigured environment/dependency.",
                    confidence=0.7,
                    is_confirmed=False,
                    supporting_evidence=evidence,
                ),
                CauseHypothesis(
                    description="External service unreachable or permission denied.",
                    confidence=0.5,
                    is_confirmed=False,
                    supporting_evidence=evidence,
                ),
            ]
        return [
            CauseHypothesis(
                description=f"Candidate {category.value} cause: {error_message}",
                confidence=0.4 if not code_locations else 0.6,
                is_confirmed=False,
                supporting_evidence=evidence,
            )
        ]
