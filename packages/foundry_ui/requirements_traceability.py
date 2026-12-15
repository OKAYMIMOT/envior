"""UI-08 — Requirements & Traceability domain service.

Implements searchable/filterable requirements, acceptance criteria with strict
evidence-backed verification (never marking code-generated items verified),
requirement-to-design-to-code-to-test-to-evidence traceability matrix, and
deterministic downstream change-impact analysis.
"""

from __future__ import annotations

from collections import deque
from datetime import UTC, datetime

from packages.common_models.project_contract import AcceptanceStatus, RequirementPriority
from packages.common_models.requirements_traceability import (
    ChangeImpactReport,
    ImpactSeverity,
    RequirementCategory,
    RequirementChangeEvent,
    RequirementCreateRequest,
    RequirementLifecycleStatus,
    RequirementRecord,
    RequirementsListResponse,
    RequirementsSummary,
    RequirementUpdateRequest,
    TraceabilityLinks,
    TraceabilityMatrixRow,
)
from packages.common_models.ux_design_tokens import StatusKind

L3_VERIFIED_CAPABILITIES: dict[str, dict[str, str]] = {
    "instructor-container-blueprint": {
        "maturity": "L3",
        "role": "Containerized runtime blueprint for structured requirement extraction & verification workers.",
    },
    "instructor-data-models": {
        "maturity": "L3",
        "role": "Typed Pydantic v2 schema patterns for requirements, acceptance criteria, and change-impact models.",
    },
    "instructor-api-subsystem": {
        "maturity": "L3",
        "role": "FastAPI control-plane route and validation patterns for requirement CRUD and traceability.",
    },
    "resend-python-container-blueprint": {
        "maturity": "L3",
        "role": "Notification delivery blueprint for requirement change-impact and approval alerts.",
    },
    "openai-swarm-data-models": {
        "maturity": "L3",
        "role": "Agent ownership and multi-agent handoff attribution models on requirements.",
    },
    "qdrant-client-data-models": {
        "maturity": "L3",
        "role": "Structured filter and semantic search payload patterns for requirement discovery.",
    },
    "unleash-client-python-container-blueprint": {
        "maturity": "L3",
        "role": "Feature-flag rollout blueprint keeping UI-08 migration reversible during adoption.",
    },
    "stripe-python-api-subsystem": {
        "maturity": "L3",
        "role": "Idempotent API mutation and deterministic audit-history patterns.",
    },
}


class VerificationEvidenceRequiredError(ValueError):
    """Raised when attempting to mark a requirement verified without qualifying evidence."""


class RequirementNotFoundError(KeyError):
    """Raised when a requirement does not exist in the specified project."""


class RequirementAlreadyExistsError(ValueError):
    """Raised when a requirement ID already exists in the specified project."""


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        cleaned = item.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


def collect_evidence_ids(req: RequirementRecord) -> list[str]:
    """Collect all unique evidence IDs from requirement links and acceptance criteria."""
    combined = list(req.links.evidence_ids)
    for ac in req.acceptance_criteria:
        combined.extend(ac.evidence_ids)
    return _dedupe(combined)


def compute_verification_readiness(req: RequirementRecord) -> tuple[bool, list[str]]:
    """Evaluate whether a requirement satisfies strict verification evidence rules.

    Master Spec Section 6.3 & Rule #5:
    - Do not mark a requirement verified merely because code was generated.
    - Verification requires linked evidence and passing acceptance criteria.
    """
    blockers: list[str] = []

    if req.blocked_reason.strip():
        blockers.append(f"Requirement is blocked: {req.blocked_reason.strip()}")

    if not req.acceptance_criteria:
        blockers.append("At least one acceptance criterion is required before verification.")
    else:
        non_passing = [
            f"{ac.id} ({ac.status.value})"
            for ac in req.acceptance_criteria
            if ac.status != AcceptanceStatus.PASSED
        ]
        if non_passing:
            blockers.append(
                f"All acceptance criteria must pass; pending/failing: {', '.join(non_passing)}."
            )

    evidence_ids = collect_evidence_ids(req)
    if not evidence_ids:
        blockers.append("At least one linked verification evidence record is required.")

    return len(blockers) == 0, blockers


def map_requirement_to_ui_status(req: RequirementRecord) -> StatusKind:
    """Map requirement lifecycle and acceptance evidence to canonical UI-03 StatusKind."""
    if req.status == RequirementLifecycleStatus.VERIFIED:
        return StatusKind.VERIFIED
    if req.status == RequirementLifecycleStatus.BLOCKED:
        return StatusKind.BLOCKED
    if req.status == RequirementLifecycleStatus.REJECTED:
        return StatusKind.FAILED
    if req.status == RequirementLifecycleStatus.PROPOSED:
        return StatusKind.WAITING_FOR_APPROVAL

    # Surface failing or blocked acceptance criteria immediately
    ac_statuses = {ac.status for ac in req.acceptance_criteria}
    if AcceptanceStatus.FAILED in ac_statuses:
        return StatusKind.FAILED
    if AcceptanceStatus.BLOCKED in ac_statuses:
        return StatusKind.BLOCKED

    if req.status == RequirementLifecycleStatus.IN_PROGRESS:
        return StatusKind.IN_PROGRESS
    if req.status in (RequirementLifecycleStatus.IMPLEMENTED, RequirementLifecycleStatus.WAIVED):
        return StatusKind.UNVERIFIED
    return StatusKind.NOT_RUN


def build_traceability_row(req: RequirementRecord) -> TraceabilityMatrixRow:
    """Build a single traceability matrix row with explicit gap and verification diagnostics."""
    evidence_ids = collect_evidence_ids(req)
    can_verify, verification_blockers = compute_verification_readiness(req)

    design_count = len(req.links.design_decision_ids)
    blueprint_count = len(req.links.blueprint_node_ids)
    code_count = len(req.links.code_change_refs)
    test_count = len(req.links.test_refs)
    evidence_count = len(evidence_ids)

    gaps: list[str] = []
    if design_count == 0 and blueprint_count == 0:
        gaps.append("missing_design_or_blueprint")
    if code_count == 0:
        gaps.append("missing_code_refs")
    if test_count == 0:
        gaps.append("missing_test_refs")
    if evidence_count == 0:
        gaps.append("missing_evidence")

    passed_ac = sum(1 for ac in req.acceptance_criteria if ac.status == AcceptanceStatus.PASSED)
    total_ac = len(req.acceptance_criteria)

    return TraceabilityMatrixRow(
        requirement_id=req.id,
        title=req.title,
        category=req.category,
        priority=req.priority,
        status=req.status,
        ui_status=req.ui_status,
        design_links_count=design_count,
        blueprint_nodes_count=blueprint_count,
        code_refs_count=code_count,
        test_refs_count=test_count,
        evidence_count=evidence_count,
        acceptance_passed=passed_ac,
        acceptance_total=total_ac,
        can_verify=can_verify,
        verification_blockers=verification_blockers,
        traceability_gaps=gaps,
        fully_traced=len(gaps) == 0,
    )


class RequirementsTraceabilityService:
    """Authoritative in-memory store & traceability engine for UI-08."""

    def __init__(self) -> None:
        self._projects: dict[str, dict[str, RequirementRecord]] = {}

    def _project_bucket(self, project_id: str) -> dict[str, RequirementRecord]:
        return self._projects.setdefault(project_id, {})

    def create_requirement(
        self,
        project_id: str,
        payload: RequirementCreateRequest,
    ) -> RequirementRecord:
        bucket = self._project_bucket(project_id)
        now = _utcnow()
        req_kwargs: dict[str, object] = {
            "project_id": project_id,
            "title": payload.title.strip(),
            "description": payload.description.strip(),
            "rationale": payload.rationale.strip(),
            "category": payload.category,
            "priority": payload.priority,
            "source": payload.source.strip(),
            "status": payload.status,
            "blocked_reason": payload.blocked_reason.strip(),
            "owner": payload.owner.strip() or "unassigned",
            "tags": _dedupe(payload.tags),
            "dependency_ids": _dedupe(payload.dependency_ids),
            "acceptance_criteria": payload.acceptance_criteria,
            "links": payload.links,
            "revision": 1,
            "created_at": now,
            "updated_at": now,
        }
        if payload.id:
            req_kwargs["id"] = payload.id.strip()

        record = RequirementRecord(**req_kwargs)  # type: ignore[arg-type]
        if record.id in bucket:
            raise RequirementAlreadyExistsError(
                f"Requirement '{record.id}' already exists in project '{project_id}'."
            )

        if record.status == RequirementLifecycleStatus.VERIFIED:
            can_verify, blockers = compute_verification_readiness(record)
            if not can_verify:
                raise VerificationEvidenceRequiredError(
                    "Cannot mark requirement verified without qualifying evidence: "
                    + " ".join(blockers)
                )

        record.ui_status = map_requirement_to_ui_status(record)
        record.change_history.append(
            RequirementChangeEvent(
                revision=1,
                timestamp=now,
                actor=payload.actor,
                summary=f"Created requirement '{record.title}' ({record.status.value})",
                changed_fields=["created"],
            )
        )
        bucket[record.id] = record
        return record

    def get_requirement(self, project_id: str, requirement_id: str) -> RequirementRecord:
        bucket = self._projects.get(project_id, {})
        record = bucket.get(requirement_id)
        if record is None:
            raise RequirementNotFoundError(
                f"Requirement '{requirement_id}' not found in project '{project_id}'."
            )
        return record

    def update_requirement(
        self,
        project_id: str,
        requirement_id: str,
        payload: RequirementUpdateRequest,
    ) -> RequirementRecord:
        existing = self.get_requirement(project_id, requirement_id)
        updates = payload.model_dump(
            exclude_unset=True,
            exclude={"actor", "change_summary"},
        )
        if not updates:
            return existing

        candidate_data = existing.model_dump()
        changed_fields: list[str] = []
        for field_name, value in updates.items():
            if field_name in ("tags", "dependency_ids") and isinstance(value, list):
                value = _dedupe(value)
            elif isinstance(value, str):
                value = value.strip()
            candidate_data[field_name] = value
            changed_fields.append(field_name)

        candidate = RequirementRecord(**candidate_data)

        # Enforce strict verification truthfulness
        if candidate.status == RequirementLifecycleStatus.VERIFIED:
            can_verify, blockers = compute_verification_readiness(candidate)
            if not can_verify:
                if "status" in updates:
                    raise VerificationEvidenceRequiredError(
                        "Cannot mark requirement verified without qualifying evidence: "
                        + " ".join(blockers)
                    )
                # If evidence/criteria were modified and no longer qualify, demote from verified
                candidate.status = RequirementLifecycleStatus.IMPLEMENTED
                if "status" not in changed_fields:
                    changed_fields.append("status")

        now = _utcnow()
        candidate.revision = existing.revision + 1
        candidate.updated_at = now
        candidate.ui_status = map_requirement_to_ui_status(candidate)
        candidate.change_history = [
            *existing.change_history,
            RequirementChangeEvent(
                revision=candidate.revision,
                timestamp=now,
                actor=payload.actor,
                summary=payload.change_summary,
                changed_fields=changed_fields,
            ),
        ]
        self._project_bucket(project_id)[requirement_id] = candidate
        return candidate

    def attach_traceability_links(
        self,
        project_id: str,
        requirement_id: str,
        links: TraceabilityLinks,
        actor: str = "engineer",
    ) -> RequirementRecord:
        existing = self.get_requirement(project_id, requirement_id)
        merged = TraceabilityLinks(
            blueprint_node_ids=_dedupe(
                existing.links.blueprint_node_ids + links.blueprint_node_ids
            ),
            design_decision_ids=_dedupe(
                existing.links.design_decision_ids + links.design_decision_ids
            ),
            code_change_refs=_dedupe(existing.links.code_change_refs + links.code_change_refs),
            test_refs=_dedupe(existing.links.test_refs + links.test_refs),
            evidence_ids=_dedupe(existing.links.evidence_ids + links.evidence_ids),
        )
        return self.update_requirement(
            project_id,
            requirement_id,
            RequirementUpdateRequest(
                links=merged,
                actor=actor,
                change_summary="Attached traceability links",
            ),
        )

    def delete_requirement(self, project_id: str, requirement_id: str) -> None:
        bucket = self._projects.get(project_id, {})
        if requirement_id not in bucket:
            raise RequirementNotFoundError(
                f"Requirement '{requirement_id}' not found in project '{project_id}'."
            )
        del bucket[requirement_id]

    def get_summary(self, project_id: str) -> RequirementsSummary:
        all_reqs = list(self._projects.get(project_id, {}).values())
        rows = [build_traceability_row(r) for r in all_reqs]
        total = len(all_reqs)
        verified = sum(1 for r in all_reqs if r.status == RequirementLifecycleStatus.VERIFIED)
        blocked = sum(1 for r in all_reqs if r.status == RequirementLifecycleStatus.BLOCKED)
        in_progress = sum(
            1 for r in all_reqs if r.status == RequirementLifecycleStatus.IN_PROGRESS
        )
        proposed = sum(1 for r in all_reqs if r.status == RequirementLifecycleStatus.PROPOSED)
        accepted = sum(1 for r in all_reqs if r.status == RequirementLifecycleStatus.ACCEPTED)
        implemented_unverified = sum(
            1 for r in all_reqs if r.status == RequirementLifecycleStatus.IMPLEMENTED
        )
        waived = sum(1 for r in all_reqs if r.status == RequirementLifecycleStatus.WAIVED)
        rejected = sum(1 for r in all_reqs if r.status == RequirementLifecycleStatus.REJECTED)
        unverified = sum(
            1
            for r in all_reqs
            if r.status not in (RequirementLifecycleStatus.VERIFIED, RequirementLifecycleStatus.REJECTED)
        )
        fully_traced = sum(1 for row in rows if row.fully_traced)
        coverage_pct = round((fully_traced / total) * 100.0, 1) if total else 0.0

        return RequirementsSummary(
            project_id=project_id,
            total=total,
            verified_count=verified,
            unverified_count=unverified,
            blocked_count=blocked,
            in_progress_count=in_progress,
            proposed_count=proposed,
            accepted_count=accepted,
            implemented_unverified_count=implemented_unverified,
            waived_count=waived,
            rejected_count=rejected,
            fully_traced_count=fully_traced,
            traceability_coverage_pct=coverage_pct,
        )

    def get_traceability_matrix(self, project_id: str) -> list[TraceabilityMatrixRow]:
        all_reqs = list(self._projects.get(project_id, {}).values())
        return [build_traceability_row(r) for r in all_reqs]

    def list_requirements(
        self,
        project_id: str,
        *,
        query: str | None = None,
        category: RequirementCategory | None = None,
        status: RequirementLifecycleStatus | None = None,
        priority: RequirementPriority | None = None,
        owner: str | None = None,
        unverified_only: bool = False,
        blocked_only: bool = False,
    ) -> RequirementsListResponse:
        all_reqs = list(self._projects.get(project_id, {}).values())
        filtered: list[RequirementRecord] = []
        q = query.strip().lower() if query else ""
        owner_q = owner.strip().lower() if owner else ""

        for req in all_reqs:
            if category is not None and req.category != category:
                continue
            if status is not None and req.status != status:
                continue
            if priority is not None and req.priority != priority:
                continue
            if owner_q and req.owner.lower() != owner_q:
                continue
            if unverified_only and req.status in (
                RequirementLifecycleStatus.VERIFIED,
                RequirementLifecycleStatus.REJECTED,
            ):
                continue
            if blocked_only and req.status != RequirementLifecycleStatus.BLOCKED:
                continue
            if q:
                haystack = " ".join(
                    [
                        req.id,
                        req.title,
                        req.description,
                        req.rationale,
                        req.owner,
                        " ".join(req.tags),
                    ]
                ).lower()
                if q not in haystack:
                    continue
            filtered.append(req)

        return RequirementsListResponse(
            project_id=project_id,
            summary=self.get_summary(project_id),
            requirements=filtered,
            traceability_matrix=[build_traceability_row(r) for r in filtered],
        )

    def analyze_change_impact(
        self,
        project_id: str,
        requirement_id: str,
        proposed_change_summary: str = "Requirement specification updated",
    ) -> ChangeImpactReport:
        """Compute deterministic downstream impact across dependencies, design, code, tests, and evidence."""
        target = self.get_requirement(project_id, requirement_id)
        bucket = self._projects.get(project_id, {})

        # Build reverse dependency adjacency: dep_id -> list of dependent requirement IDs
        dependents_map: dict[str, list[str]] = {}
        for req in bucket.values():
            for dep_id in req.dependency_ids:
                dependents_map.setdefault(dep_id, []).append(req.id)

        direct_dependents = sorted(set(dependents_map.get(requirement_id, [])))
        visited: set[str] = {requirement_id, *direct_dependents}
        queue: deque[str] = deque(direct_dependents)
        transitive_dependents: list[str] = []

        while queue:
            current = queue.popleft()
            for nxt in sorted(set(dependents_map.get(current, []))):
                if nxt not in visited:
                    visited.add(nxt)
                    transitive_dependents.append(nxt)
                    queue.append(nxt)

        impacted_ids = [requirement_id, *direct_dependents, *transitive_dependents]
        blueprint_nodes: list[str] = []
        design_decisions: list[str] = []
        code_refs: list[str] = []
        test_refs: list[str] = []
        stale_evidence: list[str] = []

        for rid in impacted_ids:
            rec = bucket.get(rid)
            if rec is None:
                continue
            blueprint_nodes.extend(rec.links.blueprint_node_ids)
            design_decisions.extend(rec.links.design_decision_ids)
            code_refs.extend(rec.links.code_change_refs)
            test_refs.extend(rec.links.test_refs)
            stale_evidence.extend(collect_evidence_ids(rec))

        blueprint_nodes = _dedupe(blueprint_nodes)
        design_decisions = _dedupe(design_decisions)
        code_refs = _dedupe(code_refs)
        test_refs = _dedupe(test_refs)
        stale_evidence = _dedupe(stale_evidence)

        requires_reverification = (
            target.status == RequirementLifecycleStatus.VERIFIED
            or len(stale_evidence) > 0
            or any(
                bucket[rid].status == RequirementLifecycleStatus.VERIFIED
                for rid in direct_dependents + transitive_dependents
                if rid in bucket
            )
        )

        # Deterministic severity scoring
        total_dependents = len(direct_dependents) + len(transitive_dependents)
        if target.category == RequirementCategory.SECURITY or total_dependents >= 3:
            severity = ImpactSeverity.CRITICAL
        elif (
            target.priority == RequirementPriority.MUST
            and (total_dependents >= 1 or len(code_refs) > 0)
        ):
            severity = ImpactSeverity.HIGH
        elif len(blueprint_nodes) > 0 or len(test_refs) > 0 or len(stale_evidence) > 0:
            severity = ImpactSeverity.MEDIUM
        else:
            severity = ImpactSeverity.LOW

        recommended_actions: list[str] = []
        if blueprint_nodes or design_decisions:
            recommended_actions.append(
                f"Review {len(blueprint_nodes)} blueprint node(s) and {len(design_decisions)} design decision(s)."
            )
        if code_refs:
            recommended_actions.append(
                f"Audit {len(code_refs)} linked code reference(s) for specification drift."
            )
        if test_refs:
            recommended_actions.append(
                f"Re-run {len(test_refs)} linked verification test(s) after applying change."
            )
        if requires_reverification:
            recommended_actions.append(
                "Mark existing evidence stale and re-verify acceptance criteria before release."
            )
        if not recommended_actions:
            recommended_actions.append(
                "No downstream artifacts linked yet; link blueprint, code, and test artifacts."
            )

        return ChangeImpactReport(
            project_id=project_id,
            requirement_id=target.id,
            requirement_title=target.title,
            proposed_change_summary=proposed_change_summary,
            severity=severity,
            direct_dependent_requirement_ids=direct_dependents,
            transitive_dependent_requirement_ids=sorted(transitive_dependents),
            affected_blueprint_node_ids=blueprint_nodes,
            affected_design_decision_ids=design_decisions,
            affected_code_change_refs=code_refs,
            affected_test_refs=test_refs,
            stale_evidence_ids=stale_evidence,
            requires_reverification=requires_reverification,
            recommended_actions=recommended_actions,
        )
