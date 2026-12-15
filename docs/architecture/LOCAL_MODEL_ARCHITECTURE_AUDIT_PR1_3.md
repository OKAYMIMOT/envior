# PR 1.3 — Phase 0 — Audit and baseline (LM-01)

- **Generated at:** `2026-12-15T17:08:39.335984+00:00`
- **Exit gate passed:** `True`
- **Reused L3 capabilities:** `instructor-container-blueprint`, `instructor-data-models`, `instructor-api-subsystem`, `resend-python-container-blueprint`, `openai-swarm-data-models`, `qdrant-client-data-models`, `unleash-client-python-container-blueprint`, `stripe-python-api-subsystem`

## 1. Component Inventory

| Domain | Component | Status | Verified Files |
|---|---|---|---|
| `model_gateway` | Model Gateway & Provider Routing | `implemented` | 3/3 |
| `qwen_support` | Qwen Registry & Local Inference Adapter | `implemented` | 3/3 |
| `agents_and_prompts` | Agent Contracts & Specialist Orchestration | `partial` | 2/2 |
| `mds_orchestration` | MDS Durable Workflow & Subagent Coordination | `implemented` | 2/2 |
| `session_handling` | Model Session Manager | `implemented` | 2/2 |
| `hardware_monitoring` | Hardware-Aware Inference Scheduler | `implemented` | 2/2 |
| `context_engine` | Context Retrieval, Assembly & Pack Builder | `implemented` | 3/3 |
| `memory` | Durable Memory & Audit | `implemented` | 3/3 |
| `evaluation` | Model Evaluation & Engineering Benchmarks | `partial` | 3/3 |
| `ui_and_routes` | Model Observatory & Benchmark Routes | `partial` | 2/2 |

## 2. Reuse / Extend / Replace Matrix

| Domain | Existing Module | Decision | Target PR | Rationale |
|---|---|---|---|---|
| `model_gateway` | `workers/intelligence/model_gateway.py` | `extend` | LM-03 / LM-07 | Reuse existing gateway and extend with specialist profile routing and escalation. |
| `qwen_support` | `workers/intelligence/qwen_model_registry.py` | `extend` | LM-02 / LM-04 | Reuse versioned Qwen registry and attach benchmark qualification thresholds per specialist profile. |
| `session_handling` | `workers/intelligence/model_session_manager.py` | `reuse_as_is` | LM-05 | Existing resident-model session manager already supports shared sessions and eviction. |
| `hardware_monitoring` | `workers/intelligence/hardware_scheduler.py` | `reuse_as_is` | LM-06 | Existing hardware scheduler already enforces RAM headroom and safe concurrency. |
| `context_engine` | `workers/intelligence/context_assembly_engine.py` | `extend` | LM-09 | Reuse context assembly and extend with per-specialist token budgets and provenance checks. |
| `memory` | `workers/intelligence/durable_memory.py` | `reuse_as_is` | LM-10 | Reuse durable and shared intelligence memory without creating parallel memory stores. |
| `evaluation` | `workers/intelligence/engineering_task_benchmark.py` | `extend` | LM-04 / LM-11 | Extend existing benchmark harness with specialist profile qualification suites and held-out checks. |
| `agents_and_prompts` | `packages/agent_orchestration/agent_contracts.py` | `extend` | LM-08 | Bind existing agent contracts to specialist profiles via policy rather than hardcoded model IDs. |
| `mds_orchestration` | `apps/control-plane/app/subagent_delegation_routes.py` | `reuse_as_is` | LM-10 | Reuse existing MDS and subagent delegation workflows so agents share model infrastructure. |
| `ui_and_routes` | `apps/control-plane/app/local_model_benchmark_routes.py` | `extend` | LM-14 | Extend existing benchmark and observatory routes to surface specialist routing and qualification state. |

## 3. Baseline Benchmark Report

- **Hardware profile:** `workstation-32gb-radeon-840m` (32.0 GB total / 24.0 GB available, AMD Radeon 840M (iGPU))
- **Base registry models:** 7
- **Registered Qwen models:** 5
- **Defined specialist profiles:** 8
- **Qualified specialist profiles:** 0
- **Measured live inference runs:** 0

### Known Baseline Limitations

- No candidate Qwen model is qualified for a specialist profile until LM-04 benchmarks run.
- Baseline report records static hardware constraints and registry state; live tok/s and TTFT require local runtime execution.
- Only one active local model should be resident by default on 32 GB RAM hosts.
