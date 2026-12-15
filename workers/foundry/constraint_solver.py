"""P3-02 — Constraint and compatibility solver.

Deterministic multi-component constraint and compatibility solver that prevents
invalid component combinations across:
1. Version and runtime constraints
2. API / schema compatibility
3. Dependency conflicts
4. License compatibility
5. Security and permission constraints
6. Resource and deployment constraints
7. Adapter feasibility and cost

Reuses ENVIOR's existing compatibility rules (`workers.intelligence.compatibility_v2`,
`workers.intelligence.capability_catalog`) and canonical capability contracts
(`packages.common_models.capability_contract`).
"""

from __future__ import annotations

import hashlib
import json
import re
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from packages.common_models.capability_contract import CapabilityContract
from workers.intelligence.capability_catalog import RESTRICTED_LICENSES
from workers.intelligence.compatibility_v2 import (
    BLOCKED_LICENSES,
    PERMISSIVE_LICENSES,
    evaluate_compatibility_v2,
)

# ---------------------------------------------------------------------------
# Normalization tables (ensure naming differences never cause false rejections)
# ---------------------------------------------------------------------------

_LANGUAGE_ALIASES: dict[str, str] = {
    "py": "python",
    "python": "python",
    "python3": "python",
    "python-3": "python",
    "cpython": "python",
    "ts": "typescript",
    "typescript": "typescript",
    "js": "javascript",
    "javascript": "javascript",
    "node": "javascript",
    "nodejs": "javascript",
    "golang": "go",
    "go": "go",
    "rs": "rust",
    "rust": "rust",
    "rb": "ruby",
    "ruby": "ruby",
    "java": "java",
    "kt": "kotlin",
    "kotlin": "kotlin",
    "cs": "csharp",
    "c#": "csharp",
    "csharp": "csharp",
}

_FRAMEWORK_ALIASES: dict[str, str] = {
    "fastapi": "fastapi",
    "fast-api": "fastapi",
    "fast_api": "fastapi",
    "django": "django",
    "flask": "flask",
    "nextjs": "nextjs",
    "next.js": "nextjs",
    "next": "nextjs",
    "react": "react",
    "reactjs": "react",
    "react.js": "react",
    "express": "express",
    "expressjs": "express",
    "express.js": "express",
    "nestjs": "nestjs",
    "nest.js": "nestjs",
    "spring": "spring",
    "springboot": "spring",
    "spring-boot": "spring",
}

_DATABASE_ALIASES: dict[str, str] = {
    "pg": "postgresql",
    "psql": "postgresql",
    "postgres": "postgresql",
    "postgresql": "postgresql",
    "sqlite": "sqlite",
    "sqlite3": "sqlite",
    "mysql": "mysql",
    "mariadb": "mysql",
    "mongo": "mongodb",
    "mongodb": "mongodb",
    "redis": "redis",
    "qdrant": "qdrant",
}

_API_STYLE_ALIASES: dict[str, str] = {
    "rest": "rest",
    "restful": "rest",
    "http": "rest",
    "http-json": "rest",
    "json-rest": "rest",
    "openapi": "rest",
    "graphql": "graphql",
    "gql": "graphql",
    "grpc": "grpc",
    "protobuf": "grpc",
    "rpc": "grpc",
    "websocket": "websocket",
    "ws": "websocket",
    "websockets": "websocket",
    "event": "event",
    "async": "event",
    "pubsub": "event",
}

_AUTH_ALIASES: dict[str, str] = {
    "jwt": "jwt",
    "bearer": "jwt",
    "bearer-jwt": "jwt",
    "oauth": "oauth2",
    "oauth2": "oauth2",
    "oidc": "oidc",
    "openid": "oidc",
    "openid-connect": "oidc",
    "apikey": "api_key",
    "api-key": "api_key",
    "api_key": "api_key",
    "rbac": "rbac",
    "session": "session",
    "cookie": "session",
    "mtls": "mtls",
    "none": "none",
}

_LICENSE_ALIASES: dict[str, str] = {
    "mit": "MIT",
    "mit license": "MIT",
    "apache-2.0": "Apache-2.0",
    "apache 2.0": "Apache-2.0",
    "apache2": "Apache-2.0",
    "apache-2": "Apache-2.0",
    "apache license 2.0": "Apache-2.0",
    "bsd-2-clause": "BSD-2-Clause",
    "bsd-2": "BSD-2-Clause",
    "bsd2": "BSD-2-Clause",
    "bsd-3-clause": "BSD-3-Clause",
    "bsd-3": "BSD-3-Clause",
    "bsd3": "BSD-3-Clause",
    "isc": "ISC",
    "first-party": "first-party",
    "proprietary": "proprietary",
    "unlicense": "Unlicense",
    "cc0-1.0": "CC0-1.0",
    "mpl-2.0": "MPL-2.0",
    "lgpl-2.1": "LGPL-2.1",
    "lgpl-3.0": "LGPL-3.0",
    "gpl-2.0": "GPL-2.0",
    "gpl-2.0-only": "GPL-2.0",
    "gpl-3.0": "GPL-3.0",
    "gpl-3.0-only": "GPL-3.0",
    "gpl-3.0-or-later": "GPL-3.0",
    "agpl-3.0": "AGPL-3.0",
    "agpl-3.0-only": "AGPL-3.0",
    "agpl-3.0-or-later": "AGPL-3.0",
    "sspl-1.0": "SSPL-1.0",
    "unknown": "unknown",
}

_TYPE_ALIASES: dict[str, str] = {
    "str": "string",
    "string": "string",
    "text": "string",
    "varchar": "string",
    "uuid": "string",
    "int": "integer",
    "int32": "integer",
    "int64": "integer",
    "integer": "integer",
    "long": "integer",
    "float": "number",
    "float32": "number",
    "float64": "number",
    "double": "number",
    "decimal": "number",
    "number": "number",
    "bool": "boolean",
    "boolean": "boolean",
    "dict": "object",
    "map": "object",
    "object": "object",
    "json": "object",
    "record": "object",
    "list": "array",
    "array": "array",
    "sequence": "array",
    "datetime": "timestamp",
    "timestamp": "timestamp",
    "date": "timestamp",
    "any": "any",
}

_STRONG_COPYLEFT_LICENSES: frozenset[str] = frozenset(
    {x for x in BLOCKED_LICENSES} | {"GPL-2.0", "GPL-3.0", "AGPL-3.0", "SSPL-1.0"}
)
_WEAK_COPYLEFT_LICENSES: frozenset[str] = frozenset({"LGPL-2.1", "LGPL-3.0", "MPL-2.0"})
_ALL_PERMISSIVE_LICENSES: frozenset[str] = frozenset(
    set(PERMISSIVE_LICENSES) | {"Unlicense", "CC0-1.0", "proprietary"}
)

_ADAPTER_COST_TABLE: dict[str, tuple[str, float]] = {
    "api_style": ("medium", 3.0),
    "schema_mapping": ("low", 1.5),
    "database": ("high", 5.0),
    "auth_model": ("medium", 3.5),
    "framework": ("medium", 3.0),
    "event_bus": ("low", 2.0),
    "permission_mapping": ("low", 1.0),
}

_RUNTIME_RE = re.compile(
    r"^(?P<family>[a-zA-Z]+)[-_ ]?(?P<op>>=|<=|==|!=|~=|\^|>|<)?v?(?P<ver>\d+(?:\.\d+){0,2})?$"
)
_SPEC_CLAUSE_RE = re.compile(
    r"^(?P<op>>=|<=|==|!=|~=|\^|>|<)?\s*v?(?P<ver>\d+(?:\.\d+){0,2})(?:\.\*)?$"
)
_CAMEL_RE_1 = re.compile(r"(.)([A-Z][a-z]+)")
_CAMEL_RE_2 = re.compile(r"([a-z0-9])([A-Z])")
_PEP503_RE = re.compile(r"[-_.]+")


# ---------------------------------------------------------------------------
# Public Pydantic Models
# ---------------------------------------------------------------------------


class ViolationSeverity(StrEnum):
    BLOCKING = "blocking"
    ADAPTABLE = "adaptable"
    WARNING = "warning"


class SolverOutcome(StrEnum):
    FEASIBLE = "feasible"
    FEASIBLE_WITH_ADAPTERS = "feasible_with_adapters"
    INFEASIBLE = "infeasible"


class CandidateResolution(BaseModel):
    """Actionable resolution candidate for a constraint conflict."""

    model_config = ConfigDict(extra="forbid")

    action: str = Field(min_length=1, max_length=64)
    description: str = Field(min_length=1, max_length=512)
    target_components: list[str] = Field(default_factory=list)
    estimated_cost: float = Field(default=1.0, ge=0.0)
    automatable: bool = False


class ConstraintViolation(BaseModel):
    """Structured explanation of a constraint conflict or adaptation need."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=96)
    dimension: str = Field(min_length=1, max_length=64)
    severity: ViolationSeverity
    components: list[str] = Field(default_factory=list)
    summary: str = Field(min_length=1, max_length=256)
    explanation: str = Field(min_length=1, max_length=1024)
    evidence: dict[str, Any] = Field(default_factory=dict)
    resolutions: list[CandidateResolution] = Field(default_factory=list)


class AdapterPlanItem(BaseModel):
    """Adapter feasibility and cost estimate for an adaptable mismatch."""

    model_config = ConfigDict(extra="forbid")

    adapter_id: str = Field(min_length=1, max_length=160)
    dimension: str = Field(min_length=1, max_length=64)
    source: str
    target: str
    components: list[str] = Field(default_factory=list)
    feasible: bool = True
    complexity: str = Field(default="medium")
    estimated_cost: float = Field(default=2.0, ge=0.0)
    rationale: str = Field(default="")


class TargetConstraints(BaseModel):
    """Target stack, policy, security, resource, and adapter constraints."""

    model_config = ConfigDict(extra="allow")

    language: str = "python"
    runtime: str = "python3.12"
    framework: str = ""
    database: str = ""
    api_style: str = ""
    event_bus: str = ""
    auth_model: str = ""
    dependencies: dict[str, str] = Field(default_factory=dict)
    existing_tables: list[str] = Field(default_factory=list)

    # License policy
    license_policy: str = "permissive_only"  # permissive_only | allow_weak_copyleft | open
    allowed_licenses: list[str] = Field(default_factory=list)
    blocked_licenses: list[str] = Field(default_factory=list)

    # Security & permissions
    allowed_permissions: list[str] = Field(default_factory=list)
    forbidden_permissions: list[str] = Field(
        default_factory=lambda: ["host:shell", "docker:socket", "cloud:admin"]
    )
    disallowed_services: list[str] = Field(default_factory=list)
    disallowed_data_access: list[str] = Field(default_factory=list)
    airgapped: bool = False
    max_critical_findings: int = Field(default=0, ge=0)
    max_high_findings: int | None = Field(default=None, ge=0)
    strict_auth: bool = False

    # Resource & deployment
    deployment_target: str = "container"  # container | serverless | edge | kubernetes | vm
    require_non_root: bool = True
    gpu_available: bool = False
    stateful_allowed: bool = True
    max_memory_mb: int | None = Field(default=None, ge=1)
    max_cpu_cores: float | None = Field(default=None, gt=0.0)
    max_latency_ms_p95: float | None = Field(default=None, gt=0.0)
    max_monthly_cost_usd: float | None = Field(default=None, ge=0.0)

    # Adapter feasibility & budget
    allow_adapters: bool = True
    max_adapters: int | None = Field(default=None, ge=0)
    max_adapter_cost: float | None = Field(default=None, ge=0.0)


class SolverResult(BaseModel):
    """Deterministic result of solving constraints for a component combination."""

    model_config = ConfigDict(extra="forbid")

    feasible: bool
    outcome: SolverOutcome
    selected_components: list[str] = Field(default_factory=list)
    violations: list[ConstraintViolation] = Field(default_factory=list)
    blocking_violations: list[ConstraintViolation] = Field(default_factory=list)
    adapters: list[AdapterPlanItem] = Field(default_factory=list)
    total_adapter_cost: float = Field(default=0.0, ge=0.0)
    resource_summary: dict[str, Any] = Field(default_factory=dict)
    resolutions: list[CandidateResolution] = Field(default_factory=list)
    dimension_status: dict[str, str] = Field(default_factory=dict)
    determinism_hash: str = ""


# ---------------------------------------------------------------------------
# Normalization & Version Interval Helpers
# ---------------------------------------------------------------------------


def normalize_identifier(value: str) -> str:
    """Normalize camelCase, kebab-case, and snake_case to canonical snake_case."""
    cleaned = value.strip()
    if not cleaned:
        return ""
    s1 = _CAMEL_RE_1.sub(r"\1_\2", cleaned)
    s2 = _CAMEL_RE_2.sub(r"\1_\2", s1)
    return re.sub(r"[\s\-./:]+", "_", s2).strip("_").lower()


def normalize_package_name(name: str) -> str:
    """PEP 503 package name normalization."""
    return _PEP503_RE.sub("-", name.strip().lower()).strip("-")


def normalize_language(value: str) -> str:
    key = value.strip().lower().replace(" ", "")
    return _LANGUAGE_ALIASES.get(key, key)


def normalize_framework(value: str) -> str:
    key = value.strip().lower().replace(" ", "")
    return _FRAMEWORK_ALIASES.get(key, normalize_identifier(value).replace("_", "-"))


def normalize_database(value: str) -> str:
    key = value.strip().lower().replace(" ", "")
    return _DATABASE_ALIASES.get(key, key)


def normalize_api_style(value: str) -> str:
    key = value.strip().lower().replace(" ", "-")
    return _API_STYLE_ALIASES.get(key, key)


def normalize_auth_model(value: str) -> str:
    key = value.strip().lower().replace(" ", "-")
    return _AUTH_ALIASES.get(key, normalize_identifier(value))


def normalize_license(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        return "unknown"
    return _LICENSE_ALIASES.get(cleaned.lower(), cleaned)


def normalize_type(value: str) -> str:
    cleaned = value.strip().lower()
    if cleaned.endswith("?"):
        cleaned = cleaned[:-1]
    return _TYPE_ALIASES.get(cleaned, cleaned)


def normalize_permission(value: str) -> str:
    """Normalize permissions like 'users:read', 'users.read', 'read_users' consistently."""
    raw = value.strip().lower()
    if not raw:
        return ""
    tokens = [t for t in re.split(r"[:./_\-\s]+", raw) if t]
    if len(tokens) == 2:
        verbs = {"read", "write", "create", "delete", "admin", "list", "update", "execute", "manage"}
        if tokens[0] in verbs and tokens[1] not in verbs:
            return f"{tokens[1]}:{tokens[0]}"
        return f"{tokens[0]}:{tokens[1]}"
    return ":".join(tokens)


def parse_version(ver: str) -> tuple[int, int, int]:
    """Parse '3.12', '2.0.1', '20' into a 3-tuple of ints."""
    parts = [int(p) for p in ver.strip().lstrip("v").split(".") if p.isdigit()]
    while len(parts) < 3:
        parts.append(0)
    return (parts[0], parts[1], parts[2])


def parse_runtime(raw: str) -> tuple[str, str]:
    """Parse a runtime string like 'python3.12' or 'Python >=3.11' into (family, version_spec)."""
    cleaned = raw.strip().lower()
    if not cleaned:
        return ("", "")
    # Handle comma-separated runtime specs like 'python>=3.10,<3.13'
    m = re.match(r"^(?P<family>[a-zA-Z]+)[-_ ]*(?P<rest>[><=!~^0-9.,*\s]+)$", cleaned)
    if m:
        fam = normalize_language(m.group("family"))
        rest = m.group("rest").strip()
        if not rest:
            return (fam, "*")
        if rest[0].isdigit():
            # Bare version like python3.12 -> ~=3.12.0 (matches 3.12.x)
            parts = rest.split(".")
            if len(parts) == 1:
                return (fam, f">={parts[0]}.0.0,<{int(parts[0]) + 1}.0.0")
            if len(parts) == 2:
                return (fam, f">={parts[0]}.{parts[1]}.0,<{parts[0]}.{int(parts[1]) + 1}.0")
            return (fam, f"=={rest}")
        return (fam, rest)
    m2 = _RUNTIME_RE.match(cleaned)
    if m2:
        fam = normalize_language(m2.group("family"))
        ver = m2.group("ver") or ""
        op = m2.group("op") or ""
        if not ver:
            return (fam, "*")
        return (fam, f"{op}{ver}" if op else f"=={ver}")
    return (normalize_language(cleaned), "*")


def _spec_to_bounds(
    spec: str,
) -> tuple[
    tuple[int, int, int] | None,
    bool,
    tuple[int, int, int] | None,
    bool,
    set[tuple[int, int, int]],
]:
    """Convert a version specifier string into (lower, lower_inc, upper, upper_inc, excluded).

    Returns an interval representation that supports exact intersection checks.
    """
    lower: tuple[int, int, int] | None = None
    lower_inc = True
    upper: tuple[int, int, int] | None = None
    upper_inc = True
    excluded: set[tuple[int, int, int]] = set()

    cleaned = spec.strip()
    if not cleaned or cleaned in {"*", "any", "latest"}:
        return (lower, lower_inc, upper, upper_inc, excluded)

    for raw_clause in cleaned.split(","):
        clause = raw_clause.strip()
        if not clause or clause == "*":
            continue
        match = _SPEC_CLAUSE_RE.match(clause)
        if not match:
            continue
        op = match.group("op") or "=="
        ver_str = match.group("ver")
        ver = parse_version(ver_str)
        parts_count = len([p for p in ver_str.split(".") if p.isdigit()])

        if op == "==":
            if clause.endswith(".*"):
                if parts_count == 1:
                    c_low, c_linc = (ver[0], 0, 0), True
                    c_high, c_hinc = (ver[0] + 1, 0, 0), False
                else:
                    c_low, c_linc = (ver[0], ver[1], 0), True
                    c_high, c_hinc = (ver[0], ver[1] + 1, 0), False
            else:
                c_low, c_linc = ver, True
                c_high, c_hinc = ver, True
            lower, lower_inc = _max_lower(lower, lower_inc, c_low, c_linc)
            upper, upper_inc = _min_upper(upper, upper_inc, c_high, c_hinc)
        elif op == "!=":
            excluded.add(ver)
        elif op == ">=":
            lower, lower_inc = _max_lower(lower, lower_inc, ver, True)
        elif op == ">":
            lower, lower_inc = _max_lower(lower, lower_inc, ver, False)
        elif op == "<=":
            upper, upper_inc = _min_upper(upper, upper_inc, ver, True)
        elif op == "<":
            upper, upper_inc = _min_upper(upper, upper_inc, ver, False)
        elif op == "~=":
            lower, lower_inc = _max_lower(lower, lower_inc, ver, True)
            c_high = (ver[0] + 1, 0, 0) if parts_count <= 2 else (ver[0], ver[1] + 1, 0)
            upper, upper_inc = _min_upper(upper, upper_inc, c_high, False)
        elif op == "^":
            lower, lower_inc = _max_lower(lower, lower_inc, ver, True)
            if ver[0] > 0:
                c_high = (ver[0] + 1, 0, 0)
            elif ver[1] > 0:
                c_high = (0, ver[1] + 1, 0)
            else:
                c_high = (0, 0, ver[2] + 1)
            upper, upper_inc = _min_upper(upper, upper_inc, c_high, False)

    return (lower, lower_inc, upper, upper_inc, excluded)


def _max_lower(
    a: tuple[int, int, int] | None,
    a_inc: bool,
    b: tuple[int, int, int],
    b_inc: bool,
) -> tuple[tuple[int, int, int], bool]:
    if a is None:
        return (b, b_inc)
    if b > a:
        return (b, b_inc)
    if b < a:
        return (a, a_inc)
    return (a, a_inc and b_inc)


def _min_upper(
    a: tuple[int, int, int] | None,
    a_inc: bool,
    b: tuple[int, int, int],
    b_inc: bool,
) -> tuple[tuple[int, int, int], bool]:
    if a is None:
        return (b, b_inc)
    if b < a:
        return (b, b_inc)
    if b > a:
        return (a, a_inc)
    return (a, a_inc and b_inc)


def specs_are_compatible(specs: list[str]) -> bool:
    """Return True if there exists at least one version satisfying all specs."""
    lower: tuple[int, int, int] | None = None
    lower_inc = True
    upper: tuple[int, int, int] | None = None
    upper_inc = True
    excluded: set[tuple[int, int, int]] = set()

    for spec in specs:
        c_low, c_linc, c_high, c_hinc, c_excl = _spec_to_bounds(spec)
        if c_low is not None:
            lower, lower_inc = _max_lower(lower, lower_inc, c_low, c_linc)
        if c_high is not None:
            upper, upper_inc = _min_upper(upper, upper_inc, c_high, c_hinc)
        excluded.update(c_excl)

    if lower is not None and upper is not None:
        if lower > upper:
            return False
        if lower == upper:
            if not (lower_inc and upper_inc):
                return False
            if lower in excluded:
                return False
    return True


def version_satisfies(version: str, spec: str) -> bool:
    """Check if a concrete version satisfies a version specifier."""
    return specs_are_compatible([f"=={version}", spec])


# ---------------------------------------------------------------------------
# Component Normalization (CapabilityContract | dict -> canonical dict)
# ---------------------------------------------------------------------------


def _normalize_component(raw: CapabilityContract | dict[str, Any]) -> dict[str, Any]:
    """Normalize a CapabilityContract or raw capability dict into a uniform solver record."""
    if isinstance(raw, CapabilityContract):
        deps_map = {
            normalize_package_name(d.name): d.version_spec
            for d in raw.dependencies
            if not d.optional
        }
        return {
            "name": raw.name,
            "version": raw.version,
            "languages": [normalize_language(x) for x in raw.runtime_constraints.languages if x],
            "runtime": raw.runtime_constraints.runtime,
            "frameworks": [
                normalize_framework(x) for x in raw.runtime_constraints.frameworks if x
            ],
            "version_constraints": {
                normalize_package_name(k): v
                for k, v in raw.runtime_constraints.version_constraints.items()
            },
            "dependencies": deps_map,
            "capability_dependencies": [],
            "conflicts": [normalize_package_name(c) for c in raw.conflicts if c],
            "license": normalize_license(raw.provenance.license),
            "permissions": [normalize_permission(p) for p in raw.trust_profile.permissions if p],
            "data_access": [normalize_identifier(d) for d in raw.trust_profile.data_access if d],
            "trust_assumptions": list(raw.trust_profile.trust_assumptions),
            "api_style": _extract_api_style(raw.interface_contract.api_contracts),
            "event_bus": "",
            "database": "",
            "auth_model": "",
            "tables": [],
            "produces_schemas": _parse_schema_list(raw.interface_contract.schema_contracts),
            "consumes_schemas": {},
            "memory_mb": raw.performance.memory_mb,
            "cpu_cores": _parse_cpu_cores(raw.performance.cpu_profile),
            "latency_ms_p95": raw.performance.latency_ms_p95,
            "monthly_cost_usd": 0.0,
            "requires_root": False,
            "requires_gpu": False,
            "stateful": False,
            "requires_outbound_network": False,
            "external_services": [],
            "quarantined": False,
            "critical_findings": 0,
            "high_findings": 0,
            "maturity": raw.verification.maturity,
            "raw": raw.model_dump(mode="json"),
        }

    # Plain dict (legacy capability, L3_VERIFIED_CAPABILITIES, or rich solver dict)
    source = raw.get("source") if isinstance(raw.get("source"), dict) else {}
    contract = raw.get("contract") if isinstance(raw.get("contract"), dict) else {}
    rt_block = (
        raw.get("runtime_constraints") if isinstance(raw.get("runtime_constraints"), dict) else {}
    )
    trust = raw.get("trust_profile") if isinstance(raw.get("trust_profile"), dict) else {}
    perf = raw.get("performance") if isinstance(raw.get("performance"), dict) else {}

    raw_langs = (
        raw.get("languages")
        or rt_block.get("languages")
        or contract.get("supported_stacks")
        or ([raw["language"]] if raw.get("language") else [])
        or ["python"]
    )
    languages = sorted({normalize_language(str(x)) for x in raw_langs if str(x).strip()})

    raw_fws = raw.get("frameworks") or rt_block.get("frameworks") or []
    if raw.get("framework"):
        raw_fws = [*raw_fws, raw["framework"]]
    frameworks = sorted({normalize_framework(str(x)) for x in raw_fws if str(x).strip()})

    # Dependencies may be dict[str, str], list[str] (capability names), or list[dict]
    deps_map: dict[str, str] = {}
    cap_deps: list[str] = []
    raw_deps = raw.get("dependencies", {})
    if isinstance(raw_deps, dict):
        for k, v in raw_deps.items():
            deps_map[normalize_package_name(str(k))] = str(v)
    elif isinstance(raw_deps, list):
        for item in raw_deps:
            if isinstance(item, dict):
                if not item.get("optional", False) and item.get("name"):
                    deps_map[normalize_package_name(str(item["name"]))] = str(
                        item.get("version_spec", "*")
                    )
            elif isinstance(item, str) and item.strip():
                cap_deps.append(normalize_package_name(item))

    raw_cap_deps = raw.get("capability_dependencies", [])
    if isinstance(raw_cap_deps, list):
        for d in raw_cap_deps:
            if str(d).strip():
                norm = normalize_package_name(str(d))
                if norm not in cap_deps:
                    cap_deps.append(norm)

    raw_vc = raw.get("version_constraints") or rt_block.get("version_constraints") or {}
    version_constraints = {
        normalize_package_name(str(k)): str(v) for k, v in dict(raw_vc).items()
    }

    raw_perms = (
        raw.get("required_permissions")
        or raw.get("permissions")
        or trust.get("permissions")
        or []
    )
    permissions = sorted({normalize_permission(str(p)) for p in raw_perms if str(p).strip()})

    raw_data_access = raw.get("data_access") or trust.get("data_access") or []
    data_access = sorted(
        {normalize_identifier(str(d)) for d in raw_data_access if str(d).strip()}
    )

    raw_license = (
        raw.get("license")
        or source.get("license")
        or (raw.get("provenance") or {}).get("license")
        or "MIT"
    )

    cpu_cores = raw.get("cpu_cores")
    if cpu_cores is None:
        cpu_cores = _parse_cpu_cores(str(perf.get("cpu_profile") or raw.get("cpu_profile") or ""))

    memory_mb = raw.get("memory_mb")
    if memory_mb is None:
        memory_mb = perf.get("memory_mb")

    latency_ms = raw.get("latency_ms_p95")
    if latency_ms is None:
        latency_ms = perf.get("latency_ms_p95")

    return {
        "name": str(raw.get("name", "unnamed-component")),
        "version": str(raw.get("version", "1.0.0")),
        "languages": languages,
        "runtime": str(raw.get("runtime") or rt_block.get("runtime") or ""),
        "frameworks": frameworks,
        "version_constraints": version_constraints,
        "dependencies": deps_map,
        "capability_dependencies": sorted(cap_deps),
        "conflicts": sorted(
            {normalize_package_name(str(c)) for c in raw.get("conflicts", []) if str(c).strip()}
        ),
        "license": normalize_license(str(raw_license)),
        "permissions": permissions,
        "data_access": data_access,
        "trust_assumptions": list(
            raw.get("trust_assumptions") or trust.get("trust_assumptions") or []
        ),
        "api_style": normalize_api_style(str(raw.get("api_style", ""))),
        "event_bus": normalize_identifier(str(raw.get("event_bus", ""))),
        "database": normalize_database(str(raw.get("database", ""))),
        "auth_model": normalize_auth_model(str(raw.get("auth_model", ""))),
        "tables": sorted({normalize_identifier(str(t)) for t in raw.get("tables", []) if str(t)}),
        "produces_schemas": _normalize_schema_map(raw.get("produces_schemas") or {}),
        "consumes_schemas": _normalize_schema_map(raw.get("consumes_schemas") or {}),
        "memory_mb": int(memory_mb) if memory_mb is not None else None,
        "cpu_cores": float(cpu_cores) if cpu_cores is not None else None,
        "latency_ms_p95": float(latency_ms) if latency_ms is not None else None,
        "monthly_cost_usd": float(raw.get("monthly_cost_usd", 0.0) or 0.0),
        "requires_root": bool(raw.get("requires_root", False)),
        "requires_gpu": bool(raw.get("requires_gpu", False)),
        "stateful": bool(raw.get("stateful", False)),
        "requires_outbound_network": bool(raw.get("requires_outbound_network", False)),
        "external_services": sorted(
            {normalize_identifier(str(s)) for s in raw.get("external_services", []) if str(s)}
        ),
        "quarantined": bool(raw.get("quarantined", False)),
        "critical_findings": int(raw.get("critical_findings", 0) or 0),
        "high_findings": int(raw.get("high_findings", 0) or 0),
        "maturity": str(raw.get("maturity", "L3")),
        "raw": dict(raw),
    }


def _extract_api_style(api_contracts: list[str]) -> str:
    joined = " ".join(api_contracts).lower()
    if "grpc" in joined or "protobuf" in joined:
        return "grpc"
    if "graphql" in joined:
        return "graphql"
    if "rest" in joined or "openapi" in joined or "http" in joined:
        return "rest"
    return ""


def _parse_cpu_cores(cpu_profile: str) -> float | None:
    cleaned = cpu_profile.strip().lower()
    if not cleaned:
        return None
    m_milli = re.search(r"(\d+(?:\.\d+)?)\s*m\b", cleaned)
    if m_milli:
        return round(float(m_milli.group(1)) / 1000.0, 3)
    m_core = re.search(r"(\d+(?:\.\d+)?)\s*(?:v?cpu|cores?)?", cleaned)
    if m_core:
        return float(m_core.group(1))
    return None


def _parse_schema_list(schema_contracts: list[str]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for entry in schema_contracts:
        key = normalize_identifier(entry)
        if key:
            out[key] = {"version": "1.0.0", "fields": {}}
    return out


def _normalize_schema_map(raw: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Normalize schema names, field names, and field types for structural comparison."""
    out: dict[str, dict[str, Any]] = {}
    for schema_name, spec in raw.items():
        norm_schema = normalize_identifier(str(schema_name))
        if not norm_schema:
            continue
        if isinstance(spec, dict):
            raw_fields = spec.get("fields") if isinstance(spec.get("fields"), dict) else {}
            norm_fields = {
                normalize_identifier(str(fname)): normalize_type(str(ftype))
                for fname, ftype in raw_fields.items()
            }
            out[norm_schema] = {
                "original_name": str(schema_name),
                "version": str(spec.get("version", "1.0.0")),
                "fields": norm_fields,
                "required": sorted(
                    {normalize_identifier(str(r)) for r in spec.get("required", []) if str(r)}
                ),
            }
    return out


# ---------------------------------------------------------------------------
# Core Solver Engine
# ---------------------------------------------------------------------------


def solve_constraints(
    *,
    components: list[CapabilityContract | dict[str, Any]],
    target: TargetConstraints | dict[str, Any] | None = None,
) -> SolverResult:
    """Solve all 7 constraint dimensions for a candidate component combination.

    Deterministic: identical inputs (regardless of component list ordering or
    superficial naming differences) always produce identical outputs and
    `determinism_hash`.
    """
    target_cfg = (
        target
        if isinstance(target, TargetConstraints)
        else TargetConstraints.model_validate(target or {})
    )
    norm_components = sorted(
        [_normalize_component(c) for c in components],
        key=lambda c: normalize_package_name(c["name"]),
    )
    selected_names = [c["name"] for c in norm_components]

    violations: list[ConstraintViolation] = []
    adapters: list[AdapterPlanItem] = []

    # Baseline check via existing ENVIOR compatibility_v2 (reused, not rebuilt)
    _run_baseline_v2_signals(norm_components, target_cfg)

    # Dimension 1: Version & runtime constraints
    _check_version_and_runtime(norm_components, target_cfg, violations)

    # Dimension 2: API / schema compatibility
    _check_api_and_schema(norm_components, target_cfg, violations, adapters)

    # Dimension 3: Dependency conflicts
    _check_dependencies_and_conflicts(norm_components, target_cfg, violations)

    # Dimension 4: License compatibility
    _check_licenses(norm_components, target_cfg, violations)

    # Dimension 5: Security & permission constraints
    _check_security_and_permissions(norm_components, target_cfg, violations, adapters)

    # Dimension 6: Resource & deployment constraints
    resource_summary = _check_resources_and_deployment(norm_components, target_cfg, violations)

    # Dimension 7: Adapter feasibility & cost
    total_adapter_cost = _evaluate_adapter_feasibility(target_cfg, violations, adapters)

    # Deterministic sorting of all outputs
    severity_order = {
        ViolationSeverity.BLOCKING: 0,
        ViolationSeverity.ADAPTABLE: 1,
        ViolationSeverity.WARNING: 2,
    }
    violations.sort(
        key=lambda v: (
            severity_order[v.severity],
            v.dimension,
            v.code,
            tuple(sorted(v.components)),
            v.summary,
        )
    )
    adapters.sort(key=lambda a: (a.dimension, a.adapter_id, tuple(sorted(a.components))))

    blocking = [v for v in violations if v.severity == ViolationSeverity.BLOCKING]
    adaptable = [v for v in violations if v.severity == ViolationSeverity.ADAPTABLE]

    if blocking:
        outcome = SolverOutcome.INFEASIBLE
        feasible = False
    elif adaptable or adapters:
        outcome = SolverOutcome.FEASIBLE_WITH_ADAPTERS
        feasible = True
    else:
        outcome = SolverOutcome.FEASIBLE
        feasible = True

    # Aggregate deduplicated candidate resolutions deterministically
    resolutions = _collect_resolutions(violations)

    # Compute per-dimension status
    dimensions = [
        "version_runtime",
        "api_schema",
        "dependencies",
        "license",
        "security_permissions",
        "resource_deployment",
        "adapter_feasibility",
    ]
    dimension_status: dict[str, str] = {}
    for dim in dimensions:
        dim_viols = [v for v in violations if v.dimension == dim]
        if any(v.severity == ViolationSeverity.BLOCKING for v in dim_viols):
            dimension_status[dim] = "infeasible"
        elif any(v.severity == ViolationSeverity.ADAPTABLE for v in dim_viols):
            dimension_status[dim] = "adaptable"
        elif dim_viols:
            dimension_status[dim] = "warning"
        else:
            dimension_status[dim] = "satisfied"

    result = SolverResult(
        feasible=feasible,
        outcome=outcome,
        selected_components=selected_names,
        violations=violations,
        blocking_violations=blocking,
        adapters=adapters,
        total_adapter_cost=round(total_adapter_cost, 2),
        resource_summary=resource_summary,
        resolutions=resolutions,
        dimension_status=dimension_status,
        determinism_hash="",
    )

    canonical_payload = json.dumps(
        result.model_dump(mode="json", exclude={"determinism_hash"}),
        sort_keys=True,
        separators=(",", ":"),
    )
    result.determinism_hash = hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest()
    return result


# ---------------------------------------------------------------------------
# Dimension Check Implementations
# ---------------------------------------------------------------------------


def _run_baseline_v2_signals(
    components: list[dict[str, Any]],
    target: TargetConstraints,
) -> dict[str, dict[str, Any]]:
    """Invoke ENVIOR's existing 15-dimension compatibility_v2 for baseline telemetry."""
    target_dict = {
        "language": normalize_language(target.language),
        "runtime": target.runtime,
        "database": normalize_database(target.database),
        "api_style": normalize_api_style(target.api_style),
        "auth_model": normalize_auth_model(target.auth_model),
        "event_bus": normalize_identifier(target.event_bus),
        "dependencies": target.dependencies,
        "existing_tables": target.existing_tables,
        "disallowed_services": target.disallowed_services,
        "airgapped": target.airgapped,
    }
    signals: dict[str, dict[str, Any]] = {}
    for comp in components:
        signals[comp["name"]] = evaluate_compatibility_v2(
            target_stack=target_dict,
            capability={
                "languages": comp["languages"],
                "runtime": comp["runtime"] or target.runtime,
                "dependencies": comp["dependencies"],
                "api_style": comp["api_style"],
                "event_bus": comp["event_bus"],
                "database": comp["database"],
                "tables": comp["tables"],
                "auth_model": comp["auth_model"],
                "required_permissions": comp["permissions"],
                "external_services": comp["external_services"],
                "requires_outbound_network": comp["requires_outbound_network"],
                "license": comp["license"],
            },
        )
    return signals


def _check_version_and_runtime(
    components: list[dict[str, Any]],
    target: TargetConstraints,
    violations: list[ConstraintViolation],
) -> None:
    target_lang = normalize_language(target.language)
    target_rt_family, target_rt_spec = parse_runtime(target.runtime)

    # Track runtime specs per family across target + all components
    family_specs: dict[str, list[tuple[str, str]]] = {}
    if target_rt_family and target_rt_spec:
        family_specs.setdefault(target_rt_family, []).append(("target", target_rt_spec))

    # Index component concrete versions by normalized name
    comp_versions = {normalize_package_name(c["name"]): c for c in components}

    for comp in components:
        name = comp["name"]
        # Language compatibility (normalized)
        if target_lang and comp["languages"] and target_lang not in comp["languages"]:
            violations.append(
                ConstraintViolation(
                    code="LANGUAGE_MISMATCH",
                    dimension="version_runtime",
                    severity=ViolationSeverity.BLOCKING,
                    components=[name],
                    summary=f"{name} requires {comp['languages']}, target uses '{target_lang}'.",
                    explanation=(
                        f"Component '{name}' supports languages {comp['languages']} which does "
                        f"not include target language '{target_lang}'."
                    ),
                    evidence={
                        "target_language": target_lang,
                        "component_languages": comp["languages"],
                    },
                    resolutions=[
                        CandidateResolution(
                            action="replace_component",
                            description=(
                                f"Replace '{name}' with a {target_lang}-compatible capability."
                            ),
                            target_components=[name],
                            estimated_cost=4.0,
                        ),
                        CandidateResolution(
                            action="isolate_service",
                            description=(
                                f"Deploy '{name}' as an isolated sidecar/microservice over HTTP/gRPC."
                            ),
                            target_components=[name],
                            estimated_cost=5.0,
                        ),
                    ],
                )
            )

        # Runtime compatibility (family + version range)
        if comp["runtime"]:
            comp_family, comp_spec = parse_runtime(comp["runtime"])
            if target_rt_family and comp_family and comp_family != target_rt_family:
                violations.append(
                    ConstraintViolation(
                        code="RUNTIME_FAMILY_MISMATCH",
                        dimension="version_runtime",
                        severity=ViolationSeverity.BLOCKING,
                        components=[name],
                        summary=(
                            f"{name} runtime family '{comp_family}' conflicts with "
                            f"target '{target_rt_family}'."
                        ),
                        explanation=(
                            f"Component '{name}' requires runtime '{comp['runtime']}' "
                            f"(family '{comp_family}'), incompatible with target '{target.runtime}'."
                        ),
                        evidence={
                            "target_runtime": target.runtime,
                            "component_runtime": comp["runtime"],
                        },
                        resolutions=[
                            CandidateResolution(
                                action="replace_component",
                                description=(
                                    f"Select a '{target_rt_family}' alternative for '{name}'."
                                ),
                                target_components=[name],
                                estimated_cost=4.0,
                            )
                        ],
                    )
                )
            elif comp_family:
                family_specs.setdefault(comp_family, []).append((name, comp_spec))
                if (
                    target_rt_family == comp_family
                    and target_rt_spec
                    and not specs_are_compatible([target_rt_spec, comp_spec])
                ):
                    violations.append(
                        ConstraintViolation(
                            code="RUNTIME_VERSION_CONFLICT",
                            dimension="version_runtime",
                            severity=ViolationSeverity.BLOCKING,
                            components=[name],
                            summary=(
                                f"{name} runtime '{comp['runtime']}' incompatible with "
                                f"target '{target.runtime}'."
                            ),
                            explanation=(
                                f"Runtime version constraint '{comp_spec}' for '{name}' "
                                f"does not intersect target runtime '{target.runtime}' "
                                f"({target_rt_spec})."
                            ),
                            evidence={
                                "target_runtime": target.runtime,
                                "target_spec": target_rt_spec,
                                "component_runtime": comp["runtime"],
                                "component_spec": comp_spec,
                            },
                            resolutions=[
                                CandidateResolution(
                                    action="pin_runtime",
                                    description=(
                                        f"Update target runtime to satisfy '{comp['runtime']}'."
                                    ),
                                    target_components=[name],
                                    estimated_cost=2.0,
                                    automatable=True,
                                ),
                                CandidateResolution(
                                    action="upgrade_component",
                                    description=(
                                        f"Upgrade '{name}' to a version supporting "
                                        f"'{target.runtime}'."
                                    ),
                                    target_components=[name],
                                    estimated_cost=3.0,
                                ),
                            ],
                        )
                    )

        # Inter-component version constraints
        for req_pkg, req_spec in sorted(comp["version_constraints"].items()):
            if req_pkg in comp_versions:
                provider = comp_versions[req_pkg]
                if not version_satisfies(provider["version"], req_spec):
                    violations.append(
                        ConstraintViolation(
                            code="COMPONENT_VERSION_MISMATCH",
                            dimension="version_runtime",
                            severity=ViolationSeverity.BLOCKING,
                            components=sorted([name, provider["name"]]),
                            summary=(
                                f"{name} requires {provider['name']} {req_spec}, "
                                f"found {provider['version']}."
                            ),
                            explanation=(
                                f"Component '{name}' constrains '{provider['name']}' to "
                                f"'{req_spec}', which is not satisfied by version "
                                f"'{provider['version']}'."
                            ),
                            evidence={
                                "consumer": name,
                                "provider": provider["name"],
                                "required_spec": req_spec,
                                "actual_version": provider["version"],
                            },
                            resolutions=[
                                CandidateResolution(
                                    action="upgrade_component",
                                    description=(
                                        f"Upgrade '{provider['name']}' from {provider['version']} "
                                        f"to satisfy '{req_spec}'."
                                    ),
                                    target_components=[provider["name"]],
                                    estimated_cost=2.0,
                                    automatable=True,
                                )
                            ],
                        )
                    )

    # Cross-component runtime range intersection check
    for family, entries in sorted(family_specs.items()):
        comp_only = [(owner, spec) for owner, spec in entries if owner != "target"]
        if len(comp_only) >= 2 and not specs_are_compatible([s for _, s in comp_only]):
            owners = sorted({owner for owner, _ in comp_only})
            violations.append(
                ConstraintViolation(
                    code="CROSS_COMPONENT_RUNTIME_CONFLICT",
                    dimension="version_runtime",
                    severity=ViolationSeverity.BLOCKING,
                    components=owners,
                    summary=f"Components {owners} have disjoint '{family}' runtime requirements.",
                    explanation=(
                        f"No '{family}' runtime version satisfies all component constraints: "
                        f"{dict(comp_only)}."
                    ),
                    evidence={"runtime_family": family, "constraints": dict(comp_only)},
                    resolutions=[
                        CandidateResolution(
                            action="upgrade_component",
                            description=(
                                f"Align '{family}' runtime versions across {', '.join(owners)}."
                            ),
                            target_components=owners,
                            estimated_cost=3.0,
                        )
                    ],
                )
            )


def _check_api_and_schema(
    components: list[dict[str, Any]],
    target: TargetConstraints,
    violations: list[ConstraintViolation],
    adapters: list[AdapterPlanItem],
) -> None:
    target_api = normalize_api_style(target.api_style)
    target_db = normalize_database(target.database)
    target_fw = normalize_framework(target.framework) if target.framework else ""
    target_ev = normalize_identifier(target.event_bus)

    # 1. Target-level API style, DB, framework, event bus checks (adaptable)
    for comp in components:
        name = comp["name"]
        if target_api and comp["api_style"] and comp["api_style"] != target_api:
            _record_adaptable_mismatch(
                dimension="api_schema",
                adapter_kind="api_style",
                code="API_STYLE_MISMATCH",
                source=comp["api_style"],
                target=target_api,
                components=[name],
                summary=f"{name} exposes '{comp['api_style']}' API; target expects '{target_api}'.",
                explanation=(
                    f"API style mismatch between '{name}' ({comp['api_style']}) and target "
                    f"({target_api}). A protocol/gateway adapter is required."
                ),
                violations=violations,
                adapters=adapters,
            )

        if target_db and comp["database"] and comp["database"] != target_db:
            _record_adaptable_mismatch(
                dimension="api_schema",
                adapter_kind="database",
                code="DATABASE_MISMATCH",
                source=comp["database"],
                target=target_db,
                components=[name],
                summary=f"{name} expects database '{comp['database']}'; target uses '{target_db}'.",
                explanation=(
                    f"Database dialect mismatch between '{name}' ({comp['database']}) and target "
                    f"({target_db}). Requires a persistence/repository adapter."
                ),
                violations=violations,
                adapters=adapters,
            )

        if target_fw and comp["frameworks"] and target_fw not in comp["frameworks"]:
            _record_adaptable_mismatch(
                dimension="api_schema",
                adapter_kind="framework",
                code="FRAMEWORK_MISMATCH",
                source=comp["frameworks"][0],
                target=target_fw,
                components=[name],
                summary=(
                    f"{name} targets framework {comp['frameworks']}; target uses '{target_fw}'."
                ),
                explanation=(
                    f"Framework mismatch between '{name}' ({comp['frameworks']}) and target "
                    f"('{target_fw}'). Requires a routing/middleware adapter."
                ),
                violations=violations,
                adapters=adapters,
            )

        if target_ev and comp["event_bus"] and comp["event_bus"] != target_ev:
            _record_adaptable_mismatch(
                dimension="api_schema",
                adapter_kind="event_bus",
                code="EVENT_BUS_MISMATCH",
                source=comp["event_bus"],
                target=target_ev,
                components=[name],
                summary=f"{name} uses event bus '{comp['event_bus']}'; target uses '{target_ev}'.",
                explanation=(
                    f"Event bus mismatch between '{name}' ({comp['event_bus']}) and target "
                    f"({target_ev}). Requires an event bridge adapter."
                ),
                violations=violations,
                adapters=adapters,
            )

    # 2. Table / migration collisions (target + pairwise across components)
    table_owners: dict[str, list[str]] = {}
    for tbl in target.existing_tables:
        norm_tbl = normalize_identifier(tbl)
        if norm_tbl:
            table_owners.setdefault(norm_tbl, []).append("target")
    for comp in components:
        for tbl in comp["tables"]:
            table_owners.setdefault(tbl, []).append(comp["name"])

    for tbl, owners in sorted(table_owners.items()):
        unique_owners = sorted(set(owners))
        if len(unique_owners) > 1:
            comp_owners = [o for o in unique_owners if o != "target"]
            violations.append(
                ConstraintViolation(
                    code="SCHEMA_TABLE_COLLISION",
                    dimension="api_schema",
                    severity=ViolationSeverity.BLOCKING,
                    components=comp_owners,
                    summary=f"Database table '{tbl}' collision across {unique_owners}.",
                    explanation=(
                        f"Multiple owners ({', '.join(unique_owners)}) claim migration ownership "
                        f"of table '{tbl}'."
                    ),
                    evidence={"table": tbl, "owners": unique_owners},
                    resolutions=[
                        CandidateResolution(
                            action="namespace_tables",
                            description=f"Prefix or isolate table '{tbl}' in a dedicated schema.",
                            target_components=comp_owners,
                            estimated_cost=2.0,
                            automatable=True,
                        )
                    ],
                )
            )

    # 3. Producer/Consumer schema contract compatibility (normalized names & types)
    producers: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for comp in components:
        for schema_key, schema_def in comp["produces_schemas"].items():
            producers.setdefault(schema_key, []).append((comp["name"], schema_def))

    for consumer in components:
        for schema_key, req_schema in sorted(consumer["consumes_schemas"].items()):
            matched_producers = producers.get(schema_key, [])
            if not matched_producers:
                violations.append(
                    ConstraintViolation(
                        code="MISSING_SCHEMA_PRODUCER",
                        dimension="api_schema",
                        severity=ViolationSeverity.BLOCKING,
                        components=[consumer["name"]],
                        summary=(
                            f"{consumer['name']} consumes schema '{schema_key}' with no producer."
                        ),
                        explanation=(
                            f"Component '{consumer['name']}' requires schema '{schema_key}', "
                            "but no selected component produces it."
                        ),
                        evidence={"consumer": consumer["name"], "schema": schema_key},
                        resolutions=[
                            CandidateResolution(
                                action="add_missing_dependency",
                                description=f"Add a capability that produces schema '{schema_key}'.",
                                target_components=[consumer["name"]],
                                estimated_cost=3.0,
                            )
                        ],
                    )
                )
                continue

            # Verify against the best matching producer (normalized field names + types)
            for prod_name, prod_schema in matched_producers:
                if prod_name == consumer["name"]:
                    continue
                prod_ver = parse_version(prod_schema.get("version", "1.0.0"))
                req_ver = parse_version(req_schema.get("version", "1.0.0"))
                if prod_ver[0] != req_ver[0]:
                    _record_adaptable_mismatch(
                        dimension="api_schema",
                        adapter_kind="schema_mapping",
                        code="SCHEMA_MAJOR_VERSION_MISMATCH",
                        source=f"{schema_key}@v{prod_ver[0]}",
                        target=f"{schema_key}@v{req_ver[0]}",
                        components=sorted([prod_name, consumer["name"]]),
                        summary=(
                            f"Schema '{schema_key}' major version mismatch: "
                            f"{prod_name} v{prod_ver[0]} vs {consumer['name']} v{req_ver[0]}."
                        ),
                        explanation=(
                            f"Producer '{prod_name}' emits '{schema_key}' v{prod_ver[0]} while "
                            f"consumer '{consumer['name']}' expects v{req_ver[0]}."
                        ),
                        violations=violations,
                        adapters=adapters,
                    )

                prod_fields = prod_schema.get("fields", {})
                req_fields = req_schema.get("fields", {})
                required_keys = req_schema.get("required") or sorted(req_fields.keys())
                missing_fields = [f for f in required_keys if f not in prod_fields]
                type_mismatches = [
                    {
                        "field": f,
                        "producer_type": prod_fields[f],
                        "consumer_type": req_fields[f],
                    }
                    for f in sorted(req_fields)
                    if f in prod_fields
                    and req_fields[f] != "any"
                    and prod_fields[f] != "any"
                    and prod_fields[f] != req_fields[f]
                ]
                if missing_fields or type_mismatches:
                    violations.append(
                        ConstraintViolation(
                            code="SCHEMA_INCOMPATIBLE",
                            dimension="api_schema",
                            severity=ViolationSeverity.BLOCKING,
                            components=sorted([prod_name, consumer["name"]]),
                            summary=(
                                f"Schema '{schema_key}' incompatible between "
                                f"{prod_name} and {consumer['name']}."
                            ),
                            explanation=(
                                f"Producer '{prod_name}' does not satisfy consumer "
                                f"'{consumer['name']}' contract for '{schema_key}': "
                                f"missing_fields={missing_fields}, type_mismatches={type_mismatches}."
                            ),
                            evidence={
                                "schema": schema_key,
                                "producer": prod_name,
                                "consumer": consumer["name"],
                                "missing_fields": missing_fields,
                                "type_mismatches": type_mismatches,
                            },
                            resolutions=[
                                CandidateResolution(
                                    action="add_schema_transformer",
                                    description=(
                                        f"Introduce a schema transformer for '{schema_key}' "
                                        f"between '{prod_name}' and '{consumer['name']}'."
                                    ),
                                    target_components=sorted([prod_name, consumer["name"]]),
                                    estimated_cost=2.5,
                                )
                            ],
                        )
                    )


def _check_dependencies_and_conflicts(
    components: list[dict[str, Any]],
    target: TargetConstraints,
    violations: list[ConstraintViolation],
) -> None:
    # 1. Aggregate dependency version specs across target + all components
    dep_specs: dict[str, list[tuple[str, str]]] = {}
    for pkg, spec in sorted(target.dependencies.items()):
        norm_pkg = normalize_package_name(pkg)
        dep_specs.setdefault(norm_pkg, []).append(("target", spec))

    selected_norm_names = {normalize_package_name(c["name"]): c["name"] for c in components}

    for comp in components:
        name = comp["name"]
        for pkg, spec in sorted(comp["dependencies"].items()):
            dep_specs.setdefault(pkg, []).append((name, spec))

        # 2. Missing internal capability dependencies
        for cap_dep in comp["capability_dependencies"]:
            if cap_dep not in selected_norm_names:
                violations.append(
                    ConstraintViolation(
                        code="MISSING_CAPABILITY_DEPENDENCY",
                        dimension="dependencies",
                        severity=ViolationSeverity.BLOCKING,
                        components=[name],
                        summary=f"{name} requires capability '{cap_dep}', which is not selected.",
                        explanation=(
                            f"Component '{name}' declares a required capability dependency on "
                            f"'{cap_dep}', but it is absent from the candidate set."
                        ),
                        evidence={"component": name, "missing_dependency": cap_dep},
                        resolutions=[
                            CandidateResolution(
                                action="add_missing_dependency",
                                description=f"Include '{cap_dep}' in the component selection.",
                                target_components=[name],
                                estimated_cost=1.0,
                                automatable=True,
                            )
                        ],
                    )
                )

        # 3. Explicit pairwise component conflicts
        for conflict_norm in comp["conflicts"]:
            if conflict_norm in selected_norm_names:
                other_name = selected_norm_names[conflict_norm]
                pair = sorted([name, other_name])
                # Avoid duplicate symmetric reporting
                if name <= other_name or normalize_package_name(name) not in {
                    c for x in components if x["name"] == other_name for c in x["conflicts"]
                }:
                    violations.append(
                        ConstraintViolation(
                            code="EXPLICIT_COMPONENT_CONFLICT",
                            dimension="dependencies",
                            severity=ViolationSeverity.BLOCKING,
                            components=pair,
                            summary=f"Explicit conflict between '{pair[0]}' and '{pair[1]}'.",
                            explanation=(
                                f"Component '{name}' declares an explicit conflict with "
                                f"'{other_name}'."
                            ),
                            evidence={"components": pair},
                            resolutions=[
                                CandidateResolution(
                                    action="remove_conflicting_component",
                                    description=(
                                        f"Remove either '{pair[0]}' or '{pair[1]}' from the selection."
                                    ),
                                    target_components=pair,
                                    estimated_cost=2.0,
                                )
                            ],
                        )
                    )

    # Check satisfiability of every shared package dependency
    for pkg, entries in sorted(dep_specs.items()):
        specs = [spec for _, spec in entries]
        if len(entries) >= 2 and not specs_are_compatible(specs):
            owners = sorted({owner for owner, _ in entries if owner != "target"})
            violations.append(
                ConstraintViolation(
                    code="DEPENDENCY_VERSION_CONFLICT",
                    dimension="dependencies",
                    severity=ViolationSeverity.BLOCKING,
                    components=owners,
                    summary=f"Unsatisfiable dependency '{pkg}': {dict(entries)}.",
                    explanation=(
                        f"No version of dependency '{pkg}' satisfies all constraints: "
                        f"{dict(entries)}."
                    ),
                    evidence={"package": pkg, "constraints": dict(entries)},
                    resolutions=[
                        CandidateResolution(
                            action="upgrade_dependency",
                            description=(
                                f"Align '{pkg}' version constraints across "
                                f"{', '.join(o for o, _ in entries)}."
                            ),
                            target_components=owners,
                            estimated_cost=2.5,
                        ),
                        CandidateResolution(
                            action="replace_component",
                            description=(
                                f"Replace one of {owners} to eliminate the '{pkg}' version split."
                            ),
                            target_components=owners,
                            estimated_cost=4.0,
                        ),
                    ],
                )
            )


def _check_licenses(
    components: list[dict[str, Any]],
    target: TargetConstraints,
    violations: list[ConstraintViolation],
) -> None:
    policy = target.license_policy.strip().lower()
    allowed_set = {normalize_license(x) for x in target.allowed_licenses if x}
    blocked_set = (
        {normalize_license(x) for x in target.blocked_licenses if x}
        | {normalize_license(x) for x in RESTRICTED_LICENSES}
        | set(BLOCKED_LICENSES)
    )

    licenses_seen: dict[str, list[str]] = {}
    for comp in components:
        name = comp["name"]
        lic = comp["license"]
        licenses_seen.setdefault(lic, []).append(name)

        if lic in blocked_set or (policy == "permissive_only" and lic in _STRONG_COPYLEFT_LICENSES):
            violations.append(
                ConstraintViolation(
                    code="BLOCKED_LICENSE",
                    dimension="license",
                    severity=ViolationSeverity.BLOCKING,
                    components=[name],
                    summary=f"{name} uses blocked/copyleft license '{lic}'.",
                    explanation=(
                        f"Component '{name}' license '{lic}' violates license policy '{policy}'."
                    ),
                    evidence={"license": lic, "policy": policy},
                    resolutions=[
                        CandidateResolution(
                            action="replace_component",
                            description=(
                                f"Replace '{name}' with an MIT or Apache-2.0 licensed capability."
                            ),
                            target_components=[name],
                            estimated_cost=4.0,
                        )
                    ],
                )
            )
        elif allowed_set and lic not in allowed_set:
            violations.append(
                ConstraintViolation(
                    code="LICENSE_NOT_ALLOWLISTED",
                    dimension="license",
                    severity=ViolationSeverity.BLOCKING,
                    components=[name],
                    summary=f"{name} license '{lic}' is not in allowed licenses.",
                    explanation=(
                        f"Component '{name}' license '{lic}' is outside target allowlist "
                        f"{sorted(allowed_set)}."
                    ),
                    evidence={"license": lic, "allowed_licenses": sorted(allowed_set)},
                    resolutions=[
                        CandidateResolution(
                            action="replace_component",
                            description=f"Replace '{name}' with an allowlisted capability.",
                            target_components=[name],
                            estimated_cost=4.0,
                        )
                    ],
                )
            )
        elif policy == "permissive_only" and lic in _WEAK_COPYLEFT_LICENSES:
            violations.append(
                ConstraintViolation(
                    code="WEAK_COPYLEFT_DISALLOWED",
                    dimension="license",
                    severity=ViolationSeverity.BLOCKING,
                    components=[name],
                    summary=f"{name} uses weak-copyleft '{lic}' under permissive_only policy.",
                    explanation=(
                        f"Component '{name}' uses '{lic}', which is disallowed under "
                        "'permissive_only' policy."
                    ),
                    evidence={"license": lic, "policy": policy},
                    resolutions=[
                        CandidateResolution(
                            action="relax_policy",
                            description=(
                                "Switch license_policy to 'allow_weak_copyleft' with legal review "
                                f"or replace '{name}'."
                            ),
                            target_components=[name],
                            estimated_cost=3.0,
                        )
                    ],
                )
            )
        elif lic == "unknown" and policy == "permissive_only":
            violations.append(
                ConstraintViolation(
                    code="UNKNOWN_LICENSE",
                    dimension="license",
                    severity=ViolationSeverity.BLOCKING,
                    components=[name],
                    summary=f"{name} has unknown license provenance.",
                    explanation=(
                        f"Component '{name}' lacks verified license metadata under "
                        "'permissive_only' policy."
                    ),
                    evidence={"license": lic, "policy": policy},
                    resolutions=[
                        CandidateResolution(
                            action="verify_provenance",
                            description=f"Run license scan on '{name}' to establish SPDX license.",
                            target_components=[name],
                            estimated_cost=1.5,
                            automatable=True,
                        )
                    ],
                )
            )

    # Pairwise Apache-2.0 + GPL-2.0 incompatibility (even under open policy)
    if "Apache-2.0" in licenses_seen and "GPL-2.0" in licenses_seen:
        pair_comps = sorted(set(licenses_seen["Apache-2.0"] + licenses_seen["GPL-2.0"]))
        violations.append(
            ConstraintViolation(
                code="PAIRWISE_LICENSE_INCOMPATIBILITY",
                dimension="license",
                severity=ViolationSeverity.BLOCKING,
                components=pair_comps,
                summary="Apache-2.0 and GPL-2.0-only licenses are mutually incompatible.",
                explanation=(
                    f"Components {licenses_seen['Apache-2.0']} (Apache-2.0) cannot be legally "
                    f"combined in the same binary with {licenses_seen['GPL-2.0']} (GPL-2.0)."
                ),
                evidence={
                    "apache_components": sorted(licenses_seen["Apache-2.0"]),
                    "gpl2_components": sorted(licenses_seen["GPL-2.0"]),
                },
                resolutions=[
                    CandidateResolution(
                        action="replace_component",
                        description="Replace the GPL-2.0 component with an Apache-2.0/MIT alternative.",
                        target_components=sorted(licenses_seen["GPL-2.0"]),
                        estimated_cost=4.0,
                    )
                ],
            )
        )


def _check_security_and_permissions(
    components: list[dict[str, Any]],
    target: TargetConstraints,
    violations: list[ConstraintViolation],
    adapters: list[AdapterPlanItem],
) -> None:
    forbidden_perms = {normalize_permission(p) for p in target.forbidden_permissions if p}
    allowed_perms = {normalize_permission(p) for p in target.allowed_permissions if p}
    disallowed_services = {normalize_identifier(s) for s in target.disallowed_services if s}
    disallowed_data = {normalize_identifier(d) for d in target.disallowed_data_access if d}
    target_auth = normalize_auth_model(target.auth_model)

    for comp in components:
        name = comp["name"]
        if comp["quarantined"]:
            violations.append(
                ConstraintViolation(
                    code="QUARANTINED_COMPONENT",
                    dimension="security_permissions",
                    severity=ViolationSeverity.BLOCKING,
                    components=[name],
                    summary=f"{name} is quarantined and cannot be composed.",
                    explanation=f"Component '{name}' is marked quarantined in the catalog.",
                    evidence={"quarantined": True},
                    resolutions=[
                        CandidateResolution(
                            action="replace_component",
                            description=f"Replace quarantined capability '{name}'.",
                            target_components=[name],
                            estimated_cost=4.0,
                        )
                    ],
                )
            )

        if comp["critical_findings"] > target.max_critical_findings:
            violations.append(
                ConstraintViolation(
                    code="CRITICAL_SECURITY_FINDINGS",
                    dimension="security_permissions",
                    severity=ViolationSeverity.BLOCKING,
                    components=[name],
                    summary=(
                        f"{name} has {comp['critical_findings']} critical security findings "
                        f"(max allowed: {target.max_critical_findings})."
                    ),
                    explanation=(
                        f"Unresolved critical vulnerabilities on '{name}' exceed security policy."
                    ),
                    evidence={
                        "critical_findings": comp["critical_findings"],
                        "max_critical_findings": target.max_critical_findings,
                    },
                    resolutions=[
                        CandidateResolution(
                            action="upgrade_component",
                            description=f"Upgrade '{name}' to a patched release with 0 critical CVEs.",
                            target_components=[name],
                            estimated_cost=3.0,
                        )
                    ],
                )
            )

        if target.max_high_findings is not None and comp["high_findings"] > target.max_high_findings:
            violations.append(
                ConstraintViolation(
                    code="HIGH_SECURITY_FINDINGS",
                    dimension="security_permissions",
                    severity=ViolationSeverity.BLOCKING,
                    components=[name],
                    summary=(
                        f"{name} has {comp['high_findings']} high security findings "
                        f"(max allowed: {target.max_high_findings})."
                    ),
                    explanation=(
                        f"Unresolved high-severity findings on '{name}' exceed security policy."
                    ),
                    evidence={
                        "high_findings": comp["high_findings"],
                        "max_high_findings": target.max_high_findings,
                    },
                    resolutions=[
                        CandidateResolution(
                            action="upgrade_component",
                            description=f"Upgrade or patch '{name}' to reduce high findings.",
                            target_components=[name],
                            estimated_cost=2.5,
                        )
                    ],
                )
            )

        # Forbidden permissions
        bad_perms = sorted(set(comp["permissions"]) & forbidden_perms)
        if bad_perms:
            violations.append(
                ConstraintViolation(
                    code="FORBIDDEN_PERMISSION",
                    dimension="security_permissions",
                    severity=ViolationSeverity.BLOCKING,
                    components=[name],
                    summary=f"{name} requests forbidden permissions: {bad_perms}.",
                    explanation=(
                        f"Component '{name}' requires forbidden permissions {bad_perms} "
                        "which violate ENVIOR security boundaries."
                    ),
                    evidence={"forbidden_permissions": bad_perms},
                    resolutions=[
                        CandidateResolution(
                            action="replace_component",
                            description=(
                                f"Replace '{name}' with a least-privilege capability that does "
                                f"not require {bad_perms}."
                            ),
                            target_components=[name],
                            estimated_cost=4.0,
                        )
                    ],
                )
            )

        # Permissions outside explicit allowlist (when allowlist is configured)
        if allowed_perms:
            ungranted = sorted(set(comp["permissions"]) - allowed_perms - set(bad_perms))
            if ungranted:
                violations.append(
                    ConstraintViolation(
                        code="UNGRANTED_PERMISSION",
                        dimension="security_permissions",
                        severity=ViolationSeverity.BLOCKING,
                        components=[name],
                        summary=f"{name} requires ungranted permissions: {ungranted}.",
                        explanation=(
                            f"Permissions {ungranted} required by '{name}' are not in target "
                            f"allowed_permissions {sorted(allowed_perms)}."
                        ),
                        evidence={
                            "missing_permissions": ungranted,
                            "allowed_permissions": sorted(allowed_perms),
                        },
                        resolutions=[
                            CandidateResolution(
                                action="grant_permission",
                                description=(
                                    f"Review and explicitly grant {ungranted} in target policy."
                                ),
                                target_components=[name],
                                estimated_cost=1.0,
                            )
                        ],
                    )
                )

        # Disallowed external services
        bad_services = sorted(set(comp["external_services"]) & disallowed_services)
        if bad_services:
            violations.append(
                ConstraintViolation(
                    code="DISALLOWED_EXTERNAL_SERVICE",
                    dimension="security_permissions",
                    severity=ViolationSeverity.BLOCKING,
                    components=[name],
                    summary=f"{name} depends on disallowed external services: {bad_services}.",
                    explanation=(
                        f"External services {bad_services} used by '{name}' are disallowed by "
                        "target security policy."
                    ),
                    evidence={"disallowed_services": bad_services},
                    resolutions=[
                        CandidateResolution(
                            action="replace_component",
                            description=f"Use a self-hosted alternative for {bad_services}.",
                            target_components=[name],
                            estimated_cost=4.0,
                        )
                    ],
                )
            )

        # Disallowed data access (e.g. pii, payment_cards)
        bad_data = sorted(set(comp["data_access"]) & disallowed_data)
        if bad_data:
            violations.append(
                ConstraintViolation(
                    code="DISALLOWED_DATA_ACCESS",
                    dimension="security_permissions",
                    severity=ViolationSeverity.BLOCKING,
                    components=[name],
                    summary=f"{name} accesses restricted data scopes: {bad_data}.",
                    explanation=(
                        f"Component '{name}' accesses data scopes {bad_data} prohibited by policy."
                    ),
                    evidence={"disallowed_data_access": bad_data},
                    resolutions=[
                        CandidateResolution(
                            action="strip_data_scope",
                            description=f"Configure '{name}' without access to {bad_data}.",
                            target_components=[name],
                            estimated_cost=2.0,
                        )
                    ],
                )
            )

        # Airgapped network policy
        if target.airgapped and comp["requires_outbound_network"]:
            violations.append(
                ConstraintViolation(
                    code="AIRGAP_NETWORK_VIOLATION",
                    dimension="security_permissions",
                    severity=ViolationSeverity.BLOCKING,
                    components=[name],
                    summary=f"{name} requires outbound network in an airgapped target.",
                    explanation=(
                        f"Target environment is airgapped, but '{name}' requires outbound network."
                    ),
                    evidence={"airgapped": True, "requires_outbound_network": True},
                    resolutions=[
                        CandidateResolution(
                            action="replace_component",
                            description=f"Replace '{name}' with an offline/local-first alternative.",
                            target_components=[name],
                            estimated_cost=4.5,
                        )
                    ],
                )
            )

        # Auth model compatibility
        if target_auth and comp["auth_model"] and comp["auth_model"] != target_auth:
            if target.strict_auth:
                violations.append(
                    ConstraintViolation(
                        code="AUTH_MODEL_INCOMPATIBLE",
                        dimension="security_permissions",
                        severity=ViolationSeverity.BLOCKING,
                        components=[name],
                        summary=(
                            f"{name} auth '{comp['auth_model']}' conflicts with strict target "
                            f"auth '{target_auth}'."
                        ),
                        explanation=(
                            f"Strict auth enforcement rejects '{comp['auth_model']}' when target "
                            f"requires '{target_auth}'."
                        ),
                        evidence={"target_auth": target_auth, "component_auth": comp["auth_model"]},
                        resolutions=[
                            CandidateResolution(
                                action="replace_component",
                                description=f"Use a capability natively supporting '{target_auth}'.",
                                target_components=[name],
                                estimated_cost=3.5,
                            )
                        ],
                    )
                )
            else:
                _record_adaptable_mismatch(
                    dimension="security_permissions",
                    adapter_kind="auth_model",
                    code="AUTH_MODEL_MISMATCH",
                    source=comp["auth_model"],
                    target=target_auth,
                    components=[name],
                    summary=(
                        f"{name} uses auth '{comp['auth_model']}'; target uses '{target_auth}'."
                    ),
                    explanation=(
                        f"Auth model mismatch between '{name}' ({comp['auth_model']}) and target "
                        f"({target_auth}). An auth bridge adapter is required."
                    ),
                    violations=violations,
                    adapters=adapters,
                )


def _check_resources_and_deployment(
    components: list[dict[str, Any]],
    target: TargetConstraints,
    violations: list[ConstraintViolation],
) -> dict[str, Any]:
    total_memory_mb = sum(c["memory_mb"] or 0 for c in components)
    total_cpu_cores = round(sum(c["cpu_cores"] or 0.0 for c in components), 3)
    total_latency_ms = round(sum(c["latency_ms_p95"] or 0.0 for c in components), 2)
    total_monthly_cost = round(sum(c["monthly_cost_usd"] or 0.0 for c in components), 2)

    all_names = [c["name"] for c in components]

    if target.max_memory_mb is not None and total_memory_mb > target.max_memory_mb:
        violations.append(
            ConstraintViolation(
                code="MEMORY_BUDGET_EXCEEDED",
                dimension="resource_deployment",
                severity=ViolationSeverity.BLOCKING,
                components=all_names,
                summary=(
                    f"Aggregate memory {total_memory_mb}MB exceeds budget {target.max_memory_mb}MB."
                ),
                explanation=(
                    f"Selected components require {total_memory_mb}MB RAM, exceeding target "
                    f"max_memory_mb={target.max_memory_mb}MB."
                ),
                evidence={
                    "total_memory_mb": total_memory_mb,
                    "max_memory_mb": target.max_memory_mb,
                },
                resolutions=[
                    CandidateResolution(
                        action="adjust_resource_budget",
                        description=f"Increase max_memory_mb to at least {total_memory_mb}MB.",
                        target_components=all_names,
                        estimated_cost=1.5,
                    )
                ],
            )
        )

    if target.max_cpu_cores is not None and total_cpu_cores > target.max_cpu_cores:
        violations.append(
            ConstraintViolation(
                code="CPU_BUDGET_EXCEEDED",
                dimension="resource_deployment",
                severity=ViolationSeverity.BLOCKING,
                components=all_names,
                summary=(
                    f"Aggregate CPU {total_cpu_cores} cores exceeds budget "
                    f"{target.max_cpu_cores} cores."
                ),
                explanation=(
                    f"Selected components require {total_cpu_cores} CPU cores, exceeding target "
                    f"max_cpu_cores={target.max_cpu_cores}."
                ),
                evidence={
                    "total_cpu_cores": total_cpu_cores,
                    "max_cpu_cores": target.max_cpu_cores,
                },
                resolutions=[
                    CandidateResolution(
                        action="adjust_resource_budget",
                        description=f"Increase max_cpu_cores to at least {total_cpu_cores}.",
                        target_components=all_names,
                        estimated_cost=1.5,
                    )
                ],
            )
        )

    if target.max_latency_ms_p95 is not None and total_latency_ms > target.max_latency_ms_p95:
        violations.append(
            ConstraintViolation(
                code="LATENCY_BUDGET_EXCEEDED",
                dimension="resource_deployment",
                severity=ViolationSeverity.BLOCKING,
                components=all_names,
                summary=(
                    f"Aggregate p95 latency {total_latency_ms}ms exceeds budget "
                    f"{target.max_latency_ms_p95}ms."
                ),
                explanation=(
                    f"Combined p95 latency ({total_latency_ms}ms) exceeds target SLA "
                    f"({target.max_latency_ms_p95}ms)."
                ),
                evidence={
                    "total_latency_ms_p95": total_latency_ms,
                    "max_latency_ms_p95": target.max_latency_ms_p95,
                },
                resolutions=[
                    CandidateResolution(
                        action="optimize_topology",
                        description="Parallelize calls or replace high-latency component.",
                        target_components=all_names,
                        estimated_cost=3.0,
                    )
                ],
            )
        )

    if (
        target.max_monthly_cost_usd is not None
        and total_monthly_cost > target.max_monthly_cost_usd
    ):
        violations.append(
            ConstraintViolation(
                code="COST_BUDGET_EXCEEDED",
                dimension="resource_deployment",
                severity=ViolationSeverity.BLOCKING,
                components=all_names,
                summary=(
                    f"Aggregate monthly cost ${total_monthly_cost} exceeds budget "
                    f"${target.max_monthly_cost_usd}."
                ),
                explanation=(
                    f"Estimated monthly cost (${total_monthly_cost}) exceeds target "
                    f"max_monthly_cost_usd (${target.max_monthly_cost_usd})."
                ),
                evidence={
                    "total_monthly_cost_usd": total_monthly_cost,
                    "max_monthly_cost_usd": target.max_monthly_cost_usd,
                },
                resolutions=[
                    CandidateResolution(
                        action="adjust_resource_budget",
                        description=f"Increase monthly budget to ${total_monthly_cost} or swap tier.",
                        target_components=all_names,
                        estimated_cost=2.0,
                    )
                ],
            )
        )

    # Deployment platform constraints
    deploy_target = target.deployment_target.strip().lower()
    for comp in components:
        name = comp["name"]
        if target.require_non_root and comp["requires_root"]:
            violations.append(
                ConstraintViolation(
                    code="ROOT_CONTAINER_DISALLOWED",
                    dimension="resource_deployment",
                    severity=ViolationSeverity.BLOCKING,
                    components=[name],
                    summary=f"{name} requires root privileges, disallowed by non-root policy.",
                    explanation=(
                        f"Component '{name}' requires root execution, violating "
                        "require_non_root=True."
                    ),
                    evidence={"requires_root": True, "require_non_root": True},
                    resolutions=[
                        CandidateResolution(
                            action="replace_component",
                            description=f"Use a rootless container blueprint for '{name}'.",
                            target_components=[name],
                            estimated_cost=3.0,
                        )
                    ],
                )
            )

        if comp["requires_gpu"] and not target.gpu_available:
            violations.append(
                ConstraintViolation(
                    code="GPU_UNAVAILABLE",
                    dimension="resource_deployment",
                    severity=ViolationSeverity.BLOCKING,
                    components=[name],
                    summary=f"{name} requires GPU acceleration, unavailable on target.",
                    explanation=f"Component '{name}' requires GPU, but target has gpu_available=False.",
                    evidence={"requires_gpu": True, "gpu_available": False},
                    resolutions=[
                        CandidateResolution(
                            action="provision_gpu",
                            description="Enable GPU nodes or use a CPU/API-backed alternative.",
                            target_components=[name],
                            estimated_cost=5.0,
                        )
                    ],
                )
            )

        if comp["stateful"] and (
            not target.stateful_allowed or deploy_target in {"serverless", "edge"}
        ):
            violations.append(
                ConstraintViolation(
                    code="STATEFUL_ON_STATELESS_TARGET",
                    dimension="resource_deployment",
                    severity=ViolationSeverity.BLOCKING,
                    components=[name],
                    summary=(
                        f"{name} is stateful and incompatible with '{deploy_target}' deployment."
                    ),
                    explanation=(
                        f"Stateful component '{name}' cannot run on stateless deployment target "
                        f"'{deploy_target}'."
                    ),
                    evidence={
                        "stateful": True,
                        "deployment_target": deploy_target,
                        "stateful_allowed": target.stateful_allowed,
                    },
                    resolutions=[
                        CandidateResolution(
                            action="change_deployment_target",
                            description=(
                                f"Deploy '{name}' on container/kubernetes or externalize state."
                            ),
                            target_components=[name],
                            estimated_cost=3.5,
                        )
                    ],
                )
            )

    return {
        "total_memory_mb": total_memory_mb,
        "total_cpu_cores": total_cpu_cores,
        "total_latency_ms_p95": total_latency_ms,
        "total_monthly_cost_usd": total_monthly_cost,
        "deployment_target": deploy_target,
    }


def _record_adaptable_mismatch(
    *,
    dimension: str,
    adapter_kind: str,
    code: str,
    source: str,
    target: str,
    components: list[str],
    summary: str,
    explanation: str,
    violations: list[ConstraintViolation],
    adapters: list[AdapterPlanItem],
) -> None:
    complexity, cost = _ADAPTER_COST_TABLE.get(adapter_kind, ("medium", 2.5))
    adapter_id = f"{adapter_kind}-adapter:{source}-to-{target}"
    adapters.append(
        AdapterPlanItem(
            adapter_id=adapter_id,
            dimension=dimension,
            source=source,
            target=target,
            components=sorted(components),
            feasible=True,
            complexity=complexity,
            estimated_cost=cost,
            rationale=explanation,
        )
    )
    violations.append(
        ConstraintViolation(
            code=code,
            dimension=dimension,
            severity=ViolationSeverity.ADAPTABLE,
            components=sorted(components),
            summary=summary,
            explanation=explanation,
            evidence={
                "source": source,
                "target": target,
                "adapter_id": adapter_id,
                "adapter_cost": cost,
            },
            resolutions=[
                CandidateResolution(
                    action="add_adapter",
                    description=f"Generate adapter '{adapter_id}' (cost={cost}, {complexity}).",
                    target_components=sorted(components),
                    estimated_cost=cost,
                    automatable=complexity in {"low", "medium"},
                )
            ],
        )
    )


def _evaluate_adapter_feasibility(
    target: TargetConstraints,
    violations: list[ConstraintViolation],
    adapters: list[AdapterPlanItem],
) -> float:
    total_cost = sum(a.estimated_cost for a in adapters)

    if not adapters:
        return 0.0

    if not target.allow_adapters:
        for a in adapters:
            a.feasible = False
        affected = sorted({c for a in adapters for c in a.components})
        violations.append(
            ConstraintViolation(
                code="ADAPTERS_DISALLOWED",
                dimension="adapter_feasibility",
                severity=ViolationSeverity.BLOCKING,
                components=affected,
                summary=f"{len(adapters)} adapter(s) required, but allow_adapters=False.",
                explanation=(
                    "Target policy forbids generated adapters, making adaptable mismatches blocking."
                ),
                evidence={"required_adapters": [a.adapter_id for a in adapters]},
                resolutions=[
                    CandidateResolution(
                        action="enable_adapters",
                        description="Set allow_adapters=True or pick natively compatible capabilities.",
                        target_components=affected,
                        estimated_cost=total_cost,
                    )
                ],
            )
        )
        return total_cost

    if target.max_adapters is not None and len(adapters) > target.max_adapters:
        affected = sorted({c for a in adapters for c in a.components})
        violations.append(
            ConstraintViolation(
                code="ADAPTER_COUNT_EXCEEDED",
                dimension="adapter_feasibility",
                severity=ViolationSeverity.BLOCKING,
                components=affected,
                summary=f"{len(adapters)} adapters required (max_adapters={target.max_adapters}).",
                explanation=(
                    f"Composition requires {len(adapters)} adapters, exceeding budget of "
                    f"{target.max_adapters}."
                ),
                evidence={
                    "adapter_count": len(adapters),
                    "max_adapters": target.max_adapters,
                },
                resolutions=[
                    CandidateResolution(
                        action="replace_component",
                        description=(
                            "Replace highest-adapter-cost component with a native alternative."
                        ),
                        target_components=affected,
                        estimated_cost=3.0,
                    )
                ],
            )
        )

    if target.max_adapter_cost is not None and total_cost > target.max_adapter_cost:
        affected = sorted({c for a in adapters for c in a.components})
        violations.append(
            ConstraintViolation(
                code="ADAPTER_COST_EXCEEDED",
                dimension="adapter_feasibility",
                severity=ViolationSeverity.BLOCKING,
                components=affected,
                summary=(
                    f"Total adapter cost {total_cost:.1f} exceeds budget "
                    f"{target.max_adapter_cost:.1f}."
                ),
                explanation=(
                    f"Combined adapter cost ({total_cost:.1f}) exceeds target max_adapter_cost "
                    f"({target.max_adapter_cost:.1f})."
                ),
                evidence={
                    "total_adapter_cost": round(total_cost, 2),
                    "max_adapter_cost": target.max_adapter_cost,
                },
                resolutions=[
                    CandidateResolution(
                        action="increase_adapter_budget",
                        description=(
                            f"Raise max_adapter_cost to {total_cost:.1f} or swap mismatched stack."
                        ),
                        target_components=affected,
                        estimated_cost=total_cost,
                    )
                ],
            )
        )

    return total_cost


def _collect_resolutions(violations: list[ConstraintViolation]) -> list[CandidateResolution]:
    seen: set[tuple[str, str, tuple[str, ...]]] = set()
    resolutions: list[CandidateResolution] = []
    for viol in violations:
        for res in viol.resolutions:
            key = (res.action, res.description, tuple(sorted(res.target_components)))
            if key not in seen:
                seen.add(key)
                resolutions.append(res)
    resolutions.sort(
        key=lambda r: (r.estimated_cost, r.action, tuple(sorted(r.target_components)), r.description)
    )
    return resolutions
