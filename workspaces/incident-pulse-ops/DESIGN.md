# DESIGN.md — Incident Pulse Ops

## Design Tokens
- **Background:** `#0d1117`
- **Surface / Panel:** `#161b22`
- **Border:** `#30363d`
- **Primary Text:** `#e6edf3`
- **Muted Text:** `#8b949e`
- **Accent (Action / Links):** `#2f81f7`
- **Warning (SEV2 / Escalate):** `#d29922`
- **Danger (SEV1 / Breach):** `#f85149`
- **Success (Resolved / OK):** `#3fb950`
- **Typography:** `system-ui, -apple-system, sans-serif` (20px header, 16px section headings, 13px metadata)
- **Radii:** `10px` cards, `8px` incident rows, `6px` inputs/buttons, `999px` severity badges

## Layout Structure
- Top bar with title, subtitle, and live **Refresh** action.
- Two-column operational grid (`1fr 2fr`):
  - Left column: **Trigger Alert / Incident** form + active **Escalation Policies**.
  - Right column: **Active Incident Queue** with per-incident SLA timer, runbook link, Acknowledge / Escalate / Resolve controls, and inline **Post-Mortem Markdown Export** viewer.
