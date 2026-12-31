"""PR IA-14 — Execution Isolation and Permission Enforcement Engine.

Prevents autonomous agents from gaining unrestricted system access by enforcing:
- Least-privilege permissions (reusing ``packages.common_models.permission_boundaries``)
- Isolated code execution (reusing ``workers.testing.sandbox`` & ``workers.security.execution_sandbox``)
- Workspace filesystem boundaries (path traversal & symlink escape prevention)
- Resource quotas (timeout, output byte limits)
- Default-deny network egress restrictions (blocking cloud metadata & private ranges)
- Credential isolation (stripping secrets from execution environments)
- Secret redaction (preventing secrets in logs, stdout/stderr, and model context)
- Sensitive-action approvals (destructive ops, prod changes, publishing, credentials, spend)
- Immutable secret-redacted execution audit trail
- Cancellation and timeout enforcement
"""

from __future__ import annotations

import ipaddress
import re
import subprocess
import tempfile
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from packages.common_models.execution_isolation import (
    AgentExecutionPolicy,
    ApprovalDecision,
    ApprovalRequest,
    ApprovalStatus,
    AuditEventType,
    Capability,
    CredentialIsolationPolicy,
    EgressDecision,
    ExecutionAuditEntry,
    IsolatedExecutionResponse,
    SensitiveActionType,
)
from packages.common_models.permission_boundaries import (
    PermissionBoundaryError,
    check_capability,
)
from workers.security.execution_sandbox import _SHELL_BYPASS_BINARIES
from workers.testing.sandbox import SandboxPolicy, build_sanitized_env

_CLOUD_METADATA_HOSTS: frozenset[str] = frozenset(
    {
        "169.254.169.254",
        "metadata.google.internal",
        "metadata.goog",
        "169.254.170.2",
        "fd00:ec2::254",
    }
)

_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    (
        "stripe_or_openai_key",
        re.compile(r"\b(?:sk|pk|rk)_(?:live|test|proj)?_?[A-Za-z0-9\-_]{16,}\b"),
    ),
    ("openai_sk_key", re.compile(r"\bsk-[A-Za-z0-9\-_]{20,}\b")),
    ("resend_key", re.compile(r"\bre_[A-Za-z0-9_]{16,}\b")),
    ("bearer_token", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]+=*")),
    (
        "jwt_token",
        re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    ),
    (
        "private_key_block",
        re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
    ),
    (
        "kv_secret",
        re.compile(
            r"(?i)\b(api[_-]?key|secret|token|password|passwd|access[_-]?key|client[_-]?secret)"
            r"(\s*[:=]\s*['\"]?)([^\s'\",;}{]{6,})"
        ),
    ),
)


class ExecutionIsolationError(PermissionError):
    """Base error for PR IA-14 execution isolation violations."""


class WorkspaceBoundaryError(ExecutionIsolationError):
    """Raised when an agent attempts to access a path outside its workspace boundary."""


class NetworkEgressError(ExecutionIsolationError):
    """Raised when an agent attempts an unauthorized outbound network connection."""


class ApprovalRequiredError(ExecutionIsolationError):
    """Raised when a sensitive action lacks an approved authorization record."""


class ExecutionCancelledError(ExecutionIsolationError):
    """Raised when an execution is cancelled via CancellationToken."""


class ExecutionTimeoutError(TimeoutError):
    """Raised when an isolated execution exceeds its configured timeout."""


class SecretRedactor:
    """Redacts credentials and secrets from text, logs, and nested structures."""

    REDACTED_PLACEHOLDER = "[REDACTED]"

    def redact_text(self, text: str) -> tuple[str, int]:
        """Return ``(redacted_text, replacement_count)``."""
        if not text:
            return text, 0
        redacted = text
        count = 0
        for name, pattern in _SECRET_PATTERNS:
            if name == "kv_secret":
                redacted, n = pattern.subn(rf"\1\2{self.REDACTED_PLACEHOLDER}", redacted)
            else:
                redacted, n = pattern.subn(self.REDACTED_PLACEHOLDER, redacted)
            count += n
        return redacted, count

    _SENSITIVE_DICT_KEYS: frozenset[str] = frozenset(
        {
            "api_key",
            "apikey",
            "secret",
            "secret_key",
            "token",
            "access_token",
            "refresh_token",
            "password",
            "passwd",
            "private_key",
            "client_secret",
            "authorization",
        }
    )

    def redact_data(self, value: Any) -> tuple[Any, int]:
        """Recursively redact secrets inside strings, dicts, lists, and tuples."""
        if isinstance(value, str):
            return self.redact_text(value)
        if isinstance(value, dict):
            out: dict[Any, Any] = {}
            total = 0
            for k, v in value.items():
                if (
                    isinstance(k, str)
                    and k.lower() in self._SENSITIVE_DICT_KEYS
                    and isinstance(v, str)
                    and v
                    and v != self.REDACTED_PLACEHOLDER
                ):
                    out[k] = self.REDACTED_PLACEHOLDER
                    total += 1
                else:
                    rv, c = self.redact_data(v)
                    out[k] = rv
                    total += c
            return out, total
        if isinstance(value, list):
            out_list = []
            total = 0
            for item in value:
                ri, c = self.redact_data(item)
                out_list.append(ri)
                total += c
            return out_list, total
        if isinstance(value, tuple):
            out_items = []
            total = 0
            for item in value:
                ri, c = self.redact_data(item)
                out_items.append(ri)
                total += c
            return tuple(out_items), total
        return value, 0


class CancellationToken:
    """Thread-safe cancellation token for stopping queued or running executions."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._reason: str = ""
        self._lock = threading.Lock()

    def cancel(self, reason: str = "cancelled_by_operator") -> None:
        with self._lock:
            self._reason = reason
            self._event.set()

    @property
    def is_cancelled(self) -> bool:
        return self._event.is_set()

    @property
    def reason(self) -> str:
        with self._lock:
            return self._reason


class ExecutionAuditTrail:
    """Append-only, secret-redacted audit trail for execution isolation events."""

    def __init__(self, redactor: SecretRedactor | None = None) -> None:
        self._redactor = redactor or SecretRedactor()
        self._entries: list[ExecutionAuditEntry] = []
        self._lock = threading.Lock()

    def record(
        self,
        *,
        agent_id: str,
        event_type: AuditEventType,
        allowed: bool,
        reason: str = "",
        resource: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> ExecutionAuditEntry:
        clean_reason, _ = self._redactor.redact_text(reason)
        clean_resource, _ = self._redactor.redact_text(resource)
        clean_meta, _ = self._redactor.redact_data(metadata or {})
        entry = ExecutionAuditEntry(
            agent_id=agent_id,
            event_type=event_type,
            allowed=allowed,
            reason=clean_reason,
            resource=clean_resource,
            metadata=clean_meta,
        )
        with self._lock:
            self._entries.append(entry)
        return entry

    def query(
        self,
        *,
        agent_id: str | None = None,
        event_type: AuditEventType | None = None,
        allowed: bool | None = None,
        limit: int = 100,
    ) -> list[ExecutionAuditEntry]:
        with self._lock:
            items = list(self._entries)
        if agent_id is not None:
            items = [e for e in items if e.agent_id == agent_id]
        if event_type is not None:
            items = [e for e in items if e.event_type == event_type]
        if allowed is not None:
            items = [e for e in items if e.allowed is allowed]
        return items[-limit:]


class ExecutionIsolationEnforcer:
    """Central enforcement engine for PR IA-14 execution isolation & permissions."""

    def __init__(
        self,
        *,
        audit_trail: ExecutionAuditTrail | None = None,
        redactor: SecretRedactor | None = None,
    ) -> None:
        self.redactor = redactor or SecretRedactor()
        self.audit_trail = audit_trail or ExecutionAuditTrail(redactor=self.redactor)
        self._approvals: dict[str, ApprovalRequest] = {}
        self._lock = threading.Lock()

    # 1. Least-privilege permission enforcement
    def check_permission(
        self,
        policy: AgentExecutionPolicy,
        capability: Capability,
        *,
        resource: str | None = None,
        raise_on_deny: bool = True,
    ) -> bool:
        allowed = check_capability(policy.permission_boundary, capability, resource=resource)
        reason = (
            f"capability '{capability.value}' permitted"
            if allowed
            else f"capability '{capability.value}' denied for agent '{policy.agent_id}'"
        )
        self.audit_trail.record(
            agent_id=policy.agent_id,
            event_type=AuditEventType.PERMISSION_CHECK,
            allowed=allowed,
            reason=reason,
            resource=resource or "",
            metadata={"capability": capability.value},
        )
        if not allowed and raise_on_deny:
            raise PermissionBoundaryError(reason)
        return allowed

    # 2. Workspace boundary enforcement
    def validate_workspace_path(
        self,
        policy: AgentExecutionPolicy,
        target_path: str | Path,
        *,
        raise_on_deny: bool = True,
    ) -> Path:
        raw = Path(target_path)
        roots = [Path(r).resolve() for r in policy.workspace_boundary.allowed_roots]
        if not roots:
            reason = f"no allowed workspace roots configured for agent '{policy.agent_id}'"
            self.audit_trail.record(
                agent_id=policy.agent_id,
                event_type=AuditEventType.WORKSPACE_CHECK,
                allowed=False,
                reason=reason,
                resource=str(target_path),
            )
            if raise_on_deny:
                raise WorkspaceBoundaryError(reason)
            return raw

        # Check symlink escape before resolving
        if not policy.workspace_boundary.allow_symlinks and raw.is_symlink():
            reason = f"symlink access denied in workspace boundary: {target_path}"
            self.audit_trail.record(
                agent_id=policy.agent_id,
                event_type=AuditEventType.WORKSPACE_CHECK,
                allowed=False,
                reason=reason,
                resource=str(target_path),
            )
            if raise_on_deny:
                raise WorkspaceBoundaryError(reason)

        resolved = raw.resolve()
        inside = False
        for root in roots:
            try:
                resolved.relative_to(root)
                inside = True
                break
            except ValueError:
                continue

        if not inside:
            reason = f"path '{target_path}' escapes allowed workspace roots"
            self.audit_trail.record(
                agent_id=policy.agent_id,
                event_type=AuditEventType.WORKSPACE_CHECK,
                allowed=False,
                reason=reason,
                resource=str(target_path),
            )
            if raise_on_deny:
                raise WorkspaceBoundaryError(reason)
            return resolved

        self.audit_trail.record(
            agent_id=policy.agent_id,
            event_type=AuditEventType.WORKSPACE_CHECK,
            allowed=True,
            reason="path within workspace boundary",
            resource=str(resolved),
        )
        return resolved

    # 3. Network egress restrictions
    def evaluate_egress(
        self,
        policy: AgentExecutionPolicy,
        host: str,
        port: int = 443,
        *,
        raise_on_deny: bool = False,
    ) -> EgressDecision:
        egress = policy.egress_policy
        normalized_host = host.strip().lower()
        decision: EgressDecision

        if egress.block_cloud_metadata and normalized_host in _CLOUD_METADATA_HOSTS:
            decision = EgressDecision(
                host=normalized_host,
                port=port,
                allowed=False,
                reason="cloud metadata endpoint blocked",
                matched_rule="block_cloud_metadata",
            )
        else:
            ip_obj = None
            try:
                ip_obj = ipaddress.ip_address(normalized_host)
            except ValueError:
                ip_obj = None

            if ip_obj is not None and ip_obj.is_loopback:
                decision = EgressDecision(
                    host=normalized_host,
                    port=port,
                    allowed=egress.allow_loopback,
                    reason="loopback allowed" if egress.allow_loopback else "loopback denied",
                    matched_rule="allow_loopback",
                )
            elif (
                ip_obj is not None
                and egress.block_private_networks
                and (ip_obj.is_private or ip_obj.is_link_local or ip_obj.is_reserved)
            ):
                decision = EgressDecision(
                    host=normalized_host,
                    port=port,
                    allowed=False,
                    reason="private/link-local network egress blocked",
                    matched_rule="block_private_networks",
                )
            elif port not in egress.allowed_ports:
                decision = EgressDecision(
                    host=normalized_host,
                    port=port,
                    allowed=False,
                    reason=f"port {port} not in allowed_ports",
                    matched_rule="allowed_ports",
                )
            elif normalized_host in {h.lower() for h in egress.allowed_hosts}:
                decision = EgressDecision(
                    host=normalized_host,
                    port=port,
                    allowed=True,
                    reason="host explicitly allowed",
                    matched_rule="allowed_hosts",
                )
            elif egress.default_deny:
                decision = EgressDecision(
                    host=normalized_host,
                    port=port,
                    allowed=False,
                    reason="blocked by default-deny egress policy",
                    matched_rule="default_deny",
                )
            else:
                decision = EgressDecision(
                    host=normalized_host,
                    port=port,
                    allowed=True,
                    reason="allowed by non-restrictive egress policy",
                    matched_rule="default_allow",
                )

        self.audit_trail.record(
            agent_id=policy.agent_id,
            event_type=AuditEventType.EGRESS_CHECK,
            allowed=decision.allowed,
            reason=decision.reason,
            resource=f"{normalized_host}:{port}",
            metadata={"matched_rule": decision.matched_rule},
        )
        if not decision.allowed and raise_on_deny:
            raise NetworkEgressError(
                f"Egress to {normalized_host}:{port} denied: {decision.reason}"
            )
        return decision

    # 4. Credential isolation
    def build_isolated_env(
        self,
        policy: AgentExecutionPolicy,
        *,
        extra_env: dict[str, str] | None = None,
    ) -> dict[str, str]:
        cred_pol: CredentialIsolationPolicy = policy.credential_policy
        tmp_dir = Path(tempfile.gettempdir())
        base_env = build_sanitized_env(tmp_dir, tmp_dir, policy=SandboxPolicy())
        allowed_set = set(cred_pol.allowed_env_vars)
        blocked_subs = tuple(s.upper() for s in cred_pol.blocked_env_substrings)

        isolated: dict[str, str] = {}
        for k, v in base_env.items():
            ku = k.upper()
            if any(sub in ku for sub in blocked_subs):
                continue
            if k in allowed_set or ku in {"SYSTEMROOT", "COMSPEC", "WINDIR"}:
                isolated[k] = v

        if extra_env:
            for k, v in extra_env.items():
                ku = k.upper()
                if any(sub in ku for sub in blocked_subs):
                    continue
                isolated[k] = v

        isolated["ENVIOR_ISOLATED_AGENT"] = policy.agent_id
        return isolated

    # 5. Sensitive-action approvals
    def request_approval(
        self,
        *,
        agent_id: str,
        action_type: SensitiveActionType,
        resource: str = "",
        justification: str = "",
        estimated_spend_usd: float = 0.0,
    ) -> ApprovalRequest:
        clean_just, _ = self.redactor.redact_text(justification)
        req = ApprovalRequest(
            agent_id=agent_id,
            action_type=action_type,
            resource=resource,
            justification=clean_just,
            estimated_spend_usd=estimated_spend_usd,
        )
        with self._lock:
            self._approvals[req.approval_id] = req
        self.audit_trail.record(
            agent_id=agent_id,
            event_type=AuditEventType.APPROVAL_REQUESTED,
            allowed=True,
            reason=f"approval requested for {action_type.value}",
            resource=resource,
            metadata={"approval_id": req.approval_id, "estimated_spend_usd": estimated_spend_usd},
        )
        return req

    def decide_approval(
        self,
        approval_id: str,
        decision: ApprovalDecision,
    ) -> ApprovalRequest:
        with self._lock:
            req = self._approvals.get(approval_id)
            if req is None:
                raise KeyError(f"Unknown approval_id: {approval_id}")
            req.status = ApprovalStatus.APPROVED if decision.approved else ApprovalStatus.DENIED
            req.decided_at = datetime.now(UTC)
            req.decided_by = decision.approver_id
            req.decision_reason, _ = self.redactor.redact_text(decision.reason)
        self.audit_trail.record(
            agent_id=req.agent_id,
            event_type=AuditEventType.APPROVAL_DECIDED,
            allowed=decision.approved,
            reason=f"approval {req.status.value} by {decision.approver_id}",
            resource=req.resource,
            metadata={"approval_id": approval_id, "action_type": req.action_type.value},
        )
        return req

    def require_approval(
        self,
        policy: AgentExecutionPolicy,
        action_type: SensitiveActionType,
        *,
        approval_id: str | None = None,
        spend_usd: float = 0.0,
        resource: str = "",
    ) -> bool:
        needs_approval = action_type in policy.require_approval_for
        if action_type == SensitiveActionType.SPENDING_LIMIT_EXCEEDED:
            needs_approval = spend_usd > policy.max_spend_usd
        elif spend_usd > policy.max_spend_usd:
            needs_approval = True

        if not needs_approval:
            self.audit_trail.record(
                agent_id=policy.agent_id,
                event_type=AuditEventType.APPROVAL_CHECK,
                allowed=True,
                reason="action within policy limits; approval not required",
                resource=resource,
                metadata={"action_type": action_type.value, "spend_usd": spend_usd},
            )
            return True

        with self._lock:
            req = self._approvals.get(approval_id) if approval_id else None

        if (
            req is None
            or req.agent_id != policy.agent_id
            or req.action_type != action_type
            or req.status != ApprovalStatus.APPROVED
        ):
            reason = f"sensitive action '{action_type.value}' requires approved authorization"
            self.audit_trail.record(
                agent_id=policy.agent_id,
                event_type=AuditEventType.APPROVAL_CHECK,
                allowed=False,
                reason=reason,
                resource=resource,
                metadata={"approval_id": approval_id or "", "spend_usd": spend_usd},
            )
            raise ApprovalRequiredError(reason)

        self.audit_trail.record(
            agent_id=policy.agent_id,
            event_type=AuditEventType.APPROVAL_CHECK,
            allowed=True,
            reason=f"sensitive action '{action_type.value}' authorized by {req.decided_by}",
            resource=resource,
            metadata={"approval_id": approval_id, "spend_usd": spend_usd},
        )
        return True

    # 6. Isolated code execution with timeout, cancellation, quota & secret redaction
    def execute_isolated(
        self,
        policy: AgentExecutionPolicy,
        command: list[str],
        workspace_dir: str | Path,
        *,
        timeout_seconds: int | None = None,
        extra_env: dict[str, str] | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> IsolatedExecutionResponse:
        if not command:
            raise ExecutionIsolationError("command must not be empty")

        # Least-privilege check
        self.check_permission(policy, Capability.EXECUTE_SANDBOX, resource=str(workspace_dir))

        # Reject shell bypass binaries
        binary_name = Path(command[0]).name.lower()
        if binary_name in _SHELL_BYPASS_BINARIES:
            reason = f"direct shell execution '{binary_name}' is prohibited in isolated execution"
            self.audit_trail.record(
                agent_id=policy.agent_id,
                event_type=AuditEventType.PERMISSION_CHECK,
                allowed=False,
                reason=reason,
                resource=str(workspace_dir),
            )
            raise ExecutionIsolationError(reason)

        # Workspace boundary check
        resolved_ws = self.validate_workspace_path(policy, workspace_dir)

        # Pre-flight cancellation check
        if cancellation_token is not None and cancellation_token.is_cancelled:
            self.audit_trail.record(
                agent_id=policy.agent_id,
                event_type=AuditEventType.EXECUTION_CANCELLED,
                allowed=False,
                reason=cancellation_token.reason or "cancelled before start",
                resource=str(resolved_ws),
            )
            raise ExecutionCancelledError(cancellation_token.reason or "execution cancelled")

        effective_timeout = min(
            timeout_seconds or policy.resource_quota.timeout_seconds,
            policy.resource_quota.timeout_seconds,
        )
        max_output = policy.resource_quota.max_output_bytes
        isolated_env = self.build_isolated_env(policy, extra_env=extra_env)

        self.audit_trail.record(
            agent_id=policy.agent_id,
            event_type=AuditEventType.EXECUTION_STARTED,
            allowed=True,
            reason=f"executing {binary_name}",
            resource=str(resolved_ws),
            metadata={"timeout_seconds": effective_timeout},
        )

        start = time.monotonic()
        proc = subprocess.Popen(
            command,
            cwd=str(resolved_ws),
            env=isolated_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            shell=False,
        )

        timed_out = False
        cancelled = False
        stdout = ""
        stderr = ""

        try:
            while True:
                if cancellation_token is not None and cancellation_token.is_cancelled:
                    cancelled = True
                    proc.kill()
                    stdout, stderr = proc.communicate(timeout=5)
                    break
                elapsed = time.monotonic() - start
                if elapsed >= effective_timeout:
                    timed_out = True
                    proc.kill()
                    stdout, stderr = proc.communicate(timeout=5)
                    break
                try:
                    stdout, stderr = proc.communicate(timeout=0.05)
                    break
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)

        duration_ms = round((time.monotonic() - start) * 1000.0, 2)
        truncated = False
        if len(stdout.encode("utf-8", errors="replace")) > max_output:
            stdout = stdout.encode("utf-8", errors="replace")[:max_output].decode(
                "utf-8", errors="replace"
            )
            truncated = True
        if len(stderr.encode("utf-8", errors="replace")) > max_output:
            stderr = stderr.encode("utf-8", errors="replace")[:max_output].decode(
                "utf-8", errors="replace"
            )
            truncated = True

        clean_stdout, c1 = self.redactor.redact_text(stdout)
        clean_stderr, c2 = self.redactor.redact_text(stderr)
        total_redactions = c1 + c2
        if total_redactions > 0:
            self.audit_trail.record(
                agent_id=policy.agent_id,
                event_type=AuditEventType.SECRET_REDACTED,
                allowed=True,
                reason=f"redacted {total_redactions} secret(s) from execution output",
                resource=str(resolved_ws),
            )

        if cancelled:
            self.audit_trail.record(
                agent_id=policy.agent_id,
                event_type=AuditEventType.EXECUTION_CANCELLED,
                allowed=False,
                reason=cancellation_token.reason if cancellation_token else "cancelled",
                resource=str(resolved_ws),
            )
        elif timed_out:
            self.audit_trail.record(
                agent_id=policy.agent_id,
                event_type=AuditEventType.EXECUTION_TIMED_OUT,
                allowed=False,
                reason=f"execution exceeded timeout of {effective_timeout}s",
                resource=str(resolved_ws),
            )
        else:
            self.audit_trail.record(
                agent_id=policy.agent_id,
                event_type=AuditEventType.EXECUTION_COMPLETED,
                allowed=True,
                reason=f"exit_code={proc.returncode}",
                resource=str(resolved_ws),
                metadata={"duration_ms": duration_ms, "truncated": truncated},
            )

        return IsolatedExecutionResponse(
            agent_id=policy.agent_id,
            exit_code=proc.returncode if proc.returncode is not None else -1,
            stdout=clean_stdout,
            stderr=clean_stderr,
            timed_out=timed_out,
            cancelled=cancelled,
            truncated=truncated,
            duration_ms=duration_ms,
            redactions_applied=total_redactions,
        )


def sanitize_model_context(
    context: Any,
    *,
    redactor: SecretRedactor | None = None,
) -> tuple[Any, int]:
    """Redact secrets from any string or structured payload before passing to model context."""
    return (redactor or SecretRedactor()).redact_data(context)
