# Discovery Network — Security Threat Model & Sandbox Requirements (PR 0.5)

## 1. Security Baseline & Threat Model (`GOV-SANDBOX-001`)

External and generated code/data is treated as untrusted. Every connector and execution capability must satisfy `SandboxSecuritySpec` validated by `validate_sandbox_spec` in `packages/discovery_contracts/governance.py`.

| Threat | Control | Enforceable Requirement |
| --- | --- | --- |
| Cross-tenant data leakage | Tenant/project isolation | `tenant_isolated == True` |
| Data exfiltration from sandboxes | Default-deny outbound network | `default_deny_egress == True`, no `*` in `egress_allowlist` |
| Host compromise / container escape | No host shell or Docker socket | `expose_host_shell == False`, `expose_docker_socket == False` |
| Credential leakage | Secrets manager & redaction | `secrets_in_prompts_or_logs == False` |
| Unaudited agent actions | Immutable audit logging | `audit_logging_enabled == True` |
| Resource exhaustion (DoS) | Memory & execution quotas | `128 <= max_memory_mb <= 16384`, `1 <= max_timeout_seconds <= 3600` |

## 2. Control-to-Code Mapping

All controls are registered in `GOVERNANCE_CONTROL_REGISTRY` (`packages/discovery_contracts/governance.py`) and verified in `tests/unit/test_discovery_governance.py`.
