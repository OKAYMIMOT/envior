import React from "react";
import type { ThemeMode, WorkspaceView } from "../types/models";

interface WorkspaceShellProps {
  theme: ThemeMode;
  activeView: WorkspaceView;
  onSelectView: (view: WorkspaceView) => void;
  onToggleTheme: () => void;
  onOpenCommandPalette: () => void;
  lastExportSummary?: string | null;
  counts: {
    sessions: number;
    habits: number;
    notes: number;
    connections: number;
  };
  children?: React.ReactNode;
}

export const WorkspaceShell: React.FC<WorkspaceShellProps> = ({
  theme,
  activeView,
  onSelectView,
  onToggleTheme,
  onOpenCommandPalette,
  lastExportSummary,
  counts,
  children,
}) => {
  return (
    <div className="atlas-shell" data-testid="atlas-workspace-shell">
      <aside className="atlas-sidebar">
        <div>
          <strong style={{ fontFamily: "var(--font-serif)", fontSize: "1.25rem" }}>
            AtlasDesk
          </strong>
          <div style={{ color: "var(--text-muted)", fontSize: "0.8rem" }}>
            Local-First Research Studio
          </div>
        </div>

        <button
          type="button"
          onClick={onOpenCommandPalette}
          data-testid="command-palette-trigger"
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            padding: "8px 12px",
            borderRadius: "var(--radius-sm)",
            border: "1px solid var(--border-subtle)",
            background: "var(--bg-elevated)",
            color: "var(--text-secondary)",
            cursor: "pointer",
            fontSize: "0.85rem",
          }}
        >
          <span>Command Palette…</span>
          <kbd className="atlas-kbd">Ctrl+K</kbd>
        </button>

        <nav style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
          {(["today", "canvas", "synthesis"] as WorkspaceView[]).map((view, idx) => (
            <button
              key={view}
              type="button"
              onClick={() => onSelectView(view)}
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                textAlign: "left",
                padding: "8px 12px",
                borderRadius: "var(--radius-sm)",
                border: "1px solid var(--border-subtle)",
                background:
                  activeView === view ? "var(--bg-elevated)" : "transparent",
                color: "var(--text-primary)",
                cursor: "pointer",
              }}
            >
              <span>{view.charAt(0).toUpperCase() + view.slice(1)}</span>
              <kbd className="atlas-kbd">Alt+{idx + 1}</kbd>
            </button>
          ))}
        </nav>

        <div style={{ marginTop: "auto" }}>
          <button
            type="button"
            onClick={onToggleTheme}
            style={{
              width: "100%",
              padding: "8px 12px",
              borderRadius: "var(--radius-sm)",
              border: "1px solid var(--border-subtle)",
              background: "var(--bg-elevated)",
              color: "var(--text-primary)",
              cursor: "pointer",
            }}
          >
            Theme: {theme === "warm-paper" ? "Warm Paper" : "Deep Ink"}
          </button>
        </div>
      </aside>

      <main className="atlas-main">
        <header>
          <h1 style={{ margin: 0, fontFamily: "var(--font-serif)" }}>
            {activeView === "today" && "Today — Focus & Daily Habits"}
            {activeView === "canvas" && "Spatial Research Canvas"}
            {activeView === "synthesis" && "Synthesis Grid"}
          </h1>
          <p style={{ color: "var(--text-secondary)", marginTop: "4px" }}>
            {counts.sessions} focus sessions · {counts.habits} habits ·{" "}
            {counts.notes} notes · {counts.connections} connections
          </p>
          {lastExportSummary && (
            <p
              data-testid="export-status"
              style={{ color: "var(--status-success)", fontSize: "0.85rem" }}
            >
              {lastExportSummary}
            </p>
          )}
        </header>
        {children}
      </main>
    </div>
  );
};
