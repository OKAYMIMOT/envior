import React, { useEffect, useState } from "react";
import { WorkspaceShell } from "./components/WorkspaceShell";
import { loadWorkspaceState, saveTheme } from "./storage/localStore";
import type { AtlasWorkspaceState, ThemeMode, WorkspaceView } from "./types/models";

export const App: React.FC = () => {
  const [state, setState] = useState<AtlasWorkspaceState>(() =>
    loadWorkspaceState()
  );

  useEffect(() => {
    saveTheme(state.theme);
  }, [state.theme]);

  const handleToggleTheme = () => {
    setState((prev) => ({
      ...prev,
      theme: (prev.theme === "warm-paper" ? "deep-ink" : "warm-paper") as ThemeMode,
    }));
  };

  const handleSelectView = (activeView: WorkspaceView) => {
    setState((prev) => ({ ...prev, activeView }));
  };

  return (
    <WorkspaceShell
      theme={state.theme}
      activeView={state.activeView}
      onSelectView={handleSelectView}
      onToggleTheme={handleToggleTheme}
      counts={{
        sessions: state.focusSessions.length,
        habits: state.habits.length,
        notes: state.fieldNotes.length,
        connections: state.noteConnections.length,
      }}
    />
  );
};

export default App;
