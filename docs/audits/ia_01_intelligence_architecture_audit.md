# PR IA-01 — Existing Intelligence Architecture Audit

- **Generated (UTC):** `2026-12-15T01:39:27.616999+00:00`
- **Repository Root:** `C:\Users\miles\ENVIOR`
- **Subsystems Audited:** `8`
- **L3 Capabilities Reused:** `8`

## 1. Existing Architecture Inventory

### 1.1 Qwen & Model Policy Snapshot
- **Ollama Gateway Default:** `qwen4 (via ENVIOR_LOCAL_MODEL in workers/intelligence/model_gateway.py)`
- **Registered Local Models:** `qwen2.5-coder:7b`
- **Registered Remote Models:** `gemini-hydrogen-low, gemini-neon-low`
- **Allowed Planning / Task Models:** `gemini-neon-low` / `gemini-hydrogen-low`
- **Policy Discrepancy:** workers/intelligence/model_gateway.py defaults ENVIOR_GEMINI_MODEL to 'gemini-2.5-flash', outside ALLOWED_REMOTE_MODELS=['gemini-hydrogen-low', 'gemini-neon-low'].
- **Discovery Specialist Systems (7):** `FRONTIER, EVIDENCE, FAILURE_LAB, PATTERN, AFTERMATH, HUMANITY_ATLAS, GHOST`

### 1.2 Subsystem Inventory

| Subsystem | Domain | Status | Verified Files | Key Limitations |
|---|---|---|---:|---|
| `model_gateway` (Model Gateway & Provider Adapters) | Model Infrastructure | `partial` | 2/2 | make_gemini_provider defaults to 'gemini-2.5-flash' which violates model_routing.ALLOWED_REMOTE_MODELS |
| `model_routing` (4-Tier & Adaptive Model Routing) | Model Infrastructure | `implemented` | 6/6 | Three overlapping routers (TieredModelRouter, IntelligentRouter, AdaptiveModelRouter) are not unified |
| `agent_runtime` (Agent Contracts, Roles & Discovery Specialists) | Agent Foundations | `partial` | 6/6 | No unified 11-role versioned agent registry mapping Orchestrator..Evaluator with memory_scope and model_policy |
| `mds_workflows` (MDS Workflow Engine & Durable Recovery) | Workflow Durability | `implemented` | 3/3 | Three separate workflow engines (UnifiedMDSWorkflowEngine, workflow_durability, MasterOrchestrator) with divergent state enums |
| `context_and_memory` (Context Pack Builder & Multi-Store Memory) | Context & Memory | `partial` | 7/7 | Three fragmented memory stores (DurableEngineeringMemory, discovery_memory.store, dscvrysrch.research_memory) |
| `tools_and_security` (MCP Server, Execution Sandbox & Approval Gates) | Tools & Security | `partial` | 7/7 | No centralized Tool Broker uniting Git, file, browser, code execution, test, and MCP tools under one schema/audit layer |
| `verification_and_eval` (Independent Verifier, Benchmarks & Learning Loop) | Evaluation & Learning | `partial` | 7/7 | No Qwen-specific 10-category local benchmark suite measuring TTFT, tokens/sec, RAM, and tool-call accuracy (IA-07) |
| `dscvrysrch_integration` (DscvrySrch <-> ENVIOR Integration Boundary) | Cross-Product Integration | `implemented` | 5/5 | DscvrySrch and ENVIOR do not yet share a unified runtime service facade or model session manager (IA-15) |

## 2. Reuse-versus-Extension Matrix

| Capability Area | Existing Component | Decision | Target PR | Rationale |
|---|---|---|---|---|
| Model Registry & Policy | `workers/intelligence/model_registry.py + model_routing.py` | `extend` | `IA-05` | Extend ModelEntry with Qwen family/version, quantization, memory estimates, and hardware compatibility instead of building a parallel registry. |
| Local Ollama Inference Adapter | `workers/intelligence/model_gateway.py` | `extend` | `IA-06` | Extend make_ollama_provider with health checks, /api/tags discovery, streaming, structured outputs, cancellation, and fix Gemini default model discrepancy. |
| Model Routing | `workers/intelligence/adaptive_router.py + model_routing.py + intelligent_routing.py` | `consolidate` | `IA-10` | Consolidate three overlapping routers around AdaptiveModelRouter + 4-tier Qwen policies (Tier 0 deterministic, Tier 1 small Qwen, Tier 2 strong Qwen, Tier 3 escalation). |
| Model Session & Hardware Scheduling | `(none)` | `build_new` | `IA-08 / IA-09` | No loaded-model session manager or RAM/GPU-aware scheduler exists; required to share one local Qwen instance across logical agents on 32 GB RAM / Radeon 840M. |
| Agent Contracts & Roles | `packages/agent_orchestration/agent_contracts.py + specialist_orchestrator.py` | `extend` | `IA-02` | Reuse existing contract validation, file ownership, and 7 Discovery specialists; add versioned registry for all 11 core logical roles. |
| Agent Lifecycle & Dynamic Subagents | `packages/agent_orchestration/task_assignment.py + mds_workflow_engine.py` | `extend` | `IA-03 / IA-04` | Bind standardized agent execution lifecycle and parent-child subagent DAGs onto existing MDS durable persistence without creating a new workflow engine. |
| Context Engineering | `workers/intelligence/context_pack_builder.py + context_retrieval.py` | `extend` | `IA-11` | Reuse AST symbol extraction and token-budgeted ContextPackBuilder; add cross-domain retrieval, deduplication, compression, and package persistence. |
| Shared Intelligence Memory | `workers/intelligence/durable_memory.py + discovery_memory/store.py + dscvrysrch/research_memory.py` | `consolidate` | `IA-12` | Unify access behind a 7-domain Shared Memory facade preserving provenance, verification status, supersession, and product-level boundaries. |
| Tool Broker & Execution Isolation | `packages/envior_mcp/ + workers/security/execution_sandbox.py + approval_gates.py` | `extend` | `IA-13 / IA-14` | Wrap existing MCP adapter, sandbox, and ApprovalGateEnforcer in a centralized Tool Broker with unified schema validation and audit trails. |
| DscvrySrch <-> ENVIOR Integration | `workers/intelligence/discovery_envior_integration.py + packages/envior_integration/` | `extend` | `IA-15 / IA-16` | Reuse existing versioned handoff package and quarantine gateway; add shared runtime service binding and ENVIOR -> DscvrySrch research requests. |
| Independent Verification & Learning | `workers/testing/independent_product_verifier.py + independent_eval.py + model_evaluation.py` | `extend` | `IA-07 / IA-17 / IA-18 / IA-19` | Reuse anti-self-certification and held-out benchmark primitives; add Qwen 10-task benchmark, agent evaluator, performance profiles, and controlled learning experiments. |

## 3. Dependency Diagram

```mermaid
flowchart TD
    IA_01["IA-01: Existing Intelligence Architecture Audit"]
    IA_02["IA-02: Standardized Agent Contract System"]
    IA_01 --> IA_02
    IA_03["IA-03: Agent Lifecycle and Execution Manager"]
    IA_02 --> IA_03
    IA_04["IA-04: Dynamic Subagent Delegation"]
    IA_02 --> IA_04
    IA_03 --> IA_04
    IA_05["IA-05: Qwen Model Registry and Capability Profiles"]
    IA_01 --> IA_05
    IA_06["IA-06: Local Qwen Inference Adapter"]
    IA_05 --> IA_06
    IA_07["IA-07: Local Model Benchmark Harness"]
    IA_06 --> IA_07
    IA_08["IA-08: Model Session Manager"]
    IA_06 --> IA_08
    IA_07 --> IA_08
    IA_09["IA-09: Hardware-Aware Resource Scheduler"]
    IA_08 --> IA_09
    IA_10["IA-10: Task-Based Model Routing"]
    IA_05 --> IA_10
    IA_07 --> IA_10
    IA_08 --> IA_10
    IA_11["IA-11: Context Retrieval and Assembly Engine"]
    IA_02 --> IA_11
    IA_10 --> IA_11
    IA_12["IA-12: Shared Intelligence Memory Integration"]
    IA_11 --> IA_12
    IA_13["IA-13: Centralized Tool Broker"]
    IA_02 --> IA_13
    IA_03 --> IA_13
    IA_14["IA-14: Execution Isolation and Permission Enforcement"]
    IA_13 --> IA_14
    IA_15["IA-15: Shared Intelligence Service Integration"]
    IA_03 --> IA_15
    IA_10 --> IA_15
    IA_11 --> IA_15
    IA_12 --> IA_15
    IA_13 --> IA_15
    IA_16["IA-16: Research-to-Engineering Handoff"]
    IA_15 --> IA_16
    IA_17["IA-17: Independent Agent Evaluation Framework"]
    IA_03 --> IA_17
    IA_11 --> IA_17
    IA_13 --> IA_17
    IA_18["IA-18: Model and Agent Performance Profiles"]
    IA_07 --> IA_18
    IA_17 --> IA_18
    IA_19["IA-19: Evidence-Based Learning Engine"]
    IA_12 --> IA_19
    IA_17 --> IA_19
    IA_18 --> IA_19
```

## 4. Gap Analysis & Overlapping Components

### 4.1 Duplicate / Overlapping Components

| ID | Area | Overlapping Modules | Target PR | Consolidation Plan |
|---|---|---|---|---|
| `OVL-01` | Model Routing | `workers/intelligence/model_routing.py`, `workers/intelligence/intelligent_routing.py`, `workers/intelligence/adaptive_router.py` | `IA-10` | Designate AdaptiveModelRouter as the canonical policy router backed by ModelRegistry and 4-tier Qwen rules; keep TieredModelRouter as a thin compatibility facade. |
| `OVL-02` | Secret Redaction | `workers/intelligence/model_gateway.py`, `workers/intelligence/model_routing.py`, `workers/security/secrets_management.py` | `IA-06` | Consolidate prompt and log redaction into one shared utility imported by gateway, router, and tool broker. |
| `OVL-03` | Workflow State Machines | `packages/network_orchestration/mds_workflow_engine.py`, `workers/jobs/workflow_durability.py`, `packages/network_orchestration/master_orchestrator.py` | `IA-03` | Bind Agent Lifecycle Manager (IA-03) to existing MDS/workflow_durability persistence rather than introducing a fourth workflow engine. |
| `OVL-04` | Memory Stores | `workers/intelligence/durable_memory.py`, `packages/discovery_memory/store.py`, `packages/dscvrysrch/research_memory.py` | `IA-12` | Expose a unified 7-domain Shared Intelligence Memory interface backed by durable storage while keeping domain isolation. |
| `OVL-05` | Discovery-to-ENVIOR Handoff Contracts | `packages/envior_integration/handoff_contract.py`, `workers/intelligence/discovery_envior_integration.py` | `IA-16` | Standardize on versioned ProjectRequirementEvidencePackage and extend for bidirectional ENVIOR -> DscvrySrch research requests. |

### 4.2 Missing Infrastructure & Discrepancies

| Gap ID | Area | Severity | Target PR | Description |
|---|---|---|---|---|
| `GAP-01` | Model Policy Discrepancy | `high` | `IA-06` | workers/intelligence/model_gateway.py defaults make_gemini_provider() to 'gemini-2.5-flash', which is not in model_routing.ALLOWED_REMOTE_MODELS. |
| `GAP-02` | Qwen Capability Profiles | `critical` | `IA-05` | ModelRegistry lacks Qwen family/version, quantization, parameter count, memory estimate, tool-calling, structured-output, and runtime availability separation. |
| `GAP-03` | Local Qwen Inference Adapter | `critical` | `IA-06` | Ollama adapter lacks /api/tags model discovery, health checks, streaming, structured JSON schema output, normalized errors, and request cancellation. |
| `GAP-04` | Model Session & Hardware Scheduler | `critical` | `IA-08` | No Model Session Manager or RAM/GPU-aware scheduler exists to share one loaded Qwen instance across logical agents without OOM on 32 GB RAM / Radeon 840M. |
| `GAP-05` | Dynamic Subagent Delegation | `critical` | `IA-04` | No orchestrator protocol for dynamic subagent spawning, parent-child DAG scheduling, isolated context handoffs, and subtask cancellation. |
| `GAP-06` | Centralized Tool Broker | `critical` | `IA-13` | Tools are split across envior_mcp, sandbox, and worker modules without a single broker enforcing schemas, least-privilege permissions, timeouts, and task-linked audit logs. |
| `GAP-07` | Independent Agent Evaluation & Evidence Learning | `high` | `IA-07` | No 10-task Qwen benchmark harness, independent per-agent evaluator, or controlled A/B learning promotion loop. |

## 5. Technical Implementation Plan

| PR | Phase | Priority | Dependencies | Title |
|---|---|---|---|---|
| `IA-01` | Phase 0 | Critical | None | Existing Intelligence Architecture Audit |
| `IA-02` | Phase 1 | Critical | IA-01 | Standardized Agent Contract System |
| `IA-03` | Phase 1 | Critical | IA-02 | Agent Lifecycle and Execution Manager |
| `IA-04` | Phase 1 | Critical | IA-02, IA-03 | Dynamic Subagent Delegation |
| `IA-05` | Phase 2 | Critical | IA-01 | Qwen Model Registry and Capability Profiles |
| `IA-06` | Phase 2 | Critical | IA-05 | Local Qwen Inference Adapter |
| `IA-07` | Phase 2 | High | IA-06 | Local Model Benchmark Harness |
| `IA-08` | Phase 2 | Critical | IA-06, IA-07 | Model Session Manager |
| `IA-09` | Phase 2 | High | IA-08 | Hardware-Aware Resource Scheduler |
| `IA-10` | Phase 3 | Critical | IA-05, IA-07, IA-08 | Task-Based Model Routing |
| `IA-11` | Phase 3 | Critical | IA-02, IA-10 | Context Retrieval and Assembly Engine |
| `IA-12` | Phase 3 | Critical | IA-11 | Shared Intelligence Memory Integration |
| `IA-13` | Phase 4 | Critical | IA-02, IA-03 | Centralized Tool Broker |
| `IA-14` | Phase 4 | Critical | IA-13 | Execution Isolation and Permission Enforcement |
| `IA-15` | Phase 5 | Critical | IA-03, IA-10, IA-11, IA-12, IA-13 | Shared Intelligence Service Integration |
| `IA-16` | Phase 5 | Critical | IA-15 | Research-to-Engineering Handoff |
| `IA-17` | Phase 6 | Critical | IA-03, IA-11, IA-13 | Independent Agent Evaluation Framework |
| `IA-18` | Phase 6 | High | IA-07, IA-17 | Model and Agent Performance Profiles |
| `IA-19` | Phase 6 | Critical | IA-12, IA-17, IA-18 | Evidence-Based Learning Engine |

## 6. Risk Register

| Risk ID | Severity | Owner PR | Title | Mitigation |
|---|---|---|---|---|
| `RSK-01` | `critical` | `IA-08` | Local Memory Exhaustion on 32 GB RAM / Radeon 840M | Enforce single active local Qwen session by default in IA-08 and conservative RAM thresholds in IA-09. |
| `RSK-02` | `high` | `IA-10` | Duplicate Runtime Divergence | Follow the Reuse-vs-Extension matrix: consolidate routers in IA-10, bind agents to MDS in IA-03, and unify memory facade in IA-12. |
| `RSK-03` | `high` | `IA-06` | Remote Model Policy Bypass | Route all remote calls through validate_remote_model and a single shared secret redactor in IA-06. |
| `RSK-04` | `high` | `IA-17` | Unverified Knowledge Promotion | Preserve staging_candidate quarantine, require independent verification in IA-17, and block self-certification. |
| `RSK-05` | `critical` | `IA-13` | Unauthorized Tool or Workspace Access | Enforce file ownership claims, centralized Tool Broker permissions (IA-13), sandbox isolation, and ApprovalGateEnforcer (IA-14). |

## 7. Baseline Test Report

- **Command:** `pytest tests/unit/test_mcp_and_gateway.py tests/unit/test_model_registry.py tests/unit/test_model_routing.py tests/test_intelligent_routing.py tests/test_adaptive_model_router_p7_02.py tests/test_agent_contracts.py tests/unit/test_pr4_specialist_orchestrator.py tests/unit/test_pr8_mds_workflow_engine.py tests/unit/test_p9_02_workflow_durability.py tests/test_context_retrieval.py tests/unit/test_p7_03_context_packs.py tests/unit/test_durable_memory.py tests/unit/test_discovery_memory.py tests/unit/test_dscvrysrch_research_memory.py tests/unit/test_discovery_envior_integration_p5_05.py tests/test_approval_gates.py tests/test_execution_sandbox.py tests/unit/test_mcp_server.py tests/unit/test_independent_eval.py tests/unit/test_pr11_independent_product_verifier.py tests/test_model_evaluation.py tests/test_master_orchestrator_pr17_1.py -q`
- **Suites Executed:** `22`
- **Passed:** `123` | **Failed:** `0` | **Skipped:** `0` | **Errors:** `0`
- **Duration:** `18.19s`
- **Known Failures:** None

## 8. PR Governance Metadata

- **Objective:** Establish the exact current state of ENVIOR's model gateway, agent runtime, MDS workflows, memory, Discovery integration, and independent verification before implementing PRs IA-02 through IA-19.
- **Database / Configuration Changes:** None (read-only audit and documentation).
- **Security Considerations:** Identified make_gemini_provider default model discrepancy (gemini-2.5-flash vs ALLOWED_REMOTE_MODELS) and duplicate secret redaction regex sets across model_gateway.py and model_routing.py; scheduled for remediation in PR IA-06.
- **Performance Considerations:** Local host target is 32 GB RAM with Radeon 840M integrated graphics; single active local Qwen session and RAM-aware scheduling are gated on PR IA-08 and PR IA-09.
- **Rollback Procedure:** Revert the PR IA-01 commit; no runtime behavior, APIs, or schemas are altered.
- **Remaining Limitations:** All missing Shared Intelligence Runtime layers (IA-02 through IA-19) remain unimplemented until their respective PRs pass verification.
