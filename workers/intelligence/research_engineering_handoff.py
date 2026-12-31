"""Research-to-Engineering Handoff Service (PR IA-16).

Coordinates structured handoffs from DscvrySrch to ENVIOR engineering knowledge
and ENVIOR-initiated requests for additional research back to DscvrySrch:
- Enforces source/evidence traceability and SHA-256 evidence preservation.
- Prevents unverified claims from being automatically promoted to engineering knowledge.
- Tracks handoff lifecycle status, bounded retries, and dead-lettering on exhaustion.
- Supports end-to-end round-trip fulfillment of ENVIOR research requests.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from packages.common_models.research_engineering_handoff import (
    AdditionalResearchRequest,
    HandoffAttemptRecord,
    HandoffLifecycleStatus,
    HandoffReceipt,
    HandoffRecord,
    ProductIdentifier,
    ResearchRequestStatus,
    ResearchToEngineeringHandoff,
    ValidationStatus,
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


class HandoffNotFoundError(KeyError):
    """Raised when a handoff ID is not found."""


class ResearchRequestNotFoundError(KeyError):
    """Raised when a research request ID is not found."""


class HandoffDeliveryError(RuntimeError):
    """Raised by a delivery hook when downstream delivery fails."""

    def __init__(self, message: str, *, retriable: bool = True) -> None:
        super().__init__(message)
        self.retriable = retriable


DeliveryHook = Callable[[HandoffRecord], None]


class ResearchEngineeringHandoffService:
    """Manages DscvrySrch <-> ENVIOR handoffs, verification gates, retries, and requests."""

    def __init__(
        self,
        *,
        min_promotion_confidence: float = 0.7,
        default_max_retries: int = 3,
    ) -> None:
        if not 0.0 <= min_promotion_confidence <= 1.0:
            raise ValueError("min_promotion_confidence must be between 0.0 and 1.0")
        if default_max_retries < 0:
            raise ValueError("default_max_retries must be >= 0")

        self.min_promotion_confidence = min_promotion_confidence
        self.default_max_retries = default_max_retries
        self._handoffs: dict[str, HandoffRecord] = {}
        self._research_requests: dict[str, AdditionalResearchRequest] = {}

    def evaluate_promotion_eligibility(
        self,
        handoff: ResearchToEngineeringHandoff,
    ) -> tuple[bool, str | None]:
        """Determine whether a handoff may be automatically promoted to engineering knowledge.

        Unverified claims, unverified findings, low confidence, or unresolved
        high-severity contradictions block automatic promotion.
        """
        if handoff.validation_status != ValidationStatus.VALIDATED:
            return (
                False,
                f"Validation status is {handoff.validation_status.value!r}; "
                "only 'validated' handoffs may be auto-promoted.",
            )

        if handoff.confidence < self.min_promotion_confidence:
            return (
                False,
                f"Confidence {handoff.confidence:.2f} is below minimum promotion "
                f"threshold {self.min_promotion_confidence:.2f}.",
            )

        unverified_evidence = [e.evidence_id for e in handoff.evidence if not e.verified]
        if unverified_evidence:
            return (
                False,
                f"Contains unverified evidence claims: {', '.join(unverified_evidence)}.",
            )

        unverified_findings = [f.finding_id for f in handoff.findings if not f.verified]
        if unverified_findings:
            return (
                False,
                f"Contains unverified findings: {', '.join(unverified_findings)}.",
            )

        unresolved_high = [
            c.contradiction_id
            for c in handoff.contradictions
            if c.severity == "high" and not c.resolved
        ]
        if unresolved_high:
            return (
                False,
                f"Contains unresolved high-severity contradictions: {', '.join(unresolved_high)}.",
            )

        return True, None

    def submit_handoff(
        self,
        handoff: ResearchToEngineeringHandoff,
        *,
        auto_promote: bool = True,
        max_retries: int | None = None,
        delivery_hook: DeliveryHook | None = None,
    ) -> HandoffReceipt:
        """Submit a structured DscvrySrch -> ENVIOR research handoff."""
        if handoff.source_product == handoff.destination_product:
            raise ValueError("source_product and destination_product must differ")

        digest = handoff.compute_evidence_digest()
        record = HandoffRecord(
            handoff=handoff,
            status=HandoffLifecycleStatus.VALIDATING,
            evidence_digest=digest,
            max_retries=self.default_max_retries if max_retries is None else max_retries,
        )
        self._handoffs[record.handoff_id] = record
        return self._process_attempt(record, auto_promote=auto_promote, delivery_hook=delivery_hook)

    def retry_handoff(
        self,
        handoff_id: str,
        *,
        auto_promote: bool = True,
        delivery_hook: DeliveryHook | None = None,
    ) -> HandoffReceipt:
        """Retry a handoff that is currently in RETRYING or FAILED state."""
        record = self.get_handoff(handoff_id)
        if record.status in {
            HandoffLifecycleStatus.PROMOTED,
            HandoffLifecycleStatus.ACCEPTED,
        }:
            return self._build_receipt(record, "Handoff already completed; no retry needed.")

        if record.status == HandoffLifecycleStatus.DEAD_LETTERED:
            return self._build_receipt(
                record,
                "Handoff is dead-lettered after exhausting max retries.",
            )

        if record.retry_count >= record.max_retries:
            record.status = HandoffLifecycleStatus.DEAD_LETTERED
            record.updated_at = _utcnow()
            return self._build_receipt(
                record,
                "Handoff moved to dead-letter queue after reaching max retries.",
            )

        record.retry_count += 1
        return self._process_attempt(record, auto_promote=auto_promote, delivery_hook=delivery_hook)

    def _process_attempt(
        self,
        record: HandoffRecord,
        *,
        auto_promote: bool,
        delivery_hook: DeliveryHook | None,
    ) -> HandoffReceipt:
        attempt_number = len(record.attempts) + 1
        now = _utcnow()

        if delivery_hook is not None:
            try:
                delivery_hook(record)
            except HandoffDeliveryError as exc:
                retriable = exc.retriable and record.retry_count < record.max_retries
                next_status = (
                    HandoffLifecycleStatus.RETRYING
                    if retriable
                    else HandoffLifecycleStatus.DEAD_LETTERED
                    if exc.retriable
                    else HandoffLifecycleStatus.FAILED
                )
                record.status = next_status
                record.updated_at = now
                record.attempts.append(
                    HandoffAttemptRecord(
                        attempt_number=attempt_number,
                        timestamp=now,
                        status=next_status,
                        error_message=str(exc),
                        retriable=retriable,
                    )
                )
                return self._build_receipt(record, f"Delivery failed: {exc}")
            except Exception as exc:  # pragma: no cover - defensive fallback
                next_status = (
                    HandoffLifecycleStatus.RETRYING
                    if record.retry_count < record.max_retries
                    else HandoffLifecycleStatus.DEAD_LETTERED
                )
                record.status = next_status
                record.updated_at = now
                record.attempts.append(
                    HandoffAttemptRecord(
                        attempt_number=attempt_number,
                        timestamp=now,
                        status=next_status,
                        error_message=str(exc),
                        retriable=next_status == HandoffLifecycleStatus.RETRYING,
                    )
                )
                return self._build_receipt(record, f"Unexpected delivery error: {exc}")

        eligible, reason = self.evaluate_promotion_eligibility(record.handoff)
        if auto_promote and eligible:
            record.promoted_to_engineering_knowledge = True
            record.promotion_rejection_reason = None
            record.status = HandoffLifecycleStatus.PROMOTED
            message = "Validated research handoff accepted and promoted to engineering knowledge."
        else:
            record.promoted_to_engineering_knowledge = False
            record.promotion_rejection_reason = reason if auto_promote else "auto_promote disabled"
            record.status = HandoffLifecycleStatus.ACCEPTED
            message = (
                f"Research handoff accepted with evidence preserved, but not promoted: "
                f"{record.promotion_rejection_reason}"
            )

        record.updated_at = now
        record.attempts.append(
            HandoffAttemptRecord(
                attempt_number=attempt_number,
                timestamp=now,
                status=record.status,
                error_message=None,
                retriable=False,
            )
        )
        return self._build_receipt(record, message)

    def _build_receipt(self, record: HandoffRecord, message: str) -> HandoffReceipt:
        return HandoffReceipt(
            handoff_id=record.handoff_id,
            request_id=record.handoff.request_id,
            status=record.status,
            promoted_to_engineering_knowledge=record.promoted_to_engineering_knowledge,
            promotion_rejection_reason=record.promotion_rejection_reason,
            evidence_digest=record.evidence_digest,
            retry_count=record.retry_count,
            message=message,
        )

    def get_handoff(self, handoff_id: str) -> HandoffRecord:
        """Retrieve a handoff record by ID."""
        if handoff_id not in self._handoffs:
            raise HandoffNotFoundError(f"Handoff {handoff_id!r} not found")
        return self._handoffs[handoff_id]

    def list_handoffs(
        self,
        *,
        status: HandoffLifecycleStatus | None = None,
        source_product: ProductIdentifier | None = None,
        promoted_only: bool = False,
    ) -> list[HandoffRecord]:
        """List handoffs with optional filters."""
        records = list(self._handoffs.values())
        if status is not None:
            records = [r for r in records if r.status == status]
        if source_product is not None:
            records = [r for r in records if r.handoff.source_product == source_product]
        if promoted_only:
            records = [r for r in records if r.promoted_to_engineering_knowledge]
        return records

    def verify_evidence_integrity(self, handoff_id: str) -> bool:
        """Verify that preserved sources, evidence, and findings match the stored digest."""
        record = self.get_handoff(handoff_id)
        return record.handoff.compute_evidence_digest() == record.evidence_digest

    def request_additional_research(
        self,
        request: AdditionalResearchRequest,
    ) -> AdditionalResearchRequest:
        """Register an ENVIOR request for additional research from DscvrySrch."""
        if (
            request.parent_handoff_id is not None
            and request.parent_handoff_id not in self._handoffs
        ):
            raise HandoffNotFoundError(f"Parent handoff {request.parent_handoff_id!r} not found")
        self._research_requests[request.request_id] = request
        return request

    def get_research_request(self, request_id: str) -> AdditionalResearchRequest:
        """Retrieve a research request by ID."""
        if request_id not in self._research_requests:
            raise ResearchRequestNotFoundError(f"Research request {request_id!r} not found")
        return self._research_requests[request_id]

    def list_research_requests(
        self,
        *,
        status: ResearchRequestStatus | None = None,
    ) -> list[AdditionalResearchRequest]:
        """List ENVIOR-to-DscvrySrch research requests."""
        requests = list(self._research_requests.values())
        if status is not None:
            requests = [r for r in requests if r.status == status]
        return requests

    def fulfill_research_request(
        self,
        request_id: str,
        handoff: ResearchToEngineeringHandoff,
        *,
        auto_promote: bool = True,
        delivery_hook: DeliveryHook | None = None,
    ) -> HandoffReceipt:
        """Fulfill an ENVIOR research request with a DscvrySrch handoff."""
        req = self.get_research_request(request_id)
        linked_handoff = handoff.model_copy(update={"request_id": req.request_id})
        receipt = self.submit_handoff(
            linked_handoff,
            auto_promote=auto_promote,
            delivery_hook=delivery_hook,
        )
        if receipt.status in {HandoffLifecycleStatus.ACCEPTED, HandoffLifecycleStatus.PROMOTED}:
            req.status = ResearchRequestStatus.FULFILLED
            req.fulfilled_handoff_id = receipt.handoff_id
        else:
            req.status = ResearchRequestStatus.FAILED
        req.updated_at = _utcnow()
        return receipt
