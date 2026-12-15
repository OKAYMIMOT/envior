"""P10-05 — Portfolio-wide capability transfer engine.

Enables users to reuse proven capabilities across distinct projects with:
1. Immutable source provenance and cross-project lineage preservation
2. SPDX license classification, obligation reporting, and policy enforcement
3. Runtime, language, framework, dependency, and capability conflict checks
4. Configuration diffing, environment variable checks, and schema migration planning
5. Security boundary checks (permissions, data access, trust assumptions, advisories)
6. Independent destination verification with reproducible evidence before marking verified
"""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import UTC, datetime

from packages.common_models.knowledge_graph import ProvenanceRecord, ProvenanceSourceType
from packages.common_models.portfolio_capability_transfer import (
    CapabilityLineageView,
    CapabilityTransferRecord,
    CheckOutcome,
    CompatibilityCheckResult,
    ConfigDiffEntry,
    DestinationVerificationRecord,
    EvaluateTransferRequest,
    ExecuteTransferRequest,
    LicenseCategory,
    LicenseCheckResult,
    LicensePolicyMode,
    MigrationCheckResult,
    ProjectCapabilityRecord,
    ProjectProfile,
    ProvenanceCheckResult,
    RegisterProjectCapabilityRequest,
    RegisterProjectProfileRequest,
    RollbackTransferRequest,
    SecurityCheckResult,
    SecurityRiskLevel,
    TransferAuditEntry,
    TransferEvaluationReport,
    TransferStatus,
    VerifyDestinationTransferRequest,
)

_PERMISSIVE_LICENSES = frozenset(
    {
        "MIT",
        "APACHE-2.0",
        "BSD-2-CLAUSE",
        "BSD-3-CLAUSE",
        "ISC",
        "UNLICENSE",
        "CC0-1.0",
        "0BSD",
        "ZLIB",
    }
)
_WEAK_COPYLEFT_LICENSES = frozenset({"MPL-2.0", "LGPL-2.1", "LGPL-3.0", "EPL-2.0", "CDDL-1.0"})
_STRONG_COPYLEFT_LICENSES = frozenset({"GPL-2.0", "GPL-3.0", "AGPL-3.0"})
_SEMVER_RE = re.compile(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?")


class PortfolioTransferError(Exception):
    """Base error for P10-05 portfolio capability transfer operations."""


class TransferNotFoundError(PortfolioTransferError):
    """Raised when a project, capability, or transfer record is not found."""


class TransferValidationError(PortfolioTransferError):
    """Raised when a transfer request or verification violates policy invariants."""


class TransferConflictError(PortfolioTransferError):
    """Raised when a transfer operation conflicts with existing state."""


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _parse_version_tuple(raw: str) -> tuple[int, int, int] | None:
    match = _SEMVER_RE.search(raw)
    if not match:
        return None
    major = int(match.group(1))
    minor = int(match.group(2) or 0)
    patch = int(match.group(3) or 0)
    return (major, minor, patch)


def _version_satisfies(installed_version: str, required_spec: str) -> bool:
    """Evaluate common version specifiers (==, >=, <=, >, <, ~=, ^, *) conservatively."""
    spec = required_spec.strip()
    if not spec or spec == "*":
        return True
    installed = _parse_version_tuple(installed_version)
    if installed is None:
        return True

    for clause in (part.strip() for part in spec.split(",") if part.strip()):
        target = _parse_version_tuple(clause)
        if target is None:
            continue
        if clause.startswith("=="):
            if installed != target:
                return False
        elif clause.startswith(">="):
            if installed < target:
                return False
        elif clause.startswith("<="):
            if installed > target:
                return False
        elif clause.startswith(">"):
            if installed <= target:
                return False
        elif clause.startswith("<"):
            if installed >= target:
                return False
        elif clause.startswith("^"):
            if installed[0] != target[0] or installed < target:
                return False
        elif clause.startswith("~="):
            if installed[0] != target[0] or installed[1] != target[1] or installed < target:
                return False
        elif installed != target:
            return False
    return True


def _runtime_family(runtime: str) -> str:
    cleaned = runtime.strip().lower()
    match = re.match(r"^([a-z]+)", cleaned)
    return match.group(1) if match else cleaned


def _classify_license(license_id: str) -> LicenseCategory:
    normalized = license_id.strip().upper()
    if normalized in _PERMISSIVE_LICENSES:
        return LicenseCategory.PERMISSIVE
    if normalized in _WEAK_COPYLEFT_LICENSES:
        return LicenseCategory.WEAK_COPYLEFT
    if normalized in _STRONG_COPYLEFT_LICENSES:
        return LicenseCategory.STRONG_COPYLEFT
    return LicenseCategory.RESTRICTED_OR_UNKNOWN


class PortfolioCapabilityTransferEngine:
    """In-memory portfolio registry and governance engine for P10-05 capability transfer."""

    def __init__(self) -> None:
        self._projects: dict[str, ProjectProfile] = {}
        self._capabilities: dict[tuple[str, str], ProjectCapabilityRecord] = {}
        self._transfers: dict[str, CapabilityTransferRecord] = {}

    # ------------------------------------------------------------------
    # Project & Capability Registration
    # ------------------------------------------------------------------

    def register_project(self, request: RegisterProjectProfileRequest) -> ProjectProfile:
        """Register or update a project profile in the portfolio."""
        profile = ProjectProfile(**request.model_dump())
        self._projects[profile.project_id] = profile
        return profile

    def get_project(self, project_id: str) -> ProjectProfile:
        """Return a registered project profile or raise TransferNotFoundError."""
        project = self._projects.get(project_id)
        if project is None:
            raise TransferNotFoundError(f"Project '{project_id}' not found.")
        return project

    def list_projects(self) -> list[ProjectProfile]:
        """List all registered projects sorted by project_id."""
        return [self._projects[k] for k in sorted(self._projects)]

    def register_capability(
        self,
        project_id: str,
        request: RegisterProjectCapabilityRequest,
    ) -> ProjectCapabilityRecord:
        """Register a capability on a project so it can be transferred across the portfolio."""
        project = self.get_project(project_id)
        record = ProjectCapabilityRecord(
            project_id=project_id,
            contract=request.contract,
            schema_migrations=list(request.schema_migrations),
            security_advisories=list(request.security_advisories),
            lineage_projects=[project_id],
            destination_verified=request.contract.verification.tests_passed,
            verification_evidence_refs=list(request.contract.verification.evidence_refs),
        )
        self._capabilities[(project_id, request.contract.name)] = record
        if request.contract.name not in project.installed_capabilities:
            project.installed_capabilities.append(request.contract.name)
        return record

    def get_project_capability(
        self, project_id: str, capability_name: str
    ) -> ProjectCapabilityRecord:
        """Retrieve a specific capability registered under a project."""
        self.get_project(project_id)
        record = self._capabilities.get((project_id, capability_name))
        if record is None:
            raise TransferNotFoundError(
                f"Capability '{capability_name}' not found in project '{project_id}'."
            )
        return record

    def list_project_capabilities(self, project_id: str) -> list[ProjectCapabilityRecord]:
        """List all capabilities registered under a project."""
        self.get_project(project_id)
        return [
            rec
            for (pid, _), rec in sorted(self._capabilities.items())
            if pid == project_id
        ]

    # ------------------------------------------------------------------
    # Pre-Transfer Evaluation (5 Governance Gates)
    # ------------------------------------------------------------------

    def evaluate_transfer(self, request: EvaluateTransferRequest) -> TransferEvaluationReport:
        """Evaluate transferring a capability between two distinct projects."""
        source = self.get_project(request.source_project_id)
        destination = self.get_project(request.destination_project_id)
        capability = self.get_project_capability(request.source_project_id, request.capability_name)

        provenance_res = self._check_provenance(source, destination, capability)
        license_res = self._check_license(destination, capability)
        compatibility_res = self._check_compatibility(destination, capability)
        migration_res = self._check_migration(destination, capability, request)
        security_res = self._check_security(destination, capability)

        checks = [provenance_res, license_res, compatibility_res, migration_res, security_res]
        blocking_reasons: list[str] = []
        warnings: list[str] = []

        for check in checks:
            if check.outcome == CheckOutcome.FAILED:
                blocking_reasons.extend(check.issues)
            elif check.outcome == CheckOutcome.WARNING:
                warnings.extend(check.issues)

        if blocking_reasons:
            overall = CheckOutcome.FAILED
            transferable = False
        elif warnings:
            overall = CheckOutcome.WARNING
            transferable = True
        else:
            overall = CheckOutcome.PASSED
            transferable = True

        return TransferEvaluationReport(
            source_project_id=source.project_id,
            destination_project_id=destination.project_id,
            capability_name=capability.contract.name,
            capability_version=capability.contract.version,
            overall_outcome=overall,
            transferable=transferable,
            provenance=provenance_res,
            license=license_res,
            compatibility=compatibility_res,
            migration=migration_res,
            security=security_res,
            blocking_reasons=blocking_reasons,
            warnings=warnings,
        )

    def _check_provenance(
        self,
        source: ProjectProfile,
        destination: ProjectProfile,
        capability: ProjectCapabilityRecord,
    ) -> ProvenanceCheckResult:
        prov = capability.contract.provenance
        issues: list[str] = []
        outcome = CheckOutcome.PASSED

        if source.project_id == destination.project_id:
            issues.append(
                f"Source and destination projects must be distinct (got '{source.project_id}')."
            )
            outcome = CheckOutcome.FAILED

        if not prov.source_repo.strip():
            issues.append("Capability provenance is missing source_repo.")
            outcome = CheckOutcome.FAILED

        if not prov.source_commit.strip():
            issues.append("Capability provenance is missing immutable source_commit SHA.")
            outcome = CheckOutcome.FAILED

        if not prov.source_files and outcome != CheckOutcome.FAILED:
            issues.append("Capability provenance has no explicit source_files references.")
            outcome = CheckOutcome.WARNING

        lineage = list(capability.lineage_projects) or [source.project_id]
        if destination.project_id not in lineage:
            lineage.append(destination.project_id)

        fingerprint_payload = "|".join(
            [
                prov.source_repo.strip(),
                prov.source_commit.strip(),
                capability.contract.name,
                capability.contract.version,
                source.project_id,
                destination.project_id,
            ]
        )
        fingerprint = hashlib.sha256(fingerprint_payload.encode("utf-8")).hexdigest()

        return ProvenanceCheckResult(
            outcome=outcome,
            source_repo=prov.source_repo,
            source_commit=prov.source_commit,
            source_file_count=len(prov.source_files),
            lineage_chain=lineage,
            fingerprint_sha256=fingerprint,
            issues=issues,
        )

    def _check_license(
        self,
        destination: ProjectProfile,
        capability: ProjectCapabilityRecord,
    ) -> LicenseCheckResult:
        prov = capability.contract.provenance
        detected = prov.license.strip() or "unknown"
        category = _classify_license(detected)
        policy = destination.license_policy

        obligations: list[str] = []
        issues: list[str] = []
        outcome = CheckOutcome.PASSED

        attribution = prov.attribution.strip() or (
            f"{capability.contract.name} ({detected}) from "
            f"{prov.source_repo or 'unknown-repo'}@{prov.source_commit or 'unknown-commit'}"
        )

        if category == LicenseCategory.PERMISSIVE:
            obligations.append(f"Preserve {detected} license text and copyright attribution.")
        elif category == LicenseCategory.WEAK_COPYLEFT:
            obligations.extend(
                [
                    f"Preserve {detected} license notice and disclose modifications to covered files.",
                    "Keep covered capability boundaries isolated from proprietary modules.",
                ]
            )
            if policy == LicensePolicyMode.PERMISSIVE_ONLY:
                outcome = CheckOutcome.FAILED
                issues.append(
                    f"License '{detected}' (weak_copyleft) violates destination policy 'permissive_only'."
                )
            else:
                outcome = CheckOutcome.WARNING
                issues.append(
                    f"License '{detected}' introduces weak-copyleft disclosure obligations."
                )
        elif category == LicenseCategory.STRONG_COPYLEFT:
            obligations.extend(
                [
                    f"Comply with {detected} source-disclosure requirements for derivative works.",
                    "Review legal compatibility with destination distribution model.",
                ]
            )
            if policy in {
                LicensePolicyMode.PERMISSIVE_ONLY,
                LicensePolicyMode.ALLOW_WEAK_COPYLEFT,
            }:
                outcome = CheckOutcome.FAILED
                issues.append(
                    f"License '{detected}' (strong_copyleft) violates destination policy '{policy.value}'."
                )
            else:
                outcome = CheckOutcome.WARNING
                issues.append(
                    f"License '{detected}' requires strong-copyleft compliance review."
                )
        else:
            outcome = CheckOutcome.FAILED
            obligations.append("Manual legal clearance required before transfer.")
            issues.append(
                f"License '{detected}' is unknown or restricted and blocked from automated transfer."
            )

        return LicenseCheckResult(
            outcome=outcome,
            detected_license=detected,
            category=category,
            policy_mode=policy,
            obligations=obligations,
            attribution_notice=attribution,
            issues=issues,
        )

    def _check_compatibility(
        self,
        destination: ProjectProfile,
        capability: ProjectCapabilityRecord,
    ) -> CompatibilityCheckResult:
        rc = capability.contract.runtime_constraints
        issues: list[str] = []
        outcome = CheckOutcome.PASSED

        runtime_match = True
        if rc.runtime.strip():
            cap_family = _runtime_family(rc.runtime)
            dest_family = _runtime_family(destination.runtime)
            if cap_family != dest_family:
                runtime_match = False
                outcome = CheckOutcome.FAILED
                issues.append(
                    f"Runtime mismatch: capability requires '{rc.runtime}', "
                    f"destination runs '{destination.runtime}'."
                )

        dest_langs = {lang.lower() for lang in destination.languages}
        cap_langs = [lang.lower() for lang in rc.languages]
        language_matches = [lang for lang in cap_langs if lang in dest_langs]
        if cap_langs and not language_matches:
            outcome = CheckOutcome.FAILED
            issues.append(
                f"Language mismatch: capability supports {rc.languages}, "
                f"destination uses {destination.languages}."
            )

        dest_frameworks = {fw.lower() for fw in destination.frameworks}
        cap_frameworks = [fw.lower() for fw in rc.frameworks]
        framework_matches = [fw for fw in cap_frameworks if fw in dest_frameworks]
        if cap_frameworks and dest_frameworks and not framework_matches:
            if outcome != CheckOutcome.FAILED:
                outcome = CheckOutcome.WARNING
            issues.append(
                f"Framework difference: capability targets {rc.frameworks}, "
                f"destination uses {destination.frameworks}."
            )

        dependency_conflicts: list[str] = []
        for dep in capability.contract.dependencies:
            if dep.name in destination.dependencies:
                installed_ver = destination.dependencies[dep.name]
                if not _version_satisfies(installed_ver, dep.version_spec):
                    msg = (
                        f"Dependency conflict for '{dep.name}': capability requires "
                        f"'{dep.version_spec}', destination has '{installed_ver}'."
                    )
                    dependency_conflicts.append(msg)
                    issues.append(msg)
                    outcome = CheckOutcome.FAILED

        installed_set = set(destination.installed_capabilities)
        capability_conflicts = [
            conflict for conflict in capability.contract.conflicts if conflict in installed_set
        ]
        if capability_conflicts:
            outcome = CheckOutcome.FAILED
            issues.append(
                f"Conflicts with destination installed capabilities: {', '.join(capability_conflicts)}."
            )

        required_adapters = list(capability.contract.adaptation.required_adapters)
        if required_adapters:
            if outcome == CheckOutcome.PASSED:
                outcome = CheckOutcome.WARNING
            issues.append(
                f"Transfer requires adapter wiring: {', '.join(required_adapters)}."
            )

        return CompatibilityCheckResult(
            outcome=outcome,
            runtime_match=runtime_match,
            language_matches=language_matches,
            framework_matches=framework_matches,
            dependency_conflicts=dependency_conflicts,
            capability_conflicts=capability_conflicts,
            required_adapters=required_adapters,
            issues=issues,
        )

    def _check_migration(
        self,
        destination: ProjectProfile,
        capability: ProjectCapabilityRecord,
        request: EvaluateTransferRequest,
    ) -> MigrationCheckResult:
        issues: list[str] = []
        outcome = CheckOutcome.PASSED

        available_env = set(destination.env_vars) | set(request.provided_env_vars)
        missing_env_vars = [
            var for var in capability.contract.setup.env_vars if var not in available_env
        ]
        if missing_env_vars:
            outcome = CheckOutcome.WARNING
            issues.append(
                f"Destination is missing required environment variables: {', '.join(missing_env_vars)}."
            )

        config_diffs: list[ConfigDiffEntry] = []
        for key, default_val in sorted(capability.contract.setup.configuration.items()):
            dest_val = destination.configuration.get(key)
            if key in request.config_overrides:
                config_diffs.append(
                    ConfigDiffEntry(
                        key=key,
                        capability_default=default_val,
                        destination_value=request.config_overrides[key],
                        action="override_applied",
                    )
                )
            elif dest_val is None:
                config_diffs.append(
                    ConfigDiffEntry(
                        key=key,
                        capability_default=default_val,
                        destination_value=None,
                        action="add_default",
                    )
                )
            elif dest_val != default_val:
                config_diffs.append(
                    ConfigDiffEntry(
                        key=key,
                        capability_default=default_val,
                        destination_value=dest_val,
                        action="differs_from_destination",
                    )
                )
                if outcome == CheckOutcome.PASSED:
                    outcome = CheckOutcome.WARNING
                issues.append(
                    f"Config key '{key}' differs (capability='{default_val}', destination='{dest_val}')."
                )
            else:
                config_diffs.append(
                    ConfigDiffEntry(
                        key=key,
                        capability_default=default_val,
                        destination_value=dest_val,
                        action="matches",
                    )
                )

        required_migrations = list(capability.schema_migrations)
        breaking_migrations = [m.migration_id for m in required_migrations if m.breaking]
        all_reversible = all(
            m.reversible and bool(m.down_step.strip()) for m in required_migrations
        )

        if breaking_migrations and not request.allow_breaking_migrations:
            outcome = CheckOutcome.FAILED
            issues.append(
                "Breaking schema migrations require explicit approval "
                f"(allow_breaking_migrations=True): {', '.join(breaking_migrations)}."
            )
        elif required_migrations and not all_reversible:
            if outcome == CheckOutcome.PASSED:
                outcome = CheckOutcome.WARNING
            issues.append(
                "One or more required schema migrations are not reversible (missing down_step)."
            )

        return MigrationCheckResult(
            outcome=outcome,
            missing_env_vars=missing_env_vars,
            config_diffs=config_diffs,
            required_schema_migrations=required_migrations,
            breaking_migrations=breaking_migrations,
            all_reversible=all_reversible,
            issues=issues,
        )

    def _check_security(
        self,
        destination: ProjectProfile,
        capability: ProjectCapabilityRecord,
    ) -> SecurityCheckResult:
        trust = capability.contract.trust_profile
        issues: list[str] = []
        outcome = CheckOutcome.PASSED
        risk_level = SecurityRiskLevel.LOW

        disallowed_set = set(destination.disallowed_permissions)
        allowed_set = set(destination.allowed_permissions)

        disallowed_perms = [p for p in trust.permissions if p in disallowed_set]
        new_perms = [
            p
            for p in trust.permissions
            if p not in disallowed_set and (bool(allowed_set) and p not in allowed_set)
        ]

        if disallowed_perms:
            outcome = CheckOutcome.FAILED
            risk_level = SecurityRiskLevel.HIGH
            issues.append(
                f"Capability requests disallowed destination permissions: {', '.join(disallowed_perms)}."
            )

        if new_perms:
            if outcome == CheckOutcome.PASSED:
                outcome = CheckOutcome.WARNING
            if risk_level == SecurityRiskLevel.LOW:
                risk_level = SecurityRiskLevel.MEDIUM
            issues.append(
                f"Capability introduces new permissions outside destination allowlist: {', '.join(new_perms)}."
            )

        blocking_advisories: list[str] = []
        for adv in capability.security_advisories:
            if adv.mitigated:
                continue
            if adv.severity in {SecurityRiskLevel.CRITICAL, SecurityRiskLevel.HIGH}:
                blocking_advisories.append(f"{adv.advisory_id} ({adv.severity.value}): {adv.summary}")
                outcome = CheckOutcome.FAILED
                risk_level = (
                    SecurityRiskLevel.CRITICAL
                    if adv.severity == SecurityRiskLevel.CRITICAL
                    else max(
                        risk_level,
                        SecurityRiskLevel.HIGH,
                        key=lambda lvl: list(SecurityRiskLevel).index(lvl),
                    )
                )
                issues.append(
                    f"Unmitigated {adv.severity.value} security advisory {adv.advisory_id}: {adv.summary}"
                )
            else:
                if outcome == CheckOutcome.PASSED:
                    outcome = CheckOutcome.WARNING
                if risk_level == SecurityRiskLevel.LOW:
                    risk_level = SecurityRiskLevel.MEDIUM
                issues.append(
                    f"Unmitigated {adv.severity.value} security advisory {adv.advisory_id}: {adv.summary}"
                )

        return SecurityCheckResult(
            outcome=outcome,
            new_permissions=new_perms,
            disallowed_permissions=disallowed_perms,
            data_access_scopes=list(trust.data_access),
            trust_assumptions=list(trust.trust_assumptions),
            blocking_advisories=blocking_advisories,
            risk_level=risk_level,
            issues=issues,
        )

    # ------------------------------------------------------------------
    # Transfer Execution, Independent Destination Verification & Rollback
    # ------------------------------------------------------------------

    def execute_transfer(self, request: ExecuteTransferRequest) -> CapabilityTransferRecord:
        """Execute a capability transfer from source project to destination project."""
        evaluation = self.evaluate_transfer(request)
        source_cap = self.get_project_capability(
            request.source_project_id, request.capability_name
        )
        destination = self.get_project(request.destination_project_id)

        transfer_id = f"xfer-{uuid.uuid4().hex[:12]}"
        now = _utcnow()

        first_file = (
            source_cap.contract.provenance.source_files[0].file_path
            if source_cap.contract.provenance.source_files
            else ""
        )
        provenance_record = ProvenanceRecord(
            source_type=ProvenanceSourceType.REPO_ANALYSIS,
            repository_id=request.source_project_id,
            source_uri=source_cap.contract.provenance.source_repo,
            commit_sha=source_cap.contract.provenance.source_commit,
            file_path=first_file,
            evidence_hash=evaluation.provenance.fingerprint_sha256,
            recorded_by=request.actor,
            recorded_at=now,
        )

        can_proceed = evaluation.transferable and (
            request.accept_warnings or evaluation.overall_outcome == CheckOutcome.PASSED
        )

        if not can_proceed:
            record = CapabilityTransferRecord(
                transfer_id=transfer_id,
                source_project_id=request.source_project_id,
                destination_project_id=request.destination_project_id,
                capability_name=source_cap.contract.name,
                capability_version=source_cap.contract.version,
                status=TransferStatus.BLOCKED,
                provenance_record=provenance_record,
                evaluation=evaluation,
                audit_trail=[
                    TransferAuditEntry(
                        timestamp=now,
                        actor=request.actor,
                        action="transfer.blocked",
                        detail="; ".join(evaluation.blocking_reasons or evaluation.warnings),
                    )
                ],
                created_at=now,
                updated_at=now,
            )
            self._transfers[transfer_id] = record
            return record

        # Apply configuration overrides & defaults to destination project
        applied_config: dict[str, str] = {}
        for diff in evaluation.migration.config_diffs:
            if diff.action == "override_applied" and diff.destination_value is not None:
                destination.configuration[diff.key] = diff.destination_value
                applied_config[diff.key] = diff.destination_value
            elif diff.action == "add_default":
                destination.configuration[diff.key] = diff.capability_default
                applied_config[diff.key] = diff.capability_default

        applied_env_vars: list[str] = []
        for env_var in request.provided_env_vars:
            if env_var not in destination.env_vars:
                destination.env_vars.append(env_var)
                applied_env_vars.append(env_var)

        applied_migration_ids: list[str] = []
        if request.apply_migrations:
            for mig in evaluation.migration.required_schema_migrations:
                applied_migration_ids.append(mig.migration_id)
                if mig.target_table not in destination.schema_tables:
                    destination.schema_tables.append(mig.target_table)

        # Register transferred capability on destination as UNVERIFIED until independent verification
        transferred_contract = source_cap.contract.model_copy(deep=True)
        dest_cap = ProjectCapabilityRecord(
            project_id=destination.project_id,
            contract=transferred_contract,
            schema_migrations=list(source_cap.schema_migrations),
            security_advisories=list(source_cap.security_advisories),
            origin_transfer_id=transfer_id,
            lineage_projects=list(evaluation.provenance.lineage_chain),
            destination_verified=False,
            verification_evidence_refs=[],
            registered_at=now,
        )
        self._capabilities[(destination.project_id, transferred_contract.name)] = dest_cap
        if transferred_contract.name not in destination.installed_capabilities:
            destination.installed_capabilities.append(transferred_contract.name)

        record = CapabilityTransferRecord(
            transfer_id=transfer_id,
            source_project_id=request.source_project_id,
            destination_project_id=request.destination_project_id,
            capability_name=source_cap.contract.name,
            capability_version=source_cap.contract.version,
            status=TransferStatus.TRANSFERRED,
            provenance_record=provenance_record,
            evaluation=evaluation,
            applied_config_overrides=applied_config,
            applied_env_vars=applied_env_vars,
            applied_migration_ids=applied_migration_ids,
            audit_trail=[
                TransferAuditEntry(
                    timestamp=now,
                    actor=request.actor,
                    action="transfer.executed",
                    detail=(
                        f"Transferred '{source_cap.contract.name}' from "
                        f"'{request.source_project_id}' to '{request.destination_project_id}'. "
                        "Awaiting independent destination verification."
                    ),
                )
            ],
            created_at=now,
            updated_at=now,
        )
        self._transfers[transfer_id] = record
        return record

    def verify_destination_transfer(
        self,
        transfer_id: str,
        request: VerifyDestinationTransferRequest,
    ) -> CapabilityTransferRecord:
        """Record independent destination verification evidence for a transferred capability."""
        record = self.get_transfer(transfer_id)
        if record.status not in {TransferStatus.TRANSFERRED, TransferStatus.VERIFICATION_FAILED}:
            raise TransferConflictError(
                f"Transfer '{transfer_id}' in state '{record.status.value}' cannot be verified."
            )

        if not request.independent_from_source:
            raise TransferValidationError(
                "Destination verification must be independent from the source project "
                "(independent_from_source=True)."
            )

        if request.verifier_id == record.source_project_id:
            raise TransferValidationError(
                "verifier_id must identify an independent destination verifier, not the source project."
            )

        if request.tests_passed and not request.evidence_refs:
            raise TransferValidationError(
                "Passing destination verification requires non-empty evidence_refs."
            )

        now = _utcnow()
        verdict = CheckOutcome.PASSED if request.tests_passed else CheckOutcome.FAILED
        verification = DestinationVerificationRecord(
            verification_id=f"ver-{uuid.uuid4().hex[:12]}",
            transfer_id=transfer_id,
            destination_project_id=record.destination_project_id,
            verifier_id=request.verifier_id,
            independent_from_source=request.independent_from_source,
            tests_passed=request.tests_passed,
            test_command=request.test_command,
            test_summary=request.test_summary,
            checks_run=list(request.checks_run),
            evidence_refs=list(request.evidence_refs),
            verdict=verdict,
            verified_at=now,
        )

        record.destination_verification = verification
        record.updated_at = now

        dest_cap = self._capabilities.get(
            (record.destination_project_id, record.capability_name)
        )
        if request.tests_passed:
            record.status = TransferStatus.VERIFIED
            if dest_cap is not None:
                dest_cap.destination_verified = True
                dest_cap.verification_evidence_refs = list(request.evidence_refs)
            action = "transfer.verified"
            detail = (
                f"Independently verified in '{record.destination_project_id}' "
                f"by '{request.verifier_id}' ({len(request.evidence_refs)} evidence refs)."
            )
        else:
            record.status = TransferStatus.VERIFICATION_FAILED
            if dest_cap is not None:
                dest_cap.destination_verified = False
            action = "transfer.verification_failed"
            detail = (
                f"Destination verification failed in '{record.destination_project_id}': "
                f"{request.test_summary or request.test_command}"
            )

        record.audit_trail.append(
            TransferAuditEntry(
                timestamp=now,
                actor=request.verifier_id,
                action=action,
                detail=detail,
            )
        )
        return record

    def rollback_transfer(
        self,
        transfer_id: str,
        request: RollbackTransferRequest,
    ) -> CapabilityTransferRecord:
        """Roll back a transferred capability from the destination project."""
        record = self.get_transfer(transfer_id)
        if record.status in {TransferStatus.BLOCKED, TransferStatus.ROLLED_BACK}:
            raise TransferConflictError(
                f"Transfer '{transfer_id}' in state '{record.status.value}' cannot be rolled back."
            )

        destination = self.get_project(record.destination_project_id)
        self._capabilities.pop((record.destination_project_id, record.capability_name), None)
        if record.capability_name in destination.installed_capabilities:
            destination.installed_capabilities.remove(record.capability_name)

        now = _utcnow()
        record.status = TransferStatus.ROLLED_BACK
        record.updated_at = now
        record.audit_trail.append(
            TransferAuditEntry(
                timestamp=now,
                actor=request.actor,
                action="transfer.rolled_back",
                detail=request.reason,
            )
        )
        return record

    # ------------------------------------------------------------------
    # Queries & Portfolio Lineage
    # ------------------------------------------------------------------

    def get_transfer(self, transfer_id: str) -> CapabilityTransferRecord:
        """Retrieve a capability transfer record by ID."""
        record = self._transfers.get(transfer_id)
        if record is None:
            raise TransferNotFoundError(f"Transfer '{transfer_id}' not found.")
        return record

    def list_transfers(
        self,
        *,
        project_id: str | None = None,
        status: TransferStatus | None = None,
    ) -> list[CapabilityTransferRecord]:
        """List capability transfers with optional project or status filtering."""
        records = list(self._transfers.values())
        if project_id is not None:
            records = [
                r
                for r in records
                if r.source_project_id == project_id or r.destination_project_id == project_id
            ]
        if status is not None:
            records = [r for r in records if r.status == status]
        return sorted(records, key=lambda r: r.created_at)

    def get_capability_lineage(self, capability_name: str) -> CapabilityLineageView:
        """Return portfolio-wide lineage for a capability across all projects."""
        origin_projects: list[str] = []
        adopted_projects: list[str] = []
        verified_projects: list[str] = []

        for (project_id, cap_name), rec in sorted(self._capabilities.items()):
            if cap_name != capability_name:
                continue
            if rec.origin_transfer_id is None:
                origin_projects.append(project_id)
            else:
                adopted_projects.append(project_id)
                if rec.destination_verified:
                    verified_projects.append(project_id)

        transfers = [
            {
                "transfer_id": t.transfer_id,
                "source_project_id": t.source_project_id,
                "destination_project_id": t.destination_project_id,
                "status": t.status.value,
                "fingerprint_sha256": t.evaluation.provenance.fingerprint_sha256,
            }
            for t in self.list_transfers()
            if t.capability_name == capability_name
        ]

        return CapabilityLineageView(
            capability_name=capability_name,
            origin_projects=origin_projects,
            adopted_projects=adopted_projects,
            verified_projects=verified_projects,
            transfers=transfers,
        )
