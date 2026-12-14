export type ThemeMode = "warm-paper" | "deep-ink";

export type WorkspaceView = "today" | "canvas" | "synthesis";

export interface FocusSession {
  id: string;
  label: string;
  durationMinutes: number;
  completedAt: string;
  status: "active" | "completed" | "cancelled";
}

export interface Habit {
  id: string;
  title: string;
  rhythmDays: boolean[];
  streak: number;
  createdAt: string;
}

export type FieldNoteKind = "source" | "insight" | "question" | "hypothesis";

export interface FieldNote {
  id: string;
  kind: FieldNoteKind;
  title: string;
  body: string;
  x: number;
  y: number;
  tags: string[];
  updatedAt: string;
}

export interface NoteConnection {
  id: string;
  fromNoteId: string;
  toNoteId: string;
  label?: string;
}

export interface AtlasWorkspaceState {
  theme: ThemeMode;
  activeView: WorkspaceView;
  focusSessions: FocusSession[];
  habits: Habit[];
  fieldNotes: FieldNote[];
  noteConnections: NoteConnection[];
}
