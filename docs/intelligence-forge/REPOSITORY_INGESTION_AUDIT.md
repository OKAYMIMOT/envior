# ENVIOR — Repository Ingestion & Software Intelligence Forge Audit

**Audit Date:** 2026-12-14  
**Scope:** Actual verified filesystem, `workers/intelligence/`, `packages/dscvrysrch/`, `knowledge/ingestion/`, `scripts/`, and `tests/`.

---

## 1. Current Architecture
- **Control Plane & API:** FastAPI (`app/main.py`, live at `https://enviorlab.app`) + React/TypeScript Dashboard (`apps/dashboard/`) + Local Terminal & Preview Bridge (`scripts/agy_terminal_bridge.py` on `127.0.0.1:8787`).
- **Autonomous Discovery & Build Loop:** `packages/dscvrysrch/` (`factory_research.py`, `continuous_builder.py`) → `project-inbox/` (`roadmap/`, `prs/`) → `scripts/envior_autonomous_runner.py` (local Ollama swarm `qwen2.5-coder:14b` / `qwen4:latest`) → `workspaces/<slug>/`.
- **Software Intelligence Workers (`workers/intelligence/`):** 36 modular Python engines covering snapshotting, structural DNA, capability extraction, compatibility analysis, quality verification, gap discovery, semantic/context retrieval, and model routing.

## 2. Existing Ingestion Functionality
- **Hook-Disabled OSS Runner (`scripts/ingest_oss_repo.py`):** Shallow-clones (`--depth 1`, `core.hooksPath=/dev/null`, `core.longpaths=true`, short Windows temp path `C:\e\i-*\r`), resolves commit SHA, computes SHA-256 content hashes (`workers/intelligence/snapshot.py` with Windows `\\?\` extended-length path support), extracts Structural DNA (`structural_dna.py`), analyzes CI/workflows (`workflow_permission.py`), extracts reusable capabilities (`capability_extractor_v2.py`), evaluates runtime intelligence (`runtime_intelligence.py`), and checks license boundaries (`quality_scoring.py`).
- **Sequential Batch Runner (`scripts/ingest_20_repos_batch.py`):** Ingests repositories one at a time, persisting `knowledge/ingestion/batch_20_summary.json` after each repository.

## 3. Existing Catalog Capabilities
- `workers/intelligence/capability_catalog.py` & `software_knowledge_library.py` store provenance-linked capabilities with SPDX license verdicts (`PERMISSIVE_REUSE_ELIGIBLE`, `BLOCKED_FOR_DIRECT_SOURCE_REUSE`, `LEGAL_REVIEW_REQUIRED`).
- `workers/intelligence/capability_search.py` & `context_retrieval.py` provide keyword + semantic retrieval over extracted capabilities.

## 4. Verified Repository Inventory (`knowledge/ingestion/` — 30 Repositories)
### A. Pre-Existing Baseline Repositories (9 verified on disk)
1. `appsmith`
2. `chatwoot`
3. `docuseal`
4. `erpnext`
5. `focalboard`
6. `inventree`
7. `paperless-ngx`
8. `plane`
9. `superset`

### B. Tooling & Design System Ingestion (1 verified on disk)
10. `google-stitch` (`@google/stitch` v0.14.1 CLI, MCP & Skills — 10 L3 capabilities)

### C. Software Intelligence Forge 20-Repository Expansion (20/20 verified on disk)
11. `temporal` (`temporalio/temporal`) — 4,538 files, 16 capabilities, MIT
12. `n8n` (`n8n-io/n8n`) — 38,897 files, 7 capabilities, detected (Sustainable Use / Fair-code — review required)
13. `kestra` (`kestra-io/kestra`) — 7,164 files, 19 capabilities, Apache-2.0
14. `openhands` (`OpenHands/OpenHands`) — 3,169 files, 11 capabilities, MIT
15. `litellm` (`BerriAI/litellm`) — 17,713 files, 3 capabilities, MIT
16. `vllm` (`vllm-project/vllm`) — 10,647 files, 11 capabilities, Apache-2.0
17. `langfuse` (`langfuse/langfuse`) — 9,559 files, 9 capabilities, MIT
18. `promptfoo` (`promptfoo/promptfoo`) — 5,878 files, 9 capabilities, MIT
19. `ragas` (`explodinggradients/ragas`) — 694 files, 3 capabilities, Apache-2.0
20. `guardrails` (`guardrails-ai/guardrails`) — 563 files, 4 capabilities, Apache-2.0
21. `browser-use` (`browser-use/browser-use`) — 147 files, 4 capabilities, MIT
22. `playwright` (`microsoft/playwright`) — 3,153 files, 7 capabilities, Apache-2.0
23. `e2b` (`e2b-dev/E2B`) — 1,309 files, 4 capabilities, Apache-2.0
24. `daytona` (`daytonaio/daytona`) — 3 files (stub/redirect), 0 capabilities, unknown
25. `semgrep` (`semgrep/semgrep`) — 13,249 files, 6 capabilities, GPL-3.0 (Reference Only / Pattern Extraction)
26. `trivy` (`aquasecurity/trivy`) — 3,359 files, 10 capabilities, Apache-2.0
27. `opentelemetry-collector` (`open-telemetry/opentelemetry-collector`) — 2,995 files, 24 capabilities, Apache-2.0
28. `dagger` (`dagger/dagger`) — 20,595 files, 19 capabilities, Apache-2.0
29. `qdrant` (`qdrant/qdrant`) — 2,758 files, 5 capabilities, Apache-2.0
30. `neo4j` (`neo4j/neo4j`) — 14,566 files, 0 capabilities, AGPL-3.0 (Reference Only / Copyleft Boundary)

## 5–9. Extraction, Search, Composition, Agents & Verification
- **Extraction:** `capability_extractor_v2.py`, `component_extraction.py`, `structural_dna.py`.
- **Search & Retrieval:** `capability_search.py`, `context_retrieval.py`, `repo_recommender.py`.
- **Composition:** `compatibility_v2.py`, `compatibility_analysis.py`, `gap_discovery.py`.
- **Autonomous Agents:** `scripts/envior_autonomous_runner.py` + `packages/dscvrysrch/`.
- **Verification:** 95+ pytest suites including `tests/test_e2e_idea_to_product.py` and the workspace-aware Rule 001 UI Integrity Gate (`tests/test_ui_button_and_link_integrity.py` with `ENVIOR_TARGET_WORKSPACE`).

## 10. Missing Functionality & Technical Limitations
1. **Unified Cross-Repo Capability Index:** The 20 newly ingested repositories each have individual `knowledge/ingestion/<slug>/` artifacts, but need a unified searchable index + cross-repo composition query test so ENVIOR can compose multi-repo architectures directly from them.
2. **Copyleft / Fair-Code Boundary Enforcement:** `semgrep` (GPL-3.0), `neo4j` (AGPL-3.0), and `n8n` (Fair-code) must be strictly tagged `REFERENCE_ONLY` for architectural pattern extraction (never direct source copying).
3. **`daytonaio/daytona` Shallow Stub:** Only 3 files were present on the default branch; requires deeper branch/monorepo inspection if direct code patterns are needed.

## 11–13. New vs Overlapping Additions & Ingestion Order
- **Genuinely New Capabilities (18 of 20):** All 9 baseline repos were end-user business apps (CRM, ERP, BI, PM, DMS, Low-Code). The 20 new repos add **infrastructure, AI orchestration, observability, sandboxing, security scanning, browser automation, and vector/graph intelligence** — zero duplication with the 9 baseline apps.
- **Recommended Reuse Priority:**
  1. **Tier 1 (Immediate Permissive Reuse — MIT/Apache-2.0):** `temporal`, `kestra`, `openhands`, `litellm`, `vllm`, `langfuse`, `promptfoo`, `ragas`, `guardrails`, `browser-use`, `playwright`, `e2b`, `trivy`, `opentelemetry-collector`, `dagger`, `qdrant`.
  2. **Tier 2 (Reference / Pattern Extraction Only):** `n8n`, `semgrep` (GPL-3.0), `neo4j` (AGPL-3.0), `daytona` (verify target branch).
