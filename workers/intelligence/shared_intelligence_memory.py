"""Shared Intelligence Memory Integration store and service (PR IA-12).

Unifies memory access across ENVIOR and DscvrySrch while preserving strict
separation across the 7 memory domains, provenance, epistemic trust classes,
duplicate detection, access controls, and verified-record immutability.
"""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from typing import Any

from packages.common_models.shared_intelligence_memory import (
    AccessControlPolicy,
    DuplicateCheckResult,
    KnowledgeClass,
    MemoryDomain,
    MemoryQuery,
    MemoryRecord,
    MemoryStoreResult,
    ProductScope,
    ProvenanceChain,
    RetentionPolicy,
    SourceReference,
    VerificationStatus,
)


class MemoryAccessDeniedError(PermissionError):
    """Raised when a product or role lacks permission to access a memory record."""


class VerifiedRecordOverwriteError(ValueError):
    """Raised when an update attempts to silently overwrite a verified record."""


class DuplicateMemoryRecordError(ValueError):
    """Raised when a duplicate record is rejected by policy."""


class UnverifiedTrustEscalationError(ValueError):
    """Raised when unverified model output attempts to bypass verification rules."""


class RetentionPolicyViolationError(PermissionError):
    """Raised when attempting to remove an audit-locked record."""


def _utc_now() -> datetime:
    return datetime.now(UTC)


def compute_content_hash(
    *,
    domain: MemoryDomain,
    record_type: str,
    content: str,
    project_id: str | None = None,
    owner_product: ProductScope = ProductScope.SHARED,
) -> str:
    """Compute a deterministic fingerprint for duplicate detection."""
    normalized_content = re.sub(r"\s+", " ", content.strip().lower())
    payload = "|".join(
        [
            domain.value,
            record_type.strip().lower(),
            (project_id or "").strip().lower(),
            owner_product.value,
            normalized_content,
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _product_authorized(requester: ProductScope, allowed: list[ProductScope]) -> bool:
    if ProductScope.SHARED in allowed:
        return True
    if requester == ProductScope.SHARED:
        return True
    return requester in allowed


class SharedIntelligenceMemoryStore:
    """In-memory, domain-partitioned shared intelligence memory engine.

    Maintains strict logical separation across all 7 MemoryDomain partitions
    while providing unified querying, provenance tracking, duplicate detection,
    and access-controlled cross-product sharing.
    """

    def __init__(self) -> None:
        self._domains: dict[MemoryDomain, dict[str, MemoryRecord]] = {
            domain: {} for domain in MemoryDomain
        }
        self._record_index: dict[str, MemoryDomain] = {}

    # ------------------------------------------------------------------
    # Access Control
    # ------------------------------------------------------------------
    @staticmethod
    def can_read(
        record: MemoryRecord,
        requester_product: ProductScope,
        requester_role: str | None = None,
    ) -> bool:
        policy = record.access_control
        if not _product_authorized(requester_product, policy.read_products):
            return False
        return not (policy.allowed_roles and requester_role not in policy.allowed_roles)

    @staticmethod
    def can_write(
        policy: AccessControlPolicy,
        requester_product: ProductScope,
        requester_role: str | None = None,
    ) -> bool:
        if not _product_authorized(requester_product, policy.write_products):
            return False
        return not (policy.allowed_roles and requester_role not in policy.allowed_roles)

    # ------------------------------------------------------------------
    # Duplicate Detection
    # ------------------------------------------------------------------
    def detect_duplicates(
        self,
        *,
        domain: MemoryDomain,
        record_type: str,
        content: str,
        project_id: str | None = None,
        owner_product: ProductScope = ProductScope.SHARED,
    ) -> DuplicateCheckResult:
        content_hash = compute_content_hash(
            domain=domain,
            record_type=record_type,
            content=content,
            project_id=project_id,
            owner_product=owner_product,
        )
        matching_ids = [
            rec.record_id
            for rec in self._domains[domain].values()
            if rec.content_hash == content_hash
            and rec.verification_status
            not in {VerificationStatus.SUPERSEDED, VerificationStatus.REMOVED}
        ]
        return DuplicateCheckResult(
            is_duplicate=bool(matching_ids),
            content_hash=content_hash,
            matching_record_ids=matching_ids,
        )

    # ------------------------------------------------------------------
    # Create / Store
    # ------------------------------------------------------------------
    def store_record(
        self,
        record: MemoryRecord,
        *,
        requester_product: ProductScope,
        requester_role: str | None = None,
        reject_duplicates: bool = False,
    ) -> MemoryStoreResult:
        if not self.can_write(record.access_control, requester_product, requester_role):
            raise MemoryAccessDeniedError(
                f"Product '{requester_product.value}' (role={requester_role}) cannot write to record '{record.record_id}'"
            )

        # Unverified model output must never automatically become trusted engineering knowledge.
        if (
            record.knowledge_class == KnowledgeClass.MODEL_SUGGESTION
            and record.verification_status == VerificationStatus.VERIFIED
        ):
            raise UnverifiedTrustEscalationError(
                "Model suggestions cannot be stored directly as verified; use verify_record with evidence."
            )
        if record.verification_status == VerificationStatus.VERIFIED and not record.source_refs:
            raise UnverifiedTrustEscalationError(
                "Verified records require at least one immutable SourceReference."
            )

        dup = self.detect_duplicates(
            domain=record.domain,
            record_type=record.record_type,
            content=record.content,
            project_id=record.project_id,
            owner_product=record.access_control.owner_product,
        )
        if dup.is_duplicate and reject_duplicates:
            raise DuplicateMemoryRecordError(
                f"Duplicate memory record detected in domain '{record.domain.value}': {dup.matching_record_ids}"
            )

        stored = record.model_copy(
            update={
                "content_hash": dup.content_hash,
                "updated_at": _utc_now(),
            }
        )
        self._domains[stored.domain][stored.record_id] = stored
        self._record_index[stored.record_id] = stored.domain
        return MemoryStoreResult(
            record=stored,
            duplicate_detected=dup.is_duplicate,
            duplicate_record_ids=dup.matching_record_ids,
        )

    # ------------------------------------------------------------------
    # Read / Query
    # ------------------------------------------------------------------
    def get_record(
        self,
        record_id: str,
        *,
        requester_product: ProductScope,
        requester_role: str | None = None,
    ) -> MemoryRecord:
        domain = self._record_index.get(record_id)
        if domain is None:
            raise KeyError(f"Memory record '{record_id}' not found")
        record = self._domains[domain][record_id]
        if not self.can_read(record, requester_product, requester_role):
            raise MemoryAccessDeniedError(
                f"Product '{requester_product.value}' (role={requester_role}) cannot read record '{record_id}'"
            )
        return record

    def query_records(self, query: MemoryQuery) -> list[MemoryRecord]:
        domains = [query.domain] if query.domain is not None else list(MemoryDomain)
        results: list[MemoryRecord] = []
        needle = query.query_text.strip().lower() if query.query_text else None

        for domain in domains:
            for record in self._domains[domain].values():
                if not self.can_read(record, query.requester_product, query.requester_role):
                    continue
                if (
                    not query.include_superseded
                    and record.verification_status == VerificationStatus.SUPERSEDED
                ):
                    continue
                if (
                    not query.include_removed
                    and record.verification_status == VerificationStatus.REMOVED
                ):
                    continue
                if (
                    query.verified_only
                    and record.verification_status != VerificationStatus.VERIFIED
                ):
                    continue
                if query.record_type and record.record_type != query.record_type:
                    continue
                if query.project_id and record.project_id != query.project_id:
                    continue
                if query.agent_id and record.agent_id != query.agent_id:
                    continue
                if query.knowledge_class and record.knowledge_class != query.knowledge_class:
                    continue
                if (
                    query.verification_status
                    and record.verification_status != query.verification_status
                ):
                    continue
                if record.confidence < query.min_confidence:
                    continue
                if (
                    needle
                    and needle not in record.content.lower()
                    and needle not in record.title.lower()
                ):
                    continue
                results.append(record)

        results.sort(key=lambda r: (r.is_verified, r.confidence, r.updated_at), reverse=True)
        return results[: query.limit]

    # ------------------------------------------------------------------
    # Update (with Verified-Record Overwrite Protection)
    # ------------------------------------------------------------------
    def update_record(
        self,
        record_id: str,
        *,
        requester_product: ProductScope,
        requester_role: str | None = None,
        content: str | None = None,
        title: str | None = None,
        confidence: float | None = None,
        additional_source_refs: list[SourceReference] | None = None,
        metadata_updates: dict[str, Any] | None = None,
    ) -> MemoryRecord:
        domain = self._record_index.get(record_id)
        if domain is None:
            raise KeyError(f"Memory record '{record_id}' not found")
        existing = self._domains[domain][record_id]

        if not self.can_write(existing.access_control, requester_product, requester_role):
            raise MemoryAccessDeniedError(
                f"Product '{requester_product.value}' cannot update record '{record_id}'"
            )

        if existing.verification_status == VerificationStatus.VERIFIED:
            raise VerifiedRecordOverwriteError(
                f"Verified record '{record_id}' cannot be silently overwritten; use supersede_record() instead."
            )

        new_content = content if content is not None else existing.content
        new_title = title if title is not None else existing.title
        new_confidence = confidence if confidence is not None else existing.confidence
        new_sources = list(existing.source_refs)
        if additional_source_refs:
            new_sources.extend(additional_source_refs)
        new_metadata = dict(existing.metadata)
        if metadata_updates:
            new_metadata.update(metadata_updates)

        new_hash = compute_content_hash(
            domain=existing.domain,
            record_type=existing.record_type,
            content=new_content,
            project_id=existing.project_id,
            owner_product=existing.access_control.owner_product,
        )
        updated = existing.model_copy(
            update={
                "content": new_content,
                "title": new_title,
                "confidence": new_confidence,
                "source_refs": new_sources,
                "metadata": new_metadata,
                "content_hash": new_hash,
                "version": existing.version + 1,
                "updated_at": _utc_now(),
            }
        )
        self._domains[domain][record_id] = updated
        return updated

    # ------------------------------------------------------------------
    # Supersession & Verification Promotion
    # ------------------------------------------------------------------
    def supersede_record(
        self,
        record_id: str,
        *,
        requester_product: ProductScope,
        requester_role: str | None = None,
        new_content: str,
        new_title: str | None = None,
        new_source_refs: list[SourceReference] | None = None,
        new_confidence: float | None = None,
        new_knowledge_class: KnowledgeClass | None = None,
        new_verification_status: VerificationStatus = VerificationStatus.UNVERIFIED,
    ) -> MemoryRecord:
        domain = self._record_index.get(record_id)
        if domain is None:
            raise KeyError(f"Memory record '{record_id}' not found")
        existing = self._domains[domain][record_id]

        if not self.can_write(existing.access_control, requester_product, requester_role):
            raise MemoryAccessDeniedError(
                f"Product '{requester_product.value}' cannot supersede record '{record_id}'"
            )

        merged_sources = list(existing.source_refs)
        if new_source_refs:
            merged_sources.extend(new_source_refs)

        target_class = new_knowledge_class or existing.knowledge_class
        if (
            target_class == KnowledgeClass.MODEL_SUGGESTION
            and new_verification_status == VerificationStatus.VERIFIED
        ):
            raise UnverifiedTrustEscalationError(
                "Superseding record with MODEL_SUGGESTION class cannot be marked verified directly."
            )

        now = _utc_now()
        replacement = MemoryRecord(
            domain=existing.domain,
            record_type=existing.record_type,
            title=new_title if new_title is not None else existing.title,
            content=new_content,
            source_refs=merged_sources,
            project_id=existing.project_id,
            agent_id=existing.agent_id,
            knowledge_class=target_class,
            verification_status=new_verification_status,
            confidence=new_confidence if new_confidence is not None else existing.confidence,
            version=existing.version + 1,
            supersedes_record_id=existing.record_id,
            access_control=existing.access_control.model_copy(deep=True),
            retention_policy=existing.retention_policy,
            created_at=now,
            updated_at=now,
            metadata=dict(existing.metadata),
        )
        replacement = replacement.model_copy(
            update={
                "content_hash": compute_content_hash(
                    domain=replacement.domain,
                    record_type=replacement.record_type,
                    content=replacement.content,
                    project_id=replacement.project_id,
                    owner_product=replacement.access_control.owner_product,
                )
            }
        )

        superseded_old = existing.model_copy(
            update={
                "verification_status": VerificationStatus.SUPERSEDED,
                "superseded_by_record_id": replacement.record_id,
                "updated_at": now,
            }
        )
        self._domains[domain][existing.record_id] = superseded_old
        self._domains[domain][replacement.record_id] = replacement
        self._record_index[replacement.record_id] = domain
        return replacement

    def verify_record(
        self,
        record_id: str,
        *,
        verifier_id: str,
        evidence_ref: SourceReference,
        promoted_class: KnowledgeClass = KnowledgeClass.INDEPENDENTLY_VERIFIED,
        requester_product: ProductScope = ProductScope.SHARED,
        requester_role: str | None = None,
    ) -> MemoryRecord:
        if promoted_class == KnowledgeClass.MODEL_SUGGESTION:
            raise UnverifiedTrustEscalationError(
                "Verified records must be promoted to a verified knowledge class."
            )
        domain = self._record_index.get(record_id)
        if domain is None:
            raise KeyError(f"Memory record '{record_id}' not found")
        existing = self._domains[domain][record_id]
        if not self.can_write(existing.access_control, requester_product, requester_role):
            raise MemoryAccessDeniedError(
                f"Product '{requester_product.value}' cannot verify record '{record_id}'"
            )

        now = _utc_now()
        updated = existing.model_copy(
            update={
                "knowledge_class": promoted_class,
                "verification_status": VerificationStatus.VERIFIED,
                "verified_by": verifier_id,
                "verified_at": now,
                "source_refs": [*existing.source_refs, evidence_ref],
                "updated_at": now,
            }
        )
        self._domains[domain][record_id] = updated
        return updated

    # ------------------------------------------------------------------
    # Removal / Retention & Provenance
    # ------------------------------------------------------------------
    def remove_record(
        self,
        record_id: str,
        *,
        requester_product: ProductScope,
        reason: str,
        requester_role: str | None = None,
    ) -> MemoryRecord:
        domain = self._record_index.get(record_id)
        if domain is None:
            raise KeyError(f"Memory record '{record_id}' not found")
        existing = self._domains[domain][record_id]
        if not self.can_write(existing.access_control, requester_product, requester_role):
            raise MemoryAccessDeniedError(
                f"Product '{requester_product.value}' cannot remove record '{record_id}'"
            )
        if existing.retention_policy == RetentionPolicy.AUDIT_LOCKED:
            raise RetentionPolicyViolationError(
                f"Record '{record_id}' is audit-locked and cannot be removed."
            )

        now = _utc_now()
        removed = existing.model_copy(
            update={
                "verification_status": VerificationStatus.REMOVED,
                "deleted_at": now,
                "deletion_reason": reason,
                "updated_at": now,
            }
        )
        self._domains[domain][record_id] = removed
        return removed

    def get_provenance_chain(
        self,
        record_id: str,
        *,
        requester_product: ProductScope,
        requester_role: str | None = None,
    ) -> ProvenanceChain:
        current = self.get_record(
            record_id,
            requester_product=requester_product,
            requester_role=requester_role,
        )
        lineage: list[MemoryRecord] = [current]
        seen: set[str] = {current.record_id}
        cursor = current
        while cursor.supersedes_record_id and cursor.supersedes_record_id not in seen:
            prev = self.get_record(
                cursor.supersedes_record_id,
                requester_product=requester_product,
                requester_role=requester_role,
            )
            lineage.append(prev)
            seen.add(prev.record_id)
            cursor = prev

        lineage.reverse()
        all_refs: list[SourceReference] = []
        seen_ref_ids: set[str] = set()
        for item in lineage:
            for ref in item.source_refs:
                if ref.source_id not in seen_ref_ids:
                    all_refs.append(ref)
                    seen_ref_ids.add(ref.source_id)

        return ProvenanceChain(
            record_id=record_id,
            domain=current.domain,
            lineage=lineage,
            all_source_refs=all_refs,
        )

    def get_domain_stats(self) -> dict[str, dict[str, int]]:
        stats: dict[str, dict[str, int]] = {}
        for domain, records in self._domains.items():
            stats[domain.value] = {
                "total": len(records),
                "verified": sum(
                    1
                    for r in records.values()
                    if r.verification_status == VerificationStatus.VERIFIED
                ),
                "unverified": sum(
                    1
                    for r in records.values()
                    if r.verification_status == VerificationStatus.UNVERIFIED
                ),
                "superseded": sum(
                    1
                    for r in records.values()
                    if r.verification_status == VerificationStatus.SUPERSEDED
                ),
            }
        return stats
