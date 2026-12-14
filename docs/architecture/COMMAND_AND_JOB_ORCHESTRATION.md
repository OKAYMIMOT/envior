# Command & Job Orchestration Architecture (PR 4.0)

## Overview
ENVIOR uses a single authoritative command and job orchestration service (`packages/command_orchestration`) exposed via the FastAPI Control Plane (`/api/v1/commands`). Dashboard, CLI, MCP, and local bridge clients submit typed commands through `UnifiedCommandClient` or `/api/v1/commands/execute`, ensuring one authoritative job record per accepted command/idempotency key.

## Command Schema (`CommandDefinition`)
Each registered command in `CommandRegistry` defines:
- `name` and `version`
- `description` and `category`
- `input_schema` (JSON-schema-style typed parameter validation; arbitrary natural-language shell execution is prohibited)
- `required_permission` (`packages.common_models.rbac.Permission`)
- `execution_class`: `read_only`, `bounded_reversible`, or `consequential`
- `handler_target`, `timeout_seconds`, and `resource_budget`
- `approval_policy`: `auto` or `explicit_approval` (enforced server-side for all `consequential` commands)
- `idempotency_behavior`: `none`, `keyed`, or `content_hash`

## Job Lifecycle State Machine
Validated transitions are enforced in `packages/command_orchestration/lifecycle.py`:

`created -> validating -> awaiting_approval | queued -> running -> paused | cancelling -> succeeded | failed | cancelled | timed_out | interrupted`

## Event Contract & Recovery
- Every transition appends a `JobEvent` with `event_id`, `seq`, `correlation_id`, `trace_id`, `actor`, and `timestamp`.
- Duplicate events are ignored via `event_id` deduplication.
- Clients reconnect to event streams using `after_seq`.
- Worker leases (`lease_expires_at`), timeouts (`timeout_at`), bounded retries (`attempt_count < max_attempts`), and restart recovery (`mark_interrupted_on_restart`) prevent silent job loss.
- `redact_secrets` sanitizes Bearer tokens, API keys, passwords, and AWS/OpenAI keys from logs and errors.
