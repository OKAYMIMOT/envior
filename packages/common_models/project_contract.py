"""Canonical versioned project contract schema (P1-01).

Makes user intent structured, persistent, versioned, traceable, and testable
across Discovery, Architecture, Foundry, Verification, and Control Plane.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

CONTRACT_SCHEMA_VERSION = "1.0.0"
SUPPORTED_CONTRACT_VERSIONS: frozenset[str] = frozenset({CONTRACT_SCHEMA_VERSION})


class UnknownContractVersionError(ValueError):
    """Raised when a project contract declares an unsupported schema_version."""


class ContractValidationError(ValueError):
    """Raised when a project contract fails strict semantic or contradiction checks."""


def is_supported_contract_version(version: str) -> bool:
    """Return True if the given contract schema version is supported."""
    return version in SUPPORTED_CONTRACT_VERSIONS


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _new_id(prefix: str = "id") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


class RequirementKind(StrEnum):
    FUNCTIONAL = "functional"
    NON_FUNCTIONAL = "non_functional"


class RequirementPriority(StrEnum):
    MUST = "must"
    SHOULD = "should"
    COULD = "could"
    WONT = "wont"


class RequirementStatus(StrEnum):
    DRAFT = "draft"
    PROPOSED = "proposed"
    APPROVED = "approved"
    IN_PROGRESS = "in_progress"
    IMPLEMENTED = "implemented"
    VERIFIED = "verified"
    DEFERRED = "deferred"
    REJECTED = "rejected"


class DataSensitivity(StrEnum):
    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    RESTRICTED = "restricted"
    PII = "pii"


class ContradictionSeverity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    BLOCKING = "blocking"


class ContradictionStatus(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"
    WAIVED = "waived"


class AutonomyLevel(StrEnum):
    ADVISORY = "advisory"
    SUPERVISED = "supervised"
    BOUNDED_AUTONOMOUS = "bounded_autonomous"
    FULL_AUTONOMOUS = "full_autonomous"


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    REVOKED = "revoked"


class AcceptanceStatus(StrEnum):
    NOT_RUN = "not_run"
    PASSED = "passed"
    FAILED = "failed"
    BLOCKED = "blocked"


class ProblemStatement(BaseModel):
    """Structured problem statement and measurable desired outcome."""

    summary: str = Field(..., min_length=1, description="Concise problem statement.")
    desired_outcome: str = Field(default="", description="Target state after delivery.")
    target_domain: str = Field(default="general", description="Primary domain or industry.")
    success_metrics: list[str] = Field(default_factory=list)


class UserRole(BaseModel):
    """A user persona or system role interacting with the product."""

    id: str = Field(default_factory=lambda: _new_id("role"), min_length=1)
    name: str = Field(..., min_length=1)
    description: str = Field(default="")
    permissions: list[str] = Field(default_factory=list)


class UserJourney(BaseModel):
    """An end-to-end journey for a user role."""

    id: str = Field(default_factory=lambda: _new_id("journey"), min_length=1)
    role_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    steps: list[str] = Field(default_factory=list)
    expected_outcome: str = Field(default="")


class RequirementTraceLinks(BaseModel):
    """Traceability links from a requirement to decisions, code, tests, and evidence."""

    design_decision_ids: list[str] = Field(default_factory=list)
    code_change_refs: list[str] = Field(default_factory=list)
    test_refs: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)


class Requirement(BaseModel):
    """A functional or non-functional requirement with a stable ID and lifecycle."""

    id: str = Field(default_factory=lambda: _new_id("req"), min_length=1)
    kind: RequirementKind = RequirementKind.FUNCTIONAL
    title: str = Field(..., min_length=1)
    description: str = Field(default="")
    priority: RequirementPriority = RequirementPriority.MUST
    status: RequirementStatus = RequirementStatus.DRAFT
    links: RequirementTraceLinks = Field(default_factory=RequirementTraceLinks)
    tags: list[str] = Field(default_factory=list)


class DataEntity(BaseModel):
    """A persisted or processed data entity with sensitivity, ownership, and retention."""

    id: str = Field(default_factory=lambda: _new_id("entity"), min_length=1)
    name: str = Field(..., min_length=1)
    description: str = Field(default="")
    sensitivity: DataSensitivity = DataSensitivity.INTERNAL
    owner: str = Field(default="unassigned")
    retention_days: int | None = Field(default=None, ge=0)
    retention_policy: str = Field(default="")
    lifecycle_stages: list[str] = Field(
        default_factory=lambda: ["created", "active", "archived", "deleted"]
    )


class ExternalIntegration(BaseModel):
    """An external service, API, or dependency."""

    id: str = Field(default_factory=lambda: _new_id("int"), min_length=1)
    name: str = Field(..., min_length=1)
    provider: str = Field(default="")
    kind: str = Field(default="api")
    required: bool = True
    auth_method: str = Field(default="api_key")
    fallback_strategy: str = Field(default="")
    notes: str = Field(default="")


class OperationalConstraints(BaseModel):
    """Stack, hosting, budget, and operational SLO constraints."""

    preferred_stack: list[str] = Field(default_factory=list)
    forbidden_stack: list[str] = Field(default_factory=list)
    hosting_target: str = Field(default="unspecified")
    budget_usd_monthly: float | None = Field(default=None, ge=0.0)
    latency_slo_ms: int | None = Field(default=None, gt=0)
    availability_slo_pct: float | None = Field(default=None, gt=0.0, le=100.0)
    notes: str = Field(default="")


class SecurityAndCompliance(BaseModel):
    """Security, privacy, accessibility, and compliance requirements."""

    security_requirements: list[str] = Field(default_factory=list)
    privacy_requirements: list[str] = Field(default_factory=list)
    accessibility_standard: str = Field(default="WCAG-2.1-AA")
    compliance_frameworks: list[str] = Field(default_factory=list)
    data_residency: str = Field(default="")


class AcceptanceCriterion(BaseModel):
    """Testable acceptance criterion with required evidence types."""

    id: str = Field(default_factory=lambda: _new_id("ac"), min_length=1)
    requirement_ids: list[str] = Field(default_factory=list)
    description: str = Field(..., min_length=1)
    required_evidence_types: list[str] = Field(default_factory=lambda: ["automated_test"])
    verification_method: str = Field(default="pytest")
    status: AcceptanceStatus = AcceptanceStatus.NOT_RUN


class Assumption(BaseModel):
    """Explicit assumption made during intake or planning."""

    id: str = Field(default_factory=lambda: _new_id("asm"), min_length=1)
    statement: str = Field(..., min_length=1)
    validated: bool = False
    owner: str = Field(default="")


class UnknownItem(BaseModel):
    """Open question or unknown requiring clarification."""

    id: str = Field(default_factory=lambda: _new_id("unk"), min_length=1)
    question: str = Field(..., min_length=1)
    blocking: bool = False
    resolved: bool = False
    resolution: str = Field(default="")


class Contradiction(BaseModel):
    """Detected or recorded contradiction between contract clauses."""

    id: str = Field(default_factory=lambda: _new_id("ctr"), min_length=1)
    code: str = Field(default="CONFLICT")
    description: str = Field(..., min_length=1)
    severity: ContradictionSeverity = ContradictionSeverity.BLOCKING
    status: ContradictionStatus = ContradictionStatus.OPEN
    related_ids: list[str] = Field(default_factory=list)


class DeferredItem(BaseModel):
    """Explicitly deferred scope item."""

    id: str = Field(default_factory=lambda: _new_id("def"), min_length=1)
    title: str = Field(..., min_length=1)
    reason: str = Field(default="")
    target_phase: str = Field(default="")


class UserApproval(BaseModel):
    """Recorded human approval for a contract milestone or boundary."""

    id: str = Field(default_factory=lambda: _new_id("apr"), min_length=1)
    scope: str = Field(..., min_length=1)
    approver: str = Field(..., min_length=1)
    status: ApprovalStatus = ApprovalStatus.PENDING
    approved_at: datetime | None = None
    notes: str = Field(default="")


class AutonomyBoundary(BaseModel):
    """Explicit autonomy limits and human-in-the-loop gates."""

    level: AutonomyLevel = AutonomyLevel.SUPERVISED
    require_approval_for: list[str] = Field(
        default_factory=lambda: ["production_deploy", "destructive_change", "billable_resource"]
    )
    max_budget_usd_per_run: float | None = Field(default=None, ge=0.0)
    allowed_actions: list[str] = Field(default_factory=list)
    forbidden_actions: list[str] = Field(default_factory=list)


class ContractValidationReport(BaseModel):
    """Result of semantic validation and contradiction detection."""

    valid: bool
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    contradictions: list[Contradiction] = Field(default_factory=list)


class ProjectContract(BaseModel):
    """Canonical versioned project contract schema (P1-01)."""

    schema_version: str = CONTRACT_SCHEMA_VERSION
    contract_id: str = Field(default_factory=lambda: _new_id("contract"), min_length=1)
    project_id: str = Field(default_factory=lambda: str(uuid.uuid4()), min_length=1)
    slug: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    owner_team: str = Field(default="unassigned")
    problem: ProblemStatement
    users: list[UserRole] = Field(default_factory=list)
    user_journeys: list[UserJourney] = Field(default_factory=list)
    requirements: list[Requirement] = Field(default_factory=list)
    data_entities: list[DataEntity] = Field(default_factory=list)
    integrations: list[ExternalIntegration] = Field(default_factory=list)
    constraints: OperationalConstraints = Field(default_factory=OperationalConstraints)
    security_compliance: SecurityAndCompliance = Field(default_factory=SecurityAndCompliance)
    acceptance_criteria: list[AcceptanceCriterion] = Field(default_factory=list)
    assumptions: list[Assumption] = Field(default_factory=list)
    unknowns: list[UnknownItem] = Field(default_factory=list)
    contradictions: list[Contradiction] = Field(default_factory=list)
    deferred_scope: list[DeferredItem] = Field(default_factory=list)
    approvals: list[UserApproval] = Field(default_factory=list)
    autonomy_boundary: AutonomyBoundary = Field(default_factory=AutonomyBoundary)
    legacy_metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)

    @field_validator("schema_version")
    @classmethod
    def _validate_schema_version(cls, v: str) -> str:
        if v not in SUPPORTED_CONTRACT_VERSIONS:
            raise UnknownContractVersionError(
                f"Unsupported contract schema_version {v!r}; "
                f"supported={sorted(SUPPORTED_CONTRACT_VERSIONS)}"
            )
        return v

    @model_validator(mode="after")
    def _validate_structural_integrity(self) -> ProjectContract:
        # 1. Requirement IDs must be unique.
        req_ids: list[str] = [r.id for r in self.requirements]
        if len(req_ids) != len(set(req_ids)):
            seen: set[str] = set()
            dups = sorted({rid for rid in req_ids if rid in seen or seen.add(rid)})  # type: ignore[func-returns-value]
            raise ValueError(f"Duplicate requirement IDs are not allowed: {dups}")

        # 2. Acceptance criteria must reference existing requirement IDs.
        req_id_set = set(req_ids)
        for ac in self.acceptance_criteria:
            unknown_refs = [rid for rid in ac.requirement_ids if rid not in req_id_set]
            if unknown_refs:
                raise ValueError(
                    f"Acceptance criterion {ac.id!r} references unknown requirement IDs: {unknown_refs}"
                )

        # 3. User journeys must reference defined user roles if users are specified.
        if self.users:
            role_ids = {u.id for u in self.users}
            for journey in self.user_journeys:
                if journey.role_id not in role_ids:
                    raise ValueError(
                        f"User journey {journey.id!r} references unknown role_id {journey.role_id!r}"
                    )

        return self

    def get_requirement(self, requirement_id: str) -> Requirement | None:
        """Return the requirement with the given stable ID, or None."""
        for req in self.requirements:
            if req.id == requirement_id:
                return req
        return None

    def link_requirement_trace(
        self,
        requirement_id: str,
        *,
        design_decision_id: str | None = None,
        code_change_ref: str | None = None,
        test_ref: str | None = None,
        evidence_id: str | None = None,
    ) -> Requirement:
        """Attach traceability links to a requirement by its stable ID."""
        req = self.get_requirement(requirement_id)
        if req is None:
            raise KeyError(
                f"Requirement {requirement_id!r} not found in contract {self.contract_id!r}"
            )
        if design_decision_id and design_decision_id not in req.links.design_decision_ids:
            req.links.design_decision_ids.append(design_decision_id)
        if code_change_ref and code_change_ref not in req.links.code_change_refs:
            req.links.code_change_refs.append(code_change_ref)
        if test_ref and test_ref not in req.links.test_refs:
            req.links.test_refs.append(test_ref)
        if evidence_id and evidence_id not in req.links.evidence_ids:
            req.links.evidence_ids.append(evidence_id)
        self.updated_at = _utcnow()
        return req


def detect_contradictions(contract: ProjectContract) -> list[Contradiction]:
    """Detect semantic contradictions in a ProjectContract."""
    found: list[Contradiction] = []

    # 1. Preferred vs forbidden stack overlap.
    preferred_norm = {s.strip().lower(): s for s in contract.constraints.preferred_stack}
    forbidden_norm = {s.strip().lower(): s for s in contract.constraints.forbidden_stack}
    stack_overlap = sorted(set(preferred_norm) & set(forbidden_norm))
    for tech in stack_overlap:
        found.append(
            Contradiction(
                code="STACK_CONFLICT",
                description=(
                    f"Technology {preferred_norm[tech]!r} appears in both "
                    f"preferred_stack and forbidden_stack."
                ),
                severity=ContradictionSeverity.BLOCKING,
                status=ContradictionStatus.OPEN,
                related_ids=[tech],
            )
        )

    # 2. Allowed vs forbidden autonomy actions overlap.
    allowed_norm = {a.strip().lower() for a in contract.autonomy_boundary.allowed_actions}
    forbidden_actions_norm = {
        a.strip().lower() for a in contract.autonomy_boundary.forbidden_actions
    }
    action_overlap = sorted(allowed_norm & forbidden_actions_norm)
    for action in action_overlap:
        found.append(
            Contradiction(
                code="AUTONOMY_ACTION_CONFLICT",
                description=(
                    f"Action {action!r} appears in both allowed_actions and forbidden_actions."
                ),
                severity=ContradictionSeverity.BLOCKING,
                status=ContradictionStatus.OPEN,
                related_ids=[action],
            )
        )

    # 3. Verified requirement without linked test or evidence.
    for req in contract.requirements:
        if req.status == RequirementStatus.VERIFIED and not (
            req.links.evidence_ids or req.links.test_refs
        ):
            found.append(
                Contradiction(
                    code="UNVERIFIED_CLAIM",
                    description=(
                        f"Requirement {req.id!r} is marked 'verified' without any "
                        f"linked test_refs or evidence_ids."
                    ),
                    severity=ContradictionSeverity.BLOCKING,
                    status=ContradictionStatus.OPEN,
                    related_ids=[req.id],
                )
            )

    # 4. Sensitive data (PII / restricted) without privacy requirements.
    sensitive_entities = [
        e.id
        for e in contract.data_entities
        if e.sensitivity in {DataSensitivity.PII, DataSensitivity.RESTRICTED}
    ]
    if sensitive_entities and not contract.security_compliance.privacy_requirements:
        found.append(
            Contradiction(
                code="SENSITIVE_DATA_WITHOUT_PRIVACY_CONTROLS",
                description=(
                    f"Contract defines PII/restricted data entities ({sensitive_entities}) "
                    f"but specifies no privacy_requirements."
                ),
                severity=ContradictionSeverity.WARNING,
                status=ContradictionStatus.OPEN,
                related_ids=sensitive_entities,
            )
        )

    return found


def validate_project_contract(
    contract: ProjectContract,
    *,
    strict: bool = False,
) -> ContractValidationReport:
    """Validate semantic consistency and contradictions for a ProjectContract.

    When strict=True, raises ContractValidationError if any blocking
    contradiction (detected or already open in contract.contradictions) exists.
    """
    detected = detect_contradictions(contract)
    existing_open = [c for c in contract.contradictions if c.status == ContradictionStatus.OPEN]
    all_contradictions = existing_open + detected

    errors = [
        f"[{c.code}] {c.description}"
        for c in all_contradictions
        if c.severity == ContradictionSeverity.BLOCKING
    ]
    warnings = [
        f"[{c.code}] {c.description}"
        for c in all_contradictions
        if c.severity != ContradictionSeverity.BLOCKING
    ]

    report = ContractValidationReport(
        valid=len(errors) == 0,
        errors=errors,
        warnings=warnings,
        contradictions=all_contradictions,
    )
    if strict and not report.valid:
        raise ContractValidationError(
            "Project contract failed strict validation: " + "; ".join(report.errors)
        )
    return report


def export_contract_json_schema() -> dict[str, Any]:
    """Export the JSON Schema for ProjectContract."""
    return ProjectContract.model_json_schema()


def migrate_project_record(
    record: dict[str, Any],
    target_version: str = CONTRACT_SCHEMA_VERSION,
) -> ProjectContract:
    """Migrate a legacy or versioned project record into a canonical ProjectContract.

    Preserves all unrecognized legacy fields in `legacy_metadata` so no
    information is lost during migration.
    """
    if target_version not in SUPPORTED_CONTRACT_VERSIONS:
        raise UnknownContractVersionError(
            f"Unsupported target_version {target_version!r}; "
            f"supported={sorted(SUPPORTED_CONTRACT_VERSIONS)}"
        )

    if not isinstance(record, dict):
        raise ValueError("Project record must be a dictionary.")

    # Already a versioned ProjectContract payload.
    if "schema_version" in record:
        src_ver = record["schema_version"]
        if src_ver not in SUPPORTED_CONTRACT_VERSIONS:
            raise UnknownContractVersionError(
                f"Unsupported source schema_version {src_ver!r}; "
                f"supported={sorted(SUPPORTED_CONTRACT_VERSIONS)}"
            )
        return ProjectContract.model_validate(record)

    # Legacy record (e.g. apps/control-plane Project ORM dict: id, slug, name, owner_team, description, created_at).
    known_legacy_keys = {
        "id",
        "project_id",
        "slug",
        "name",
        "owner_team",
        "description",
        "problem",
        "desired_outcome",
        "created_at",
        "updated_at",
    }
    extra_legacy = {k: v for k, v in record.items() if k not in known_legacy_keys}

    project_id = str(record.get("project_id") or record.get("id") or uuid.uuid4())
    name = str(record.get("name") or record.get("slug") or f"project-{project_id[:8]}")
    slug = str(record.get("slug") or name.lower().replace(" ", "-"))
    owner_team = str(record.get("owner_team") or "unassigned")
    description = str(record.get("description") or "").strip()

    raw_problem = record.get("problem")
    if isinstance(raw_problem, dict):
        problem = ProblemStatement.model_validate(raw_problem)
    else:
        problem = ProblemStatement(
            summary=description or f"Migrated project: {name}",
            desired_outcome=str(record.get("desired_outcome") or ""),
        )

    kwargs: dict[str, Any] = {
        "schema_version": target_version,
        "project_id": project_id,
        "slug": slug,
        "name": name,
        "owner_team": owner_team,
        "problem": problem,
        "legacy_metadata": extra_legacy,
    }
    if record.get("created_at") is not None:
        kwargs["created_at"] = record["created_at"]
    if record.get("updated_at") is not None:
        kwargs["updated_at"] = record["updated_at"]

    return ProjectContract.model_validate(kwargs)
