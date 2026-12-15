"""UI-16 — Capability Explorer Engine & Stitch-ready HTML Renderer.

Implements Section 8.2 Capability Explorer, Section 4.1 Capability Context
Inspector, and Section 8.5 Shared Provenance while reusing ENVIOR's existing
Capability Contract (P2-01), Scorecard & Hard Policy Gates (Phase 4),
Deterministic Compatibility Engine (Phase 5), and Intelligence Environment
Maturity Definitions (UI-14).
"""

from __future__ import annotations

import html
import uuid
from typing import Any

from packages.common_models.capability_contract import (
    DependencySpec,
    InterfaceContract,
    OperationalBurden,
    PerformanceProfile,
    SetupProfile,
    SourceSymbolRef,
    TrustProfile,
    migrate_legacy_capability_record,
)
from packages.common_models.capability_explorer import (
    AttachBlueprintCapabilityRequest,
    AttachBlueprintCapabilityResponse,
    CapabilityComparisonMatrixRow,
    CapabilityComparisonResponse,
    CapabilityCompatibilityReport,
    CapabilityExplorerCard,
    CapabilityExplorerDetail,
    CapabilityExplorerListResponse,
    CapabilityMaturityEvidence,
    CapabilityScorecardView,
    CapabilitySecurityStatus,
    CapabilityTestEvidence,
    CompatibilityOutcome,
    PriorProjectUsageRecord,
)
from packages.common_models.intelligence_environment import (
    BlueprintCapabilityAttachment,
    IntelligenceExperienceMode,
    MaturityDefinition,
    MaturityLevel,
    ProvenanceEntityKind,
    ProvenanceRecord,
)
from packages.foundry_ui.intelligence_environment import (
    L3_VERIFIED_CAPABILITIES,
    MATURITY_DEFINITIONS,
)
from workers.intelligence.capability_catalog import RESTRICTED_LICENSES, compute_scorecard
from workers.intelligence.compatibility import evaluate_compatibility

_MATURITY_DEF_MAP: dict[MaturityLevel, MaturityDefinition] = {
    definition.level: definition for definition in MATURITY_DEFINITIONS
}


class CapabilityExplorerNotFoundError(LookupError):
    """Raised when a requested capability cannot be found."""


class CapabilityExplorerPolicyError(ValueError):
    """Raised when a capability violates quarantine, license, or maturity policy gates."""


def _parse_maturity(raw: str) -> MaturityLevel:
    cleaned = (raw or "L0").strip().upper()
    try:
        return MaturityLevel(cleaned)
    except ValueError:
        return MaturityLevel.L0


def _evaluate_maturity_evidence(
    *,
    maturity: MaturityLevel,
    source_repo: str,
    source_commit: str,
    license_name: str,
    source_files: list[SourceSymbolRef],
    completeness_status: str,
    dependencies: list[DependencySpec],
    tests_passed: bool,
    evidence_refs: list[str],
    critical_findings: int,
    prior_usage: list[PriorProjectUsageRecord],
    compatibility_outcome: CompatibilityOutcome,
) -> CapabilityMaturityEvidence:
    """Evaluate documented L0-L5 evidence requirements (score alone is never sufficient)."""
    definition = _MATURITY_DEF_MAP[maturity]
    evidence_checks: dict[str, bool] = {
        "source_repository": bool(source_repo.strip()),
        "source_commit": bool(source_commit.strip()),
        "pinned_commit": len(source_commit.strip()) >= 7,
        "license": bool(license_name.strip()) and license_name.strip().lower() != "unknown",
        "source_files": len(source_files) > 0,
        "formal_contract": completeness_status == "complete",
        "dependency_manifest": len(dependencies) > 0 or completeness_status == "complete",
        "static_checks": len(evidence_refs) > 0 or completeness_status == "complete",
        "isolated_test_pass": tests_passed,
        "security_scan_evidence": critical_findings == 0 and (tests_passed or len(evidence_refs) > 0),
        "prior_project_e2e_pass": any(
            u.verification_status.upper() == "PASS" for u in prior_usage
        ),
        "compatibility_record": compatibility_outcome
        not in {CompatibilityOutcome.NOT_EVALUATED, CompatibilityOutcome.INSUFFICIENT_EVIDENCE},
        "multi_project_usage": len({u.project_id for u in prior_usage}) >= 2,
        "operational_telemetry": any("telemetry" in ref.lower() for ref in evidence_refs),
        "regression_suite_pass": tests_passed
        and any("regression" in ref.lower() for ref in evidence_refs),
    }

    satisfied: list[str] = []
    missing: list[str] = []
    for req in definition.required_evidence:
        if evidence_checks.get(req, False):
            satisfied.append(req)
        else:
            missing.append(req)

    return CapabilityMaturityEvidence(
        level=maturity,
        label=definition.label,
        summary=definition.summary,
        score_alone_sufficient=False,
        required_evidence=list(definition.required_evidence),
        satisfied_evidence=satisfied,
        missing_evidence=missing,
        evidence_verified=len(missing) == 0,
    )


def build_capability_detail(
    raw_capability: dict[str, Any],
    *,
    target_stack: dict[str, str] | None = None,
    prior_usage: list[PriorProjectUsageRecord] | None = None,
) -> CapabilityExplorerDetail:
    """Convert a serialized CapabilityRecord dict into a canonical CapabilityExplorerDetail."""
    cap_id = str(raw_capability.get("id") or raw_capability.get("capability_id") or "")
    name = str(raw_capability.get("name") or cap_id or "unnamed-capability")
    version = str(raw_capability.get("version") or "1.0.0")
    level = str(raw_capability.get("level") or "component")
    summary = str(raw_capability.get("summary") or "")
    source = raw_capability.get("source") if isinstance(raw_capability.get("source"), dict) else {}
    source_repo = str(raw_capability.get("source_repo") or source.get("repository") or "")
    source_commit = str(raw_capability.get("source_commit") or source.get("commit") or "")
    license_name = str(raw_capability.get("license") or source.get("license") or "unknown")
    maturity = _parse_maturity(str(raw_capability.get("maturity") or "L0"))
    quarantined = bool(raw_capability.get("quarantined", False))
    quarantine_reason = str(raw_capability.get("quarantine_reason") or "")
    critical_findings = int(raw_capability.get("critical_findings", 0))
    created_at = raw_capability.get("created_at")

    raw_contract = raw_capability.get("contract")
    if not isinstance(raw_contract, dict) or "provenance" not in raw_contract:
        migrated = migrate_legacy_capability_record(
            {
                "name": name,
                "version": version,
                "level": level,
                "summary": summary,
                "source_repo": source_repo,
                "source_commit": source_commit,
                "license": license_name,
                "maturity": maturity.value,
                "tests_passed": bool(raw_capability.get("tests_passed", False)),
                "contract": raw_contract if isinstance(raw_contract, dict) else {},
            }
        )
        contract_dict = migrated.model_dump(mode="json")
    else:
        contract_dict = dict(raw_contract)

    verification = (
        contract_dict.get("verification")
        if isinstance(contract_dict.get("verification"), dict)
        else {}
    )
    tests_passed = bool(
        raw_capability.get("tests_passed", verification.get("tests_passed", False))
    )
    evidence_refs = list(
        dict.fromkeys(
            [
                *(contract_dict.get("evidence_refs") or []),
                *(verification.get("evidence_refs") or []),
            ]
        )
    )
    test_refs = [str(x) for x in (verification.get("test_refs") or [])]
    benchmarks = [str(x) for x in (verification.get("benchmarks") or [])]
    confidence = float(verification.get("confidence") or 0.0)
    validation_date = verification.get("validation_date")

    runtime_cfg = (
        contract_dict.get("runtime_constraints")
        if isinstance(contract_dict.get("runtime_constraints"), dict)
        else {}
    )
    languages = [str(x) for x in (runtime_cfg.get("languages") or [])]
    frameworks = [str(x) for x in (runtime_cfg.get("frameworks") or [])]
    supported_stacks = list(
        dict.fromkeys(
            [
                *(runtime_cfg.get("supported_stacks") or []),
                *(contract_dict.get("supported_stacks") or []),
            ]
        )
    )
    runtime_name = str(runtime_cfg.get("runtime") or "")
    version_constraints = {
        str(k): str(v) for k, v in (runtime_cfg.get("version_constraints") or {}).items()
    }

    prov_dict = (
        contract_dict.get("provenance")
        if isinstance(contract_dict.get("provenance"), dict)
        else {}
    )
    source_files: list[SourceSymbolRef] = []
    for item in prov_dict.get("source_files") or []:
        if isinstance(item, SourceSymbolRef):
            source_files.append(item)
        elif isinstance(item, dict) and item.get("file_path"):
            source_files.append(SourceSymbolRef.model_validate(item))
        elif isinstance(item, str) and item.strip():
            source_files.append(SourceSymbolRef(file_path=item.strip()))

    if not source_repo:
        source_repo = str(prov_dict.get("source_repo") or "")
    if not source_commit:
        source_commit = str(prov_dict.get("source_commit") or "")
    if license_name == "unknown" and prov_dict.get("license"):
        license_name = str(prov_dict.get("license"))
    attribution = str(prov_dict.get("attribution") or "")

    interfaces_raw = contract_dict.get("interface_contract") or contract_dict.get("interfaces")
    interfaces = (
        InterfaceContract.model_validate(interfaces_raw)
        if isinstance(interfaces_raw, dict)
        else InterfaceContract()
    )

    dependencies: list[DependencySpec] = []
    for dep in contract_dict.get("dependencies") or []:
        if isinstance(dep, DependencySpec):
            dependencies.append(dep)
        elif isinstance(dep, dict) and dep.get("name"):
            dependencies.append(DependencySpec.model_validate(dep))
        elif isinstance(dep, str) and dep.strip():
            dependencies.append(DependencySpec(name=dep.strip()))

    setup_raw = contract_dict.get("setup")
    usage_instructions = (
        SetupProfile.model_validate(setup_raw)
        if isinstance(setup_raw, dict)
        else SetupProfile()
    )

    adaptation_raw = (
        contract_dict.get("adaptation")
        if isinstance(contract_dict.get("adaptation"), dict)
        else {}
    )
    adaptation_points = [str(x) for x in (adaptation_raw.get("adaptation_points") or [])]
    required_adapters = [str(x) for x in (adaptation_raw.get("required_adapters") or [])]

    trust_raw = contract_dict.get("trust_profile")
    trust_profile = (
        TrustProfile.model_validate(trust_raw)
        if isinstance(trust_raw, dict)
        else TrustProfile()
    )

    perf_raw = contract_dict.get("performance")
    performance_profile = (
        PerformanceProfile.model_validate(perf_raw)
        if isinstance(perf_raw, dict)
        else PerformanceProfile()
    )

    ops_raw = (
        contract_dict.get("operations")
        if isinstance(contract_dict.get("operations"), dict)
        else contract_dict.get("operational")
        if isinstance(contract_dict.get("operational"), dict)
        else {}
    )
    try:
        operational_burden = OperationalBurden(
            str(ops_raw.get("operational_burden") or OperationalBurden.MEDIUM.value)
        )
    except ValueError:
        operational_burden = OperationalBurden.MEDIUM
    failure_modes = [str(x) for x in (ops_raw.get("failure_modes") or [])]

    completeness_status = str(
        raw_capability.get("completeness_status")
        or contract_dict.get("completeness_status")
        or "incomplete"
    )
    missing_contract_fields = [
        str(x)
        for x in (
            raw_capability.get("missing_fields")
            or contract_dict.get("missing_fields")
            or []
        )
    ]

    scorecard_raw = raw_capability.get("scorecard")
    if not isinstance(scorecard_raw, dict):
        scorecard_raw = compute_scorecard(
            license_name=license_name,
            maturity=maturity.value,
            tests_passed=tests_passed,
            critical_findings=critical_findings,
            quarantined=quarantined,
            evidence_count=len(evidence_refs),
        )
    scorecard = CapabilityScorecardView(
        overall_score=float(scorecard_raw.get("overall_score", 0.0)),
        dimensions={
            str(k): float(v)
            for k, v in (scorecard_raw.get("dimensions") or {}).items()
        },
        hard_gate_blockers=[str(x) for x in (scorecard_raw.get("hard_gate_blockers") or [])],
        reuse_allowed=bool(scorecard_raw.get("reuse_allowed", False)),
    )

    cleaned_target_stack = {
        k: v.strip() for k, v in (target_stack or {}).items() if v and v.strip()
    }
    if cleaned_target_stack:
        compat_payload = {
            "quarantined": quarantined,
            "license": license_name,
            "critical_findings": critical_findings,
            "languages": languages or supported_stacks,
            "contract": {"supported_stacks": supported_stacks},
            "maturity": maturity.value,
            "database": str(raw_capability.get("database") or ""),
            "auth": str(raw_capability.get("auth") or ""),
        }
        compat_eval = evaluate_compatibility(
            target_stack=cleaned_target_stack,
            capability=compat_payload,
        )
        compat_outcome = CompatibilityOutcome(str(compat_eval.get("outcome", "not_evaluated")))
        missing_adapters = list(
            dict.fromkeys(
                [*(compat_eval.get("adapters_required") or []), *required_adapters]
            )
        )
        compatibility = CapabilityCompatibilityReport(
            outcome=compat_outcome,
            target_stack=cleaned_target_stack,
            reasons=[str(x) for x in (compat_eval.get("reasons") or [])],
            missing_adapters=missing_adapters,
            declared_required_adapters=required_adapters,
        )
    else:
        compatibility = CapabilityCompatibilityReport(
            outcome=CompatibilityOutcome.NOT_EVALUATED,
            target_stack={},
            reasons=["Provide a target_stack (e.g. language, database, auth) to run compatibility evaluation."],
            missing_adapters=list(required_adapters),
            declared_required_adapters=required_adapters,
        )

    usage_records = list(prior_usage or [])
    maturity_evidence = _evaluate_maturity_evidence(
        maturity=maturity,
        source_repo=source_repo,
        source_commit=source_commit,
        license_name=license_name,
        source_files=source_files,
        completeness_status=completeness_status,
        dependencies=dependencies,
        tests_passed=tests_passed,
        evidence_refs=evidence_refs,
        critical_findings=critical_findings,
        prior_usage=usage_records,
        compatibility_outcome=compatibility.outcome,
    )

    limitations: list[str] = list(failure_modes)
    if quarantined and quarantine_reason:
        limitations.append(f"Quarantined: {quarantine_reason}")
    for blocker in scorecard.hard_gate_blockers:
        if blocker not in limitations:
            limitations.append(blocker)
    if missing_contract_fields:
        limitations.append(
            f"Incomplete contract fields: {', '.join(missing_contract_fields)}"
        )
    if not maturity_evidence.evidence_verified:
        limitations.append(
            f"Missing {maturity.value} evidence: {', '.join(maturity_evidence.missing_evidence)}"
        )

    if quarantined:
        security_status = CapabilitySecurityStatus.QUARANTINED
    elif critical_findings > 0:
        security_status = CapabilitySecurityStatus.FINDINGS_OPEN
    else:
        security_status = CapabilitySecurityStatus.CLEAN

    interface_highlights = [
        *interfaces.api_contracts[:3],
        *interfaces.event_contracts[:2],
        *interfaces.schema_contracts[:2],
        *interfaces.inputs[:2],
        *interfaces.outputs[:2],
    ][:6]

    card = CapabilityExplorerCard(
        capability_id=cap_id,
        name=name,
        version=version,
        level=level,
        summary=summary,
        maturity=maturity,
        maturity_label=maturity_evidence.label,
        maturity_evidence_verified=maturity_evidence.evidence_verified,
        completeness_status=completeness_status,
        source_repository=source_repo,
        source_commit=source_commit,
        source_file_count=len(source_files),
        license=license_name,
        languages=languages,
        frameworks=frameworks,
        dependencies=[d.name for d in dependencies],
        interface_highlights=interface_highlights,
        tests_passed=tests_passed,
        evidence_count=len(evidence_refs) + len(test_refs),
        critical_findings=critical_findings,
        quarantined=quarantined,
        quarantine_reason=quarantine_reason,
        security_status=security_status,
        scorecard=scorecard,
        compatibility=compatibility,
        prior_project_count=len({u.project_id for u in usage_records}),
        limitations_count=len(limitations),
        created_at=str(created_at) if created_at else None,
    )

    provenance = ProvenanceRecord(
        provenance_id=f"prov-cap-{cap_id or name}",
        entity_id=cap_id or name,
        entity_kind=ProvenanceEntityKind.CAPABILITY,
        original_source=source_repo or "unspecified-repository",
        exact_version_or_commit=source_commit or "unpinned",
        license_and_constraints=license_name,
        extraction_or_analysis_version=str(
            contract_dict.get("schema_version") or "2.0.0"
        ),
        evidence_and_tests=list(dict.fromkeys([*evidence_refs, *test_refs])),
        compatibility_assessment=compatibility.outcome.value,
        modifications_or_adapters=list(compatibility.missing_adapters),
        projects_using=sorted({u.project_id for u in usage_records}),
        outcomes_and_failures=[
            f"{u.project_id}:{u.outcome} ({u.verification_status})" for u in usage_records
        ],
        source_files=[sf.file_path for sf in source_files],
        linked_entity_ids=[source_repo] if source_repo else [],
        actor_or_agent="capability-explorer",
    )

    return CapabilityExplorerDetail(
        card=card,
        maturity_evidence=maturity_evidence,
        source_files=source_files,
        attribution=attribution,
        interfaces=interfaces,
        runtime=runtime_name,
        supported_stacks=supported_stacks,
        version_constraints=version_constraints,
        dependencies=dependencies,
        tests=CapabilityTestEvidence(
            tests_passed=tests_passed,
            test_refs=test_refs,
            benchmarks=benchmarks,
            evidence_refs=evidence_refs,
            confidence=confidence,
            validation_date=str(validation_date) if validation_date else None,
        ),
        usage_instructions=usage_instructions,
        adaptation_points=adaptation_points,
        required_adapters=required_adapters,
        trust_profile=trust_profile,
        performance_profile=performance_profile,
        operational_burden=operational_burden,
        limitations=limitations,
        missing_contract_fields=missing_contract_fields,
        prior_project_usage=usage_records,
        provenance=provenance,
    )


def _matches_query(detail: CapabilityExplorerDetail, query: str) -> bool:
    """Search across user goal, behavior, interface, language, framework, architecture, and dependency."""
    needle = query.strip().lower()
    if not needle:
        return True
    tokens = [tok for tok in needle.split() if tok]
    haystack_parts = [
        detail.card.capability_id,
        detail.card.name,
        detail.card.summary,
        detail.card.level,
        detail.card.source_repository,
        detail.card.license,
        detail.runtime,
        *detail.card.languages,
        *detail.card.frameworks,
        *detail.supported_stacks,
        *(d.name for d in detail.dependencies),
        *detail.interfaces.inputs,
        *detail.interfaces.outputs,
        *detail.interfaces.api_contracts,
        *detail.interfaces.event_contracts,
        *detail.interfaces.schema_contracts,
        *detail.adaptation_points,
        *detail.required_adapters,
    ]
    haystack = " ".join(part.lower() for part in haystack_parts if part)
    return all(tok in haystack for tok in tokens)


def filter_capabilities(
    details: list[CapabilityExplorerDetail],
    *,
    query: str = "",
    maturity: MaturityLevel | None = None,
    license_filter: str | None = None,
    language: str | None = None,
    framework: str | None = None,
    level: str | None = None,
    min_quality_score: float | None = None,
    has_evidence: bool | None = None,
    security_clean: bool | None = None,
    include_quarantined: bool = False,
    compatibility_outcome: CompatibilityOutcome | None = None,
    mode: IntelligenceExperienceMode = IntelligenceExperienceMode.BUILDER,
    active_project_id: str | None = None,
) -> CapabilityExplorerListResponse:
    """Search and filter Capability Explorer records with truthful aggregate counts."""
    filtered: list[CapabilityExplorerCard] = []
    for detail in details:
        card = detail.card
        if not include_quarantined and card.quarantined:
            continue
        if not _matches_query(detail, query):
            continue
        if maturity is not None and card.maturity != maturity:
            continue
        if license_filter and card.license.lower() != license_filter.strip().lower():
            continue
        if language and language.strip().lower() not in {
            lang.lower() for lang in [*card.languages, *detail.supported_stacks]
        }:
            continue
        if framework and framework.strip().lower() not in {
            fw.lower() for fw in card.frameworks
        }:
            continue
        if level and card.level.lower() != level.strip().lower():
            continue
        if min_quality_score is not None and card.scorecard.overall_score < min_quality_score:
            continue
        if has_evidence is True and card.evidence_count == 0 and not card.tests_passed:
            continue
        if has_evidence is False and (card.evidence_count > 0 or card.tests_passed):
            continue
        if security_clean is True and card.security_status != CapabilitySecurityStatus.CLEAN:
            continue
        if (
            compatibility_outcome is not None
            and card.compatibility.outcome != compatibility_outcome
        ):
            continue
        filtered.append(card)

    all_cards = [d.card for d in details]
    return CapabilityExplorerListResponse(
        query=query,
        experience_mode=mode,
        active_project_id=active_project_id,
        total_count=len(all_cards),
        filtered_count=len(filtered),
        l3_plus_count=sum(
            1
            for c in all_cards
            if c.maturity in {MaturityLevel.L3, MaturityLevel.L4, MaturityLevel.L5}
        ),
        quarantined_count=sum(1 for c in all_cards if c.quarantined),
        reuse_allowed_count=sum(1 for c in all_cards if c.scorecard.reuse_allowed),
        available_maturities=sorted({c.maturity.value for c in all_cards}),
        available_licenses=sorted({c.license for c in all_cards if c.license}),
        available_languages=sorted(
            {lang for c in all_cards for lang in c.languages if lang}
        ),
        available_frameworks=sorted(
            {fw for c in all_cards for fw in c.frameworks if fw}
        ),
        available_levels=sorted({c.level for c in all_cards if c.level}),
        maturity_definitions=list(MATURITY_DEFINITIONS),
        capabilities=filtered,
        reused_l3_capabilities=L3_VERIFIED_CAPABILITIES,
    )


def compare_capabilities(
    details: list[CapabilityExplorerDetail],
    *,
    target_stack: dict[str, str] | None = None,
) -> CapabilityComparisonResponse:
    """Compare two or more capabilities side-by-side across key engineering dimensions."""
    if len(details) < 2:
        raise CapabilityExplorerPolicyError(
            "Comparison requires at least 2 capabilities."
        )

    lang_sets = [{lang.lower() for lang in d.card.languages} for d in details]
    fw_sets = [{fw.lower() for fw in d.card.frameworks} for d in details]
    dep_sets = [{dep.name.lower() for dep in d.dependencies} for d in details]

    shared_languages = sorted(set.intersection(*lang_sets)) if lang_sets else []
    shared_frameworks = sorted(set.intersection(*fw_sets)) if fw_sets else []
    shared_dependencies = sorted(set.intersection(*dep_sets)) if dep_sets else []

    def _row(dimension: str, extractor: Any) -> CapabilityComparisonMatrixRow:
        values = {d.card.capability_id: str(extractor(d)) for d in details}
        differs = len(set(values.values())) > 1
        return CapabilityComparisonMatrixRow(
            dimension=dimension, values=values, differs=differs
        )

    matrix = [
        _row("Maturity & Evidence", lambda d: f"{d.card.maturity.value} ({'verified' if d.maturity_evidence.evidence_verified else 'incomplete'})"),
        _row("License", lambda d: d.card.license),
        _row("Security Status", lambda d: f"{d.card.security_status.value} ({d.card.critical_findings} critical)"),
        _row("Compatibility", lambda d: d.card.compatibility.outcome.value),
        _row("Missing Adapters", lambda d: ", ".join(d.card.compatibility.missing_adapters) or "None"),
        _row("Languages", lambda d: ", ".join(d.card.languages) or "Unspecified"),
        _row("Frameworks", lambda d: ", ".join(d.card.frameworks) or "Unspecified"),
        _row("Dependencies", lambda d: str(len(d.dependencies))),
        _row("Source Commit", lambda d: d.card.source_commit or "unpinned"),
        _row("Prior Project Usage", lambda d: str(d.card.prior_project_count)),
        _row("Scorecard", lambda d: f"{d.card.scorecard.overall_score} ({'reuse allowed' if d.card.scorecard.reuse_allowed else 'blocked'})"),
    ]

    policy_warnings: list[str] = []
    for d in details:
        if d.card.quarantined:
            policy_warnings.append(
                f"{d.card.name} is quarantined ({d.card.quarantine_reason or 'policy hold'})."
            )
        if d.card.license.strip().lower() in RESTRICTED_LICENSES:
            policy_warnings.append(
                f"{d.card.name} has restricted/unreviewed license '{d.card.license}'."
            )
        if not d.maturity_evidence.evidence_verified:
            policy_warnings.append(
                f"{d.card.name} ({d.card.maturity.value}) is missing evidence: "
                f"{', '.join(d.maturity_evidence.missing_evidence)}."
            )

    return CapabilityComparisonResponse(
        capability_ids=[d.card.capability_id for d in details],
        target_stack=dict(target_stack or {}),
        capabilities=details,
        shared_languages=shared_languages,
        shared_frameworks=shared_frameworks,
        shared_dependencies=shared_dependencies,
        matrix=matrix,
        policy_warnings=policy_warnings,
    )


class CapabilityExplorerStore:
    """Tracks Blueprint capability attachments and prior project usage records."""

    def __init__(self) -> None:
        self._attachments: list[BlueprintCapabilityAttachment] = []
        self._usage_by_capability: dict[str, list[PriorProjectUsageRecord]] = {}

    def record_prior_usage(
        self, capability_id: str, record: PriorProjectUsageRecord
    ) -> PriorProjectUsageRecord:
        self._usage_by_capability.setdefault(capability_id, []).append(record)
        return record

    def get_prior_usage(self, capability_id: str) -> list[PriorProjectUsageRecord]:
        return list(self._usage_by_capability.get(capability_id, []))

    def list_project_attachments(
        self, project_id: str
    ) -> list[BlueprintCapabilityAttachment]:
        return [a for a in self._attachments if a.project_id == project_id]

    def attach_to_blueprint(
        self,
        detail: CapabilityExplorerDetail,
        request: AttachBlueprintCapabilityRequest,
    ) -> AttachBlueprintCapabilityResponse:
        """Attach a capability to a project Blueprint with explicit provenance & policy gates."""
        card = detail.card
        if card.quarantined:
            raise CapabilityExplorerPolicyError(
                f"Cannot attach quarantined capability '{card.name}': "
                f"{card.quarantine_reason or 'policy hold'}."
            )
        if card.license.strip().lower() in RESTRICTED_LICENSES:
            raise CapabilityExplorerPolicyError(
                f"Cannot attach capability '{card.name}' with restricted license '{card.license}'."
            )
        if card.critical_findings > 0:
            raise CapabilityExplorerPolicyError(
                f"Cannot attach capability '{card.name}' with {card.critical_findings} unresolved critical finding(s)."
            )

        attachment_id = f"bp-att-{uuid.uuid4().hex[:10]}"
        provenance_id = f"prov-bp-{attachment_id}"
        attachment = BlueprintCapabilityAttachment(
            attachment_id=attachment_id,
            project_id=request.project_id,
            architecture_node_id=request.architecture_node_id,
            capability_id=card.capability_id,
            provenance_id=provenance_id,
            source_repository_id=card.source_repository or "unspecified-repository",
            source_commit=card.source_commit or "unpinned",
            license=card.license,
            maturity=card.maturity,
            adapter_notes=request.adapter_notes,
            actor=request.actor,
        )
        self._attachments.append(attachment)

        usage = PriorProjectUsageRecord(
            project_id=request.project_id,
            architecture_node_id=request.architecture_node_id,
            outcome="attached_to_blueprint",
            verification_status="PASS" if card.tests_passed else "NOT_RUN",
            notes=request.adapter_notes or f"Attached via UI-16 by {request.actor}",
        )
        self.record_prior_usage(card.capability_id, usage)

        provenance = ProvenanceRecord(
            provenance_id=provenance_id,
            entity_id=request.architecture_node_id,
            entity_kind=ProvenanceEntityKind.ARCHITECTURE_NODE,
            original_source=card.source_repository or "unspecified-repository",
            exact_version_or_commit=card.source_commit or "unpinned",
            license_and_constraints=card.license,
            extraction_or_analysis_version=detail.provenance.extraction_or_analysis_version,
            evidence_and_tests=list(detail.provenance.evidence_and_tests),
            compatibility_assessment=card.compatibility.outcome.value,
            modifications_or_adapters=list(
                dict.fromkeys(
                    [
                        *card.compatibility.missing_adapters,
                        *([request.adapter_notes] if request.adapter_notes.strip() else []),
                    ]
                )
            ),
            projects_using=[request.project_id],
            source_files=[sf.file_path for sf in detail.source_files],
            linked_entity_ids=[card.capability_id, card.source_repository],
            actor_or_agent=request.actor,
        )

        warnings: list[str] = []
        if card.maturity not in {MaturityLevel.L3, MaturityLevel.L4, MaturityLevel.L5}:
            warnings.append(
                f"Capability maturity is {card.maturity.value}; independent L3 verification is recommended before production."
            )
        if card.compatibility.missing_adapters:
            warnings.append(
                f"Missing adapters detected: {', '.join(card.compatibility.missing_adapters)}."
            )

        return AttachBlueprintCapabilityResponse(
            attachment=attachment,
            provenance=provenance,
            compatibility=card.compatibility,
            warnings=warnings,
        )


def render_capability_explorer_html(response: CapabilityExplorerListResponse) -> str:
    """Render the dark-first UI-16 Capability Explorer view for Google Stitch Canvas."""
    esc = html.escape
    cards_html: list[str] = []
    for cap in response.capabilities:
        maturity_cls = (
            "badge-emerald"
            if cap.maturity in {MaturityLevel.L3, MaturityLevel.L4, MaturityLevel.L5}
            else "badge-amber"
        )
        sec_cls = (
            "badge-rose"
            if cap.security_status != CapabilitySecurityStatus.CLEAN
            else "badge-emerald"
        )
        langs = ", ".join(esc(lang) for lang in cap.languages) or "Unspecified"
        deps = ", ".join(esc(dep) for dep in cap.dependencies[:4]) or "None declared"
        cards_html.append(
            f"""
            <article class="cap-card" data-capability-id="{esc(cap.capability_id)}">
              <div class="cap-head">
                <div>
                  <h3 class="cap-title">{esc(cap.name)}</h3>
                  <span class="mono-meta">{esc(cap.level)} · v{esc(cap.version)}</span>
                </div>
                <span class="pill {maturity_cls}">{esc(cap.maturity.value)}</span>
              </div>
              <p class="cap-summary">{esc(cap.summary or 'No summary recorded.')}</p>
              <div class="meta-grid">
                <div><span class="label">Source Commit</span><span class="mono-val">{esc(cap.source_commit or 'unpinned')}</span></div>
                <div><span class="label">License</span><span>{esc(cap.license)}</span></div>
                <div><span class="label">Languages</span><span>{langs}</span></div>
                <div><span class="label">Dependencies</span><span>{deps}</span></div>
              </div>
              <div class="cap-foot">
                <span class="pill {sec_cls}">{esc(cap.security_status.value)}</span>
                <span class="mono-meta">Evidence: {cap.evidence_count} · Prior Projects: {cap.prior_project_count} · Score: {cap.scorecard.overall_score}</span>
              </div>
            </article>
            """
        )

    if not cards_html:
        cards_html.append(
            '<div class="empty-state">No capabilities matched the current search and filter criteria.</div>'
        )

    maturity_rows = "".join(
        f"""
        <tr>
          <td><span class="pill {'badge-emerald' if d.level in {MaturityLevel.L3, MaturityLevel.L4, MaturityLevel.L5} else 'badge-amber'}">{esc(d.level.value)}</span></td>
          <td>{esc(d.label)}</td>
          <td>{esc(d.summary)}</td>
          <td class="mono-val">{esc(', '.join(d.required_evidence))}</td>
        </tr>
        """
        for d in response.maturity_definitions
    )

    project_badge = (
        f'<span class="pill badge-sky">Project: {esc(response.active_project_id)}</span>'
        if response.active_project_id
        else '<span class="pill badge-neutral">Global Intelligence Catalog</span>'
    )

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>ENVIOR — Capability Explorer (UI-16)</title>
  <style>
    :root {{
      --bg-canvas: #0b0c0e;
      --bg-surface: #14161a;
      --bg-elevated: #22262e;
      --border-subtle: #262a32;
      --border-strong: #363c48;
      --text-primary: #f1f3f5;
      --text-secondary: #a1a8b3;
      --text-muted: #6b7280;
      --accent: #315c4b;
      --accent-hover: #3d725d;
      --emerald: #10b981;
      --amber: #d97706;
      --rose: #f43f5e;
      --sky: #06b6d4;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      background: var(--bg-canvas);
      color: var(--text-primary);
      font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      min-height: 100vh;
    }}
    header {{
      min-height: 58px;
      background: var(--bg-surface);
      border-bottom: 1px solid var(--border-subtle);
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 10px 24px;
      gap: 12px;
      flex-wrap: wrap;
    }}
    main {{
      max-width: 1280px;
      margin: 0 auto;
      padding: 24px;
      display: flex;
      flex-direction: column;
      gap: 18px;
    }}
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
      gap: 12px;
    }}
    .kpi-card, .panel, .cap-card {{
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: 12px;
      padding: 18px;
    }}
    .kpi-label, .label {{
      display: block;
      font-size: 11px;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--text-secondary);
      margin-bottom: 4px;
    }}
    .kpi-val {{ font-size: 24px; font-weight: 700; }}
    .cap-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(310px, 1fr));
      gap: 16px;
    }}
    .cap-card {{ display: flex; flex-direction: column; gap: 12px; }}
    .cap-head, .cap-foot {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
    }}
    .cap-title {{ font-size: 15px; font-weight: 600; }}
    .cap-summary {{ font-size: 13px; color: var(--text-secondary); line-height: 1.5; }}
    .meta-grid {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 8px;
      background: var(--bg-elevated);
      border-radius: 8px;
      padding: 10px 12px;
      font-size: 12px;
    }}
    .mono-meta, .mono-val {{
      font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 12px;
      color: var(--text-secondary);
    }}
    .pill {{
      display: inline-flex;
      align-items: center;
      padding: 3px 10px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 700;
    }}
    .badge-emerald {{ background: rgba(16, 185, 129, 0.16); color: var(--emerald); }}
    .badge-amber {{ background: rgba(217, 119, 6, 0.16); color: var(--amber); }}
    .badge-rose {{ background: rgba(244, 63, 94, 0.16); color: var(--rose); }}
    .badge-sky {{ background: rgba(6, 182, 212, 0.16); color: var(--sky); }}
    .badge-neutral {{ background: var(--bg-elevated); color: var(--text-secondary); }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 12px; font-size: 12.5px; }}
    th, td {{ text-align: left; padding: 10px 12px; border-bottom: 1px solid var(--border-subtle); }}
    th {{ color: var(--text-secondary); font-size: 11px; text-transform: uppercase; }}
    .empty-state {{
      background: var(--bg-surface);
      border: 1px dashed var(--border-strong);
      border-radius: 12px;
      padding: 28px;
      text-align: center;
      color: var(--text-secondary);
    }}
    :focus-visible {{ outline: 3px solid var(--sky); outline-offset: 2px; }}
  </style>
</head>
<body>
  <header>
    <div>
      <strong>ENVIOR · Capability Explorer (UI-16)</strong>
      <span class="mono-meta"> · Mode: {esc(response.experience_mode.value)}</span>
    </div>
    <div>{project_badge}</div>
  </header>
  <main>
    <section class="kpi-grid" aria-label="Capability Explorer Summary">
      <div class="kpi-card"><span class="kpi-label">Total Capabilities</span><div class="kpi-val">{response.total_count}</div></div>
      <div class="kpi-card"><span class="kpi-label">Matching Filter</span><div class="kpi-val">{response.filtered_count}</div></div>
      <div class="kpi-card"><span class="kpi-label">L3+ Verified</span><div class="kpi-val">{response.l3_plus_count}</div></div>
      <div class="kpi-card"><span class="kpi-label">Reuse Allowed</span><div class="kpi-val">{response.reuse_allowed_count}</div></div>
      <div class="kpi-card"><span class="kpi-label">Quarantined</span><div class="kpi-val">{response.quarantined_count}</div></div>
    </section>

    <section class="cap-grid" aria-label="Capabilities">
      {''.join(cards_html)}
    </section>

    <section class="panel" aria-label="Documented Maturity Definitions">
      <h2>L0–L5 Maturity Definitions &amp; Evidence Gates</h2>
      <p class="cap-summary">Maturity is never implied by a numeric score alone; every level requires verifiable evidence.</p>
      <table>
        <thead>
          <tr><th>Level</th><th>Label</th><th>Definition</th><th>Required Evidence</th></tr>
        </thead>
        <tbody>{maturity_rows}</tbody>
      </table>
    </section>
  </main>
</body>
</html>"""
