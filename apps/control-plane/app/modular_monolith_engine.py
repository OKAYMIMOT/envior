"""PR 1.12 — Modular Monolith First Engine.

Enforces the Harborlight / ENVIOR architectural standard:
- Keep the application deployable as a coherent modular monolith.
- Do not split into microservices merely for appearance.
- Establish explicit internal module boundaries and stable service interfaces.
- Ensure shared security and tenant logic has one authoritative implementation.
"""

from __future__ import annotations

import ast
import re
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class InternalModuleSpec:
    """Canonical definition of an internal module within the modular monolith."""

    module_id: str
    name: str
    pillar: str
    description: str
    public_interfaces: list[str]
    allowed_dependencies: list[str]
    owned_paths: list[str]
    authoritative_for: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class BoundaryViolation:
    """Represents a detected architectural boundary or duplication violation."""

    violation_id: str
    kind: str  # "cross_module_private_import" | "circular_dependency" | "duplicated_security_logic" | "duplicated_tenant_logic" | "unjustified_service_sprawl"
    severity: str  # "critical" | "high" | "medium" | "low"
    source_module: str
    target_module: str | None
    file_path: str
    line_number: int | None
    detail: str
    recommendation: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SplitEvaluationResult:
    """Result of evaluating a proposed microservice extraction against Modular Monolith First."""

    service_name: str
    decision: str  # "keep_monolith" | "justified_extraction"
    score: int  # 0-100 justification score (>= 70 required for extraction)
    reasons_for_monolith: list[str]
    reasons_for_extraction: list[str]
    required_prerequisites: list[str]
    recommendation: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ModularMonolithAuditReport:
    """Complete audit report for Modular Monolith First compliance."""

    audit_id: str
    timestamp: str
    target_path: str
    status: str  # "compliant" | "warning" | "violation"
    compliance_score: int  # 0-100
    deployment_unit_count: int
    registered_modules: list[dict[str, Any]]
    authoritative_security_module: str
    authoritative_tenant_module: str
    violations: list[dict[str, Any]]
    dependency_edges: list[dict[str, str]]
    summary: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# Canonical internal modules for the coherent modular monolith
DEFAULT_MODULES: list[InternalModuleSpec] = [
    InternalModuleSpec(
        module_id="platform_core",
        name="Platform Core",
        pillar="Platform Core",
        description=(
            "Single authoritative implementation for identity, authentication, "
            "authorization, tenant isolation, configuration, and audit."
        ),
        public_interfaces=[
            "app.auth.require_permission",
            "app.auth.get_current_principal",
            "app.tenant.enforce_tenant_scope",
        ],
        allowed_dependencies=[],
        owned_paths=["apps/control-plane/app/auth.py", "apps/control-plane/app/tenant"],
        authoritative_for=["authentication", "authorization", "tenant_isolation", "audit"],
    ),
    InternalModuleSpec(
        module_id="resource_engine",
        name="Resource Engine",
        pillar="Resource Engine",
        description="Donations, inventory lots, individual assets, storage, availability, and reservations.",
        public_interfaces=[
            "app.resource_network_routes.router",
            "app.movingon_donation_routes.router",
        ],
        allowed_dependencies=["platform_core"],
        owned_paths=[
            "apps/control-plane/app/resource_network",
            "apps/control-plane/app/movingon_donation",
        ],
    ),
    InternalModuleSpec(
        module_id="operations_engine",
        name="Operations Engine",
        pillar="Operations Engine",
        description="Intake, review, fulfillment, scheduling, collection, delivery, and referrals.",
        public_interfaces=[
            "app.jobs_routes.router",
            "app.factory_routes.router",
        ],
        allowed_dependencies=["platform_core", "resource_engine"],
        owned_paths=["apps/control-plane/app/jobs", "apps/control-plane/app/factory"],
    ),
    InternalModuleSpec(
        module_id="intelligence_engine",
        name="Intelligence Engine",
        pillar="Intelligence Engine",
        description="Classification, matching, forecasting, reporting, and staff assistance with human oversight.",
        public_interfaces=[
            "app.intelligence_routes.router",
            "app.intelligence_ux_routes.router",
        ],
        allowed_dependencies=["platform_core", "resource_engine", "operations_engine"],
        owned_paths=["apps/control-plane/app/intelligence", "workers/intelligence"],
    ),
    InternalModuleSpec(
        module_id="integration_engine",
        name="Integration Engine",
        pillar="Integration Engine",
        description="Signed external partner webhooks, outbox/inbox, and adapter synthesis.",
        public_interfaces=[
            "app.adapter_synthesis_routes.router",
            "app.plugin_contracts_routes.router",
        ],
        allowed_dependencies=["platform_core", "resource_engine", "operations_engine"],
        owned_paths=[
            "apps/control-plane/app/adapter_synthesis",
            "apps/control-plane/app/plugin_contracts",
        ],
    ),
]


# Patterns indicating duplicated security or tenant logic outside Platform Core
_SECURITY_DUP_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "inline_jwt_decode",
        re.compile(r"\bjwt\.decode\s*\(", re.IGNORECASE),
    ),
    (
        "custom_password_hash",
        re.compile(r"\b(hashlib\.sha256|bcrypt\.hashpw|pbkdf2_hmac)\s*\(", re.IGNORECASE),
    ),
    (
        "duplicate_permission_check",
        re.compile(r"def\s+require_permission\s*\("),
    ),
]

_TENANT_DUP_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "duplicate_tenant_filter_helper",
        re.compile(r"def\s+enforce_tenant_scope\s*\("),
    ),
    (
        "bypass_rls_hint",
        re.compile(r"SET\s+row_security\s*=\s*off", re.IGNORECASE),
    ),
]


class ModularMonolithEngine:
    """Audits and enforces Modular Monolith First architecture rules."""

    def __init__(self, modules: list[InternalModuleSpec] | None = None) -> None:
        self._modules: list[InternalModuleSpec] = list(modules or DEFAULT_MODULES)
        self._audit_history: list[ModularMonolithAuditReport] = []

    @property
    def modules(self) -> list[InternalModuleSpec]:
        return list(self._modules)

    def get_overview(self) -> dict[str, Any]:
        latest = self._audit_history[-1].to_dict() if self._audit_history else None
        return {
            "principle": "Modular monolith first",
            "policy_summary": (
                "Keep the application deployable as a coherent modular monolith with explicit "
                "internal module boundaries, stable service interfaces, and a single authoritative "
                "implementation for shared security and tenant logic."
            ),
            "authoritative_security_module": "platform_core",
            "authoritative_tenant_module": "platform_core",
            "registered_module_count": len(self._modules),
            "modules": [m.to_dict() for m in self._modules],
            "latest_audit": latest,
            "audit_count": len(self._audit_history),
        }

    def _classify_file_module(self, rel_path: str) -> str:
        norm = rel_path.replace("\\", "/")
        for mod in self._modules:
            for owned in mod.owned_paths:
                if norm.startswith(owned) or owned in norm:
                    return mod.module_id
        return "unassigned"

    def audit_directory(self, target_dir: str | Path) -> ModularMonolithAuditReport:
        """Scan Python source files under target_dir for modular monolith violations."""
        root = Path(target_dir).resolve()
        violations: list[BoundaryViolation] = []
        edges: set[tuple[str, str]] = set()
        deployment_units: set[str] = set()

        if root.exists() and root.is_dir():
            py_files = sorted(root.rglob("*.py"))
            # Detect separate FastAPI() apps / deployment units
            for py_file in py_files:
                if any(
                    part in {".venv", "venv", "__pycache__", "node_modules", ".git"}
                    for part in py_file.parts
                ):
                    continue
                try:
                    content = py_file.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue

                rel_path = str(py_file.relative_to(root)).replace("\\", "/")
                src_module = self._classify_file_module(rel_path)

                if re.search(r"\bFastAPI\s*\(", content):
                    deployment_units.add(rel_path)

                # 1. Check duplicated security logic outside platform_core
                if src_module != "platform_core" and "auth" not in py_file.name:
                    for pat_name, pattern in _SECURITY_DUP_PATTERNS:
                        for match in pattern.finditer(content):
                            line_no = content[: match.start()].count("\n") + 1
                            violations.append(
                                BoundaryViolation(
                                    violation_id=f"sec-{len(violations) + 1}",
                                    kind="duplicated_security_logic",
                                    severity="high",
                                    source_module=src_module,
                                    target_module="platform_core",
                                    file_path=rel_path,
                                    line_number=line_no,
                                    detail=f"Detected {pat_name} outside authoritative platform_core security module.",
                                    recommendation="Delegate to platform_core (app.auth) instead of duplicating security logic.",
                                )
                            )

                # 2. Check duplicated tenant logic / RLS bypass outside platform_core
                if src_module != "platform_core":
                    for pat_name, pattern in _TENANT_DUP_PATTERNS:
                        for match in pattern.finditer(content):
                            line_no = content[: match.start()].count("\n") + 1
                            severity = "critical" if pat_name == "bypass_rls_hint" else "high"
                            violations.append(
                                BoundaryViolation(
                                    violation_id=f"ten-{len(violations) + 1}",
                                    kind="duplicated_tenant_logic",
                                    severity=severity,
                                    source_module=src_module,
                                    target_module="platform_core",
                                    file_path=rel_path,
                                    line_number=line_no,
                                    detail=f"Detected {pat_name} outside authoritative platform_core tenant module.",
                                    recommendation="Use the single authoritative tenant isolation helper in platform_core.",
                                )
                            )

                # 3. Parse imports to check module boundary rules
                try:
                    tree = ast.parse(content)
                except SyntaxError:
                    continue

                for node in ast.walk(tree):
                    imported_name: str | None = None
                    if isinstance(node, ast.ImportFrom) and node.module:
                        imported_name = node.module
                    elif isinstance(node, ast.Import) and node.names:
                        imported_name = node.names[0].name

                    if not imported_name:
                        continue

                    # Check private cross-module imports (e.g. ._internal or ._private)
                    if "._" in imported_name and src_module != "unassigned":
                        violations.append(
                            BoundaryViolation(
                                violation_id=f"priv-{len(violations) + 1}",
                                kind="cross_module_private_import",
                                severity="medium",
                                source_module=src_module,
                                target_module=imported_name.split(".")[0],
                                file_path=rel_path,
                                line_number=getattr(node, "lineno", None),
                                detail=f"Private cross-module import '{imported_name}' bypasses stable service interface.",
                                recommendation="Import only through the target module's declared public interface.",
                            )
                        )

                    # Record inter-module dependency edges
                    for target_mod in self._modules:
                        if target_mod.module_id == src_module:
                            continue
                        if target_mod.module_id in imported_name:
                            edges.add((src_module, target_mod.module_id))

        # 4. Check for circular dependencies between registered modules
        circular_pairs: set[tuple[str, str]] = set()
        for src, dst in edges:
            if (dst, src) in edges and (dst, src) not in circular_pairs:
                circular_pairs.add((src, dst))
                violations.append(
                    BoundaryViolation(
                        violation_id=f"cyc-{len(violations) + 1}",
                        kind="circular_dependency",
                        severity="high",
                        source_module=src,
                        target_module=dst,
                        file_path="<module-graph>",
                        line_number=None,
                        detail=f"Circular dependency detected between '{src}' and '{dst}'.",
                        recommendation="Break the cycle by extracting a shared interface or inverting the dependency.",
                    )
                )

        # 5. Check for unjustified service sprawl (many FastAPI apps in one repo)
        if len(deployment_units) > 3:
            violations.append(
                BoundaryViolation(
                    violation_id=f"sprawl-{len(violations) + 1}",
                    kind="unjustified_service_sprawl",
                    severity="medium",
                    source_module="architecture",
                    target_module=None,
                    file_path=", ".join(sorted(deployment_units)[:5]),
                    line_number=None,
                    detail=(
                        f"Detected {len(deployment_units)} separate FastAPI deployment entrypoints. "
                        "Modular monolith first prefers a single coherent deployable application."
                    ),
                    recommendation="Consolidate into internal modules under the primary control-plane entrypoint unless independent scaling/isolation is proven.",
                )
            )

        # Compute compliance score
        penalty = 0
        for v in violations:
            if v.severity == "critical":
                penalty += 30
            elif v.severity == "high":
                penalty += 15
            elif v.severity == "medium":
                penalty += 8
            else:
                penalty += 3
        score = max(0, 100 - penalty)

        if any(v.severity in {"critical", "high"} for v in violations):
            status = "violation"
        elif violations:
            status = "warning"
        else:
            status = "compliant"

        report = ModularMonolithAuditReport(
            audit_id=f"mm-audit-{len(self._audit_history) + 1}",
            timestamp=datetime.now(UTC).isoformat(),
            target_path=str(root),
            status=status,
            compliance_score=score,
            deployment_unit_count=max(1, len(deployment_units)),
            registered_modules=[m.to_dict() for m in self._modules],
            authoritative_security_module="platform_core",
            authoritative_tenant_module="platform_core",
            violations=[v.to_dict() for v in violations],
            dependency_edges=[{"source": s, "target": t} for s, t in sorted(edges)],
            summary=(
                f"Audit {status.upper()} (score {score}/100): "
                f"{len(violations)} violation(s) across {len(self._modules)} registered modules."
            ),
        )
        self._audit_history.append(report)
        return report

    def evaluate_microservice_split(
        self,
        *,
        service_name: str,
        independent_scaling_required: bool = False,
        hard_security_isolation_required: bool = False,
        different_runtime_required: bool = False,
        independent_team_release_cadence: bool = False,
        shared_database_tables: bool = True,
        stable_contract_defined: bool = False,
    ) -> SplitEvaluationResult:
        """Evaluate whether extracting a module into a separate microservice is justified.

        Default bias is strongly 'keep_monolith' per the Modular Monolith First standard.
        """
        score = 0
        reasons_for_monolith: list[str] = []
        reasons_for_extraction: list[str] = []
        prerequisites: list[str] = []

        if independent_scaling_required:
            score += 30
            reasons_for_extraction.append(
                "Proven independent scaling bottleneck requires separate compute pool."
            )
        else:
            reasons_for_monolith.append(
                "No proven independent scaling bottleneck; in-process module calls are simpler and faster."
            )

        if hard_security_isolation_required:
            score += 35
            reasons_for_extraction.append(
                "Hard security/compliance boundary requires isolated process/credentials."
            )
        else:
            reasons_for_monolith.append(
                "Security and tenant isolation can be enforced via authoritative platform_core and PostgreSQL RLS."
            )

        if different_runtime_required:
            score += 20
            reasons_for_extraction.append(
                "Requires a fundamentally different runtime/language ecosystem."
            )
        else:
            reasons_for_monolith.append("Shares the same runtime stack as the modular monolith.")

        if independent_team_release_cadence:
            score += 15
            reasons_for_extraction.append("Dedicated team requires independent deployment cadence.")
        else:
            reasons_for_monolith.append(
                "Single coherent deployment reduces operational overhead and coordination risk."
            )

        if shared_database_tables:
            score = max(0, score - 25)
            reasons_for_monolith.append(
                "Still shares database tables with the monolith; splitting now creates a distributed monolith."
            )
            prerequisites.append(
                "Decouple database tables and establish explicit data ownership before extraction."
            )

        if not stable_contract_defined:
            score = max(0, score - 15)
            prerequisites.append(
                "Define and version a stable service interface contract (API/event schema) first."
            )

        decision = (
            "justified_extraction"
            if score >= 70 and not shared_database_tables and stable_contract_defined
            else "keep_monolith"
        )

        if decision == "keep_monolith":
            recommendation = (
                f"Keep '{service_name}' as an internal module inside the modular monolith. "
                "Enforce explicit module boundaries and stable service interfaces first."
            )
        else:
            recommendation = (
                f"Extraction of '{service_name}' is justified (score {score}/100). "
                "Proceed with versioned authenticated APIs/events and separate data stores."
            )

        return SplitEvaluationResult(
            service_name=service_name,
            decision=decision,
            score=score,
            reasons_for_monolith=reasons_for_monolith,
            reasons_for_extraction=reasons_for_extraction,
            required_prerequisites=prerequisites,
            recommendation=recommendation,
        )


# Singleton instance for the live Control Plane
_ENGINE = ModularMonolithEngine()


def get_modular_monolith_engine() -> ModularMonolithEngine:
    return _ENGINE
