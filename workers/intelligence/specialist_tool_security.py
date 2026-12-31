"""LM-13 — Tool Permissions, Isolation, and Approval Integration gateway.

Ensures specialist models cannot bypass agent permissions, routes all tool
execution through ENVIOR's CentralizedToolBroker, and enforces workspace
scoping, sandboxing/isolation, resource quotas, secret redaction, explicit
approval for sensitive actions, cancellation, and immutable audit logging.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from packages.agent_orchestration.tool_broker import CentralizedToolBroker
from packages.common_models.specialist_tool_security import (
    ApprovalDecisionStatus,
    ApprovalRequestRecord,
    IsolationProfile,
    QuotaUsageSnapshot,
    SecretRedactionReport,
    SensitiveActionCategory,
    SpecialistToolAuditRecord,
    SpecialistToolDecision,
    SpecialistToolExecutionResponse,
    SpecialistToolQuota,
    SpecialistToolRequest,
)
from packages.common_models.tool_broker import (
    ExecutionIdentity,
    ToolCategory,
    ToolInvocationRequest,
)

REDACTED_PLACEHOLDER = "[REDACTED]"

_SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "private_key_block",
        re.compile(
            r"-----BEGIN [A-Z0-9 ]+ PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]+ PRIVATE KEY-----"
        ),
    ),
    ("bearer_token", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]+=*")),
    ("openai_or_api_sk", re.compile(r"\bsk-[A-Za-z0-9]{16,}\b")),
    ("github_pat", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    (
        "kv_secret",
        re.compile(
            r"(?i)\b(api[_-]?key|secret[_-]?key|access[_-]?token|password|passwd|client[_-]?secret)\s*([:=])\s*['\"]?([^\s'\",;]+)['\"]?"
        ),
    ),
]

_DESTRUCTIVE_KEYWORDS = (
    "rm -rf",
    "del /f",
    "drop table",
    "truncate table",
    "force_push",
    "git push --force",
    "git reset --hard",
    "destroy",
    "wipe",
)

_PRODUCTION_KEYWORDS = ("prod", "production", "live-cluster", "deploy_prod")
_CREDENTIAL_KEYWORDS = ("rotate_key", "set_secret", "update_credentials", "iam_policy", "chmod 777")
_PUBLICATION_KEYWORDS = (
    "npm publish",
    "twine upload",
    "docker push",
    "publish_release",
    "gh release create",
)

_SANDBOX_REQUIRED_CATEGORIES = {
    ToolCategory.CODE_EXECUTION,
    ToolCategory.TESTING,
}


def redact_secrets(value: Any) -> tuple[Any, SecretRedactionReport]:
    """Recursively redact secrets from strings, dicts, and lists."""
    matched: set[str] = set()
    count = 0

    def _redact_str(text: str) -> str:
        nonlocal count
        result = text
        for pattern_name, regex in _SECRET_PATTERNS:
            if pattern_name == "kv_secret":

                def _kv_repl(match: re.Match[str], _name: str = pattern_name) -> str:
                    nonlocal count
                    count += 1
                    matched.add(_name)
                    return f"{match.group(1)}{match.group(2)}{REDACTED_PLACEHOLDER}"

                result = regex.sub(_kv_repl, result)
            else:
                result, n = regex.subn(REDACTED_PLACEHOLDER, result)
                if n > 0:
                    count += n
                    matched.add(pattern_name)
        return result

    def _walk(obj: Any) -> Any:
        if isinstance(obj, str):
            return _redact_str(obj)
        if isinstance(obj, dict):
            return {k: _walk(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [_walk(item) for item in obj]
        if isinstance(obj, tuple):
            return tuple(_walk(item) for item in obj)
        return obj

    redacted = _walk(value)
    return redacted, SecretRedactionReport(
        redacted_count=count,
        matched_patterns=sorted(matched),
    )


class SpecialistToolSecurityGateway:
    """Runtime security gateway wrapping ENVIOR's CentralizedToolBroker."""

    def __init__(
        self,
        broker: CentralizedToolBroker | None = None,
        quota: SpecialistToolQuota | None = None,
    ) -> None:
        self._broker = broker if broker is not None else CentralizedToolBroker()
        self._quota = quota if quota is not None else SpecialistToolQuota()
        self._approvals: dict[str, ApprovalRequestRecord] = {}
        self._audit_records: list[SpecialistToolAuditRecord] = []
        self._task_calls: dict[str, int] = {}
        self._agent_calls: dict[str, int] = {}
        self._task_spend: dict[str, float] = {}

    @property
    def broker(self) -> CentralizedToolBroker:
        return self._broker

    @property
    def quota(self) -> SpecialistToolQuota:
        return self._quota

    def _record_audit(
        self,
        request: SpecialistToolRequest,
        *,
        decision: SpecialistToolDecision,
        reason: str,
        invocation_id: str | None = None,
        approval_id: str | None = None,
        redaction_report: SecretRedactionReport | None = None,
        execution_status: Any = None,
        duration_ms: float = 0.0,
    ) -> SpecialistToolAuditRecord:
        sanitized_reason, reason_report = redact_secrets(reason)
        combined_count = (
            redaction_report.redacted_count if redaction_report else 0
        ) + reason_report.redacted_count
        combined_patterns = sorted(
            set(redaction_report.matched_patterns if redaction_report else [])
            | set(reason_report.matched_patterns)
        )
        record = SpecialistToolAuditRecord(
            request_id=request.request_id,
            invocation_id=invocation_id,
            agent_id=request.agent_id,
            task_id=request.task_id,
            project_id=request.project_id,
            workspace_path=request.workspace_path,
            specialist_profile_id=request.specialist_profile_id,
            model_id=request.model_id,
            tool_id=request.tool_id,
            decision=decision,
            reason=str(sanitized_reason),
            isolation_profile=request.isolation_profile,
            approval_id=approval_id,
            redaction_report=SecretRedactionReport(
                redacted_count=combined_count,
                matched_patterns=combined_patterns,
            ),
            execution_status=execution_status,
            duration_ms=duration_ms,
        )
        self._audit_records.append(record)
        return record

    def _check_workspace_scope(self, request: SpecialistToolRequest) -> str | None:
        """Ensure arguments do not escape the declared workspace_path."""
        for key, value in request.arguments.items():
            if not isinstance(value, str):
                continue
            normalized = value.replace("\\", "/")
            if ".." in normalized.split("/"):
                return f"Path traversal detected in argument '{key}' outside workspace '{request.workspace_path}'."
            if key in {"path", "file_path", "target_path", "cwd", "directory"}:
                ws_norm = request.workspace_path.replace("\\", "/").rstrip("/")
                is_abs = normalized.startswith("/") or (
                    len(normalized) >= 2 and normalized[1] == ":"
                )
                if is_abs and not normalized.startswith(ws_norm):
                    return (
                        f"Argument '{key}' targets '{value}' outside permitted workspace "
                        f"'{request.workspace_path}'."
                    )
        return None

    def _detect_sensitive_category(
        self, request: SpecialistToolRequest
    ) -> SensitiveActionCategory | None:
        if request.sensitive_category is not None:
            return request.sensitive_category
        projected_spend = self._task_spend.get(request.task_id, 0.0) + request.estimated_spend_usd
        if (
            projected_spend > self._quota.spend_approval_threshold_usd
            and request.estimated_spend_usd > 0
        ):
            return SensitiveActionCategory.SPEND_LIMIT_EXCEEDED

        haystack = f"{request.tool_id} {request.arguments}".lower()
        if any(kw in haystack for kw in _DESTRUCTIVE_KEYWORDS):
            return SensitiveActionCategory.DESTRUCTIVE
        if any(kw in haystack for kw in _CREDENTIAL_KEYWORDS):
            return SensitiveActionCategory.CREDENTIAL_CHANGE
        if any(kw in haystack for kw in _PUBLICATION_KEYWORDS):
            return SensitiveActionCategory.EXTERNAL_PUBLICATION
        if any(kw in haystack for kw in _PRODUCTION_KEYWORDS):
            return SensitiveActionCategory.PRODUCTION_CHANGE
        return None

    def evaluate_and_execute(
        self, request: SpecialistToolRequest
    ) -> SpecialistToolExecutionResponse:
        """Enforce permissions, isolation, quotas, approvals, and invoke broker."""
        # 1. Workspace scope enforcement
        scope_error = self._check_workspace_scope(request)
        if scope_error is not None:
            audit = self._record_audit(
                request,
                decision=SpecialistToolDecision.DENIED,
                reason=scope_error,
            )
            return SpecialistToolExecutionResponse(
                request_id=request.request_id,
                decision=SpecialistToolDecision.DENIED,
                allowed=False,
                reason=scope_error,
                audit_record=audit,
            )

        # 2. Agent permission boundary & tool allowlist enforcement
        # Specialist models may suggest tools, but can NEVER expand agent_allowed_tools.
        if request.agent_allowed_tools and request.tool_id not in request.agent_allowed_tools:
            reason = (
                f"Specialist model '{request.model_id}' (profile '{request.specialist_profile_id}') "
                f"cannot bypass agent '{request.agent_id}' allowlist for tool '{request.tool_id}'."
            )
            audit = self._record_audit(
                request,
                decision=SpecialistToolDecision.DENIED,
                reason=reason,
            )
            return SpecialistToolExecutionResponse(
                request_id=request.request_id,
                decision=SpecialistToolDecision.DENIED,
                allowed=False,
                reason=reason,
                audit_record=audit,
            )

        if (
            request.permission_scope.allowed_tools
            and request.tool_id not in request.permission_scope.allowed_tools
        ):
            reason = (
                f"Tool '{request.tool_id}' is not permitted by agent '{request.agent_id}' "
                f"ToolPermissionScope."
            )
            audit = self._record_audit(
                request,
                decision=SpecialistToolDecision.DENIED,
                reason=reason,
            )
            return SpecialistToolExecutionResponse(
                request_id=request.request_id,
                decision=SpecialistToolDecision.DENIED,
                allowed=False,
                reason=reason,
                audit_record=audit,
            )

        # 3. Execution isolation enforcement
        tool_def = self._broker.get_tool(request.tool_id)
        requires_sandbox = tool_def is not None and (
            tool_def.category in _SANDBOX_REQUIRED_CATEGORIES or tool_def.requires_write
        )
        if request.isolation_profile == IsolationProfile.HOST_UNRESTRICTED and (
            requires_sandbox or tool_def is None
        ):
            reason = (
                f"Isolation violation: tool '{request.tool_id}' cannot execute under "
                f"'{IsolationProfile.HOST_UNRESTRICTED.value}'; sandboxed isolation is required."
            )
            audit = self._record_audit(
                request,
                decision=SpecialistToolDecision.ISOLATION_VIOLATION,
                reason=reason,
            )
            return SpecialistToolExecutionResponse(
                request_id=request.request_id,
                decision=SpecialistToolDecision.ISOLATION_VIOLATION,
                allowed=False,
                reason=reason,
                audit_record=audit,
            )

        # 4. Resource quota enforcement
        task_calls = self._task_calls.get(request.task_id, 0)
        agent_calls = self._agent_calls.get(request.agent_id, 0)
        task_spend = self._task_spend.get(request.task_id, 0.0)
        if task_calls >= self._quota.max_calls_per_task:
            reason = f"Task '{request.task_id}' exceeded max_calls_per_task ({self._quota.max_calls_per_task})."
            audit = self._record_audit(
                request,
                decision=SpecialistToolDecision.QUOTA_EXCEEDED,
                reason=reason,
            )
            return SpecialistToolExecutionResponse(
                request_id=request.request_id,
                decision=SpecialistToolDecision.QUOTA_EXCEEDED,
                allowed=False,
                reason=reason,
                audit_record=audit,
            )
        if agent_calls >= self._quota.max_calls_per_agent:
            reason = f"Agent '{request.agent_id}' exceeded max_calls_per_agent ({self._quota.max_calls_per_agent})."
            audit = self._record_audit(
                request,
                decision=SpecialistToolDecision.QUOTA_EXCEEDED,
                reason=reason,
            )
            return SpecialistToolExecutionResponse(
                request_id=request.request_id,
                decision=SpecialistToolDecision.QUOTA_EXCEEDED,
                allowed=False,
                reason=reason,
                audit_record=audit,
            )
        if task_spend + request.estimated_spend_usd > self._quota.max_spend_usd:
            reason = (
                f"Task '{request.task_id}' spend ${task_spend + request.estimated_spend_usd:.2f} "
                f"exceeds max_spend_usd (${self._quota.max_spend_usd:.2f})."
            )
            audit = self._record_audit(
                request,
                decision=SpecialistToolDecision.QUOTA_EXCEEDED,
                reason=reason,
            )
            return SpecialistToolExecutionResponse(
                request_id=request.request_id,
                decision=SpecialistToolDecision.QUOTA_EXCEEDED,
                allowed=False,
                reason=reason,
                audit_record=audit,
            )

        # 5. Sensitive action approval gate
        sensitive_cat = self._detect_sensitive_category(request)
        if sensitive_cat is not None:
            existing = self._approvals.get(request.approval_id) if request.approval_id else None
            if existing is None:
                approval = ApprovalRequestRecord(
                    request_id=request.request_id,
                    agent_id=request.agent_id,
                    task_id=request.task_id,
                    project_id=request.project_id,
                    tool_id=request.tool_id,
                    specialist_profile_id=request.specialist_profile_id,
                    model_id=request.model_id,
                    category=sensitive_cat,
                    reason=(
                        f"Sensitive action ({sensitive_cat.value}) for tool '{request.tool_id}' "
                        f"requires explicit approval before execution."
                    ),
                )
                self._approvals[approval.approval_id] = approval
                audit = self._record_audit(
                    request,
                    decision=SpecialistToolDecision.APPROVAL_REQUIRED,
                    reason=approval.reason,
                    approval_id=approval.approval_id,
                )
                return SpecialistToolExecutionResponse(
                    request_id=request.request_id,
                    decision=SpecialistToolDecision.APPROVAL_REQUIRED,
                    allowed=False,
                    reason=approval.reason,
                    approval_request=approval,
                    audit_record=audit,
                )
            if existing.status == ApprovalDecisionStatus.REJECTED:
                reason = (
                    f"Approval '{existing.approval_id}' was rejected by '{existing.decided_by}'."
                )
                audit = self._record_audit(
                    request,
                    decision=SpecialistToolDecision.DENIED,
                    reason=reason,
                    approval_id=existing.approval_id,
                )
                return SpecialistToolExecutionResponse(
                    request_id=request.request_id,
                    decision=SpecialistToolDecision.DENIED,
                    allowed=False,
                    reason=reason,
                    approval_request=existing,
                    audit_record=audit,
                )
            if existing.status != ApprovalDecisionStatus.APPROVED:
                reason = f"Approval '{existing.approval_id}' is still '{existing.status.value}'."
                audit = self._record_audit(
                    request,
                    decision=SpecialistToolDecision.APPROVAL_REQUIRED,
                    reason=reason,
                    approval_id=existing.approval_id,
                )
                return SpecialistToolExecutionResponse(
                    request_id=request.request_id,
                    decision=SpecialistToolDecision.APPROVAL_REQUIRED,
                    allowed=False,
                    reason=reason,
                    approval_request=existing,
                    audit_record=audit,
                )

        # 6. Route through CentralizedToolBroker with clamped timeout
        clamped_timeout = (
            min(request.timeout_seconds, self._quota.max_timeout_seconds)
            if request.timeout_seconds is not None
            else self._quota.max_timeout_seconds
        )
        broker_request = ToolInvocationRequest(
            tool_id=request.tool_id,
            arguments=request.arguments,
            identity=ExecutionIdentity(
                agent_id=request.agent_id,
                task_id=request.task_id,
                run_id=request.run_id,
                role=request.specialist_profile_id,
                permission_scope=request.permission_scope,
            ),
            timeout_seconds=clamped_timeout,
            metadata={
                **request.metadata,
                "project_id": request.project_id,
                "workspace_path": request.workspace_path,
                "specialist_profile_id": request.specialist_profile_id,
                "model_id": request.model_id,
                "isolation_profile": request.isolation_profile.value,
                "approval_id": request.approval_id,
            },
        )
        broker_result = self._broker.invoke(broker_request)

        # Update quota counters on broker dispatch
        self._task_calls[request.task_id] = task_calls + 1
        self._agent_calls[request.agent_id] = agent_calls + 1
        self._task_spend[request.task_id] = task_spend + request.estimated_spend_usd

        # 7. Secret redaction on output and failure details
        redacted_output, output_report = redact_secrets(broker_result.output)
        if broker_result.failure is not None:
            redacted_msg, msg_report = redact_secrets(broker_result.failure.message)
            redacted_details, det_report = redact_secrets(broker_result.failure.details)
            broker_result = broker_result.model_copy(
                update={
                    "output": redacted_output,
                    "failure": broker_result.failure.model_copy(
                        update={"message": redacted_msg, "details": redacted_details}
                    ),
                }
            )
            combined_report = SecretRedactionReport(
                redacted_count=(
                    output_report.redacted_count
                    + msg_report.redacted_count
                    + det_report.redacted_count
                ),
                matched_patterns=sorted(
                    set(output_report.matched_patterns)
                    | set(msg_report.matched_patterns)
                    | set(det_report.matched_patterns)
                ),
            )
        else:
            broker_result = broker_result.model_copy(update={"output": redacted_output})
            combined_report = output_report

        audit = self._record_audit(
            request,
            decision=SpecialistToolDecision.ALLOWED,
            reason=f"Executed via CentralizedToolBroker with status '{broker_result.status.value}'.",
            invocation_id=broker_result.invocation_id,
            approval_id=request.approval_id,
            redaction_report=combined_report,
            execution_status=broker_result.status,
            duration_ms=broker_result.duration_ms,
        )
        return SpecialistToolExecutionResponse(
            request_id=request.request_id,
            decision=SpecialistToolDecision.ALLOWED,
            allowed=True,
            reason=audit.reason,
            approval_request=self._approvals.get(request.approval_id)
            if request.approval_id
            else None,
            broker_result=broker_result,
            redacted_output=redacted_output,
            redaction_report=combined_report,
            audit_record=audit,
        )

    def approve_request(
        self,
        approval_id: str,
        *,
        decided_by: str,
        note: str = "",
    ) -> ApprovalRequestRecord | None:
        record = self._approvals.get(approval_id)
        if record is None:
            return None
        updated = record.model_copy(
            update={
                "status": ApprovalDecisionStatus.APPROVED,
                "decided_by": decided_by,
                "decided_at": datetime.now(UTC),
                "decision_note": note,
            }
        )
        self._approvals[approval_id] = updated
        return updated

    def reject_request(
        self,
        approval_id: str,
        *,
        decided_by: str,
        note: str = "",
    ) -> ApprovalRequestRecord | None:
        record = self._approvals.get(approval_id)
        if record is None:
            return None
        updated = record.model_copy(
            update={
                "status": ApprovalDecisionStatus.REJECTED,
                "decided_by": decided_by,
                "decided_at": datetime.now(UTC),
                "decision_note": note,
            }
        )
        self._approvals[approval_id] = updated
        return updated

    def list_approvals(
        self,
        *,
        status: ApprovalDecisionStatus | None = None,
        project_id: str | None = None,
        agent_id: str | None = None,
    ) -> list[ApprovalRequestRecord]:
        items = list(self._approvals.values())
        if status is not None:
            items = [item for item in items if item.status == status]
        if project_id is not None:
            items = [item for item in items if item.project_id == project_id]
        if agent_id is not None:
            items = [item for item in items if item.agent_id == agent_id]
        return items

    def cancel_invocation(
        self, invocation_id: str, *, reason: str = "cancelled_by_operator"
    ) -> bool:
        return self._broker.cancel_invocation(invocation_id, reason=reason)

    def list_audit_records(
        self,
        *,
        agent_id: str | None = None,
        task_id: str | None = None,
        project_id: str | None = None,
        model_id: str | None = None,
        decision: SpecialistToolDecision | None = None,
    ) -> list[SpecialistToolAuditRecord]:
        items = list(self._audit_records)
        if agent_id is not None:
            items = [r for r in items if r.agent_id == agent_id]
        if task_id is not None:
            items = [r for r in items if r.task_id == task_id]
        if project_id is not None:
            items = [r for r in items if r.project_id == project_id]
        if model_id is not None:
            items = [r for r in items if r.model_id == model_id]
        if decision is not None:
            items = [r for r in items if r.decision == decision]
        return items

    def get_quota_usage(
        self,
        *,
        task_id: str | None = None,
        agent_id: str | None = None,
    ) -> QuotaUsageSnapshot:
        return QuotaUsageSnapshot(
            task_id=task_id,
            agent_id=agent_id,
            task_calls_used=self._task_calls.get(task_id, 0) if task_id else 0,
            agent_calls_used=self._agent_calls.get(agent_id, 0) if agent_id else 0,
            task_spend_usd=self._task_spend.get(task_id, 0.0) if task_id else 0.0,
            quota=self._quota,
        )
