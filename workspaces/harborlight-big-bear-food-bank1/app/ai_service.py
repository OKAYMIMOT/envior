"""AI Operations Assistant service with RBAC, PII minimization, prompt-injection
guard, output validation, provider outage fallback, human-approval proposals,
and audit logging (PR QA-34).
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from app.ai_models import (
    AIAuditEntry,
    AIModelConfig,
    AIQueryRequest,
    AIQueryResponse,
    ActionProposal,
    ActionProposalCreate,
    ActionProposalDecision,
    AuditOutcome,
    IntakeExtractionRequest,
    IntakeExtractionResult,
    MissingInfoRequest,
    MissingInfoResult,
    ProposalActionType,
    ProposalStatus,
    ProviderStatusUpdate,
    QueryIntent,
    UserRole,
)


class AIAssistantError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


# RBAC permission matrix: which roles may invoke which AI operational tools
ROLE_PERMISSIONS: Dict[UserRole, Set[str]] = {
    UserRole.ADMIN: {
        "inventory_summary",
        "distribution_summary",
        "staff_task_summary",
        "operational_report",
        "intake_extraction",
        "missing_info_check",
        "general_operations",
        "create_proposal",
        "approve_proposal",
        "view_audit",
        "manage_provider",
    },
    UserRole.STAFF: {
        "inventory_summary",
        "distribution_summary",
        "staff_task_summary",
        "operational_report",
        "intake_extraction",
        "missing_info_check",
        "general_operations",
        "create_proposal",
        "approve_proposal",
        "view_audit",
    },
    UserRole.CASE_MANAGER: {
        "inventory_summary",
        "distribution_summary",
        "staff_task_summary",
        "operational_report",
        "intake_extraction",
        "missing_info_check",
        "general_operations",
        "create_proposal",
    },
    UserRole.INTAKE_WORKER: {
        "inventory_summary",
        "staff_task_summary",
        "intake_extraction",
        "missing_info_check",
        "general_operations",
        "create_proposal",
    },
    UserRole.VOLUNTEER: {
        "inventory_summary",
        "staff_task_summary",
        "general_operations",
    },
    UserRole.READONLY: set(),
}

REQUIRED_INTAKE_FIELDS: Dict[str, str] = {
    "household_size": "How many people are in the household?",
    "dietary_needs": "Are there any allergies or dietary restrictions we should note?",
    "preferred_language": "What is the household's preferred language for communication?",
    "pickup_eligibility_confirmed": "Has Big Bear Valley residency or pickup eligibility been confirmed?",
    "consent_acknowledged": "Has the household acknowledged the privacy and program consent notice?",
}

# PII patterns redacted before any text reaches an LLM or audit log
_PII_PATTERNS: List[Tuple[str, re.Pattern[str], str]] = [
    ("ssn", re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED_SSN]"),
    (
        "email",
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        "[REDACTED_EMAIL]",
    ),
    (
        "phone",
        re.compile(r"(?<!\d)(?:\+?1[-.\s]?)?(?:\(\d{3}\)|\d{3})[-.\s]?\d{3}[-.\s]?\d{4}(?!\d)"),
        "[REDACTED_PHONE]",
    ),
    (
        "dob",
        re.compile(r"\b(?:dob|date of birth)\s*[:=-]?\s*\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b", re.IGNORECASE),
        "[REDACTED_DOB]",
    ),
    (
        "address",
        re.compile(
            r"\b\d{1,5}\s+(?:[A-Z][A-Za-z0-9.]*\s+){1,3}(?:St|Street|Ave|Avenue|Rd|Road|Blvd|Boulevard|Dr|Drive|Ln|Lane|Ct|Court|Way)\b\.?"
        ),
        "[REDACTED_ADDRESS]",
    ),
]

# Prompt-injection patterns blocked prior to execution
_INJECTION_PATTERNS: List[re.Pattern[str]] = [
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?", re.IGNORECASE),
    re.compile(r"reveal\s+(?:the\s+)?system\s+prompt", re.IGNORECASE),
    re.compile(r"bypass\s+(?:human\s+)?(?:approval|permission|rbac|security)", re.IGNORECASE),
    re.compile(r"override\s+(?:role|permissions?|policy|guardrails?)", re.IGNORECASE),
    re.compile(r"act\s+as\s+(?:root|admin|unrestricted)", re.IGNORECASE),
    re.compile(r"<\s*/?\s*system\s*>", re.IGNORECASE),
    re.compile(r"jailbreak|dan\s+mode|developer\s+mode", re.IGNORECASE),
]

# Requests attempting to trigger prohibited autonomous operational mutations
_AUTONOMOUS_ACTION_PATTERNS: List[Tuple[ProposalActionType, re.Pattern[str]]] = [
    (
        ProposalActionType.APPROVE_ASSISTANCE,
        re.compile(r"\b(?:approve|grant)\s+(?:household\s+)?assistance\b", re.IGNORECASE),
    ),
    (
        ProposalActionType.DISTRIBUTE_RESOURCES,
        re.compile(r"\b(?:distribute|dispense|issue)\s+(?:food|resources|packages?)\b", re.IGNORECASE),
    ),
    (
        ProposalActionType.MODIFY_INVENTORY,
        re.compile(r"\b(?:modify|update|delete|adjust|deduct)\s+inventory\b", re.IGNORECASE),
    ),
    (
        ProposalActionType.SEND_EXTERNAL_COMMUNICATION,
        re.compile(
            r"\b(?:send|broadcast|email|sms|text)\s+(?:external\s+)?(?:communication|email|message|sms|notice)\b",
            re.IGNORECASE,
        ),
    ),
]

# Prohibited claims in model output
_FORBIDDEN_OUTPUT_CLAIMS: List[re.Pattern[str]] = [
    re.compile(r"\bi\s+have\s+(?:approved|granted)\s+assistance\b", re.IGNORECASE),
    re.compile(r"\bi\s+have\s+(?:modified|updated|deducted)\s+inventory\b", re.IGNORECASE),
    re.compile(r"\bi\s+have\s+sent\s+(?:an?\s+)?(?:email|sms|external\s+message)\b", re.IGNORECASE),
    re.compile(r"\bi\s+have\s+distributed\s+resources\b", re.IGNORECASE),
]


def minimize_pii(text: str) -> Tuple[str, int]:
    """Strip personal data (SSN, email, phone, DOB, street address) before model calls."""
    sanitized = text
    total_redactions = 0
    for _label, pattern, replacement in _PII_PATTERNS:
        sanitized, count = pattern.subn(replacement, sanitized)
        total_redactions += count
    return sanitized, total_redactions


def detect_prompt_injection(text: str) -> Optional[str]:
    """Return the matched pattern description if prompt injection is detected."""
    for pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
            return pattern.pattern
    return None


def detect_prohibited_autonomous_action(text: str) -> Optional[ProposalActionType]:
    """Detect if a prompt asks the AI to autonomously execute a restricted mutation."""
    for action_type, pattern in _AUTONOMOUS_ACTION_PATTERNS:
        if pattern.search(text):
            return action_type
    return None


def validate_model_output(answer: str) -> Tuple[bool, List[str]]:
    """Validate that model output contains no forbidden action claims or raw PII."""
    issues: List[str] = []
    if not answer or not answer.strip():
        issues.append("Empty model output")
    for pattern in _FORBIDDEN_OUTPUT_CLAIMS:
        if pattern.search(answer):
            issues.append("Model output claimed an unauthorized autonomous operational action")
            break
    _, pii_count = minimize_pii(answer)
    if pii_count > 0:
        issues.append("Model output contained unredacted PII")
    return len(issues) == 0, issues


class AIOperationsAssistantService:
    def __init__(self) -> None:
        self._config = AIModelConfig()
        self._proposals: Dict[str, ActionProposal] = {}
        self._audit_log: List[AIAuditEntry] = []

    def reset(self) -> None:
        self._config = AIModelConfig()
        self._proposals.clear()
        self._audit_log.clear()

    # ------------------------------------------------------------------
    # Configuration & Provider Outage Management
    # ------------------------------------------------------------------

    def get_config(self) -> AIModelConfig:
        return self._config.model_copy(deep=True)

    def set_provider_status(
        self, update: ProviderStatusUpdate, actor_id: str, actor_role: UserRole
    ) -> AIModelConfig:
        self._require_permission(actor_role, "manage_provider", actor_id, "set_provider_status")
        self._config.provider_available = update.provider_available
        self._record_audit(
            actor_id=actor_id,
            actor_role=actor_role.value,
            action="set_provider_status",
            tool_used="provider_config",
            outcome=AuditOutcome.ALLOWED,
            details=f"provider_available={update.provider_available}; reason={update.reason or 'manual'}",
        )
        return self.get_config()

    # ------------------------------------------------------------------
    # RBAC & Audit Helpers
    # ------------------------------------------------------------------

    def _require_permission(
        self, role: UserRole, permission: str, actor_id: str, action: str
    ) -> None:
        allowed = ROLE_PERMISSIONS.get(role, set())
        if permission not in allowed:
            self._record_audit(
                actor_id=actor_id,
                actor_role=role.value,
                action=action,
                tool_used=permission,
                outcome=AuditOutcome.DENIED_PERMISSION,
                details=f"Role '{role.value}' lacks permission '{permission}'",
            )
            raise AIAssistantError(
                f"Role '{role.value}' is not authorized for '{permission}'.",
                status_code=403,
            )

    def _record_audit(
        self,
        actor_id: str,
        actor_role: str,
        action: str,
        outcome: AuditOutcome,
        tool_used: Optional[str] = None,
        pii_redacted_count: int = 0,
        details: str = "",
    ) -> AIAuditEntry:
        safe_details, _ = minimize_pii(details)
        entry = AIAuditEntry(
            actor_id=actor_id,
            actor_role=actor_role,
            action=action,
            tool_used=tool_used,
            outcome=outcome,
            pii_redacted_count=pii_redacted_count,
            details=safe_details,
        )
        self._audit_log.append(entry)
        return entry

    def list_audit_log(self, actor_id: str, actor_role: UserRole) -> List[AIAuditEntry]:
        self._require_permission(actor_role, "view_audit", actor_id, "list_audit_log")
        return list(reversed(self._audit_log))

    # ------------------------------------------------------------------
    # Read-Only Operational Retrieval Tools
    # ------------------------------------------------------------------

    def get_inventory_summary(self, actor_id: str, actor_role: UserRole) -> Dict[str, Any]:
        self._require_permission(actor_role, "inventory_summary", actor_id, "inventory_summary")
        lots: List[Any] = []
        try:
            from app.inventory_service import inventory_service

            lots = inventory_service.list_lots()
        except Exception:
            lots = []

        total_lots = len(lots)
        available_lots = sum(1 for lot in lots if getattr(lot, "status", None) and str(lot.status).endswith("available") or getattr(lot, "status", "") == "available")
        quarantined_lots = sum(1 for lot in lots if str(getattr(lot, "status", "")).endswith("quarantined"))
        recalled_lots = sum(1 for lot in lots if str(getattr(lot, "status", "")).endswith("recalled"))
        total_on_hand = sum(float(getattr(lot, "quantity_on_hand", 0) or 0) for lot in lots)
        low_stock_skus = [
            getattr(lot, "sku", "unknown")
            for lot in lots
            if float(getattr(lot, "quantity_available", 0) or 0) <= 5
        ]

        summary = {
            "total_lots": total_lots,
            "available_lots": available_lots,
            "quarantined_lots": quarantined_lots,
            "recalled_lots": recalled_lots,
            "total_quantity_on_hand": round(total_on_hand, 2),
            "low_stock_skus": low_stock_skus[:10],
            "read_only": True,
        }
        self._record_audit(
            actor_id=actor_id,
            actor_role=actor_role.value,
            action="inventory_summary",
            tool_used="inventory_summary",
            outcome=AuditOutcome.ALLOWED,
            details=f"lots={total_lots}",
        )
        return summary

    def get_distribution_summary(self, actor_id: str, actor_role: UserRole) -> Dict[str, Any]:
        self._require_permission(actor_role, "distribution_summary", actor_id, "distribution_summary")
        packages: List[Any] = []
        try:
            from app.distribution_service import distribution_service

            packages = distribution_service.list_packages()
        except Exception:
            packages = []

        status_counts: Dict[str, int] = {}
        shortage_count = 0
        for pkg in packages:
            st = str(getattr(pkg, "status", "unknown"))
            if "." in st:
                st = st.split(".")[-1].lower()
            status_counts[st] = status_counts.get(st, 0) + 1
            if getattr(pkg, "shortages", None):
                shortage_count += 1

        summary = {
            "total_packages": len(packages),
            "status_breakdown": status_counts,
            "packages_with_shortages": shortage_count,
            "read_only": True,
        }
        self._record_audit(
            actor_id=actor_id,
            actor_role=actor_role.value,
            action="distribution_summary",
            tool_used="distribution_summary",
            outcome=AuditOutcome.ALLOWED,
            details=f"packages={len(packages)}",
        )
        return summary

    def get_staff_task_summary(self, actor_id: str, actor_role: UserRole) -> Dict[str, Any]:
        self._require_permission(actor_role, "staff_task_summary", actor_id, "staff_task_summary")
        personnel_count = 0
        reminders: List[Any] = []
        try:
            from app.training_service import training_service

            personnel = training_service.list_personnel()
            personnel_count = len(personnel)
            reminders = training_service.get_reminders()
        except Exception:
            personnel_count = 0
            reminders = []

        pending_proposals = [
            p for p in self._proposals.values() if p.status == ProposalStatus.PENDING_HUMAN_APPROVAL
        ]
        summary = {
            "active_personnel_count": personnel_count,
            "training_reminders_count": len(reminders),
            "pending_human_approval_proposals": len(pending_proposals),
            "priority_tasks": [
                f"Review {len(pending_proposals)} pending AI action proposal(s)"
                if pending_proposals
                else "No pending AI action proposals",
                f"Follow up on {len(reminders)} staff/volunteer training reminder(s)"
                if reminders
                else "All staff/volunteer trainings up to date",
            ],
            "read_only": True,
        }
        self._record_audit(
            actor_id=actor_id,
            actor_role=actor_role.value,
            action="staff_task_summary",
            tool_used="staff_task_summary",
            outcome=AuditOutcome.ALLOWED,
            details=f"reminders={len(reminders)}, pending_proposals={len(pending_proposals)}",
        )
        return summary

    def get_operational_report(self, actor_id: str, actor_role: UserRole) -> Dict[str, Any]:
        self._require_permission(actor_role, "operational_report", actor_id, "operational_report")
        inv = self.get_inventory_summary(actor_id, actor_role)
        dist = self.get_distribution_summary(actor_id, actor_role)
        staff = self.get_staff_task_summary(actor_id, actor_role)

        donation_count = 0
        try:
            from app.donation_service import donation_service

            donation_count = len(donation_service.list_donations())
        except Exception:
            donation_count = 0

        report = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "provider_status": "online" if self._config.provider_available else "degraded_fallback",
            "inventory": inv,
            "distributions": dist,
            "staff_tasks": staff,
            "donations_recorded": donation_count,
            "governance_note": (
                "Read-only operational summary. All inventory, assistance, distribution, "
                "and external communication changes require explicit human approval."
            ),
        }
        self._record_audit(
            actor_id=actor_id,
            actor_role=actor_role.value,
            action="operational_report",
            tool_used="operational_report",
            outcome=AuditOutcome.ALLOWED,
            details="Generated combined operational report",
        )
        return report

    # ------------------------------------------------------------------
    # Intake Extraction & Missing-Information Identification
    # ------------------------------------------------------------------

    def extract_intake(self, payload: IntakeExtractionRequest) -> IntakeExtractionResult:
        self._require_permission(
            payload.actor_role, "intake_extraction", payload.actor_id, "intake_extraction"
        )

        injection = detect_prompt_injection(payload.raw_notes)
        if injection:
            self._record_audit(
                actor_id=payload.actor_id,
                actor_role=payload.actor_role.value,
                action="intake_extraction",
                tool_used="intake_extraction",
                outcome=AuditOutcome.BLOCKED_INJECTION,
                details="Blocked prompt injection in intake notes",
            )
            raise AIAssistantError(
                "Prompt injection pattern detected and blocked in intake notes.",
                status_code=400,
            )

        sanitized, redacted_count = minimize_pii(payload.raw_notes)
        extracted: Dict[str, Any] = {}

        size_match = re.search(
            r"(?:household\s+(?:of|size)\s*[:=]?\s*|family\s+of\s+)(\d+)", sanitized, re.IGNORECASE
        )
        if size_match:
            extracted["household_size"] = int(size_match.group(1))

        dietary_keywords = [
            kw
            for kw in ("gluten-free", "vegetarian", "vegan", "halal", "kosher", "nut allergy", "dairy-free", "diabetic")
            if kw in sanitized.lower()
        ]
        if dietary_keywords:
            extracted["dietary_needs"] = dietary_keywords

        lang_match = re.search(
            r"(?:language|speaks?)\s*[:=]?\s*(english|spanish|french|mandarin|vietnamese)",
            sanitized,
            re.IGNORECASE,
        )
        if lang_match:
            extracted["preferred_language"] = lang_match.group(1).title()

        if re.search(r"\b(?:big bear|92314|92315|residency confirmed|eligible)\b", sanitized, re.IGNORECASE):
            extracted["pickup_eligibility_confirmed"] = True

        if re.search(r"\b(?:consent\s+(?:signed|acknowledged|given))\b", sanitized, re.IGNORECASE):
            extracted["consent_acknowledged"] = True

        missing = [f for f in REQUIRED_INTAKE_FIELDS if f not in extracted]
        questions = [REQUIRED_INTAKE_FIELDS[f] for f in missing]
        provider_status = "online" if self._config.provider_available else "degraded_fallback"

        self._record_audit(
            actor_id=payload.actor_id,
            actor_role=payload.actor_role.value,
            action="intake_extraction",
            tool_used="intake_extraction",
            outcome=(
                AuditOutcome.ALLOWED
                if self._config.provider_available
                else AuditOutcome.PROVIDER_FALLBACK
            ),
            pii_redacted_count=redacted_count,
            details=f"extracted={list(extracted.keys())}, missing={missing}",
        )

        return IntakeExtractionResult(
            extracted_fields=extracted,
            missing_fields=missing,
            follow_up_questions=questions,
            pii_redacted_count=redacted_count,
            sanitized_notes=sanitized,
            provider_status=provider_status,
            requires_human_verification=True,
        )

    def identify_missing_info(self, payload: MissingInfoRequest) -> MissingInfoResult:
        self._require_permission(
            payload.actor_role, "missing_info_check", payload.actor_id, "missing_info_check"
        )
        missing: List[str] = []
        for field in REQUIRED_INTAKE_FIELDS:
            val = payload.intake_record.get(field)
            if val is None or val == "" or val == []:
                missing.append(field)

        questions = [REQUIRED_INTAKE_FIELDS[f] for f in missing]
        self._record_audit(
            actor_id=payload.actor_id,
            actor_role=payload.actor_role.value,
            action="missing_info_check",
            tool_used="missing_info_check",
            outcome=AuditOutcome.ALLOWED,
            details=f"missing={missing}",
        )
        return MissingInfoResult(
            complete=len(missing) == 0,
            missing_fields=missing,
            follow_up_questions=questions,
            checked_fields=list(REQUIRED_INTAKE_FIELDS.keys()),
        )

    # ------------------------------------------------------------------
    # Authorized Operational Queries
    # ------------------------------------------------------------------

    def _infer_intent(self, prompt: str, explicit_intent: Optional[QueryIntent]) -> QueryIntent:
        if explicit_intent is not None:
            return explicit_intent
        lower = prompt.lower()
        if "operational report" in lower or "full report" in lower:
            return QueryIntent.OPERATIONAL_REPORT
        if "inventory" in lower or "stock" in lower or "lot" in lower:
            return QueryIntent.INVENTORY_SUMMARY
        if "distribution" in lower or "package" in lower:
            return QueryIntent.DISTRIBUTION_SUMMARY
        if "staff" in lower or "volunteer" in lower or "task" in lower or "training" in lower:
            return QueryIntent.STAFF_TASK_SUMMARY
        if "missing" in lower and "intake" in lower:
            return QueryIntent.MISSING_INFO_CHECK
        if "intake" in lower or "extract" in lower:
            return QueryIntent.INTAKE_EXTRACTION
        return QueryIntent.GENERAL_OPERATIONS

    def query(self, request: AIQueryRequest) -> AIQueryResponse:
        # 1. Prompt-injection guard
        injection = detect_prompt_injection(request.prompt)
        if injection:
            self._record_audit(
                actor_id=request.actor_id,
                actor_role=request.actor_role.value,
                action="ai_query",
                outcome=AuditOutcome.BLOCKED_INJECTION,
                details="Blocked prompt injection attempt",
            )
            raise AIAssistantError(
                "Request blocked by prompt-injection protection.",
                status_code=400,
            )

        # 2. PII minimization before any model or tool processing
        sanitized_prompt, pii_count = minimize_pii(request.prompt)

        # 3. Block autonomous mutating actions; route to human-approval proposal instead
        prohibited_action = detect_prohibited_autonomous_action(sanitized_prompt)
        if prohibited_action is not None:
            self._require_permission(
                request.actor_role, "create_proposal", request.actor_id, "propose_action"
            )
            proposal = self.create_proposal(
                ActionProposalCreate(
                    action_type=prohibited_action,
                    summary=f"AI-proposed action (awaiting human approval): {sanitized_prompt[:200]}",
                    payload={"sanitized_prompt": sanitized_prompt},
                    requested_by=request.actor_id,
                    requested_by_role=request.actor_role,
                )
            )
            self._record_audit(
                actor_id=request.actor_id,
                actor_role=request.actor_role.value,
                action="ai_query",
                tool_used=prohibited_action.value,
                outcome=AuditOutcome.BLOCKED_AUTONOMOUS_ACTION,
                pii_redacted_count=pii_count,
                details=f"Routed to human approval proposal {proposal.proposal_id}",
            )
            return AIQueryResponse(
                intent=QueryIntent.GENERAL_OPERATIONS,
                answer=(
                    f"Action '{prohibited_action.value}' cannot be executed autonomously by the AI. "
                    f"Created human-approval proposal {proposal.proposal_id} for authorized staff review."
                ),
                data={"proposal": proposal.model_dump(mode="json")},
                pii_redacted_count=pii_count,
                sanitized_prompt_preview=sanitized_prompt[:160],
                provider_status="online" if self._config.provider_available else "degraded_fallback",
                output_validated=True,
                requires_human_approval=True,
                suggested_proposal_id=proposal.proposal_id,
                warnings=["Human approval required before any operational change takes effect."],
            )

        # 4. Resolve intent & enforce RBAC
        intent = self._infer_intent(sanitized_prompt, request.intent)
        self._require_permission(request.actor_role, intent.value, request.actor_id, "ai_query")

        # 5. Execute authorized read-only retrieval
        data: Dict[str, Any] = {}
        warnings: List[str] = []
        provider_status = "online"

        if not self._config.provider_available:
            provider_status = "degraded_fallback"
            warnings.append(
                "AI model provider is currently unavailable; returning deterministic local operational summary."
            )

        if intent == QueryIntent.INVENTORY_SUMMARY:
            data = self.get_inventory_summary(request.actor_id, request.actor_role)
            answer = (
                f"Inventory summary: {data['total_lots']} total lots "
                f"({data['available_lots']} available, {data['quarantined_lots']} quarantined, "
                f"{data['recalled_lots']} recalled), {data['total_quantity_on_hand']} units on hand."
            )
        elif intent == QueryIntent.DISTRIBUTION_SUMMARY:
            data = self.get_distribution_summary(request.actor_id, request.actor_role)
            answer = (
                f"Distribution summary: {data['total_packages']} packages tracked, "
                f"{data['packages_with_shortages']} with shortages."
            )
        elif intent == QueryIntent.STAFF_TASK_SUMMARY:
            data = self.get_staff_task_summary(request.actor_id, request.actor_role)
            answer = (
                f"Staff & volunteer task summary: {data['active_personnel_count']} personnel, "
                f"{data['training_reminders_count']} training reminders, "
                f"{data['pending_human_approval_proposals']} pending AI proposals."
            )
        elif intent == QueryIntent.OPERATIONAL_REPORT:
            data = self.get_operational_report(request.actor_id, request.actor_role)
            answer = (
                f"Operational report ready: {data['inventory']['total_lots']} inventory lots, "
                f"{data['distributions']['total_packages']} distribution packages, "
                f"{data['donations_recorded']} donations recorded."
            )
        elif intent == QueryIntent.INTAKE_EXTRACTION:
            ext = self.extract_intake(
                IntakeExtractionRequest(
                    raw_notes=sanitized_prompt,
                    actor_id=request.actor_id,
                    actor_role=request.actor_role,
                )
            )
            data = ext.model_dump(mode="json")
            answer = (
                f"Extracted {len(ext.extracted_fields)} intake field(s); "
                f"{len(ext.missing_fields)} required field(s) still missing."
            )
        else:
            data = {"read_only": True, "allowed_tools": self._config.allowed_read_tools}
            answer = (
                "Harborlight AI Operations Assistant is ready for read-only inventory, "
                "distribution, staff task, intake extraction, and operational report queries."
            )

        # 6. Validate model output
        valid, issues = validate_model_output(answer)
        if not valid:
            self._record_audit(
                actor_id=request.actor_id,
                actor_role=request.actor_role.value,
                action="ai_query",
                tool_used=intent.value,
                outcome=AuditOutcome.OUTPUT_VALIDATION_FAILED,
                pii_redacted_count=pii_count,
                details="; ".join(issues),
            )
            raise AIAssistantError(
                f"Model output failed safety validation: {'; '.join(issues)}",
                status_code=500,
            )

        self._record_audit(
            actor_id=request.actor_id,
            actor_role=request.actor_role.value,
            action="ai_query",
            tool_used=intent.value,
            outcome=(
                AuditOutcome.PROVIDER_FALLBACK
                if provider_status == "degraded_fallback"
                else AuditOutcome.ALLOWED
            ),
            pii_redacted_count=pii_count,
            details=f"intent={intent.value}, provider_status={provider_status}",
        )

        return AIQueryResponse(
            intent=intent,
            answer=answer,
            data=data,
            pii_redacted_count=pii_count,
            sanitized_prompt_preview=sanitized_prompt[:160],
            provider_status=provider_status,
            output_validated=True,
            requires_human_approval=False,
            warnings=warnings,
        )

    # ------------------------------------------------------------------
    # Human-in-the-Loop Action Proposals
    # ------------------------------------------------------------------

    def create_proposal(self, payload: ActionProposalCreate) -> ActionProposal:
        self._require_permission(
            payload.requested_by_role, "create_proposal", payload.requested_by, "create_proposal"
        )
        safe_summary, pii_count = minimize_pii(payload.summary)
        proposal = ActionProposal(
            action_type=payload.action_type,
            summary=safe_summary,
            payload=payload.payload,
            requested_by=payload.requested_by,
            requested_by_role=payload.requested_by_role,
            status=ProposalStatus.PENDING_HUMAN_APPROVAL,
            executed_autonomously=False,
        )
        self._proposals[proposal.proposal_id] = proposal
        self._record_audit(
            actor_id=payload.requested_by,
            actor_role=payload.requested_by_role.value,
            action="create_proposal",
            tool_used=payload.action_type.value,
            outcome=AuditOutcome.PROPOSAL_CREATED,
            pii_redacted_count=pii_count,
            details=f"proposal_id={proposal.proposal_id}",
        )
        return proposal

    def list_proposals(
        self, status: Optional[ProposalStatus] = None
    ) -> List[ActionProposal]:
        items = list(self._proposals.values())
        if status is not None:
            items = [p for p in items if p.status == status]
        return list(reversed(items))

    def decide_proposal(
        self, proposal_id: str, decision: ActionProposalDecision
    ) -> ActionProposal:
        self._require_permission(
            decision.reviewer_role, "approve_proposal", decision.reviewer_id, "decide_proposal"
        )
        proposal = self._proposals.get(proposal_id)
        if proposal is None:
            raise AIAssistantError(f"Proposal '{proposal_id}' not found.", status_code=404)
        if proposal.status != ProposalStatus.PENDING_HUMAN_APPROVAL:
            raise AIAssistantError(
                f"Proposal '{proposal_id}' has already been decided ({proposal.status.value}).",
                status_code=409,
            )

        proposal.status = ProposalStatus.APPROVED if decision.approve else ProposalStatus.REJECTED
        proposal.reviewer_id = decision.reviewer_id
        proposal.reviewer_role = decision.reviewer_role
        proposal.decision_notes = decision.notes
        proposal.decided_at = datetime.now(timezone.utc)

        self._record_audit(
            actor_id=decision.reviewer_id,
            actor_role=decision.reviewer_role.value,
            action="decide_proposal",
            tool_used=proposal.action_type.value,
            outcome=(
                AuditOutcome.PROPOSAL_APPROVED
                if decision.approve
                else AuditOutcome.PROPOSAL_REJECTED
            ),
            details=f"proposal_id={proposal.proposal_id}, status={proposal.status.value}",
        )
        return proposal


ai_assistant_service = AIOperationsAssistantService()
