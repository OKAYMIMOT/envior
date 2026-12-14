# AtlasDesk — Design System (`DESIGN.md`)

> Canonical design specification for Google Stitch Canvas and AtlasDesk UI builds (PR 1.0+).

## 1. Visual Philosophy
AtlasDesk unifies deep focus, daily habit tracking, and spatial research synthesis in a calm, tactile workspace. It ships with two first-class CSS token themes toggled via `data-theme`:
- **Warm Paper Light** (`data-theme="warm-paper"`): Low-glare editorial paper surface for daytime reading and synthesis.
- **Deep Ink Dark** (`data-theme="deep-ink"`): High-contrast slate-ink surface for late-night focus sessions.

## 2. Color Tokens

| Token | Warm Paper Light | Deep Ink Dark | Usage |
| :--- | :--- | :--- | :--- |
| `--bg-canvas` | `#FAF7F2` | `#0F1419` | Primary workspace & spatial canvas background |
| `--bg-surface` | `#FFFFFF` | `#171E26` | Sidebar, cards, and note surfaces |
| `--bg-elevated` | `#F3EDE3` | `#1F2933` | Active navigation items, hover states, chips |
| `--border-subtle` | `#E5DDD0` | `#2B3845` | 1px hairlines, dividers, card borders |
| `--text-primary` | `#1F1D1A` | `#F1F5F9` | Primary headings and body copy |
| `--text-secondary` | `#5C564D` | `#9FB0C2` | Subtitles, metadata, secondary labels |
| `--text-muted` | `#8A8275` | `#6C8094` | Timestamps, placeholders, keyboard hints |
| `--accent-primary` | `#B45309` | `#F59E0B` | Primary actions, focus timer ring, active highlights |
| `--accent-secondary` | `#0F766E` | `#2DD4BF` | Spatial note connections and insight badges |
| `--status-success` | `#15803D` | `#22C55E` | Completed focus sessions and habit streaks |
| `--status-warning` | `#C2410C` | `#FB923C` | Attention states and unsaved warnings |

## 3. Typography
- **UI Sans (`--font-sans`):** `Inter`, system sans-serif — navigation, controls, metadata.
- **Editorial Serif (`--font-serif`):** `Newsreader`, Georgia, serif — workspace brand title, view headers, long-form notes.
- **Monospace (`--font-mono`):** `JetBrains Mono`, ui-monospace — timer countdowns, keyboard shortcuts, JSON/Markdown export previews.

## 4. Spacing, Radii & Elevation
- **Spacing scale:** `--space-1` (`4px`), `--space-2` (`8px`), `--space-3` (`12px`), `--space-4` (`16px`), `--space-6` (`24px`), `--space-8` (`32px`).
- **Border radii:** `--radius-sm` (`6px`), `--radius-md` (`10px`), `--radius-lg` (`14px`).
- **Elevation:** `--shadow-sm` (`0 1px 3px rgba(31, 29, 26, 0.08)` in Warm Paper; `0 1px 3px rgba(0, 0, 0, 0.45)` in Deep Ink).

## 5. Layout Architecture
- **Unified Workspace Shell:** Two-column CSS Grid (`240px` persistent left navigation sidebar + `1fr` fluid main stage).
- **Navigation Views:** `Today` (Focus Timer & Habits), `Canvas` (Spatial Research Board), `Synthesis` (Searchable Grid).
- **Theme Switcher:** Anchored at the bottom of the left sidebar, persisted in `localStorage` (`atlasdesk.theme.v1`).

## 6. Command Palette & Keyboard Navigation (PR 2.0)
- **Global Trigger:** `Ctrl+K` / `Cmd+K` opens the centered Command Palette overlay (`width: min(560px, 92vw)`, `padding-top: 12vh`, backdrop `rgba(15, 20, 25, 0.48)`).
- **Dialog Surface:** `--bg-surface` with `1px solid var(--border-subtle)`, `--radius-lg` (`14px`), and `--shadow-sm`.
- **Keyboard Navigation:** `ArrowDown` / `ArrowUp` cycles active command (`--bg-elevated` highlight), `Enter` executes, `Escape` dismisses.
- **Shortcut Badges (`.atlas-kbd`):** `--font-mono`, `0.72rem`, `--radius-sm` (`6px`), `--bg-canvas` fill, `--text-muted` foreground (`Ctrl+K`, `Alt+1`, `Alt+2`, `Alt+3`, `Alt+T`).

## 7. Today View: Focus Timer & Daily Habit Tracker (PR 3.0)
- **Layout:** Responsive two-column CSS Grid (`repeat(auto-fit, minmax(300px, 1fr))`, `--space-6` gap) with `--bg-surface` cards (`--radius-lg`, `1px solid var(--border-subtle)`, `--shadow-sm`).
- **Focus Timer (25m / 50m / 5m):**
  - Preset buttons (`25m`, `50m`, `5m`) use `--font-mono`, `--radius-sm`; active preset uses `--accent-primary` fill with `#FFFFFF` text.
  - Circular SVG progress ring (`176x176`, radius `72`, stroke width `8px`): track uses `--border-subtle`, active arc uses `--accent-primary` rotated `-90deg`.
  - Countdown display uses `--font-mono` (`2rem`, weight `600`).
  - `Space` keyboard shortcut toggles Start/Pause when focus is not inside an input/textarea and Command Palette is closed.
- **Daily Habit Tracker (7-Day Rhythm Dots):**
  - Each habit row displays title, monospace streak counter (`--status-success`), and 7 circular day buttons (`26x26`, `999px` radius) for `M T W T F S S`.
  - Active rhythm dots use `--status-success` fill with `#FFFFFF` label; inactive dots use `--bg-elevated` with `--text-muted`.

## 8. Spatial Research Canvas & SVG Connections (PR 4.0)
- **Canvas Board:** Fluid `min-height: 560px` container (`--bg-surface`, `1px solid var(--border-subtle)`, `--radius-lg`) with a `24px x 24px` subtle dot-grid background (`radial-gradient(var(--border-subtle) 1px, transparent 1px)`).
- **Draggable Note Cards (`220px` width, `128px` min-height):**
  - Surface uses `--bg-surface`, `1px solid var(--border-subtle)`, `--radius-md` (`10px`), and `--shadow-sm`.
  - Active link-source highlight switches border to `2px solid var(--accent-secondary)`.
  - Note title uses `--font-serif` (`0.98rem`, weight `600`); body uses `--font-sans` (`0.82rem`, `--text-secondary`).
- **Note Kind Badges (Pill, `999px` radius, `--bg-elevated` fill):**
  - `Source`: `--accent-primary`
  - `Insight`: `--accent-secondary`
  - `Question`: `--status-warning`
  - `Hypothesis`: `--status-success`
- **Live SVG Bezier Connections:**
  - Full-bleed `<svg>` overlay (`pointer-events: none`) renders cubic Bezier curves (`M x1 y1 C cx1 y1, cx2 y2, x2 y2`) connecting note card centers.
  - Stroke uses `--accent-secondary`, `strokeWidth: 2`, `strokeLinecap: round`; clicking a curve removes the connection.

## 9. Synthesis Grid View & Markdown/JSON Export Modal (PR 5.0)
- **Search & Filter Toolbar:**
  - Full-width surface card (`--bg-surface`, `1px solid var(--border-subtle)`, `--radius-lg`, `--shadow-sm`) with search input (`--bg-canvas`, `--radius-sm`), pill-shaped kind filter chips (`All`, `Source`, `Insight`, `Question`, `Hypothesis` — active chip uses `--accent-primary` fill with `#FFFFFF` text), and primary `Export Markdown / JSON` CTA button.
- **Responsive Synthesis Card Grid:**
  - CSS Grid (`repeat(auto-fill, minmax(260px, 1fr))`, `--space-4` gap).
  - Cards use `--bg-surface`, `1px solid var(--border-subtle)`, `--radius-md` (`10px`), `--shadow-sm`, displaying kind badge, monospace connection count, `--font-serif` title, `--font-sans` body excerpt, `#tag` chips, and quick actions (`View on Canvas`, `Delete`).
- **Markdown/JSON Export Modal (`role="dialog"`):**
  - Centered overlay (`width: min(680px, 94vw)`, `max-height: 82vh`, backdrop `rgba(15, 20, 25, 0.52)`) with `Markdown (.md)` and `JSON (.json)` format tabs (`--font-mono`).
  - Live scrollable `<pre>` preview (`--bg-canvas`, `--font-mono`, `0.8rem`, `--radius-md`) with `Copy to Clipboard` and `Download` actions.
