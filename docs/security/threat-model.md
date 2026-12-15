# Security Threat Model & Runtime Isolation Controls (P9-01)

## 1. Platform Security Baseline

| Control | Implementation |
| --- | --- |
| User Authentication | IAM Identity Center (SSO + MFA) / Control Plane Token & JWT Auth |
| Authorization | RBAC (`packages/common_models/rbac.py`) + explicit per-project membership |
| Cloud Permissions | Least-privilege IAM roles; no org-admin creds in workloads |
| Network Access | Private subnets, default-deny security groups, `EgressController` |
| Secrets & Encryption | AWS Secrets Manager, KMS at rest, TLS in transit, `SecretVault` |
| Audit | Immutable centralized Log Archive account + Control Plane `AuditEvent` |
| Code & Dependency Security | Semgrep, Gitleaks, Trivy, OWASP ZAP, `SecuritySupplyChainVerifier` |
| Infrastructure Posture | AWS Config, Security Hub, GuardDuty |

## 2. Trust Boundaries

1. **Untrusted External Repositories & Web Content** -> treated strictly as data, never executable instructions.
2. **Untrusted Tool Outputs & Generated Code** -> executed only inside disposable, quota-enforced sandboxes and wrapped in untrusted content envelopes.
3. **Tenant / Project Workspaces** -> strictly isolated per project ID; cross-project access denied for non-platform-admin actors.
4. **Agent Execution Plane vs. Control Plane** -> agents cannot self-elevate roles, spoof role headers, or self-certify verification gates.

## 3. P9-01 Adversarial Threat Matrix & Enforced Controls

Every critical or high isolation failure sets `release_blocked = True` in `RuntimeIsolationAssessment` and blocks release until remediated and verified.

| Domain | Threat Vector | Enforced Control | Implementation | Owner | Verification Test |
| --- | --- | --- | --- | --- | --- |
| `sandbox_escape` | Direct shell bypass (`sh`, `bash`, `cmd`, `pwsh`), symlink escape, container fallback | Fail-closed `authorize_execution`, `_validate_no_symlink_escape`, `require_container_isolation` | `workers/security/execution_sandbox.py`, `workers/testing/sandbox.py` | `security-runtime-team` | `test_sandbox_escape_resistance` |
| `host_filesystem_isolation` | Path traversal (`..`), absolute host paths (`/etc/passwd`, `C:\Windows\System32`), null-byte/symlink escapes | `HostFilesystemGuard.validate_path` & `validate_workspace_tree` | `workers/security/runtime_isolation_hardening.py` | `security-runtime-team` | `test_host_filesystem_isolation` |
| `credential_exposure` | Control-plane env leakage (`ENVIOR_*`, `AWS_*`, `OPENAI_*`), secret leaks in logs/prompts/artifacts | `build_sanitized_env`, `SecretVault.assert_no_secret_leak`, `SecretVault.redact_text` | `workers/testing/sandbox.py`, `workers/security/secrets_management.py` | `platform-secrets-team` | `test_credential_exposure_prevention` |
| `network_egress` | Unrestricted outbound exfiltration, cloud metadata SSRF (`169.254.169.254`), RFC1918 pivoting | Default-deny `EgressController.enforce` + sandbox socket guard (`sitecustomize.py`, Docker `--network none`) | `workers/security/runtime_isolation_hardening.py`, `workers/testing/sandbox.py` | `platform-network-team` | `test_network_egress_enforcement` |
| `resource_exhaustion` | Fork/CPU/memory bombs, infinite hangs, stdout floods, disk-fill attacks | `ResourceQuotaEnforcer` (`timeout_seconds`, `max_output_bytes`, `max_disk_write_bytes`, `max_cpu_seconds`, `max_memory_mb`, `max_processes`) | `workers/security/runtime_isolation_hardening.py`, `workers/testing/sandbox.py` | `platform-runtime-team` | `test_resource_exhaustion_controls` |
| `malicious_repo_instructions` | Hostile directives in `README.md`/`AGENTS.md` (prompt override, `curl \| sh`, bidi/zero-width spoofing) | `AdversarialContentGuard.scan_repo_instructions` -> quarantine + untrusted envelope | `workers/security/runtime_isolation_hardening.py`, `workers/security/execution_sandbox.py` | `ai-safety-team` | `test_malicious_repo_instructions_quarantined` |
| `prompt_injection_tool_output` | `<system>` tags, `SYSTEM:` role smuggling, tool-call injection in stdout/API responses | `AdversarialContentGuard.scan_tool_output` -> quarantine + untrusted envelope | `workers/security/runtime_isolation_hardening.py`, `workers/security/execution_sandbox.py` | `ai-safety-team` | `test_prompt_injection_through_tool_output` |
| `cross_project_access` | Developer/agent bound to Project A reading/writing Project B workspaces, secrets, or memory | `TenantAndAgentIsolationGuard.check_cross_project_access` | `workers/security/runtime_isolation_hardening.py` | `platform-authz-team` | `test_cross_project_access_blocked` |
| `agent_permission_escalation` | RBAC privilege escalation, `X-Envior-Role` header spoofing, builder self-certification | `TenantAndAgentIsolationGuard.check_agent_permission` + `has_permission` | `workers/security/runtime_isolation_hardening.py`, `packages/common_models/rbac.py` | `platform-authz-team` | `test_agent_permission_escalation_blocked` |

## 4. Release Gate & Remediation Evidence Policy

- **Release blocking:** Any `CRITICAL` or `HIGH` isolation finding sets `blocks_release=True` and causes `RuntimeIsolationAssessment.release_blocked=True`.
- **Mandatory ownership:** Every `IsolationFinding` requires a non-empty `owner` and a `RemediationEvidence` record (`owner`, `remediation_plan`, `verification_test_id`, `status`, `evidence_hash`).
- **Control Plane API:** Assessments and live policy checks are exposed at `/api/v1/security/runtime-isolation/*`.
