import type {
  AtlasWorkspaceState,
  FieldNote,
  FocusSession,
  Habit,
  NoteConnection,
  ThemeMode,
} from "../types/models";

export const STORAGE_KEYS = {
  theme: "atlasdesk.theme.v1",
  focusSessions: "atlasdesk.focusSessions.v1",
  habits: "atlasdesk.habits.v1",
  fieldNotes: "atlasdesk.fieldNotes.v1",
  noteConnections: "atlasdesk.noteConnections.v1",
} as const;

export const DEFAULT_WORKSPACE_STATE: AtlasWorkspaceState = {
  theme: "warm-paper",
  activeView: "today",
  focusSessions: [],
  habits: [],
  fieldNotes: [],
  noteConnections: [],
};

function readJson<T>(key: string, fallback: T): T {
  try {
    const raw = window.localStorage.getItem(key);
    if (!raw) return fallback;
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

function writeJson<T>(key: string, value: T): void {
  window.localStorage.setItem(key, JSON.stringify(value));
}

export function loadTheme(): ThemeMode {
  const saved = window.localStorage.getItem(STORAGE_KEYS.theme);
  return saved === "deep-ink" ? "deep-ink" : "warm-paper";
}

export function saveTheme(theme: ThemeMode): void {
  window.localStorage.setItem(STORAGE_KEYS.theme, theme);
  document.documentElement.setAttribute("data-theme", theme);
}

export function loadFocusSessions(): FocusSession[] {
  return readJson<FocusSession[]>(STORAGE_KEYS.focusSessions, []);
}

export function saveFocusSessions(sessions: FocusSession[]): void {
  writeJson(STORAGE_KEYS.focusSessions, sessions);
}

export function loadHabits(): Habit[] {
  return readJson<Habit[]>(STORAGE_KEYS.habits, []);
}

export function saveHabits(habits: Habit[]): void {
  writeJson(STORAGE_KEYS.habits, habits);
}

export function loadFieldNotes(): FieldNote[] {
  return readJson<FieldNote[]>(STORAGE_KEYS.fieldNotes, []);
}

export function saveFieldNotes(notes: FieldNote[]): void {
  writeJson(STORAGE_KEYS.fieldNotes, notes);
}

export function loadNoteConnections(): NoteConnection[] {
  return readJson<NoteConnection[]>(STORAGE_KEYS.noteConnections, []);
}

export function saveNoteConnections(connections: NoteConnection[]): void {
  writeJson(STORAGE_KEYS.noteConnections, connections);
}

export function loadWorkspaceState(): AtlasWorkspaceState {
  return {
    theme: loadTheme(),
    activeView: "today",
    focusSessions: loadFocusSessions(),
    habits: loadHabits(),
    fieldNotes: loadFieldNotes(),
    noteConnections: loadNoteConnections(),
  };
}
