import React, { useCallback, useEffect, useState } from "react";
import { CommandPalette } from "./components/CommandPalette";
import { WorkspaceShell } from "./components/WorkspaceShell";
import {
  loadWorkspaceState,
  saveFieldNotes,
  saveTheme,
} from "./storage/localStore";
import type {
  AtlasWorkspaceState,
  FieldNote,
  FieldNoteKind,
  ThemeMode,
  WorkspaceView,
} from "./types/models";

export const App: React.FC = () => {
  const [state, setState] = useState<AtlasWorkspaceState>(() =>
    loadWorkspaceState()
  );
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [lastExportSummary, setLastExportSummary] = useState<string | null>(null);

  useEffect(() => {
    saveTheme(state.theme);
  }, [state.theme]);

  const handleToggleTheme = useCallback(() => {
    setState((prev) => ({
      ...prev,
      theme: (prev.theme === "warm-paper" ? "deep-ink" : "warm-paper") as ThemeMode,
    }));
  }, []);

  const handleSelectView = useCallback((activeView: WorkspaceView) => {
    setState((prev) => ({ ...prev, activeView }));
  }, []);

  const handleCreateNote = useCallback((kind: FieldNoteKind, title?: string) => {
    const now = new Date().toISOString();
    const note: FieldNote = {
      id: `fn-${Date.now()}`,
      kind,
      title: title || `Untitled ${kind}`,
      body: "",
      x: 120,
      y: 120,
      tags: [kind],
      updatedAt: now,
    };
    setState((prev) => {
      const nextNotes = [note, ...prev.fieldNotes];
      saveFieldNotes(nextNotes);
      return { ...prev, fieldNotes: nextNotes, activeView: "canvas" };
    });
  }, []);

  const handleExportWorkspace = useCallback(
    (format: "json" | "markdown") => {
      if (format === "json") {
        const payload = JSON.stringify(state, null, 2);
        setLastExportSummary(`Exported JSON (${payload.length} bytes)`);
      } else {
        const lines = [
          "# AtlasDesk Export",
          "",
          `Notes: ${state.fieldNotes.length}`,
          ...state.fieldNotes.map((n) => `- [${n.kind}] ${n.title}`),
        ];
        setLastExportSummary(`Exported Markdown (${lines.length} lines)`);
      }
    },
    [state]
  );

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPaletteOpen((open) => !open);
        return;
      }
      if (event.key === "Escape" && paletteOpen) {
        event.preventDefault();
        setPaletteOpen(false);
        return;
      }
      if (event.altKey && event.key === "1") {
        event.preventDefault();
        handleSelectView("today");
      } else if (event.altKey && event.key === "2") {
        event.preventDefault();
        handleSelectView("canvas");
      } else if (event.altKey && event.key === "3") {
        event.preventDefault();
        handleSelectView("synthesis");
      } else if (event.altKey && event.key.toLowerCase() === "t") {
        event.preventDefault();
        handleToggleTheme();
      }
    };

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [handleSelectView, handleToggleTheme, paletteOpen]);

  return (
    <>
      <WorkspaceShell
        theme={state.theme}
        activeView={state.activeView}
        onSelectView={handleSelectView}
        onToggleTheme={handleToggleTheme}
        onOpenCommandPalette={() => setPaletteOpen(true)}
        lastExportSummary={lastExportSummary}
        counts={{
          sessions: state.focusSessions.length,
          habits: state.habits.length,
          notes: state.fieldNotes.length,
          connections: state.noteConnections.length,
        }}
      />
      <CommandPalette
        isOpen={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        onCreateNote={handleCreateNote}
        onSelectView={handleSelectView}
        onToggleTheme={handleToggleTheme}
        onExportWorkspace={handleExportWorkspace}
      />
    </>
  );
};

export default App;
