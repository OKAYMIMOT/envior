import type {
  AtlasWorkspaceState,
  FieldNote,
  FieldNoteKind,
} from "../types/models";

export type ExportFormat = "markdown" | "json";

export function filterSynthesisNotes(
  notes: FieldNote[],
  query: string,
  kindFilter: FieldNoteKind | "all"
): FieldNote[] {
  const needle = query.trim().toLowerCase();
  return notes.filter((note) => {
    if (kindFilter !== "all" && note.kind !== kindFilter) {
      return false;
    }
    if (!needle) {
      return true;
    }
    return (
      note.title.toLowerCase().includes(needle) ||
      note.body.toLowerCase().includes(needle) ||
      note.kind.toLowerCase().includes(needle) ||
      note.tags.some((tag) => tag.toLowerCase().includes(needle))
    );
  });
}

export function buildMarkdownExport(state: AtlasWorkspaceState): string {
  const lines: string[] = [
    "# AtlasDesk Workspace Export",
    "",
    `- **Theme:** ${state.theme}`,
    `- **Focus Sessions:** ${state.focusSessions.length}`,
    `- **Habits:** ${state.habits.length}`,
    `- **Field Notes:** ${state.fieldNotes.length}`,
    `- **Connections:** ${state.noteConnections.length}`,
    "",
    "## Field Notes",
  ];

  if (state.fieldNotes.length === 0) {
    lines.push("_No field notes yet._");
  } else {
    for (const note of state.fieldNotes) {
      const tags = note.tags.length > 0 ? ` (${note.tags.join(", ")})` : "";
      lines.push(`### [${note.kind.toUpperCase()}] ${note.title}${tags}`);
      if (note.body.trim()) {
        lines.push(note.body.trim());
      }
      lines.push("");
    }
  }

  lines.push("## Connections");
  if (state.noteConnections.length === 0) {
    lines.push("_No connections yet._");
  } else {
    const titleById = new Map(state.fieldNotes.map((n) => [n.id, n.title]));
    for (const conn of state.noteConnections) {
      const fromTitle = titleById.get(conn.fromNoteId) ?? conn.fromNoteId;
      const toTitle = titleById.get(conn.toNoteId) ?? conn.toNoteId;
      const label = conn.label ? ` — ${conn.label}` : "";
      lines.push(`- ${fromTitle} -> ${toTitle}${label}`);
    }
  }

  return lines.join("\n");
}

export function buildJsonExport(state: AtlasWorkspaceState): string {
  return JSON.stringify(state, null, 2);
}
