"""Requirements analysis for converting approved EngineeringRequests into structured requirements and constraints."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum

from packages.discovery_contracts.models import (
    EngineeringRequest as DiscoveryEngineeringRequest,
)
from packages.discovery_contracts.models import (
    EngineeringRequestStatus,
)
from packages.envior_integration.request_contract import (
    DataClassification,
    EngineeringRequestValidator,
)
from packages.envior_integration.request_contract import (
    EngineeringRequest as IntegrationEngineeringRequest,
)


class RequirementPriority(StrEnum):
    """Priority level for a structured requirement."""

    MUST = "must"
    SHOULD = "should"
    COULD = "could"


class ConstraintKind(StrEnum):
    """Category of a structured constraint."""

    BUDGET = "budget"
    SECURITY = "security"
    COMPLIANCE = "compliance"
    PERFORMANCE = "performance"
    TECHNICAL = "technical"
    OPERATIONAL = "operational"


class IssueSeverity(StrEnum):
    """Severity of an ambiguity or conflict."""

    BLOCKING = "blocking"
    WARNING = "warning"


@dataclass(frozen=True)
class StructuredRequirement:
    """A normalized requirement extracted from an EngineeringRequest."""

    req_id: str
    description: str
    priority: RequirementPriority = RequirementPriority.MUST
    measurable: bool = False
    source: str = "request"


@dataclass(frozen=True)
class StructuredConstraint:
    """A normalized constraint extracted from an EngineeringRequest."""

    constraint_id: str
    description: str
    kind: ConstraintKind = ConstraintKind.TECHNICAL
    strict: bool = True
    source: str = "request"


@dataclass(frozen=True)
class AmbiguityItem:
    """An ambiguity detected in an EngineeringRequest before implementation."""

    item_id: str
    location: str
    description: str
    clarification_prompt: str
    severity: IssueSeverity = IssueSeverity.BLOCKING


@dataclass(frozen=True)
class ConflictItem:
    """A conflict detected between requirements, constraints, or metadata."""

    item_id: str
    left_ref: str
    right_ref: str
    description: str
    severity: IssueSeverity = IssueSeverity.BLOCKING


@dataclass
class RequirementsAnalysisResult:
    """Structured output of requirements analysis for an EngineeringRequest."""

    request_id: str
    approved: bool
    requirements: list[StructuredRequirement] = field(default_factory=list)
    constraints: list[StructuredConstraint] = field(default_factory=list)
    ambiguities: list[AmbiguityItem] = field(default_factory=list)
    conflicts: list[ConflictItem] = field(default_factory=list)
    rejection_reasons: list[str] = field(default_factory=list)

    @property
    def has_blocking_issues(self) -> bool:
        """Return True if any blocking ambiguities or conflicts were surfaced."""
        return any(a.severity == IssueSeverity.BLOCKING for a in self.ambiguities) or any(
            c.severity == IssueSeverity.BLOCKING for c in self.conflicts
        )

    @property
    def is_ready_for_implementation(self) -> bool:
        """Return True when the request is approved and free of blocking issues."""
        return self.approved and not self.has_blocking_issues


_VAGUE_TERMS = (
    "fast",
    "quick",
    "scalable",
    "flexible",
    "soon",
    "tbd",
    "etc",
    "appropriate",
    "reasonable",
    "user-friendly",
    "robust",
    "seamless",
    "as needed",
)

_MEASURABLE_PATTERN = re.compile(
    r"(\d+\s*(%|ms|s|sec|seconds|min|minutes|usd|\$|mb|gb|kb|rps|qps|requests|users|items))|"
    r"(<=|>=|<|>|at least|at most|within \d+|under \d+|no more than)",
    re.IGNORECASE,
)

_CONFLICT_PAIRS: tuple[tuple[str, str, str], ...] = (
    ("offline", "external api", "Offline-only requirement conflicts with external API usage."),
    ("offline", "cloud", "Offline-only requirement conflicts with cloud dependency."),
    ("zero cost", "paid", "Zero-cost constraint conflicts with paid service requirement."),
    ("no network", "webhook", "No-network constraint conflicts with webhook requirement."),
    (
        "stateless",
        "in-memory session",
        "Stateless constraint conflicts with in-memory session state.",
    ),
    ("read-only", "write", "Read-only constraint conflicts with write operation."),
)


def _is_measurable(text: str) -> bool:
    return bool(_MEASURABLE_PATTERN.search(text))


def _infer_priority(text: str) -> RequirementPriority:
    lowered = text.lower()
    if any(tok in lowered for tok in ("optional", "nice to have", "could")):
        return RequirementPriority.COULD
    if any(tok in lowered for tok in ("should", "prefer", "recommended")):
        return RequirementPriority.SHOULD
    return RequirementPriority.MUST


def _infer_constraint_kind(text: str) -> ConstraintKind:
    lowered = text.lower()
    if any(tok in lowered for tok in ("budget", "cost", "usd", "$", "token")):
        return ConstraintKind.BUDGET
    if any(tok in lowered for tok in ("auth", "encrypt", "sandbox", "secret", "pii", "security")):
        return ConstraintKind.SECURITY
    if any(tok in lowered for tok in ("gdpr", "hipaa", "soc2", "compliance", "audit")):
        return ConstraintKind.COMPLIANCE
    if any(tok in lowered for tok in ("latency", "ms", "throughput", "rps", "memory", "cpu")):
        return ConstraintKind.PERFORMANCE
    if any(tok in lowered for tok in ("uptime", "sla", "deploy", "region", "backup")):
        return ConstraintKind.OPERATIONAL
    return ConstraintKind.TECHNICAL


class RequirementsAnalyzer:
    """Converts approved EngineeringRequests into structured requirements and constraints."""

    def __init__(self, validator: EngineeringRequestValidator | None = None) -> None:
        self._validator = validator or EngineeringRequestValidator()

    def analyze(
        self,
        request: IntegrationEngineeringRequest | DiscoveryEngineeringRequest,
    ) -> RequirementsAnalysisResult:
        """Analyze an EngineeringRequest, surfacing ambiguities and conflicts before implementation."""
        if isinstance(request, IntegrationEngineeringRequest):
            return self._analyze_integration_request(request)
        if isinstance(request, DiscoveryEngineeringRequest):
            return self._analyze_discovery_request(request)
        raise TypeError(f"Unsupported request type: {type(request).__name__}")

    def _analyze_integration_request(
        self,
        request: IntegrationEngineeringRequest,
    ) -> RequirementsAnalysisResult:
        validation = self._validator.validate(request)
        if not validation.is_accepted:
            return RequirementsAnalysisResult(
                request_id=request.request_id,
                approved=False,
                rejection_reasons=list(validation.reasons),
            )

        requirements = [
            StructuredRequirement(
                req_id=f"REQ-{idx}",
                description=item.strip(),
                priority=_infer_priority(item),
                measurable=_is_measurable(item),
                source="requirements",
            )
            for idx, item in enumerate(request.requirements, start=1)
            if item.strip()
        ]

        constraints = [
            StructuredConstraint(
                constraint_id=f"CON-{idx}",
                description=item.strip(),
                kind=_infer_constraint_kind(item),
                strict=True,
                source="constraints",
            )
            for idx, item in enumerate(request.constraints, start=1)
            if item.strip()
        ]

        # Add implicit budget constraint from BudgetLimit
        constraints.append(
            StructuredConstraint(
                constraint_id=f"CON-{len(constraints) + 1}",
                description=(
                    f"Budget limit: max ${request.budget.max_cost_usd:.2f} USD, "
                    f"max {request.budget.max_duration_seconds}s"
                ),
                kind=ConstraintKind.BUDGET,
                strict=True,
                source="budget",
            )
        )

        ambiguities = self._detect_ambiguities(
            requirements=requirements,
            acceptance_criteria=request.acceptance_criteria,
        )
        conflicts = self._detect_conflicts(
            requirements=requirements,
            constraints=constraints,
            data_classification=request.data_classification,
        )

        return RequirementsAnalysisResult(
            request_id=request.request_id,
            approved=True,
            requirements=requirements,
            constraints=constraints,
            ambiguities=ambiguities,
            conflicts=conflicts,
        )

    def _analyze_discovery_request(
        self,
        request: DiscoveryEngineeringRequest,
    ) -> RequirementsAnalysisResult:
        if request.status not in (
            EngineeringRequestStatus.SUBMITTED,
            EngineeringRequestStatus.IN_PROGRESS,
        ):
            return RequirementsAnalysisResult(
                request_id=request.id,
                approved=False,
                rejection_reasons=[
                    f"EngineeringRequest '{request.id}' has status '{request.status.value}' and is not approved for analysis."
                ],
            )

        # Split specification sentences into structured requirements/constraints
        raw_clauses = [
            clause.strip()
            for clause in re.split(r"[;\n]+", request.specification)
            if clause.strip()
        ]
        requirements: list[StructuredRequirement] = []
        constraints: list[StructuredConstraint] = []

        for clause in raw_clauses:
            lowered = clause.lower()
            if any(
                tok in lowered
                for tok in ("must not", "cannot", "limit", "budget", "only", "constraint")
            ):
                constraints.append(
                    StructuredConstraint(
                        constraint_id=f"CON-{len(constraints) + 1}",
                        description=clause,
                        kind=_infer_constraint_kind(clause),
                        strict=True,
                        source="specification",
                    )
                )
            else:
                requirements.append(
                    StructuredRequirement(
                        req_id=f"REQ-{len(requirements) + 1}",
                        description=clause,
                        priority=_infer_priority(clause),
                        measurable=_is_measurable(clause),
                        source="specification",
                    )
                )

        ambiguities = self._detect_ambiguities(
            requirements=requirements,
            acceptance_criteria=request.acceptance_criteria,
        )
        conflicts = self._detect_conflicts(
            requirements=requirements,
            constraints=constraints,
            data_classification=None,
        )

        return RequirementsAnalysisResult(
            request_id=request.id,
            approved=True,
            requirements=requirements,
            constraints=constraints,
            ambiguities=ambiguities,
            conflicts=conflicts,
        )

    def _detect_ambiguities(
        self,
        requirements: list[StructuredRequirement],
        acceptance_criteria: list[str],
    ) -> list[AmbiguityItem]:
        ambiguities: list[AmbiguityItem] = []

        for req in requirements:
            lowered = req.description.lower()
            matched_vague = [
                term for term in _VAGUE_TERMS if re.search(rf"\b{re.escape(term)}\b", lowered)
            ]
            if matched_vague and not req.measurable:
                ambiguities.append(
                    AmbiguityItem(
                        item_id=f"AMB-{len(ambiguities) + 1}",
                        location=req.req_id,
                        description=(
                            f"Requirement '{req.req_id}' uses vague term(s) "
                            f"({', '.join(matched_vague)}) without measurable criteria."
                        ),
                        clarification_prompt=(
                            f"Specify measurable target(s) for {req.req_id}: '{req.description}'."
                        ),
                        severity=IssueSeverity.BLOCKING,
                    )
                )

        for idx, criterion in enumerate(acceptance_criteria, start=1):
            lowered = criterion.lower()
            matched_vague = [
                term for term in _VAGUE_TERMS if re.search(rf"\b{re.escape(term)}\b", lowered)
            ]
            if matched_vague and not _is_measurable(criterion):
                ambiguities.append(
                    AmbiguityItem(
                        item_id=f"AMB-{len(ambiguities) + 1}",
                        location=f"AC-{idx}",
                        description=(
                            f"Acceptance criterion AC-{idx} uses vague term(s) "
                            f"({', '.join(matched_vague)}) without measurable criteria."
                        ),
                        clarification_prompt=(
                            f"Define an objective pass/fail threshold for AC-{idx}: '{criterion}'."
                        ),
                        severity=IssueSeverity.BLOCKING,
                    )
                )

        return ambiguities

    def _detect_conflicts(
        self,
        requirements: list[StructuredRequirement],
        constraints: list[StructuredConstraint],
        data_classification: DataClassification | None,
    ) -> list[ConflictItem]:
        conflicts: list[ConflictItem] = []
        items: list[tuple[str, str]] = [(r.req_id, r.description.lower()) for r in requirements] + [
            (c.constraint_id, c.description.lower()) for c in constraints
        ]

        for i, (left_id, left_text) in enumerate(items):
            for right_id, right_text in items[i + 1 :]:
                for term_a, term_b, reason in _CONFLICT_PAIRS:
                    if (term_a in left_text and term_b in right_text) or (
                        term_b in left_text and term_a in right_text
                    ):
                        conflicts.append(
                            ConflictItem(
                                item_id=f"CONF-{len(conflicts) + 1}",
                                left_ref=left_id,
                                right_ref=right_id,
                                description=reason,
                                severity=IssueSeverity.BLOCKING,
                            )
                        )

        if data_classification == DataClassification.PUBLIC:
            for ref_id, text in items:
                if any(tok in text for tok in ("pii", "confidential", "restricted", "secret")):
                    conflicts.append(
                        ConflictItem(
                            item_id=f"CONF-{len(conflicts) + 1}",
                            left_ref="data_classification",
                            right_ref=ref_id,
                            description=(
                                f"Data classification is 'public' but {ref_id} references sensitive data."
                            ),
                            severity=IssueSeverity.BLOCKING,
                        )
                    )

        return conflicts
