# ENVIOR Ingestion Report — Google Stitch (`@google/stitch` CLI, MCP & Skills)

- **Source:** `https://stitch.google.com/docs/cli/mcp-and-skills/`
- **Installed CLI:** `@google/stitch` `v0.14.1` (`C:\Users\miles\AppData\Roaming\npm\node_modules\@google\stitch`)
- **Installed Agent Skill:** `C:\Users\miles\.agents\skills\stitch\SKILL.md`
- **MCP Server:** `stitch` (`stitch_find`, `stitch_get`, `stitch_create`, `stitch_delete`, `stitch_edit`, `stitch_generate`, `stitch_url`)
- **Reusable Capabilities Extracted:** **10** (L3-ready for ENVIOR UI generation, `DESIGN.md` extraction, live screen capture, and visual QA)

## Extracted Reusable Capabilities
1. **Stitch Design Flow State Machine** (`stitch status --flow=design --json`)
2. **DESIGN.md Specification Extractor & Sync** (`references/design-md.md`)
3. **Stitch Canvas Project & ETag File Sync** (`references/canvas-projects.md`)
4. **Live Browser DOM & Screenshot Capture** (`stitch capture browser`)
5. **Automated Running-App vs DESIGN.md Review** (`flows/review.md`)
6. **Codebase-to-Stitch Design Importer** (`references/code-to-design.md`)
7. **Stitch Design System Management** (`references/design-system.md`)
8. **UI Design Prompt Vocabulary & Style Enhancer** (`references/prompt-keywords.md`)
9. **Product-Type to Component & Layout Mappings** (`references/design-mappings.md`)
10. **Stitch MCP Server Tool Suite** (`stitch_*` MCP tools)

## ENVIOR Integration Notes
- Run `stitch status --flow=design --json` before UI builds.
- Extract/maintain `DESIGN.md` at every workspace root.
- Capture live preview screens (`stitch capture browser`) and review against `DESIGN.md` before approving UI exit gates.
