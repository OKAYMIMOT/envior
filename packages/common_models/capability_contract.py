"""Canonical versioned Capability Contract standard (P2-01).

Makes every catalog capability directly usable by planning, retrieval, and
composition engines with strict schema validation, immutable source provenance
links (files, symbols, commit SHA), and explicit legacy-record migration.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

CAPABILITY_CONTRACT_SCHEMA_VERSION = "2.0.0"
SUPPORTED_CAPABILITY_CONTRACT_VERSIONS: frozenset[str] = frozenset(
    {CAPABILITY_CONTRACT_SCHEMA_VERSION}
)

_COMMIT_SHA_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")
_VALID_LEVELS = frozenset({"component", "subsystem", "blueprint"})
_VALID_MATURITY = frozenset({"L0", "L1", "L2", "L3", "L4", "L5"})


class CompletenessStatus(StrEnum):
    """Indicates whether a capability record satisfies all P2-01 contract fields."""

    COMPLETE = "complete"
    INCOMPLETE = "incomplete"


class OperationalBurden(StrEnum):
    """Expected day-2 operational burden of adopting a capability."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class SourceSymbolRef(BaseModel):
    """Exact link to a source file and symbol inside an immutable repository commit."""

    model_config = ConfigDict(extra="forbid")

    file_path: str = Field(min_length=1, max_length=512)
    symbols: list[str] = Field(default_factory=list)
    start_line: int | None = Field(default=None, ge=1)
    end_line: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _validate_line_range(self) -> SourceSymbolRef:
        if (
            self.start_line is not None
            and self.end_line is not None
            and self.end_line < self.start_line
        ):
            raise ValueError("end_line must be >= start_line")
        return self


class InterfaceContract(BaseModel):
    """Inputs, outputs, and API/event/schema contracts exposed by the capability."""

    model_config = ConfigDict(extra="forbid")

    inputs: list[str] = Field(default_factory=list)
    outputs: list[str] = Field(default_factory=list)
    api_contracts: list[str] = Field(default_factory=list)
    event_contracts: list[str] = Field(default_factory=list)
    schema_contracts: list[str] = Field(default_factory=list)


class RuntimeConstraints(BaseModel):
    """Runtime, language, framework, and version constraints."""

    model_config = ConfigDict(extra="forbid")

    runtime: str = Field(default="", max_length=128)
    languages: list[str] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)
    version_constraints: dict[str, str] = Field(default_factory=dict)
    supported_stacks: list[str] = Field(default_factory=list)


class DependencySpec(BaseModel):
    """A dependency required by the capability."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=128)
    version_spec: str = Field(default="*", max_length=64)
    optional: bool = False


class TrustProfile(BaseModel):
    """Permissions, data access, and trust assumptions."""

    model_config = ConfigDict(extra="forbid")

    permissions: list[str] = Field(default_factory=list)
    data_access: list[str] = Field(default_factory=list)
    trust_assumptions: list[str] = Field(default_factory=list)


class CapabilityProvenance(BaseModel):
    """License, attribution, and immutable source provenance."""

    model_config = ConfigDict(extra="forbid")

    source_repo: str = Field(default="", max_length=512)
    source_commit: str = Field(default="", max_length=64)
    source_files: list[SourceSymbolRef] = Field(default_factory=list)
    license: str = Field(default="unknown", max_length=64)
    attribution: str = Field(default="", max_length=512)

    @field_validator("source_commit")
    @classmethod
    def _validate_commit_format(cls, value: str) -> str:
        cleaned = value.strip()
        if cleaned and not _COMMIT_SHA_RE.match(cleaned):
            raise ValueError(
                f"source_commit must be a 7-40 character hex commit SHA, got '{cleaned}'."
            )
        return cleaned


class SetupProfile(BaseModel):
    """Setup and configuration requirements."""

    model_config = ConfigDict(extra="forbid")

    configuration: dict[str, str] = Field(default_factory=dict)
    env_vars: list[str] = Field(default_factory=list)
    install_steps: list[str] = Field(default_factory=list)


class OperationalProfile(BaseModel):
    """Failure modes and operational burden."""

    model_config = ConfigDict(extra="forbid")

    failure_modes: list[str] = Field(default_factory=list)
    operational_burden: OperationalBurden = OperationalBurden.MEDIUM


class PerformanceProfile(BaseModel):
    """Performance and resource profile."""

    model_config = ConfigDict(extra="forbid")

    latency_ms_p95: float | None = Field(default=None, ge=0.0)
    memory_mb: int | None = Field(default=None, ge=0)
    cpu_profile: str = Field(default="", max_length=128)
    resource_notes: str = Field(default="", max_length=512)


class VerificationProfile(BaseModel):
    """Tests, benchmarks, maturity, confidence, and validation date."""

    model_config = ConfigDict(extra="forbid")

    tests_passed: bool = False
    test_refs: list[str] = Field(default_factory=list)
    benchmarks: list[str] = Field(default_factory=list)
    maturity: str = Field(default="L0")
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    validation_date: datetime | None = None
    evidence_refs: list[str] = Field(default_factory=list)

    @field_validator("maturity")
    @classmethod
    def _validate_maturity(cls, value: str) -> str:
        if value not in _VALID_MATURITY:
            raise ValueError(
                f"Invalid maturity '{value}'. Must be one of {sorted(_VALID_MATURITY)}."
            )
        return value

    @model_validator(mode="after")
    def _enforce_l3_test_evidence(self) -> VerificationProfile:
        if self.maturity in {"L3", "L4", "L5"} and not self.tests_passed:
            raise ValueError("Maturity L3+ requires tests_passed=True evidence.")
        return self


class AdaptationProfile(BaseModel):
    """Adaptation points and required adapters for composition."""

    model_config = ConfigDict(extra="forbid")

    adaptation_points: list[str] = Field(default_factory=list)
    required_adapters: list[str] = Field(default_factory=list)


class CapabilityContract(BaseModel):
    """Canonical P2-01 Capability Contract."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default=CAPABILITY_CONTRACT_SCHEMA_VERSION)
    name: str = Field(min_length=2, max_length=128)
    version: str = Field(default="1.0.0", max_length=32)
    level: str = Field(default="component")
    purpose: str = Field(default="", max_length=1000)
    use_cases: list[str] = Field(default_factory=list)
    exclusions: list[str] = Field(default_factory=list)

    interface_contract: InterfaceContract = Field(default_factory=InterfaceContract)
    runtime_constraints: RuntimeConstraints = Field(default_factory=RuntimeConstraints)
    dependencies: list[DependencySpec] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    trust_profile: TrustProfile = Field(default_factory=TrustProfile)
    provenance: CapabilityProvenance = Field(default_factory=CapabilityProvenance)
    setup: SetupProfile = Field(default_factory=SetupProfile)
    operations: OperationalProfile = Field(default_factory=OperationalProfile)
    performance: PerformanceProfile = Field(default_factory=PerformanceProfile)
    verification: VerificationProfile = Field(default_factory=VerificationProfile)
    adaptation: AdaptationProfile = Field(default_factory=AdaptationProfile)

    completeness_status: CompletenessStatus = CompletenessStatus.INCOMPLETE
    missing_fields: list[str] = Field(default_factory=list)
    migrated_from_legacy: bool = False

    @field_validator("schema_version")
    @classmethod
    def _validate_schema_version(cls, value: str) -> str:
        if value not in SUPPORTED_CAPABILITY_CONTRACT_VERSIONS:
            raise ValueError(
                f"Unsupported capability contract schema_version '{value}'. "
                f"Supported: {sorted(SUPPORTED_CAPABILITY_CONTRACT_VERSIONS)}."
            )
        return value

    @field_validator("level")
    @classmethod
    def _validate_level(cls, value: str) -> str:
        if value not in _VALID_LEVELS:
            raise ValueError(f"Invalid level '{value}'. Must be one of {sorted(_VALID_LEVELS)}.")
        return value

    @model_validator(mode="after")
    def _compute_completeness(self) -> CapabilityContract:
        missing = compute_missing_contract_fields(self)
        self.missing_fields = missing
        self.completeness_status = (
            CompletenessStatus.COMPLETE if not missing else CompletenessStatus.INCOMPLETE
        )
        return self


class CapabilityContractValidationError(ValueError):
    """Raised when a capability contract fails schema or policy validation."""


class CapabilityContractValidationReport(BaseModel):
    """Result of validating a capability contract payload."""

    valid: bool
    schema_version: str = CAPABILITY_CONTRACT_SCHEMA_VERSION
    completeness_status: CompletenessStatus = CompletenessStatus.INCOMPLETE
    missing_fields: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    contract: CapabilityContract | None = None


def compute_missing_contract_fields(contract: CapabilityContract) -> list[str]:
    """Identify P2-01 required fields that are still missing or empty."""
    missing: list[str] = []
    if not contract.purpose.strip():
        missing.append("purpose")
    if not contract.use_cases:
        missing.append("use_cases")
    if not (
        contract.interface_contract.inputs
        or contract.interface_contract.outputs
        or contract.interface_contract.api_contracts
        or contract.interface_contract.event_contracts
        or contract.interface_contract.schema_contracts
    ):
        missing.append("interface_contract")
    if not (
        contract.runtime_constraints.runtime.strip()
        or contract.runtime_constraints.languages
        or contract.runtime_constraints.supported_stacks
    ):
        missing.append("runtime_constraints")
    if not contract.provenance.source_repo.strip():
        missing.append("provenance.source_repo")
    if not contract.provenance.source_commit.strip():
        missing.append("provenance.source_commit")
    if not contract.provenance.source_files:
        missing.append("provenance.source_files")
    if not contract.provenance.license.strip() or contract.provenance.license.lower() == "unknown":
        missing.append("provenance.license")
    if not contract.operations.failure_modes:
        missing.append("operations.failure_modes")
    if not (
        contract.performance.cpu_profile.strip()
        or contract.performance.resource_notes.strip()
        or contract.performance.latency_ms_p95 is not None
        or contract.performance.memory_mb is not None
    ):
        missing.append("performance")
    if contract.verification.validation_date is None:
        missing.append("verification.validation_date")
    return missing


def validate_capability_contract(
    payload: dict[str, Any] | CapabilityContract,
    *,
    strict: bool = False,
) -> CapabilityContractValidationReport:
    """Validate a capability contract against the P2-01 standard.

    When `strict=True`, any missing required P2-01 fields also mark the report invalid.
    """
    try:
        contract = (
            payload
            if isinstance(payload, CapabilityContract)
            else CapabilityContract.model_validate(payload)
        )
    except ValidationError as exc:
        errors = [
            f"{'.'.join(str(loc) for loc in err['loc'])}: {err['msg']}" for err in exc.errors()
        ]
        return CapabilityContractValidationReport(
            valid=False,
            completeness_status=CompletenessStatus.INCOMPLETE,
            errors=errors,
            contract=None,
        )

    validation_errors: list[str] = []
    if strict and contract.missing_fields:
        validation_errors.append(
            f"Incomplete capability contract; missing fields: {', '.join(contract.missing_fields)}"
        )

    return CapabilityContractValidationReport(
        valid=len(validation_errors) == 0,
        schema_version=contract.schema_version,
        completeness_status=contract.completeness_status,
        missing_fields=list(contract.missing_fields),
        errors=validation_errors,
        contract=contract,
    )


def migrate_legacy_capability_record(record: dict[str, Any]) -> CapabilityContract:
    """Migrate a legacy capability record into a canonical CapabilityContract.

    Preserves all available metadata and explicitly marks incomplete records
    with `completeness_status='incomplete'` and `missing_fields`.
    """
    raw_c = record.get("contract")
    raw_contract: dict[str, Any] = raw_c if isinstance(raw_c, dict) else {}
    raw_s = record.get("source")
    source_block: dict[str, Any] = raw_s if isinstance(raw_s, dict) else {}
    raw_p = record.get("provenance")
    prov_block: dict[str, Any] = raw_p if isinstance(raw_p, dict) else {}

    source_repo = str(
        prov_block.get("source_repo")
        or source_block.get("repository")
        or record.get("source_repo")
        or ""
    )
    raw_commit = str(
        prov_block.get("source_commit")
        or source_block.get("commit")
        or record.get("source_commit")
        or ""
    ).strip()
    valid_commit = raw_commit if _COMMIT_SHA_RE.match(raw_commit) else ""

    raw_source_files = (
        prov_block.get("source_files")
        or raw_contract.get("source_files")
        or record.get("source_files")
        or record.get("source_paths")
        or []
    )
    source_files: list[SourceSymbolRef] = []
    for item in raw_source_files:
        if isinstance(item, str) and item.strip():
            source_files.append(SourceSymbolRef(file_path=item.strip()))
        elif isinstance(item, dict) and item.get("file_path"):
            source_files.append(SourceSymbolRef.model_validate(item))

    raw_deps = (
        raw_contract.get("dependencies")
        or record.get("dependencies")
        or record.get("dependency_closure")
        or []
    )
    deps: list[DependencySpec] = []
    for dep in raw_deps:
        if isinstance(dep, str) and dep.strip():
            deps.append(DependencySpec(name=dep.strip()))
        elif isinstance(dep, dict) and dep.get("name"):
            deps.append(DependencySpec.model_validate(dep))

    raw_interfaces = raw_contract.get("interfaces") or record.get("interfaces") or []
    api_contracts = [str(i) for i in raw_interfaces if str(i).strip()]

    languages = [
        str(x)
        for x in (raw_contract.get("languages") or record.get("languages") or [])
        if str(x).strip()
    ]
    frameworks = [
        str(x)
        for x in (raw_contract.get("frameworks") or record.get("frameworks") or [])
        if str(x).strip()
    ]
    supported_stacks = [
        str(x)
        for x in (raw_contract.get("supported_stacks") or record.get("supported_stacks") or [])
        if str(x).strip()
    ]
    evidence_refs = [
        str(x)
        for x in (raw_contract.get("evidence_refs") or record.get("evidence_refs") or [])
        if str(x).strip()
    ]

    maturity = str(record.get("maturity") or "L0")
    if maturity not in _VALID_MATURITY:
        maturity = "L0"
    tests_passed = bool(record.get("tests_passed", False))
    if maturity in {"L3", "L4", "L5"} and not tests_passed:
        tests_passed = bool(evidence_refs)
        if not tests_passed:
            maturity = "L2"

    level = str(record.get("level") or "component")
    if level not in _VALID_LEVELS:
        level = "component"

    validation_date = record.get("validation_date")
    if isinstance(validation_date, str) and validation_date.strip():
        try:
            parsed_date: datetime | None = datetime.fromisoformat(validation_date)
        except ValueError:
            parsed_date = None
    elif isinstance(validation_date, datetime):
        parsed_date = validation_date
    else:
        parsed_date = None

    name = str(record.get("name") or "unnamed-capability").strip()
    if len(name) < 2:
        name = f"cap-{name}"

    return CapabilityContract(
        schema_version=CAPABILITY_CONTRACT_SCHEMA_VERSION,
        name=name,
        version=str(record.get("version") or "1.0.0"),
        level=level,
        purpose=str(record.get("purpose") or record.get("summary") or ""),
        use_cases=[str(x) for x in record.get("use_cases", []) if str(x).strip()],
        exclusions=[str(x) for x in record.get("exclusions", []) if str(x).strip()],
        interface_contract=InterfaceContract(api_contracts=api_contracts),
        runtime_constraints=RuntimeConstraints(
            runtime=str(record.get("runtime") or ""),
            languages=languages,
            frameworks=frameworks,
            supported_stacks=supported_stacks,
        ),
        dependencies=deps,
        conflicts=[str(x) for x in record.get("conflicts", []) if str(x).strip()],
        provenance=CapabilityProvenance(
            source_repo=source_repo,
            source_commit=valid_commit,
            source_files=source_files,
            license=str(
                prov_block.get("license")
                or source_block.get("license")
                or record.get("license")
                or "unknown"
            ),
            attribution=str(prov_block.get("attribution") or record.get("attribution") or ""),
        ),
        verification=VerificationProfile(
            tests_passed=tests_passed,
            maturity=maturity,
            confidence=float(record.get("confidence", 0.5 if tests_passed else 0.0)),
            validation_date=parsed_date,
            evidence_refs=evidence_refs,
        ),
        migrated_from_legacy=True,
    )


def export_capability_contract_json_schema() -> dict[str, Any]:
    """Export the canonical JSON Schema for CapabilityContract."""
    schema = CapabilityContract.model_json_schema()
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["x-envior-schema-version"] = CAPABILITY_CONTRACT_SCHEMA_VERSION
    schema["x-envior-exported-at"] = datetime.now(UTC).isoformat()
    return schema
