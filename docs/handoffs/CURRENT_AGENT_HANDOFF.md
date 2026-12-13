# ENVIOR — Active Engineering Handoff

**Repository:** `https://github.com/OKAYMIMOT/envior`  
**Product Direction:** CLI + API-first AI Software Foundry with a continuously expanding Software Intelligence Library and integrated POC Lab.  
**Operating Principle:** Understand first. Preserve working systems. Build incrementally. Prove everything.

> [!NOTE]
> Full historical specification (1,688 lines) was archived on 2026-12-13 to [ARCHIVE_AGENT_HANDOFF_2026_12.md](./ARCHIVE_AGENT_HANDOFF_2026_12.md).

## Current Priorities
1. **Security & Local-First:** `ENVIOR_AUTH_MODE="dev"` is blocked outside local development; `/overview` HTML interpolation is escaped; personal IP was removed from `infrastructure/aws/ecs/main.tf`.
2. **Cross-Project Intelligence:** Extend repo analysis beyond Python/FastAPI to detect JS/TS/Electron IPC routes (`ipcMain.handle`) and Node/Playwright test suites (`*.test.js`, `*.spec.ts`).
3. **Modularity:** Keep new modules under 300 lines with focused unit tests.
