# Discovery Network — Benchmark and Acceptance Plan (PR 0.6)

This document defines the measurable, reproducible baseline comparisons, per-system acceptance metrics, and end-to-end pilot benchmark required before implementing Discovery Network features.

All benchmark contracts and evaluation rules are enforced in code in [`packages/discovery_contracts/benchmarks.py`](../../packages/discovery_contracts/benchmarks.py).

## 1. Core Metric Dimensions

Every end-to-end pilot benchmark MUST define measurable metrics across all five required dimensions (`MetricCategory`):

| Dimension | Enum Value | Purpose |
| --- | --- | --- |
| Cost | `cost` | Inference token spend and sandbox compute USD per dossier/profile |
| Latency | `latency` | End-to-end and per-stage wall-clock P95 execution time |
| Accuracy | `accuracy` | Precision, recall, F1, or expert-panel agreement against gold fixtures |
| Evidence Quality | `evidence_quality` | Citation traceability, provenance coverage, and false-positive challenge rate |
| Reproducibility | `reproducibility` | Seeded replay determinism and verdict parity across repeated runs |

## 2. Specialized System Baselines & Acceptance Metrics

Each specialized system has a registered `SystemBenchmarkSpec` in `CORE_SYSTEM_BENCHMARKS` with a declared baseline, versioned dataset fixture, and deterministic seed:

| System | Benchmark ID | Baseline Comparison | Fixture ID |
| --- | --- | --- | --- |
| **FRONTIER** | `bench.frontier.v1` | Manual literature triage + keyword heuristics | `fixture.frontier.problem_corpus.v1` |
| **EVIDENCE** | `bench.evidence.v1` | Single-pass BM25 retrieval without citation verification | `fixture.evidence.claim_verification.v1` |
| **FAILURE_LAB** | `bench.failure_lab.v1` | Unstructured LLM critique without adversarial checklist | `fixture.failure_lab.flawed_hypotheses.v1` |
| **PATTERN** | `bench.pattern.v1` | Single-domain semantic similarity search | `fixture.pattern.cross_domain_analogies.v1` |
| **AFTERMATH** | `bench.aftermath.v1` | Static impact checklist without scenario simulation | `fixture.aftermath.consequence_scenarios.v1` |
| **HUMANITY_ATLAS** | `bench.humanity_atlas.v1` | Unweighted aggregate public indicator tables | `fixture.humanity_atlas.needs_indicators.v1` |
| **GHOST** | `bench.ghost.v1` | Manual workflow interviews without trace mining | `fixture.ghost.workflow_traces.v1` |

## 3. End-to-End Pilot Benchmark

`END_TO_END_PILOT_BENCHMARK` (`pilot.discovery_network.e2e.v1`) evaluates the full pipeline across `FRONTIER`, `EVIDENCE`, `FAILURE_LAB`, and `AFTERMATH` handing off to ENVIOR POC Lab on `pilot-fixtures-2026.1` (seed `42`):

- **Cost (`pilot.cost_per_dossier_usd`):** `<= $5.00` (baseline `$15.00`)
- **Latency (`pilot.p95_e2e_latency_s`):** `<= 180s` (baseline `600s`)
- **Accuracy (`pilot.hypothesis_decision_accuracy`):** `>= 0.85` (baseline `0.60`)
- **Evidence Quality (`pilot.evidence_traceability_rate`):** `>= 0.98` (baseline `0.70`)
- **Reproducibility (`pilot.run_reproducibility_rate`):** `>= 0.95` (baseline `0.75`)

## 4. Acceptance Gate Enforcement

`evaluate_benchmark_run(spec, measurements)` fails closed:
1. Any missing declared metric fails the run (`missing_metrics`).
2. Any observed metric violating its `target_threshold` in the declared `ComparisonDirection` fails the run (`failed_metrics`).
3. A benchmark passes if and only if all declared metrics are present and meet their target thresholds.
