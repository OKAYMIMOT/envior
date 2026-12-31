"""P5-05 Discovery-to-ENVIOR Integration Contract Engine.

Implements both sides of the versioned Discovery <-> ENVIOR integration boundary:
1. Producer side (`DiscoveryEvidencePackager`, `DiscoveryIntegrationClient`):
   - Converts P5-01 `LiveSourceRecord`s and P5-02 `ClaimRecord`s into a structured,
     provenance-hashed `ProjectRequirementEvidencePackage` with shared source/claim IDs.
   - Delivers packages and catalog proposals with bounded retry, idempotency keys,
     trace header propagation, and explicit `live`/`simulated`/`disconnected` mode reporting.
2. Consumer side (`EnviorIntegrationGateway`):
   - Enforces semver contract compatibility, permission scopes, tenant isolation,
     and data-scope sensitivity boundaries.
   - Compiles accepted packages into canonical ENVIOR `ProjectContract` (P1-01) records.
   - Strictly forbids Discovery from writing directly into ENVIOR's verified catalog
     without independent validation (`staging_candidate` quarantine + validator gate).
   - Correlates traces, versioned events, and failure/dead-letter records across both systems.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Callable
from typing import Any

import httpx

from packages.common_models.claim_evidence_graph import ClaimRecord
from packages.common_models.discovery_envior_integration import (
    INTEGRATION_API_VERSION,
    INTEGRATION_CONTRACT_VERSION,
    CatalogProposalStatus,
    CatalogProposalValidationRequest,
    CatalogWriteDecision,
    CatalogWriteProposal,
    CatalogWriteTarget,
    DataScopePolicy,
    DerivedRequirementItem,
    DiscoveryHandoffReceipt,
    DiscoveryHandoffSubmission,
    HandoffDeliveryStatus,
    IntegrationEventEnvelope,
    IntegrationEventType,
    IntegrationFailureRecord,
    IntegrationHealthStatus,
    IntegrationMode,
    IntegrationPermissionScope,
    ProjectRequirementEvidencePackage,
    RetryAttemptRecord,
    SharedClaimRef,
    SharedSourceRef,
    TraceContext,
)
from packages.common_models.live_source_adapters import (
    LiveSourceRecord,
    SourceExecutionMode,
)
from packages.common_models.project_contract import (
    AcceptanceCriterion,
    Contradiction,
    ContradictionSeverity,
    ContradictionStatus,
    DataSensitivity,
    ProblemStatement,
    ProjectContract,
    Requirement,
    RequirementKind,
    RequirementPriority,
    RequirementStatus,
    RequirementTraceLinks,
    validate_project_contract,
)
from packages.discovery_contracts.api_contracts import is_schema_compatible
from packages.envior_integration.adapter import RetryPolicy

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Isolated integration boundary & contract validation container blueprint",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Structured Pydantic versioned handoff & shared source/claim contracts",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "Control-plane integration API routing & strict response schemas",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Bounded retry, backoff, and dead-letter delivery container blueprint",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Multi-system project-context handoff and trace correlation models",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Shared content-hash and canonical source identifier contracts",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Permission scope, data-scope policy, and verified-catalog gate controls",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Idempotency keys, Retry-After handling, and error envelope conventions",
    },
}

_SENSITIVITY_ORDER: dict[DataSensitivity, int] = {
    DataSensitivity.PUBLIC: 0,
    DataSensitivity.INTERNAL: 1,
    DataSensitivity.CONFIDENTIAL: 2,
    DataSensitivity.RESTRICTED: 3,
    DataSensitivity.PII: 4,
}

_SLUG_RE = re.compile(r"[^a-z0-9]+")


class IntegrationContractError(Exception):
    """Base error for P5-05 Discovery-to-ENVIOR integration contract violations."""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "integration_error",
        status_code: int = 400,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.status_code = status_code
        self.retryable = retryable


class SchemaVersionMismatchError(IntegrationContractError):
    """Raised when producer and consumer contract versions are incompatible."""

    def __init__(self, message: str) -> None:
        super().__init__(
            message,
            error_code="schema_version_mismatch",
            status_code=400,
            retryable=False,
        )


class IntegrationPermissionError(IntegrationContractError):
    """Raised when a caller lacks the required integration permission scope or tenant match."""

    def __init__(self, message: str) -> None:
        super().__init__(
            message,
            error_code="permission_denied",
            status_code=403,
            retryable=False,
        )


class DataScopeViolationError(IntegrationContractError):
    """Raised when a payload violates data sensitivity or source-class scope rules."""

    def __init__(self, message: str) -> None:
        super().__init__(
            message,
            error_code="data_scope_violation",
            status_code=403,
            retryable=False,
        )


class DirectCatalogWriteForbiddenError(IntegrationContractError):
    """Raised when Discovery attempts to write directly to ENVIOR's verified catalog."""

    def __init__(self, message: str) -> None:
        super().__init__(
            message,
            error_code="direct_verified_catalog_write_forbidden",
            status_code=403,
            retryable=False,
        )


class IdempotencyConflictError(IntegrationContractError):
    """Raised when an idempotency_key is reused with a different payload fingerprint."""

    def __init__(self, message: str) -> None:
        super().__init__(
            message,
            error_code="idempotency_conflict",
            status_code=409,
            retryable=False,
        )


class DisconnectedIntegrationError(IntegrationContractError):
    """Raised when a live integration call is attempted while disconnected."""

    def __init__(self, message: str) -> None:
        super().__init__(
            message,
            error_code="integration_disconnected",
            status_code=503,
            retryable=True,
        )


def _slugify(value: str) -> str:
    slug = _SLUG_RE.sub("-", value.lower()).strip("-")
    return slug or "discovery-project"


def _payload_fingerprint(payload: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()


class DiscoveryEvidencePackager:
    """Producer-side compiler turning P5-01 live sources + P5-02 claims into a
    structured `ProjectRequirementEvidencePackage` for ENVIOR.
    """

    @staticmethod
    def shared_source_from_live_record(record: LiveSourceRecord) -> SharedSourceRef:
        """Convert a P5-01 `LiveSourceRecord` into a canonical `SharedSourceRef`."""
        return SharedSourceRef(
            source_id=record.source_id,
            canonical_url=record.canonical_url,
            title=record.title,
            source_class=record.source_class,
            content_hash=record.content_hash,
            execution_mode=record.execution_mode,
            retrieved_at=record.retrieved_at,
            published_at=record.published_at,
            publisher=record.publisher,
            license=record.license,
        )

    @staticmethod
    def shared_claim_from_record(
        claim: ClaimRecord,
        *,
        supporting_source_ids: list[str] | None = None,
        contradicting_source_ids: list[str] | None = None,
        has_unresolved_contradiction: bool = False,
    ) -> SharedClaimRef:
        """Convert a P5-02 `ClaimRecord` into a canonical `SharedClaimRef`."""
        return SharedClaimRef(
            claim_id=claim.claim_id,
            statement=claim.statement,
            lifecycle_stage=claim.lifecycle_stage.value,
            confidence=claim.confidence,
            supporting_source_ids=list(supporting_source_ids or []),
            contradicting_source_ids=list(contradicting_source_ids or []),
            has_unresolved_contradiction=has_unresolved_contradiction,
        )

    def package_research(
        self,
        *,
        investigation_id: str,
        project_name: str,
        problem_summary: str,
        live_sources: list[LiveSourceRecord],
        claims: list[SharedClaimRef],
        requirements: list[DerivedRequirementItem] | None = None,
        desired_outcome: str = "",
        target_domain: str = "general",
        data_sensitivity: DataSensitivity = DataSensitivity.INTERNAL,
        data_scope: DataScopePolicy | None = None,
        constraints: list[str] | None = None,
        trace: TraceContext | None = None,
        require_live: bool = False,
    ) -> ProjectRequirementEvidencePackage:
        """Package live-source research and claims into an ENVIOR handoff package.

        If any source uses `SYNTHETIC_FIXTURE`, the package is automatically flagged
        as `IntegrationMode.SIMULATED` (or rejected if `require_live=True`).
        """
        if not live_sources:
            raise IntegrationContractError(
                "Cannot build ProjectRequirementEvidencePackage without at least one source.",
                error_code="missing_sources",
            )
        if not claims:
            raise IntegrationContractError(
                "Cannot build ProjectRequirementEvidencePackage without at least one claim.",
                error_code="missing_claims",
            )

        shared_sources = [self.shared_source_from_live_record(r) for r in live_sources]
        has_synthetic = any(
            s.execution_mode == SourceExecutionMode.SYNTHETIC_FIXTURE for s in shared_sources
        )
        if has_synthetic and require_live:
            raise IntegrationContractError(
                "Synthetic fixture sources cannot be packaged when require_live=True.",
                error_code="synthetic_source_in_live_mode",
                status_code=409,
            )

        mode = IntegrationMode.SIMULATED if has_synthetic else IntegrationMode.LIVE
        mode_warnings: list[str] = []
        if has_synthetic:
            mode_warnings.append(
                "Integration package contains synthetic_fixture sources and is marked simulated."
            )

        source_id_list = [s.source_id for s in shared_sources]
        derived_reqs = list(requirements or [])
        if not derived_reqs:
            for idx, claim in enumerate(claims, start=1):
                linked_sources = claim.supporting_source_ids or [source_id_list[0]]
                derived_reqs.append(
                    DerivedRequirementItem(
                        requirement_id=f"req_{investigation_id}_{idx:02d}",
                        title=claim.statement[:120],
                        description=f"Derived from Discovery claim {claim.claim_id}: {claim.statement}",
                        kind=RequirementKind.FUNCTIONAL,
                        priority=RequirementPriority.MUST,
                        claim_ids=[claim.claim_id],
                        source_ids=linked_sources,
                        acceptance_criteria=[
                            f"Verified against Discovery claim {claim.claim_id} and source(s) {', '.join(linked_sources)}"
                        ],
                        evidence_backed=bool(claim.supporting_source_ids),
                    )
                )

        unresolved = [
            f"Claim {c.claim_id} has contradicting sources: {', '.join(c.contradicting_source_ids)}"
            for c in claims
            if c.has_unresolved_contradiction or c.contradicting_source_ids
        ]

        return ProjectRequirementEvidencePackage(
            investigation_id=investigation_id,
            project_name=project_name,
            problem_summary=problem_summary,
            desired_outcome=desired_outcome,
            target_domain=target_domain,
            data_sensitivity=data_sensitivity,
            data_scope=data_scope or DataScopePolicy(),
            sources=shared_sources,
            claims=claims,
            requirements=derived_reqs,
            unresolved_contradictions=unresolved,
            constraints=list(constraints or []),
            trace=trace or TraceContext(discovery_run_id=investigation_id),
            integration_mode=mode,
            mode_warnings=mode_warnings,
        )


class EnviorIntegrationGateway:
    """Consumer-side ENVIOR gateway enforcing the P5-05 integration contract."""

    def __init__(
        self,
        *,
        mode: IntegrationMode = IntegrationMode.LIVE,
        consumer_version: str = INTEGRATION_CONTRACT_VERSION,
    ) -> None:
        self.mode = mode
        self.consumer_version = consumer_version
        self._handoffs_by_id: dict[str, DiscoveryHandoffReceipt] = {}
        self._handoffs_by_idem: dict[str, tuple[str, DiscoveryHandoffReceipt]] = {}
        self._contracts_by_handoff: dict[str, ProjectContract] = {}
        self._staged_proposals: dict[str, CatalogWriteProposal] = {}
        self._proposal_decisions: dict[str, CatalogWriteDecision] = {}
        self._verified_catalog_entries: dict[str, dict[str, Any]] = {}
        self._events: list[IntegrationEventEnvelope] = []
        self._failures: list[IntegrationFailureRecord] = []

    def health_status(self) -> IntegrationHealthStatus:
        """Return explicit connectivity and live/simulated/disconnected status."""
        warnings: list[str] = []
        if self.mode == IntegrationMode.SIMULATED:
            warnings.append("Integration gateway is running in SIMULATED mode (not live).")
        elif self.mode == IntegrationMode.DISCONNECTED:
            warnings.append("Integration gateway is DISCONNECTED; live handoffs will be rejected.")
        return IntegrationHealthStatus(
            contract_version=self.consumer_version,
            api_version=INTEGRATION_API_VERSION,
            mode=self.mode,
            connected=self.mode != IntegrationMode.DISCONNECTED,
            is_live=self.mode == IntegrationMode.LIVE,
            simulated=self.mode == IntegrationMode.SIMULATED,
            disconnected=self.mode == IntegrationMode.DISCONNECTED,
            warnings=warnings,
        )

    def _emit_event(
        self,
        *,
        event_type: IntegrationEventType,
        idempotency_key: str,
        trace: TraceContext,
        integration_mode: IntegrationMode,
        payload: dict[str, Any],
        producer: str = "envior-integration-gateway",
    ) -> IntegrationEventEnvelope:
        event = IntegrationEventEnvelope(
            event_type=event_type,
            producer=producer,
            idempotency_key=idempotency_key,
            trace=trace,
            integration_mode=integration_mode,
            payload=payload,
        )
        self._events.append(event)
        return event

    def _check_version(self, producer_version: str) -> None:
        if not is_schema_compatible(producer_version, self.consumer_version):
            raise SchemaVersionMismatchError(
                f"Incompatible contract version {producer_version!r} for consumer "
                f"{self.consumer_version!r}."
            )

    def _check_scope(
        self,
        scopes: list[IntegrationPermissionScope],
        required: IntegrationPermissionScope,
    ) -> None:
        if required not in scopes:
            raise IntegrationPermissionError(
                f"Missing required integration permission scope: {required.value}"
            )

    def _enforce_data_scope(
        self,
        *,
        tenant_id: str,
        package: ProjectRequirementEvidencePackage,
    ) -> None:
        policy = package.data_scope
        if policy.tenant_id != tenant_id:
            raise IntegrationPermissionError(
                f"Tenant scope mismatch: submission tenant {tenant_id!r} "
                f"!= package data_scope tenant {policy.tenant_id!r}."
            )
        if (
            _SENSITIVITY_ORDER[package.data_sensitivity]
            > _SENSITIVITY_ORDER[policy.max_sensitivity]
        ):
            raise DataScopeViolationError(
                f"Package data_sensitivity {package.data_sensitivity.value!r} exceeds "
                f"policy max_sensitivity {policy.max_sensitivity.value!r}."
            )
        permitted = set(policy.permitted_source_classes)
        disallowed = [
            s.source_class.value for s in package.sources if s.source_class not in permitted
        ]
        if disallowed:
            raise DataScopeViolationError(
                f"Package contains sources outside permitted_source_classes: {sorted(set(disallowed))}"
            )

    def accept_handoff(self, submission: DiscoveryHandoffSubmission) -> DiscoveryHandoffReceipt:
        """Validate and ingest a Discovery project-context handoff into ENVIOR."""
        if self.mode == IntegrationMode.DISCONNECTED:
            raise DisconnectedIntegrationError(
                "ENVIOR integration gateway is disconnected and cannot accept handoffs."
            )

        self._check_version(submission.schema_version)
        self._check_version(submission.package.schema_version)
        self._check_scope(submission.scopes, IntegrationPermissionScope.HANDOFF_SUBMIT)
        self._enforce_data_scope(tenant_id=submission.tenant_id, package=submission.package)

        fingerprint = _payload_fingerprint(
            submission.package.model_dump(mode="json", exclude={"created_at"})
        )
        if submission.idempotency_key in self._handoffs_by_idem:
            prev_fp, prev_receipt = self._handoffs_by_idem[submission.idempotency_key]
            if prev_fp != fingerprint:
                raise IdempotencyConflictError(
                    f"Idempotency key {submission.idempotency_key!r} already used with a different package."
                )
            return prev_receipt.model_copy(update={"replayed": True})

        pkg = submission.package
        effective_mode = (
            IntegrationMode.SIMULATED
            if (
                self.mode == IntegrationMode.SIMULATED
                or pkg.integration_mode == IntegrationMode.SIMULATED
            )
            else IntegrationMode.LIVE
        )
        warnings = list(pkg.mode_warnings)
        if self.mode == IntegrationMode.SIMULATED and not warnings:
            warnings.append("Accepted by ENVIOR gateway operating in SIMULATED mode.")

        # Compile ProjectRequirementEvidencePackage -> canonical ENVIOR ProjectContract (P1-01)
        contract_reqs: list[Requirement] = []
        contract_acs: list[AcceptanceCriterion] = []
        for item in pkg.requirements:
            evidence_ids = sorted(set(item.claim_ids + item.source_ids))
            contract_reqs.append(
                Requirement(
                    id=item.requirement_id,
                    kind=item.kind,
                    title=item.title,
                    description=item.description,
                    priority=item.priority,
                    status=RequirementStatus.PROPOSED,
                    links=RequirementTraceLinks(evidence_ids=evidence_ids),
                    tags=["discovery-handoff", f"mode:{effective_mode.value}"],
                )
            )
            for ac_text in item.acceptance_criteria:
                contract_acs.append(
                    AcceptanceCriterion(
                        requirement_ids=[item.requirement_id],
                        description=ac_text,
                        required_evidence_types=["automated_test", "discovery_source_citation"],
                    )
                )

        contradictions = [
            Contradiction(
                code="DISCOVERY_CONTRADICTION",
                description=note,
                severity=ContradictionSeverity.WARNING,
                status=ContradictionStatus.OPEN,
            )
            for note in pkg.unresolved_contradictions
        ]

        contract = ProjectContract(
            slug=_slugify(pkg.project_name),
            name=pkg.project_name,
            owner_team=submission.tenant_id,
            problem=ProblemStatement(
                summary=pkg.problem_summary,
                desired_outcome=pkg.desired_outcome,
                target_domain=pkg.target_domain,
            ),
            requirements=contract_reqs,
            acceptance_criteria=contract_acs,
            contradictions=contradictions,
            legacy_metadata={
                "discovery_package_id": pkg.package_id,
                "discovery_investigation_id": pkg.investigation_id,
                "discovery_provenance_hash": pkg.provenance_hash,
                "shared_source_ids": [s.source_id for s in pkg.sources],
                "shared_claim_ids": [c.claim_id for c in pkg.claims],
                "trace_id": pkg.trace.trace_id,
                "correlation_id": pkg.trace.correlation_id,
                "integration_mode": effective_mode.value,
            },
        )
        validate_project_contract(contract, strict=True)

        envior_span = pkg.trace.child_span(
            origin_system="envior",
            envior_project_id=contract.project_id,
        )

        receipt = DiscoveryHandoffReceipt(
            package_id=pkg.package_id,
            idempotency_key=submission.idempotency_key,
            status=HandoffDeliveryStatus.ACCEPTED,
            envior_project_id=contract.project_id,
            project_contract_id=contract.contract_id,
            shared_source_ids=[s.source_id for s in pkg.sources],
            shared_claim_ids=[c.claim_id for c in pkg.claims],
            requirement_ids=[r.id for r in contract.requirements],
            trace=envior_span,
            integration_mode=effective_mode,
            is_live=effective_mode == IntegrationMode.LIVE and pkg.is_live,
            warnings=warnings,
        )

        self._handoffs_by_id[receipt.handoff_id] = receipt
        self._handoffs_by_idem[submission.idempotency_key] = (fingerprint, receipt)
        self._contracts_by_handoff[receipt.handoff_id] = contract

        self._emit_event(
            event_type=IntegrationEventType.PROJECT_HANDOFF_ACCEPTED,
            idempotency_key=submission.idempotency_key,
            trace=envior_span,
            integration_mode=effective_mode,
            payload={
                "handoff_id": receipt.handoff_id,
                "package_id": pkg.package_id,
                "envior_project_id": contract.project_id,
                "project_contract_id": contract.contract_id,
                "source_count": len(pkg.sources),
                "claim_count": len(pkg.claims),
                "requirement_count": len(contract.requirements),
                "is_live": receipt.is_live,
            },
        )
        return receipt

    def submit_catalog_proposal(self, proposal: CatalogWriteProposal) -> CatalogWriteDecision:
        """Stage a Discovery capability proposal for independent validation.

        Strictly rejects any direct write to ENVIOR's verified catalog.
        """
        if self.mode == IntegrationMode.DISCONNECTED:
            raise DisconnectedIntegrationError(
                "ENVIOR integration gateway is disconnected and cannot process catalog proposals."
            )

        self._check_version(proposal.schema_version)
        self._check_scope(proposal.scopes, IntegrationPermissionScope.CATALOG_PROPOSE)

        envior_span = proposal.trace.child_span(origin_system="envior")

        # Hard boundary: Discovery must NEVER write directly to the verified catalog.
        if proposal.target == CatalogWriteTarget.VERIFIED_CATALOG:
            decision = CatalogWriteDecision(
                proposal_id=proposal.proposal_id,
                capability_name=proposal.capability_name,
                target=proposal.target,
                status=CatalogProposalStatus.REJECTED,
                written_to_verified_catalog=False,
                reason=(
                    "Direct writes from Discovery to ENVIOR's verified catalog are forbidden. "
                    "Submit to 'staging_candidate' for independent validation."
                ),
                trace=envior_span,
                integration_mode=proposal.integration_mode,
            )
            self._proposal_decisions[proposal.proposal_id] = decision
            self._emit_event(
                event_type=IntegrationEventType.CATALOG_PROPOSAL_REJECTED,
                idempotency_key=proposal.idempotency_key,
                trace=envior_span,
                integration_mode=proposal.integration_mode,
                payload={
                    "proposal_id": proposal.proposal_id,
                    "capability_name": proposal.capability_name,
                    "reason": decision.reason,
                },
            )
            raise DirectCatalogWriteForbiddenError(decision.reason)

        # Private/restricted data cannot enter shared catalog staging
        if proposal.data_sensitivity in {DataSensitivity.PII, DataSensitivity.RESTRICTED}:
            raise DataScopeViolationError(
                f"Catalog proposal with data_sensitivity={proposal.data_sensitivity.value!r} "
                "cannot enter shared catalog staging."
            )

        self._staged_proposals[proposal.proposal_id] = proposal
        decision = CatalogWriteDecision(
            proposal_id=proposal.proposal_id,
            capability_name=proposal.capability_name,
            target=CatalogWriteTarget.STAGING_CANDIDATE,
            status=CatalogProposalStatus.PENDING_VALIDATION,
            written_to_verified_catalog=False,
            reason="Staged in quarantine pending independent ENVIOR validation.",
            trace=envior_span,
            integration_mode=proposal.integration_mode,
        )
        self._proposal_decisions[proposal.proposal_id] = decision
        self._emit_event(
            event_type=IntegrationEventType.CATALOG_PROPOSAL_STAGED,
            idempotency_key=proposal.idempotency_key,
            trace=envior_span,
            integration_mode=proposal.integration_mode,
            payload={
                "proposal_id": proposal.proposal_id,
                "capability_name": proposal.capability_name,
                "status": decision.status.value,
                "source_ids": proposal.source_ids,
                "claim_ids": proposal.claim_ids,
            },
        )
        return decision

    def validate_catalog_proposal(
        self,
        proposal_id: str,
        request: CatalogProposalValidationRequest,
    ) -> CatalogWriteDecision:
        """Independent ENVIOR validation gate required before verified catalog promotion."""
        self._check_scope(request.scopes, IntegrationPermissionScope.CATALOG_VALIDATE)
        if proposal_id not in self._staged_proposals:
            raise IntegrationContractError(
                f"Staged catalog proposal {proposal_id!r} not found.",
                error_code="proposal_not_found",
                status_code=404,
            )

        proposal = self._staged_proposals[proposal_id]
        envior_span = proposal.trace.child_span(origin_system="envior-validator")

        if request.approved and not request.evidence_artifacts:
            raise IntegrationContractError(
                "Cannot promote catalog proposal to verified catalog without validation evidence_artifacts.",
                error_code="missing_validation_evidence",
                status_code=422,
            )

        if request.approved:
            status_val = CatalogProposalStatus.VALIDATED
            written = True
            reason = request.notes or "Validated with independent evidence and promoted."
            self._verified_catalog_entries[proposal.capability_name] = {
                "proposal_id": proposal.proposal_id,
                "capability_name": proposal.capability_name,
                "repository_url": proposal.repository_url,
                "commit_sha": proposal.commit_sha,
                "source_ids": proposal.source_ids,
                "claim_ids": proposal.claim_ids,
                "validator_id": request.validator_id,
                "evidence_artifacts": request.evidence_artifacts,
                "trace_id": envior_span.trace_id,
            }
            event_type = IntegrationEventType.CATALOG_PROPOSAL_VALIDATED
        else:
            status_val = CatalogProposalStatus.REJECTED
            written = False
            reason = request.notes or "Rejected by independent validator."
            event_type = IntegrationEventType.CATALOG_PROPOSAL_REJECTED

        decision = CatalogWriteDecision(
            proposal_id=proposal.proposal_id,
            capability_name=proposal.capability_name,
            target=proposal.target,
            status=status_val,
            written_to_verified_catalog=written,
            reason=reason,
            validator_id=request.validator_id,
            evidence_artifacts=request.evidence_artifacts,
            trace=envior_span,
            integration_mode=proposal.integration_mode,
        )
        self._proposal_decisions[proposal_id] = decision
        self._emit_event(
            event_type=event_type,
            idempotency_key=f"val_{proposal.idempotency_key}",
            trace=envior_span,
            integration_mode=proposal.integration_mode,
            payload={
                "proposal_id": proposal.proposal_id,
                "capability_name": proposal.capability_name,
                "written_to_verified_catalog": written,
                "validator_id": request.validator_id,
            },
        )
        return decision

    def record_failure(self, failure: IntegrationFailureRecord) -> IntegrationFailureRecord:
        """Record a failed or dead-lettered integration delivery."""
        self._failures.append(failure)
        self._emit_event(
            event_type=IntegrationEventType.PROJECT_HANDOFF_FAILED,
            idempotency_key=failure.idempotency_key,
            trace=TraceContext(
                trace_id=failure.trace_id,
                correlation_id=failure.correlation_id,
                origin_system="envior",
            ),
            integration_mode=failure.integration_mode,
            payload={
                "failure_id": failure.failure_id,
                "operation": failure.operation,
                "error_code": failure.error_code,
                "dead_lettered": failure.dead_lettered,
                "attempt_count": len(failure.attempts),
            },
        )
        return failure

    def get_handoff(
        self, handoff_id: str
    ) -> tuple[DiscoveryHandoffReceipt, ProjectContract] | None:
        receipt = self._handoffs_by_id.get(handoff_id)
        contract = self._contracts_by_handoff.get(handoff_id)
        if receipt is None or contract is None:
            return None
        return receipt, contract

    def list_events(self, *, trace_id: str | None = None) -> list[IntegrationEventEnvelope]:
        if trace_id is None:
            return list(self._events)
        return [e for e in self._events if e.trace.trace_id == trace_id]

    def list_failures(self, *, trace_id: str | None = None) -> list[IntegrationFailureRecord]:
        if trace_id is None:
            return list(self._failures)
        return [f for f in self._failures if f.trace_id == trace_id]

    def is_in_verified_catalog(self, capability_name: str) -> bool:
        return capability_name in self._verified_catalog_entries

    def get_trace_timeline(self, trace_id: str) -> dict[str, Any]:
        """Return correlated handoffs, catalog decisions, events, and failures for trace_id."""
        handoffs = [
            h.model_dump(mode="json")
            for h in self._handoffs_by_id.values()
            if h.trace.trace_id == trace_id
        ]
        decisions = [
            d.model_dump(mode="json")
            for d in self._proposal_decisions.values()
            if d.trace.trace_id == trace_id
        ]
        events = [e.model_dump(mode="json") for e in self.list_events(trace_id=trace_id)]
        failures = [f.model_dump(mode="json") for f in self.list_failures(trace_id=trace_id)]
        return {
            "trace_id": trace_id,
            "handoffs": handoffs,
            "catalog_decisions": decisions,
            "events": events,
            "failures": failures,
        }


class DiscoveryIntegrationClient:
    """Producer-side HTTP client delivering structured packages from Discovery to ENVIOR.

    Enforces:
    - Client-side permission scope checks
    - Trace & idempotency header propagation
    - Bounded retry with exponential backoff for transient errors (429/5xx/network)
    - Immediate failure without retry for non-retryable 4xx contract/permission errors
    - Explicit disconnected/simulated detection (never silently pretending to be live)
    """

    def __init__(
        self,
        *,
        base_url: str | None,
        tenant_id: str = "default",
        requester_service: str = "discovery-service",
        scopes: list[IntegrationPermissionScope] | None = None,
        retry_policy: RetryPolicy | None = None,
        transport: httpx.BaseTransport | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        simulated: bool = False,
    ) -> None:
        self.base_url = base_url.rstrip("/") if base_url else None
        self.tenant_id = tenant_id
        self.requester_service = requester_service
        self.scopes = list(
            scopes
            or [
                IntegrationPermissionScope.HEALTH_READ,
                IntegrationPermissionScope.HANDOFF_SUBMIT,
                IntegrationPermissionScope.HANDOFF_READ,
                IntegrationPermissionScope.CATALOG_PROPOSE,
                IntegrationPermissionScope.TRACE_READ,
            ]
        )
        self.retry_policy = retry_policy or RetryPolicy(max_attempts=3, backoff_seconds=0.05)
        self._transport = transport
        self._sleep = sleep_fn
        self._simulated = simulated
        self.dead_letters: list[IntegrationFailureRecord] = []

    @property
    def mode(self) -> IntegrationMode:
        if not self.base_url and self._transport is None:
            return IntegrationMode.DISCONNECTED
        if self._simulated:
            return IntegrationMode.SIMULATED
        return IntegrationMode.LIVE

    def _build_client(self) -> httpx.Client:
        if self.mode == IntegrationMode.DISCONNECTED:
            raise DisconnectedIntegrationError(
                "DiscoveryIntegrationClient has no base_url or transport configured (disconnected)."
            )
        return httpx.Client(
            base_url=self.base_url or "http://testserver",
            transport=self._transport,
            timeout=10.0,
        )

    def check_health(self) -> IntegrationHealthStatus:
        """Check ENVIOR integration health; clearly reports disconnected/simulated states."""
        if self.mode == IntegrationMode.DISCONNECTED:
            return IntegrationHealthStatus(
                mode=IntegrationMode.DISCONNECTED,
                connected=False,
                is_live=False,
                simulated=False,
                disconnected=True,
                warnings=["Discovery client is not configured with an ENVIOR endpoint."],
            )
        try:
            with self._build_client() as client:
                resp = client.get("/api/v1/discovery/integration/health")
                resp.raise_for_status()
                status_obj = IntegrationHealthStatus.model_validate(resp.json())
                if self._simulated and status_obj.mode == IntegrationMode.LIVE:
                    return status_obj.model_copy(
                        update={
                            "mode": IntegrationMode.SIMULATED,
                            "is_live": False,
                            "simulated": True,
                            "warnings": [
                                *status_obj.warnings,
                                "Client is configured in simulated mode.",
                            ],
                        }
                    )
                return status_obj
        except httpx.HTTPError as exc:
            return IntegrationHealthStatus(
                mode=IntegrationMode.DISCONNECTED,
                connected=False,
                is_live=False,
                simulated=self._simulated,
                disconnected=True,
                warnings=[f"ENVIOR endpoint unreachable: {exc}"],
            )

    def submit_handoff(
        self,
        package: ProjectRequirementEvidencePackage,
        *,
        idempotency_key: str,
    ) -> DiscoveryHandoffReceipt:
        """Submit a ProjectRequirementEvidencePackage with bounded retries and trace headers."""
        if IntegrationPermissionScope.HANDOFF_SUBMIT not in self.scopes:
            raise IntegrationPermissionError(
                "Client lacks required scope 'integration:handoff:submit'."
            )
        if self.mode == IntegrationMode.DISCONNECTED:
            failure = IntegrationFailureRecord(
                idempotency_key=idempotency_key,
                trace_id=package.trace.trace_id,
                correlation_id=package.trace.correlation_id,
                operation="submit_handoff",
                error_code="integration_disconnected",
                message="Cannot submit handoff while DiscoveryIntegrationClient is disconnected.",
                retryable=True,
                dead_lettered=True,
                integration_mode=IntegrationMode.DISCONNECTED,
            )
            self.dead_letters.append(failure)
            raise DisconnectedIntegrationError(failure.message)

        effective_pkg = package
        if self._simulated and package.integration_mode == IntegrationMode.LIVE:
            effective_pkg = package.model_copy(
                update={
                    "integration_mode": IntegrationMode.SIMULATED,
                    "mode_warnings": [
                        *package.mode_warnings,
                        "Submitted via simulated DiscoveryIntegrationClient.",
                    ],
                }
            )

        submission = DiscoveryHandoffSubmission(
            idempotency_key=idempotency_key,
            requester_service=self.requester_service,
            tenant_id=self.tenant_id,
            scopes=self.scopes,
            package=effective_pkg,
        )

        headers = {
            **effective_pkg.trace.to_headers(),
            "X-Idempotency-Key": idempotency_key,
            "X-Tenant-Id": self.tenant_id,
            "X-Integration-Mode": effective_pkg.integration_mode.value,
        }

        attempts: list[RetryAttemptRecord] = []
        last_error: IntegrationContractError | None = None

        with self._build_client() as client:
            for attempt in range(1, self.retry_policy.max_attempts + 1):
                try:
                    resp = client.post(
                        "/api/v1/discovery/integration/handoffs",
                        json=submission.model_dump(mode="json"),
                        headers=headers,
                    )
                    if resp.status_code in (200, 201):
                        receipt = DiscoveryHandoffReceipt.model_validate(resp.json())
                        return receipt.model_copy(update={"retry_attempts": attempts})

                    retryable = resp.status_code in self.retry_policy.retryable_status_codes
                    detail = resp.json() if resp.content else {}
                    err_code = (
                        detail.get("detail", {}).get("error_code", f"http_{resp.status_code}")
                        if isinstance(detail.get("detail"), dict)
                        else f"http_{resp.status_code}"
                    )
                    err_msg = (
                        detail.get("detail", {}).get("message", resp.text)
                        if isinstance(detail.get("detail"), dict)
                        else str(detail.get("detail", resp.text))
                    )
                    backoff = (
                        self.retry_policy.backoff_seconds * (2 ** (attempt - 1))
                        if retryable and attempt < self.retry_policy.max_attempts
                        else 0.0
                    )
                    attempts.append(
                        RetryAttemptRecord(
                            attempt=attempt,
                            status_code=resp.status_code,
                            error_code=err_code,
                            message=err_msg,
                            retryable=retryable,
                            backoff_seconds=backoff,
                        )
                    )
                    last_error = IntegrationContractError(
                        err_msg,
                        error_code=err_code,
                        status_code=resp.status_code,
                        retryable=retryable,
                    )
                    if not retryable:
                        break
                    if attempt < self.retry_policy.max_attempts:
                        self._sleep(backoff)
                except httpx.HTTPError as exc:
                    backoff = (
                        self.retry_policy.backoff_seconds * (2 ** (attempt - 1))
                        if attempt < self.retry_policy.max_attempts
                        else 0.0
                    )
                    attempts.append(
                        RetryAttemptRecord(
                            attempt=attempt,
                            status_code=None,
                            error_code="transport_error",
                            message=str(exc),
                            retryable=True,
                            backoff_seconds=backoff,
                        )
                    )
                    last_error = IntegrationContractError(
                        f"Transport error communicating with ENVIOR: {exc}",
                        error_code="transport_error",
                        status_code=503,
                        retryable=True,
                    )
                    if attempt < self.retry_policy.max_attempts:
                        self._sleep(backoff)

        assert last_error is not None
        failure = IntegrationFailureRecord(
            idempotency_key=idempotency_key,
            trace_id=effective_pkg.trace.trace_id,
            correlation_id=effective_pkg.trace.correlation_id,
            operation="submit_handoff",
            error_code=last_error.error_code,
            message=str(last_error),
            retryable=last_error.retryable,
            dead_lettered=True,
            attempts=attempts,
            integration_mode=effective_pkg.integration_mode,
        )
        self.dead_letters.append(failure)
        raise last_error

    def submit_catalog_proposal(self, proposal: CatalogWriteProposal) -> CatalogWriteDecision:
        """Submit a Discovery catalog proposal to ENVIOR (never bypasses validation gate)."""
        if IntegrationPermissionScope.CATALOG_PROPOSE not in self.scopes:
            raise IntegrationPermissionError(
                "Client lacks required scope 'integration:catalog:propose'."
            )
        headers = {
            **proposal.trace.to_headers(),
            "X-Idempotency-Key": proposal.idempotency_key,
            "X-Tenant-Id": proposal.tenant_id,
            "X-Integration-Mode": proposal.integration_mode.value,
        }
        with self._build_client() as client:
            resp = client.post(
                "/api/v1/discovery/integration/catalog-proposals",
                json=proposal.model_dump(mode="json"),
                headers=headers,
            )
            if resp.status_code in (200, 201, 202):
                return CatalogWriteDecision.model_validate(resp.json())
            detail = resp.json() if resp.content else {}
            err_detail = detail.get("detail", {})
            err_code = (
                err_detail.get("error_code", f"http_{resp.status_code}")
                if isinstance(err_detail, dict)
                else f"http_{resp.status_code}"
            )
            err_msg = (
                err_detail.get("message", resp.text)
                if isinstance(err_detail, dict)
                else str(err_detail or resp.text)
            )
            if err_code == "direct_verified_catalog_write_forbidden":
                raise DirectCatalogWriteForbiddenError(err_msg)
            raise IntegrationContractError(
                err_msg,
                error_code=err_code,
                status_code=resp.status_code,
                retryable=resp.status_code in self.retry_policy.retryable_status_codes,
            )
