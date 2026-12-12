# Envior Project Inbox (Roadmap, Mission & PRs)

Drop your project `.md` files into these two folders so Envior and AGY can read, remember, and refer back to them consistently throughout autonomous execution:

- **`roadmap/`** — Project goal, mission, architecture plan, milestones, and roadmap `.md` files.
- **`prs/`** — Individual PR specs, feature tickets, acceptance criteria, and checklist `.md` files (e.g., `PR-01-auth.md`, `PR-02-dashboard.md`).

## How Envior Uses This Folder
1. **Single Source of Truth:** Every autonomous build/iteration reads `roadmap/*.md` first to stay aligned with your goal, plan, and mission.
2. **Sequential PR Execution:** Works through `prs/*.md` in order, checking off acceptance criteria and running automated tests + Security POC Lab gates after each PR.
3. **Persistent Memory:** Synced with your project's NotebookLM `"start"` file and Envior's catalog so nothing is forgotten across sessions.
