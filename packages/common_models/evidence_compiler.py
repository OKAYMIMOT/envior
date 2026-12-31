"""Acceptance-criteria and evidence compiler (P1-04).

Turns every meaningful requirement in a canonical ProjectContract into a
measurable, non-circular verification plan before implementation, linking
stable requirement IDs to observable acceptance criteria, evidence types,
test IDs, and quality gates.
"""

from __future__ import annotations

import re
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from packages.common_models.project_contract import (
    AcceptanceCriterion,
    ProjectContract,
    Requirement,
    RequirementKind,
    RequirementPriority,
    RequirementStatus,
)


class EvidenceCompilationError(ValueError):
    """Raised in strict mode when mandatory requirements lack a valid evidence plan."""


class EvidenceType(StrEnum):
    """Supported verification evidence categories."""

    UNIT = "unit"
    INTEGRATION = "integration"
    BROWSER = "browser"
    SECURITY = "security"
    PERFORMANCE = "performance"
    MIGRATION = "migration"
    MANUAL_APPROVAL = "manual_approval"
    OPERATIONAL_PROOF = "operational_proof"


class QualityGate(StrEnum):
    """Quality gates enforced by the verification pipeline."""

    GATE_UNIT_TESTS = "gate_unit_tests"
    GATE_INTEGRATION_TESTS = "gate_integration_tests"
    GATE_E2E_BROWSER = "gate_e2e_browser"
    GATE_SECURITY_SCAN = "gate_security_scan"
    GATE_PERFORMANCE_BENCHMARK = "gate_performance_benchmark"
    GATE_MIGRATION_SAFETY = "gate_migration_safety"
    GATE_MANUAL_SIGNOFF = "gate_manual_signoff"
    GATE_OPERATIONAL_READINESS = "gate_operational_readiness"


EVIDENCE_TO_GATE: dict[EvidenceType, QualityGate] = {
    EvidenceType.UNIT: QualityGate.GATE_UNIT_TESTS,
    EvidenceType.INTEGRATION: QualityGate.GATE_INTEGRATION_TESTS,
    EvidenceType.BROWSER: QualityGate.GATE_E2E_BROWSER,
    EvidenceType.SECURITY: QualityGate.GATE_SECURITY_SCAN,
    EvidenceType.PERFORMANCE: QualityGate.GATE_PERFORMANCE_BENCHMARK,
    EvidenceType.MIGRATION: QualityGate.GATE_MIGRATION_SAFETY,
    EvidenceType.MANUAL_APPROVAL: QualityGate.GATE_MANUAL_SIGNOFF,
    EvidenceType.OPERATIONAL_PROOF: QualityGate.GATE_OPERATIONAL_READINESS,
}

# Patterns indicating circular or unmeasurable acceptance statements
_CIRCULAR_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bworks?\s+as\s+expected\b", re.IGNORECASE),
    re.compile(r"\bfunctions?\s+properly\b", re.IGNORECASE),
    re.compile(r"\bis\s+implemented\b", re.IGNORECASE),
    re.compile(r"\bis\s+complete(?:d)?\b", re.IGNORECASE),
    re.compile(r"\breturns?\s+success\b", re.IGNORECASE),
    re.compile(r"\bsucceeds?\s+without\s+error\b", re.IGNORECASE),
    re.compile(r"\bdoes\s+not\s+crash\b", re.IGNORECASE),
)

# Patterns indicating trivial test assertions that only check generic success
_TRIVIAL_ASSERTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^\s*assert\s+\w+\s*(?:is\s+True|==\s*True)?\s*$", re.IGNORECASE),
    re.compile(r"^\s*assert\s+\w+\.ok\s*$", re.IGNORECASE),
    re.compile(r"\breturns?\s+success\b", re.IGNORECASE),
    re.compile(r"\bfunction\s+succeeds\b", re.IGNORECASE),
    re.compile(r"\bdoes\s+not\s+raise\b", re.IGNORECASE),
)

# Observable / measurable indicators for acceptance criteria
_MEASURABLE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(given|when|then|verify|verifies|assert|rejects?|blocks?|persists?|renders?|"
        r"returns?\s+(?:http|status|\d{3}|json|a\s+list|the\s+)|emits?|transitions?|"
        r"completes?\s+within|under\s+\d+|less\s+than\s+\d+|at\s+least\s+\d+|"
        r"zero\s+|no\s+high|rollback|audit\s+log|signed\s+off|runbook)\b",
        re.IGNORECASE,
    ),
)

# Keyword heuristics for selecting evidence types
_EVIDENCE_KEYWORDS: dict[EvidenceType, tuple[str, ...]] = {
    EvidenceType.SECURITY: (
        "security",
        "auth",
        "rbac",
        "permission",
        "encrypt",
        "pii",
        "secret",
        "token",
        "xss",
        "csrf",
        "injection",
        "vulnerability",
        "audit",
        "compliance",
    ),
    EvidenceType.PERFORMANCE: (
        "latency",
        "throughput",
        "slo",
        "sla",
        "p95",
        "p99",
        "millisecond",
        "ms",
        "qps",
        "rps",
        "benchmark",
        "scale",
        "load",
        "performance",
    ),
    EvidenceType.BROWSER: (
        "ui",
        "frontend",
        "browser",
        "page",
        "dashboard",
        "button",
        "form",
        "modal",
        "wcag",
        "accessibility",
        "render",
        "click",
        "responsive",
    ),
    EvidenceType.MIGRATION: (
        "migration",
        "migrate",
        "schema",
        "backfill",
        "upgrade",
        "downgrade",
        "rollback",
        "alembic",
    ),
    EvidenceType.INTEGRATION: (
        "api",
        "endpoint",
        "webhook",
        "database",
        "integration",
        "external",
        "queue",
        "pubsub",
        "http",
        "rest",
        "graphql",
        "service",
    ),
    EvidenceType.OPERATIONAL_PROOF: (
        "deploy",
        "runbook",
        "monitoring",
        "alert",
        "backup",
        "restore",
        "disaster",
        "healthcheck",
        "observability",
        "telemetry",
        "incident",
    ),
    EvidenceType.MANUAL_APPROVAL: (
        "manual approval",
        "sign-off",
        "signoff",
        "legal review",
        "human review",
        "board approval",
        "governance",
    ),
}


class EvidenceWaiver(BaseModel):
    """Explicit waiver allowing a mandatory requirement without an automated evidence plan."""

    requirement_id: str = Field(..., min_length=1)
    reason: str = Field(..., min_length=10)
    approved_by: str = Field(..., min_length=1)
    expires_at: datetime | None = None


class TestAssertionSpec(BaseModel):
    """Concrete, non-trivial test specification linked to a stable requirement ID."""

    test_id: str = Field(..., min_length=1)
    requirement_id: str = Field(..., min_length=1)
    criterion_id: str = Field(..., min_length=1)
    evidence_type: EvidenceType
    quality_gate: QualityGate
    observable_assertion: str = Field(..., min_length=10)
    target_metric: str | None = None


class CompiledCriterion(BaseModel):
    """Compiled acceptance criterion with evidence types, test links, and quality checks."""

    criterion_id: str = Field(..., min_length=1)
    requirement_id: str = Field(..., min_length=1)
    observable_statement: str = Field(..., min_length=1)
    evidence_types: list[EvidenceType] = Field(default_factory=list)
    test_ids: list[str] = Field(default_factory=list)
    quality_gates: list[QualityGate] = Field(default_factory=list)
    assertions: list[TestAssertionSpec] = Field(default_factory=list)
    is_measurable: bool = True
    is_non_circular: bool = True
    quality_issues: list[str] = Field(default_factory=list)


class UntestedRequirementFinding(BaseModel):
    """Detected requirement that lacks a valid test or evidence strategy."""

    requirement_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    priority: RequirementPriority
    reason: str = Field(..., min_length=1)
    blocking: bool = True


class VerificationPlan(BaseModel):
    """Complete pre-implementation verification plan compiled from a ProjectContract."""

    contract_id: str = Field(..., min_length=1)
    contract_version: str = Field(..., min_length=1)
    criteria: list[CompiledCriterion] = Field(default_factory=list)
    test_specs: list[TestAssertionSpec] = Field(default_factory=list)
    gate_bindings: dict[str, list[str]] = Field(default_factory=dict)
    requirement_index: dict[str, list[str]] = Field(default_factory=dict)
    untested_requirements: list[UntestedRequirementFinding] = Field(default_factory=list)
    waivers: list[EvidenceWaiver] = Field(default_factory=list)
    implementation_ready: bool = False
    blocking_reasons: list[str] = Field(default_factory=list)

    def to_verifier_payload(self) -> dict[str, Any]:
        """Export a stable payload keyed by requirement_id for downstream verifiers."""
        waiver_map = {w.requirement_id: w for w in self.waivers}
        criteria_by_req: dict[str, list[CompiledCriterion]] = {}
        for item in self.criteria:
            criteria_by_req.setdefault(item.requirement_id, []).append(item)

        requirements_payload: dict[str, dict[str, Any]] = {}
        all_req_ids = set(self.requirement_index.keys()) | set(waiver_map.keys())
        for req_id in sorted(all_req_ids):
            req_criteria = criteria_by_req.get(req_id, [])
            test_ids = sorted({tid for c in req_criteria for tid in c.test_ids})
            gates = sorted({g.value for c in req_criteria for g in c.quality_gates})
            evidence_types = sorted({e.value for c in req_criteria for e in c.evidence_types})
            requirements_payload[req_id] = {
                "requirement_id": req_id,
                "criterion_ids": [c.criterion_id for c in req_criteria],
                "test_ids": test_ids,
                "quality_gates": gates,
                "evidence_types": evidence_types,
                "waived": req_id in waiver_map,
                "waiver_reason": waiver_map[req_id].reason if req_id in waiver_map else None,
            }

        return {
            "contract_id": self.contract_id,
            "contract_version": self.contract_version,
            "implementation_ready": self.implementation_ready,
            "gate_bindings": self.gate_bindings,
            "requirements": requirements_payload,
        }


def _slugify(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", value.strip().lower()).strip("_")
    return cleaned or "req"


def validate_criterion_quality(
    statement: str,
    requirement_title: str = "",
) -> tuple[bool, bool, list[str]]:
    """Evaluate whether an acceptance criterion is measurable and non-circular."""
    issues: list[str] = []
    normalized = statement.strip()
    if len(normalized) < 12:
        issues.append("Criterion is too short to describe an observable outcome.")

    is_non_circular = True
    for pattern in _CIRCULAR_PATTERNS:
        if pattern.search(normalized):
            is_non_circular = False
            issues.append(
                f"Criterion uses circular or vague phrasing matching '{pattern.pattern}'."
            )
            break

    if requirement_title:
        norm_title = re.sub(r"[^a-z0-9]+", " ", requirement_title.lower()).strip()
        norm_stmt = re.sub(r"[^a-z0-9]+", " ", normalized.lower()).strip()
        if norm_title and norm_stmt == norm_title:
            is_non_circular = False
            issues.append(
                "Criterion merely restates the requirement title without observable behavior."
            )

    is_measurable = any(p.search(normalized) for p in _MEASURABLE_PATTERNS)
    if not is_measurable:
        issues.append("Criterion lacks measurable or observable verification language.")

    return is_measurable, is_non_circular, issues


def validate_assertion_non_trivial(assertion: str) -> bool:
    """Return False if a test assertion merely checks generic success."""
    text = assertion.strip()
    if len(text) < 12:
        return False
    return not any(p.search(text) for p in _TRIVIAL_ASSERTION_PATTERNS)


def select_evidence_types(requirement: Requirement) -> list[EvidenceType]:
    """Select appropriate verification evidence types for a requirement."""
    corpus = " ".join(
        [
            requirement.title,
            requirement.description,
            " ".join(requirement.tags),
        ]
    ).lower()

    selected: list[EvidenceType] = []
    for ev_type, keywords in _EVIDENCE_KEYWORDS.items():
        if any(kw in corpus for kw in keywords):
            selected.append(ev_type)

    if not selected:
        if requirement.kind == RequirementKind.NON_FUNCTIONAL:
            selected.append(EvidenceType.OPERATIONAL_PROOF)
        else:
            selected.append(EvidenceType.UNIT)

    return selected


def _build_observable_statement(
    requirement: Requirement, evidence_types: list[EvidenceType]
) -> str:
    """Synthesize a measurable, non-circular observable acceptance statement."""
    primary = evidence_types[0]
    subject = requirement.title.strip().rstrip(".")
    templates: dict[EvidenceType, str] = {
        EvidenceType.UNIT: (
            f"Given valid and invalid inputs for '{subject}', verify the component returns "
            f"expected deterministic state transitions and rejects malformed inputs with explicit errors."
        ),
        EvidenceType.INTEGRATION: (
            f"When executing the integrated workflow for '{subject}', verify persisted state, "
            f"HTTP status codes, and response payload schema match the contract."
        ),
        EvidenceType.BROWSER: (
            f"When a user completes '{subject}' in a real browser, verify the rendered DOM elements, "
            f"interactive state updates, and zero uncaught console errors."
        ),
        EvidenceType.SECURITY: (
            f"When exercising '{subject}' with unauthorized or adversarial inputs, verify access is "
            f"rejected with HTTP 401/403, secrets remain redacted, and zero high-severity findings occur."
        ),
        EvidenceType.PERFORMANCE: (
            f"Under target load for '{subject}', verify p95 latency and throughput stay within "
            f"the declared SLO threshold with zero timeout errors."
        ),
        EvidenceType.MIGRATION: (
            f"When running the schema/data migration for '{subject}', verify forward migration "
            f"preserves record integrity and rollback restores the prior schema cleanly."
        ),
        EvidenceType.MANUAL_APPROVAL: (
            f"Before release of '{subject}', verify documented sign-off from the designated approver "
            f"is recorded in the audit log."
        ),
        EvidenceType.OPERATIONAL_PROOF: (
            f"In a live or staging environment for '{subject}', verify health checks, telemetry "
            f"metrics, and runbook recovery procedures complete within target thresholds."
        ),
    }
    return templates[primary]


def _build_assertion_spec(
    requirement: Requirement,
    criterion_id: str,
    evidence_type: EvidenceType,
) -> TestAssertionSpec:
    """Create a deterministic, non-trivial test assertion spec for a requirement."""
    req_slug = _slugify(requirement.id)
    test_id = f"test_{req_slug}_{evidence_type.value}"
    gate = EVIDENCE_TO_GATE[evidence_type]
    subject = requirement.title.strip().rstrip(".")

    assertions_by_type: dict[EvidenceType, tuple[str, str | None]] = {
        EvidenceType.UNIT: (
            f"Assert output fields and state invariants for '{subject}' match expected values and invalid inputs raise validation errors.",
            "100% branch pass on boundary cases",
        ),
        EvidenceType.INTEGRATION: (
            f"Assert API/service response status code, JSON schema fields, and persisted database records for '{subject}'.",
            "contract schema + persistence match",
        ),
        EvidenceType.BROWSER: (
            f"Assert rendered UI elements, accessibility attributes, and post-action DOM state for '{subject}' with zero console errors.",
            "0 console errors, visible target state",
        ),
        EvidenceType.SECURITY: (
            f"Assert unauthorized requests to '{subject}' return HTTP 401/403, payloads redact secrets, and static/security scan reports 0 critical findings.",
            "0 critical/high vulnerabilities",
        ),
        EvidenceType.PERFORMANCE: (
            f"Assert p95 latency and error rate for '{subject}' remain below the configured SLO budget under sustained load.",
            "p95 <= SLO, error_rate == 0%",
        ),
        EvidenceType.MIGRATION: (
            f"Assert forward migration for '{subject}' preserves row counts and checksums, and downgrade rollback restores prior schema.",
            "0 data loss on up/down migration",
        ),
        EvidenceType.MANUAL_APPROVAL: (
            f"Assert approval artifact for '{subject}' contains approver identity, timestamp, and explicit approval status.",
            "recorded sign-off artifact",
        ),
        EvidenceType.OPERATIONAL_PROOF: (
            f"Assert health endpoint, structured telemetry emission, and recovery drill evidence exist for '{subject}'.",
            "verified operational telemetry + runbook",
        ),
    }

    observable_assertion, target_metric = assertions_by_type[evidence_type]
    return TestAssertionSpec(
        test_id=test_id,
        requirement_id=requirement.id,
        criterion_id=criterion_id,
        evidence_type=evidence_type,
        quality_gate=gate,
        observable_assertion=observable_assertion,
        target_metric=target_metric,
    )


def compile_requirement_to_criteria(
    requirement: Requirement,
    existing_criteria: list[AcceptanceCriterion] | None = None,
) -> CompiledCriterion:
    """Compile a single Requirement into an observable CompiledCriterion with test links."""
    evidence_types = select_evidence_types(requirement)
    criterion_id = f"ac_{_slugify(requirement.id)}"

    # Prefer an existing criterion linked to this requirement if it is measurable and non-circular
    chosen_statement: str | None = None
    if existing_criteria:
        for ac in existing_criteria:
            if requirement.id in ac.requirement_ids:
                measurable, non_circular, _ = validate_criterion_quality(
                    ac.description, requirement_title=requirement.title
                )
                if measurable and non_circular:
                    chosen_statement = ac.description.strip()
                    criterion_id = ac.id
                    break

    if chosen_statement is None:
        chosen_statement = _build_observable_statement(requirement, evidence_types)

    is_measurable, is_non_circular, quality_issues = validate_criterion_quality(
        chosen_statement, requirement_title=requirement.title
    )

    assertions = [
        _build_assertion_spec(requirement, criterion_id, ev_type) for ev_type in evidence_types
    ]
    test_ids = [spec.test_id for spec in assertions]
    quality_gates = list(dict.fromkeys(spec.quality_gate for spec in assertions))

    return CompiledCriterion(
        criterion_id=criterion_id,
        requirement_id=requirement.id,
        observable_statement=chosen_statement,
        evidence_types=evidence_types,
        test_ids=test_ids,
        quality_gates=quality_gates,
        assertions=assertions,
        is_measurable=is_measurable,
        is_non_circular=is_non_circular,
        quality_issues=quality_issues,
    )


def detect_untested_requirements(
    contract: ProjectContract,
    compiled_criteria: list[CompiledCriterion],
    waivers: list[EvidenceWaiver] | None = None,
) -> list[UntestedRequirementFinding]:
    """Detect requirements that lack a valid, measurable test strategy."""
    waived_ids = {w.requirement_id for w in (waivers or [])}
    criteria_by_req: dict[str, list[CompiledCriterion]] = {}
    for item in compiled_criteria:
        criteria_by_req.setdefault(item.requirement_id, []).append(item)

    findings: list[UntestedRequirementFinding] = []
    for req in contract.requirements:
        if req.status in {RequirementStatus.DEFERRED, RequirementStatus.REJECTED}:
            continue
        if req.priority == RequirementPriority.WONT:
            continue

        req_criteria = criteria_by_req.get(req.id, [])
        is_mandatory = req.priority == RequirementPriority.MUST
        is_waived = req.id in waived_ids

        if not req_criteria:
            findings.append(
                UntestedRequirementFinding(
                    requirement_id=req.id,
                    title=req.title,
                    priority=req.priority,
                    reason="No acceptance criteria or evidence plan linked to requirement.",
                    blocking=is_mandatory and not is_waived,
                )
            )
            continue

        valid_tests = [
            spec
            for c in req_criteria
            if c.is_measurable and c.is_non_circular
            for spec in c.assertions
            if validate_assertion_non_trivial(spec.observable_assertion)
        ]
        if not valid_tests:
            findings.append(
                UntestedRequirementFinding(
                    requirement_id=req.id,
                    title=req.title,
                    priority=req.priority,
                    reason="Linked criteria are circular, unmeasurable, or only contain trivial assertions.",
                    blocking=is_mandatory and not is_waived,
                )
            )

    return findings


def compile_verification_plan(
    contract: ProjectContract,
    waivers: list[EvidenceWaiver] | None = None,
    strict: bool = False,
    auto_compile_missing: bool = True,
) -> VerificationPlan:
    """Compile a ProjectContract into a verifier-ready VerificationPlan.

    When auto_compile_missing=False, only existing contract.acceptance_criteria are
    evaluated, allowing callers to audit whether a contract already has coverage.
    """
    waiver_list = list(waivers or [])
    waived_ids = {w.requirement_id for w in waiver_list}

    compiled: list[CompiledCriterion] = []
    all_specs: list[TestAssertionSpec] = []
    gate_bindings: dict[str, list[str]] = {}
    requirement_index: dict[str, list[str]] = {}

    for req in contract.requirements:
        if req.status in {RequirementStatus.DEFERRED, RequirementStatus.REJECTED}:
            continue
        if req.priority == RequirementPriority.WONT:
            continue

        if auto_compile_missing:
            criterion = compile_requirement_to_criteria(req, contract.acceptance_criteria)
            compiled.append(criterion)
            requirement_index.setdefault(req.id, []).append(criterion.criterion_id)
            for spec in criterion.assertions:
                all_specs.append(spec)
                gate_bindings.setdefault(spec.quality_gate.value, []).append(spec.test_id)
        else:
            linked = [ac for ac in contract.acceptance_criteria if req.id in ac.requirement_ids]
            requirement_index.setdefault(req.id, [])
            for ac in linked:
                is_measurable, is_non_circular, issues = validate_criterion_quality(
                    ac.description, requirement_title=req.title
                )
                ev_types = select_evidence_types(req)
                assertions = [_build_assertion_spec(req, ac.id, ev_type) for ev_type in ev_types]
                criterion = CompiledCriterion(
                    criterion_id=ac.id,
                    requirement_id=req.id,
                    observable_statement=ac.description,
                    evidence_types=ev_types,
                    test_ids=[s.test_id for s in assertions],
                    quality_gates=list(dict.fromkeys(s.quality_gate for s in assertions)),
                    assertions=assertions,
                    is_measurable=is_measurable,
                    is_non_circular=is_non_circular,
                    quality_issues=issues,
                )
                compiled.append(criterion)
                requirement_index[req.id].append(criterion.criterion_id)
                for spec in assertions:
                    all_specs.append(spec)
                    gate_bindings.setdefault(spec.quality_gate.value, []).append(spec.test_id)

    untested = detect_untested_requirements(contract, compiled, waivers=waiver_list)
    blocking_reasons = [
        f"{f.requirement_id} ({f.title}): {f.reason}" for f in untested if f.blocking
    ]

    # Also ensure every mandatory requirement is either covered or waived
    covered_req_ids = {
        c.requirement_id for c in compiled if c.is_measurable and c.is_non_circular and c.test_ids
    }
    for req in contract.requirements:
        if (
            req.priority == RequirementPriority.MUST
            and req.status not in {RequirementStatus.DEFERRED, RequirementStatus.REJECTED}
            and req.id not in covered_req_ids
            and req.id not in waived_ids
        ):
            msg = f"{req.id} ({req.title}): Mandatory requirement lacks evidence plan or waiver."
            if msg not in blocking_reasons:
                blocking_reasons.append(msg)

    implementation_ready = len(blocking_reasons) == 0

    if strict and not implementation_ready:
        raise EvidenceCompilationError(
            "Contract is not implementation-ready: " + "; ".join(blocking_reasons)
        )

    return VerificationPlan(
        contract_id=contract.contract_id,
        contract_version=contract.schema_version,
        criteria=compiled,
        test_specs=all_specs,
        gate_bindings=gate_bindings,
        requirement_index=requirement_index,
        untested_requirements=untested,
        waivers=waiver_list,
        implementation_ready=implementation_ready,
        blocking_reasons=blocking_reasons,
    )


def can_reach_implementation_ready(
    contract: ProjectContract,
    waivers: list[EvidenceWaiver] | None = None,
    auto_compile_missing: bool = False,
) -> tuple[bool, list[str]]:
    """Check whether a contract satisfies P1-04 implementation-readiness gates."""
    plan = compile_verification_plan(
        contract,
        waivers=waivers,
        strict=False,
        auto_compile_missing=auto_compile_missing,
    )
    return plan.implementation_ready, plan.blocking_reasons
