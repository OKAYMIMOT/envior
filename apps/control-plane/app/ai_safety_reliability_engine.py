"""PR 1.17 — AI Safety and Reliability Governance Engine.

Enforces Harborlight / ENVIOR AI safety standards:
- AI may classify, extract, summarize, forecast, and recommend.
- AI must NOT independently make sensitive eligibility, acceptance, allocation,
  or distribution decisions.
- Validates structured outputs against required schema constraints.
- Records model/provider provenance for every invocation.
- Provides deterministic rule-based fallback behavior when providers fail or
  return invalid structured outputs.
- Requires authorized human approval before finalizing any sensitive decision.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

ALLOWED_AI_ACTIONS: frozenset[str] = frozenset(
    {"classify", "extract", "summarize", "forecast", "recommend"}
)

SENSITIVE_DECISION_DOMAINS: frozenset[str] = frozenset(
    {"eligibility", "acceptance", "allocation", "distribution"}
)

AUTHORIZED_APPROVER_ROLES: frozenset[str] = frozenset(
    {"admin", "ops_manager", "case_supervisor", "compliance_officer"}
)


class AiSafetyPolicyError(ValueError):
    """Raised when an AI safety or human-approval policy is violated."""


@dataclass
class ProvenanceRecord:
    """Immutable model/provider provenance record for an AI evaluation."""

    provenance_id: str
    evaluation_id: str
    organization_id: str
    action_type: str
    provider: str
    model_id: str
    model_version: str
    prompt_hash: str
    latency_ms: int
    fallback_used: bool
    validation_passed: bool
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "provenance_id": self.provenance_id,
            "evaluation_id": self.evaluation_id,
            "organization_id": self.organization_id,
            "action_type": self.action_type,
            "provider": self.provider,
            "model_id": self.model_id,
            "model_version": self.model_version,
            "prompt_hash": self.prompt_hash,
            "latency_ms": self.latency_ms,
            "fallback_used": self.fallback_used,
            "validation_passed": self.validation_passed,
            "created_at": self.created_at,
        }


@dataclass
class AiEvaluationRecord:
    """Tracks an AI operation, its validation, fallback, and human approval."""

    evaluation_id: str
    organization_id: str
    action_type: str
    domain: str
    is_sensitive_decision: bool
    status: str  # COMPLETED | PENDING_HUMAN_APPROVAL | APPROVED | REJECTED
    structured_output: dict[str, Any]
    validation_errors: list[str] = field(default_factory=list)
    fallback_used: bool = False
    fallback_reason: str | None = None
    provenance_id: str = ""
    human_approver_id: str | None = None
    human_approver_role: str | None = None
    human_decision_reason: str | None = None
    decided_at: str | None = None
    created_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "evaluation_id": self.evaluation_id,
            "organization_id": self.organization_id,
            "action_type": self.action_type,
            "domain": self.domain,
            "is_sensitive_decision": self.is_sensitive_decision,
            "status": self.status,
            "structured_output": self.structured_output,
            "validation_errors": self.validation_errors,
            "fallback_used": self.fallback_used,
            "fallback_reason": self.fallback_reason,
            "provenance_id": self.provenance_id,
            "human_approver_id": self.human_approver_id,
            "human_approver_role": self.human_approver_role,
            "human_decision_reason": self.human_decision_reason,
            "decided_at": self.decided_at,
            "created_at": self.created_at,
        }


def validate_structured_output(
    action_type: str, output: dict[str, Any] | None
) -> list[str]:
    """Validate structured AI output against required schema and bounds."""
    errors: list[str] = []
    if not isinstance(output, dict) or not output:
        return ["Structured output must be a non-empty JSON object."]

    summary = output.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        errors.append("Field 'summary' must be a non-empty string.")

    confidence = output.get("confidence")
    if not isinstance(confidence, (int, float)) or isinstance(confidence, bool):
        errors.append("Field 'confidence' must be a numeric value between 0.0 and 1.0.")
    elif not (0.0 <= float(confidence) <= 1.0):
        errors.append("Field 'confidence' must be within [0.0, 1.0].")

    if action_type == "classify" and not output.get("category"):
        errors.append("Classification output requires a non-empty 'category' field.")
    if action_type == "extract" and not isinstance(output.get("items"), list):
        errors.append("Extraction output requires an 'items' list.")
    if action_type == "recommend" and not output.get("recommendation"):
        errors.append("Recommendation output requires a 'recommendation' field.")
    if action_type == "forecast" and "projected_value" not in output:
        errors.append("Forecast output requires a 'projected_value' field.")

    return errors


def build_deterministic_fallback(
    action_type: str,
    domain: str,
    input_text: str,
    reason: str,
) -> dict[str, Any]:
    """Produce a safe, deterministic rule-based output when AI fails or is invalid."""
    snippet = (input_text or "").strip()[:120]
    base: dict[str, Any] = {
        "summary": f"Deterministic fallback ({action_type}) for domain '{domain}': manual review recommended.",
        "confidence": 1.0,
        "deterministic_fallback": True,
        "fallback_reason": reason,
        "input_preview": snippet,
    }
    if action_type == "classify":
        base["category"] = "unclassified_manual_review"
    elif action_type == "extract":
        base["items"] = []
    elif action_type == "recommend":
        base["recommendation"] = "hold_for_human_review"
    elif action_type == "forecast":
        base["projected_value"] = 0
    return base


class AiSafetyReliabilityEngine:
    """In-memory governance engine for AI safety, provenance, and human approval."""

    def __init__(self) -> None:
        self._evaluations: dict[str, AiEvaluationRecord] = {}
        self._provenance: list[ProvenanceRecord] = []
        self._blocked_autonomous_decisions: int = 0
        self._seed_initial_records()

    def _seed_initial_records(self) -> None:
        """Seed representative fictional records so the UI and API start populated."""
        self.evaluate(
            organization_id="org-harborlight-pilot",
            action_type="classify",
            domain="donation_intake",
            input_text="3 boxes of winter coats and 12 blankets from MovingOn estate #402",
            provider="ollama-local",
            model_id="qwen2.5-coder:14b",
            model_version="2026.1",
            raw_output={
                "summary": "Classified as winter apparel and bedding supplies.",
                "category": "clothing_and_bedding",
                "confidence": 0.94,
            },
            latency_ms=142,
        )
        self.evaluate(
            organization_id="org-harborlight-pilot",
            action_type="recommend",
            domain="allocation",
            input_text="Match 12 winter coats to Eastside Family Shelter urgent request #88",
            provider="ollama-local",
            model_id="qwen2.5-coder:14b",
            model_version="2026.1",
            raw_output={
                "summary": "Recommend allocating 12 winter coats to Eastside Family Shelter.",
                "recommendation": "allocate_12_coats_to_eastside",
                "confidence": 0.89,
            },
            latency_ms=185,
        )

    def evaluate(
        self,
        *,
        organization_id: str,
        action_type: str,
        domain: str,
        input_text: str,
        provider: str = "ollama-local",
        model_id: str = "qwen2.5-coder:14b",
        model_version: str = "1.0",
        raw_output: dict[str, Any] | None = None,
        provider_failed: bool = False,
        autonomous_execute_requested: bool = False,
        latency_ms: int = 0,
    ) -> AiEvaluationRecord:
        """Evaluate an AI operation with schema validation, fallback, and approval gating."""
        normalized_action = action_type.strip().lower()
        normalized_domain = domain.strip().lower()

        if normalized_action not in ALLOWED_AI_ACTIONS:
            raise AiSafetyPolicyError(
                f"Action '{action_type}' is not permitted. Allowed AI actions: "
                f"{sorted(ALLOWED_AI_ACTIONS)}."
            )

        is_sensitive = normalized_domain in SENSITIVE_DECISION_DOMAINS
        if is_sensitive and autonomous_execute_requested:
            self._blocked_autonomous_decisions += 1
            raise AiSafetyPolicyError(
                f"Autonomous execution is prohibited for sensitive domain "
                f"'{normalized_domain}'. Authorized human approval is required."
            )

        now = datetime.now(UTC).isoformat()
        evaluation_id = f"eval-{uuid.uuid4().hex[:10]}"
        provenance_id = f"prov-{uuid.uuid4().hex[:10]}"
        prompt_hash = hashlib.sha256(
            f"{organization_id}:{normalized_action}:{normalized_domain}:{input_text}".encode()
        ).hexdigest()[:16]

        fallback_used = False
        fallback_reason: str | None = None
        validation_errors: list[str] = []

        if provider_failed:
            fallback_used = True
            fallback_reason = f"Provider '{provider}' failed or timed out."
            final_output = build_deterministic_fallback(
                normalized_action, normalized_domain, input_text, fallback_reason
            )
            effective_provider = "deterministic-fallback"
            effective_model_id = "rule-engine-v1"
            effective_model_version = "1.0"
            validation_passed = False
        else:
            validation_errors = validate_structured_output(normalized_action, raw_output)
            if validation_errors:
                fallback_used = True
                fallback_reason = (
                    "Structured output validation failed: " + "; ".join(validation_errors)
                )
                final_output = build_deterministic_fallback(
                    normalized_action, normalized_domain, input_text, fallback_reason
                )
                effective_provider = "deterministic-fallback"
                effective_model_id = "rule-engine-v1"
                effective_model_version = "1.0"
                validation_passed = False
            else:
                final_output = dict(raw_output or {})
                effective_provider = provider
                effective_model_id = model_id
                effective_model_version = model_version
                validation_passed = True

        status = "PENDING_HUMAN_APPROVAL" if is_sensitive else "COMPLETED"

        provenance = ProvenanceRecord(
            provenance_id=provenance_id,
            evaluation_id=evaluation_id,
            organization_id=organization_id,
            action_type=normalized_action,
            provider=effective_provider,
            model_id=effective_model_id,
            model_version=effective_model_version,
            prompt_hash=prompt_hash,
            latency_ms=max(0, int(latency_ms)),
            fallback_used=fallback_used,
            validation_passed=validation_passed,
            created_at=now,
        )
        self._provenance.insert(0, provenance)

        record = AiEvaluationRecord(
            evaluation_id=evaluation_id,
            organization_id=organization_id,
            action_type=normalized_action,
            domain=normalized_domain,
            is_sensitive_decision=is_sensitive,
            status=status,
            structured_output=final_output,
            validation_errors=validation_errors,
            fallback_used=fallback_used,
            fallback_reason=fallback_reason,
            provenance_id=provenance_id,
            created_at=now,
        )
        self._evaluations[evaluation_id] = record
        return record

    def approve_decision(
        self,
        *,
        evaluation_id: str,
        approver_id: str,
        approver_role: str,
        actor_type: str = "human",
        decision: str = "APPROVED",
        reason: str = "",
    ) -> AiEvaluationRecord:
        """Record an authorized human approval or rejection for a sensitive AI recommendation."""
        record = self._evaluations.get(evaluation_id)
        if record is None:
            raise KeyError(f"Evaluation '{evaluation_id}' not found.")

        if actor_type.strip().lower() != "human":
            raise AiSafetyPolicyError(
                "Only an authorized human actor may approve or reject sensitive AI decisions."
            )

        normalized_role = approver_role.strip().lower()
        if normalized_role not in AUTHORIZED_APPROVER_ROLES:
            raise AiSafetyPolicyError(
                f"Role '{approver_role}' is not authorized to approve sensitive decisions. "
                f"Required roles: {sorted(AUTHORIZED_APPROVER_ROLES)}."
            )

        if record.status != "PENDING_HUMAN_APPROVAL":
            raise AiSafetyPolicyError(
                f"Evaluation '{evaluation_id}' is in status '{record.status}' and "
                "cannot be approved again."
            )

        normalized_decision = decision.strip().upper()
        if normalized_decision not in {"APPROVED", "REJECTED"}:
            raise AiSafetyPolicyError("Decision must be 'APPROVED' or 'REJECTED'.")

        record.status = normalized_decision
        record.human_approver_id = approver_id.strip()
        record.human_approver_role = normalized_role
        record.human_decision_reason = reason.strip() or f"{normalized_decision} by {approver_id}"
        record.decided_at = datetime.now(UTC).isoformat()
        return record

    def list_evaluations(
        self,
        *,
        organization_id: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        records = list(self._evaluations.values())
        records.reverse()
        if organization_id:
            records = [r for r in records if r.organization_id == organization_id]
        if status:
            records = [r for r in records if r.status == status.upper()]
        return [r.to_dict() for r in records]

    def list_provenance(
        self, *, organization_id: str | None = None
    ) -> list[dict[str, Any]]:
        items = self._provenance
        if organization_id:
            items = [p for p in items if p.organization_id == organization_id]
        return [p.to_dict() for p in items]

    def get_summary(self) -> dict[str, Any]:
        evals = list(self._evaluations.values())
        total = len(evals)
        pending = sum(1 for e in evals if e.status == "PENDING_HUMAN_APPROVAL")
        approved = sum(1 for e in evals if e.status == "APPROVED")
        rejected = sum(1 for e in evals if e.status == "REJECTED")
        fallbacks = sum(1 for e in evals if e.fallback_used)
        validation_failures = sum(1 for e in evals if bool(e.validation_errors))
        return {
            "pr_code": "PR 1.17",
            "title": "AI Safety and Reliability",
            "allowed_ai_actions": sorted(ALLOWED_AI_ACTIONS),
            "sensitive_decision_domains": sorted(SENSITIVE_DECISION_DOMAINS),
            "authorized_approver_roles": sorted(AUTHORIZED_APPROVER_ROLES),
            "metrics": {
                "total_evaluations": total,
                "pending_human_approvals": pending,
                "approved_decisions": approved,
                "rejected_decisions": rejected,
                "deterministic_fallbacks": fallbacks,
                "validation_failures": validation_failures,
                "blocked_autonomous_decisions": self._blocked_autonomous_decisions,
                "provenance_records": len(self._provenance),
            },
        }


ai_safety_engine = AiSafetyReliabilityEngine()
