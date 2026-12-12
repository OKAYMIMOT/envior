# ADR-001 (PR 0.2): Discovery Network Ecosystem Architecture & Boundaries

- **Status:** Accepted
- **Date:** 2026-12-12
- **Specification:** `DISCOVERY_NETWORK_MASTER_SPECIFICATION.md` (v1.0)

---

## 1. Ecosystem Identity & Independent Deployability
Discovery Network is an ecosystem of **distinct, independently testable and deployable intelligence systems** sharing a common infrastructure core (`Discovery Core`), rather than one monolithic prompt-switched agent:

| Component | Role / Domain Ownership | Deployability |
|---|---|---|
| **Discovery Core** | Identity/RBAC, Source Registry, Immutable Evidence Ledger, Knowledge Graph, Problem/Hypothesis/Experiment Registries, Event Bus, Audit & Cost Controls | Independent service (`services/discovery-core`) |
| **FRONTIER** | Problem & opportunity discovery (`ProblemCandidate`, `ProblemDossier`) | Independent service/module |
| **EVIDENCE** | Scientific, documentary & empirical research (`ResearchQuestion`, reviews) | Independent service/module |
| **FAILURE LAB** | Independent adversarial verification & falsification (never shares prompt/memory bias with generator) | Independent service/module |
| **PATTERN** | Cross-disciplinary mechanism & transfer discovery | Independent service/module |
| **AFTERMATH** | Consequence analysis, causal scenarios & calibrated simulation | Independent service/module |
| **HUMANITY ATLAS** | Aggregated human needs, service availability & resource-gap mapping | Independent service/module |
| **GHOST** | Authorized workflow archaeology & operational bottleneck discovery | Independent service/module |
| **ENVIOR** | Existing independent AI Software Foundry & POC Lab | **Preserved as independent product**; integrated via narrow versioned adapter |

---

## 2. ENVIOR Integration Boundary
- **Do NOT absorb ENVIOR into Discovery Network or rebuild its existing capabilities.**
- Discovery Network communicates with ENVIOR strictly through a **narrow versioned adapter** (`POST /api/v1/compositions/plan`, `POST /api/v1/compositions/assemble`, `POST /api/v1/repositories/*`, `POST /api/v1/environments`).
- ENVIOR receives bounded engineering/experiment specifications and returns execution evidence, SBOMs, provenance, and test artifacts.

---

## 3. Initial Research Scope
- **Domain:** Social and industrial problems, starting with **resource recovery and redistribution**.
- **Target Maturity:** Exceptional Level 1 (traceable sources, evidence-linked research, knowledge graph, evaluation) and bounded Level 2 (controlled computational experiments, simulations, and prototypes).

---

## 4. High-Autonomy Boundaries & Enforceable Human Approval Gates
- **Autonomous (Allowed without human pause):** Public-source research, data-quality scoring, isolated synthetic-data experiments, unit/integration tests, and non-billable local/sandbox prototypes.
- **Human Approval Required (Hard Gate):** External outreach/contact, private/sensitive or real beneficiary data, new paid/billable cloud infrastructure, production deployments, and consequential real-world actions.

---

## 5. Explicit Non-Goals & Truth Boundaries
Discovery Network must never claim guaranteed novel scientific laws, proof of causality from correlation alone, calibrated simulation outside validated domains, or legal permission to collect private data or reuse restricted code. Failed hypotheses and contradicted claims are preserved permanently in the Evidence Ledger.
