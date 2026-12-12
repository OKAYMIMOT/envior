# Envior Full 6-Gate Benchmark Report — VaultFlow (Run #02)

- **Date:** 2026-12-12
- **Control Plane:** `https://enviorlab.app` (IP-restricted to owner)
- **Project:** `VaultFlow` — Multi-Tenant Enterprise Document, Approval & Compliance Portal
- **Matched UI/UX Design Archetype:** `mantine` (**Dense Enterprise Admin**) from `knowledge/design_catalog.json`
- **Workspace Output:** `workspaces/vaultflow`
- **Paid LLM Token Spend:** **$0.00** (100% deterministic reuse-first planning, design matching, & assembly)

---

## 1. Catalog Snapshot at Run Time
- **Registered Repositories:** 46 total (**39 `ANALYZED`**, including 18+ of the 20 newly queued UI/UX design repos)
- **Extracted Capabilities:** **48 total**
- **Target Stack:** `backend: python`, `frontend: typescript`, `infra: aws-ecs`

---

## 2. Full 6-Gate Verification Summary

| Gate | Stage | Status | Latency | Details |
|---|---|---|---|---|
| **Gate 1** | Project Registration (`POST /api/v1/projects`) | **PASS** | 134.5 ms | Registered `vaultflow` (`201 Created`) |
| **Gate 2** | POC Lab Environment (`POST /api/v1/environments`) | **PASS** | 139.7 ms | Created `vaultflow-sandbox` (`201 Created`) |
| **Gate 3** | Composition Manifest (`POST /api/v1/compositions/plan`) | **PASS** | 237.7 ms | Selected **18** capabilities (**16 `reuse_unchanged`**) |
| **Gate 4** | Workspace Assembly + UI/UX Catalog (`assemble_workspace`) | **PASS** | 62.9 ms | Auto-matched **`mantine` (Dense Enterprise Admin)**, extracted `['Report', 'Notification', 'EmailAlert']`, generated SQLite + interactive Web App UI + React/Zustand scaffold |
| **Gate 5** | Automated Testing (`pytest`) | **PASS** | 640.0 ms | `1 passed` out of the box (zero `PYTHONPATH` setup needed!) |
| **Gate 6** | Security POC Lab Scan (`ruff check --select S,B,E,F`) | **PASS (0 Critical/High)** | 115.1 ms | **0 security vulnerabilities**; only 4 `E501` line-length style warnings in generated `app/main.py` and 3 expected `S101` test `assert` notices |

---

## 3. Improvements Verified Since Run #01
- `pyproject.toml` auto-generation eliminated the `PYTHONPATH` pytest failure.
- Domain entity extraction automatically detected `['Report', 'Notification', 'EmailAlert']`.
- 20-Archetype UI/UX Design Catalog automatically matched `mantine` (`Dense Enterprise Admin`) to the enterprise B2B portal requirements.
- Generated app now serves a real, SQLite-backed interactive Web App UI at `/` alongside `/docs`.
