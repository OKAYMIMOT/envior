import React, { useCallback, useEffect, useState } from "react";
import { CommandPalette } from "./components/CommandPalette";
import { ExportModal } from "./components/ExportModal";
import { SpatialCanvasView } from "./components/SpatialCanvasView";
import { SynthesisGridView } from "./components/SynthesisGridView";
import { TodayView } from "./components/TodayView";
import { WorkspaceShell } from "./components/WorkspaceShell";
import type { ExportFormat } from "./utils/exportUtils";
import {
  loadWorkspaceState,
  saveFieldNotes,
  saveFocusSessions,
  saveHabits,
  saveNoteConnections,
  saveTheme,
} from "./storage/localStore";
import type {
  AtlasWorkspaceState,
  FieldNote,
  FieldNoteKind,
  FocusSession,
  Habit,
  NoteConnection,
  ThemeMode,
  WorkspaceView,
} from "./types/models";

export const App: React.FC = () => {
  const [state, setState] = useState<AtlasWorkspaceState>(() =>
    loadWorkspaceState()
  );
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [exportModalOpen, setExportModalOpen] = useState(false);
  const [exportFormat, setExportFormat] = useState<ExportFormat>("markdown");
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

  const handleCompleteSession = useCallback(
    (durationMinutes: 25 | 50 | 5, label: string) => {
      const session: FocusSession = {
        id: `fs-${Date.now()}`,
        label,
        durationMinutes,
        completedAt: new Date().toISOString(),
        status: "completed",
      };
      setState((prev) => {
        const nextSessions = [session, ...prev.focusSessions];
        saveFocusSessions(nextSessions);
        return { ...prev, focusSessions: nextSessions };
      });
    },
    []
  );

  const handleAddHabit = useCallback((title: string) => {
    const habit: Habit = {
      id: `hb-${Date.now()}`,
      title,
      rhythmDays: [false, false, false, false, false, false, false],
      streak: 0,
      createdAt: new Date().toISOString(),
    };
    setState((prev) => {
      const nextHabits = [...prev.habits, habit];
      saveHabits(nextHabits);
      return { ...prev, habits: nextHabits };
    });
  }, []);

  const handleToggleHabitDay = useCallback((habitId: string, dayIndex: number) => {
    setState((prev) => {
      const nextHabits = prev.habits.map((habit) => {
        if (habit.id !== habitId) return habit;
        const days = [...habit.rhythmDays];
        while (days.length < 7) days.push(false);
        days[dayIndex] = !days[dayIndex];
        let streak = 0;
        for (let i = days.length - 1; i >= 0; i -= 1) {
          if (days[i]) streak += 1;
          else break;
        }
        return { ...habit, rhythmDays: days, streak };
      });
      saveHabits(nextHabits);
      return { ...prev, habits: nextHabits };
    });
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

  const handleMoveNote = useCallback((noteId: string, x: number, y: number) => {
    const now = new Date().toISOString();
    setState((prev) => {
      const nextNotes = prev.fieldNotes.map((n) =>
        n.id === noteId ? { ...n, x, y, updatedAt: now } : n
      );
      saveFieldNotes(nextNotes);
      return { ...prev, fieldNotes: nextNotes };
    });
  }, []);

  const handleUpdateNote = useCallback(
    (noteId: string, patch: { title?: string; body?: string }) => {
      const now = new Date().toISOString();
      setState((prev) => {
        const nextNotes = prev.fieldNotes.map((n) =>
          n.id === noteId ? { ...n, ...patch, updatedAt: now } : n
        );
        saveFieldNotes(nextNotes);
        return { ...prev, fieldNotes: nextNotes };
      });
    },
    []
  );

  const handleDeleteNote = useCallback((noteId: string) => {
    setState((prev) => {
      const nextNotes = prev.fieldNotes.filter((n) => n.id !== noteId);
      const nextConnections = prev.noteConnections.filter(
        (c) => c.fromNoteId !== noteId && c.toNoteId !== noteId
      );
      saveFieldNotes(nextNotes);
      saveNoteConnections(nextConnections);
      return {
        ...prev,
        fieldNotes: nextNotes,
        noteConnections: nextConnections,
      };
    });
  }, []);

  const handleCreateConnection = useCallback(
    (fromNoteId: string, toNoteId: string, label?: string) => {
      if (fromNoteId === toNoteId) return;
      const conn: NoteConnection = {
        id: `nc-${Date.now()}`,
        fromNoteId,
        toNoteId,
        label,
      };
      setState((prev) => {
        const nextConnections = [...prev.noteConnections, conn];
        saveNoteConnections(nextConnections);
        return { ...prev, noteConnections: nextConnections };
      });
    },
    []
  );

  const handleDeleteConnection = useCallback((connectionId: string) => {
    setState((prev) => {
      const nextConnections = prev.noteConnections.filter(
        (c) => c.id !== connectionId
      );
      saveNoteConnections(nextConnections);
      return { ...prev, noteConnections: nextConnections };
    });
  }, []);

  const handleOpenExportModal = useCallback((format: ExportFormat = "markdown") => {
    setExportFormat(format);
    setExportModalOpen(true);
  }, []);

  const handleExportWorkspace = useCallback(
    (format: "json" | "markdown") => {
      setExportFormat(format);
      setExportModalOpen(true);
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
      >
        {state.activeView === "today" && (
          <TodayView
            focusSessions={state.focusSessions}
            habits={state.habits}
            paletteOpen={paletteOpen}
            onCompleteSession={handleCompleteSession}
            onAddHabit={handleAddHabit}
            onToggleHabitDay={handleToggleHabitDay}
          />
        )}
        {state.activeView === "canvas" && (
          <SpatialCanvasView
            notes={state.fieldNotes}
            connections={state.noteConnections}
            onCreateNote={handleCreateNote}
            onMoveNote={handleMoveNote}
            onUpdateNote={handleUpdateNote}
            onDeleteNote={handleDeleteNote}
            onCreateConnection={handleCreateConnection}
            onDeleteConnection={handleDeleteConnection}
          />
        )}
        {state.activeView === "synthesis" && (
          <SynthesisGridView
            notes={state.fieldNotes}
            connections={state.noteConnections}
            onOpenExportModal={handleOpenExportModal}
            onDeleteNote={handleDeleteNote}
            onOpenInCanvas={() => handleSelectView("canvas")}
          />
        )}
      </WorkspaceShell>
      <CommandPalette
        isOpen={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        onCreateNote={handleCreateNote}
        onSelectView={handleSelectView}
        onToggleTheme={handleToggleTheme}
        onExportWorkspace={handleExportWorkspace}
      />
      <ExportModal
        isOpen={exportModalOpen}
        initialFormat={exportFormat}
        state={state}
        onClose={() => setExportModalOpen(false)}
        onExportComplete={(summary) => setLastExportSummary(summary)}
      />
    </>
  );
};

export default App;
