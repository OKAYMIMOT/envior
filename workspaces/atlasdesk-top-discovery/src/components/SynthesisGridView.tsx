import React, { useMemo, useState } from "react";
import type { FieldNote, FieldNoteKind, NoteConnection } from "../types/models";
import { filterSynthesisNotes } from "../utils/exportUtils";

interface SynthesisGridViewProps {
  notes: FieldNote[];
  connections: NoteConnection[];
  onOpenExportModal: (format?: "markdown" | "json") => void;
  onDeleteNote: (noteId: string) => void;
  onOpenInCanvas: () => void;
}

const KIND_FILTERS: Array<{ value: FieldNoteKind | "all"; label: string }> = [
  { value: "all", label: "All" },
  { value: "source", label: "Source" },
  { value: "insight", label: "Insight" },
  { value: "question", label: "Question" },
  { value: "hypothesis", label: "Hypothesis" },
];

const KIND_ACCENT: Record<FieldNoteKind, string> = {
  source: "var(--accent-primary)",
  insight: "var(--accent-secondary)",
  question: "var(--status-warning)",
  hypothesis: "var(--status-success)",
};

export const SynthesisGridView: React.FC<SynthesisGridViewProps> = ({
  notes,
  connections,
  onOpenExportModal,
  onDeleteNote,
  onOpenInCanvas,
}) => {
  const [query, setQuery] = useState("");
  const [kindFilter, setKindFilter] = useState<FieldNoteKind | "all">("all");

  const filteredNotes = useMemo(
    () => filterSynthesisNotes(notes, query, kindFilter),
    [notes, query, kindFilter]
  );

  const connectionCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const conn of connections) {
      counts[conn.fromNoteId] = (counts[conn.fromNoteId] ?? 0) + 1;
      counts[conn.toNoteId] = (counts[conn.toNoteId] ?? 0) + 1;
    }
    return counts;
  }, [connections]);

  return (
    <section
      data-testid="synthesis-grid-view"
      style={{ display: "flex", flexDirection: "column", gap: "var(--space-4)" }}
    >
      <div
        style={{
          display: "flex",
          flexWrap: "wrap",
          alignItems: "center",
          justifyContent: "space-between",
          gap: "var(--space-3)",
          padding: "var(--space-4)",
          background: "var(--bg-surface)",
          border: "1px solid var(--border-subtle)",
          borderRadius: "var(--radius-lg)",
          boxShadow: "var(--shadow-sm)",
        }}
      >
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search notes by title, body, kind, or tag..."
          data-testid="synthesis-search-input"
          aria-label="Search Synthesis Grid"
          style={{
            flex: "1 1 260px",
            padding: "8px 12px",
            borderRadius: "var(--radius-sm)",
            border: "1px solid var(--border-subtle)",
            background: "var(--bg-canvas)",
            color: "var(--text-primary)",
            fontFamily: "var(--font-sans)",
            fontSize: "0.9rem",
          }}
        />

        <div style={{ display: "flex", flexWrap: "wrap", gap: "6px" }}>
          {KIND_FILTERS.map((item) => {
            const active = kindFilter === item.value;
            return (
              <button
                key={item.value}
                type="button"
                data-testid={`synthesis-filter-${item.value}`}
                onClick={() => setKindFilter(item.value)}
                style={{
                  padding: "6px 12px",
                  borderRadius: "999px",
                  border: "1px solid var(--border-subtle)",
                  background: active
                    ? "var(--accent-primary)"
                    : "var(--bg-elevated)",
                  color: active ? "#ffffff" : "var(--text-secondary)",
                  cursor: "pointer",
                  fontSize: "0.8rem",
                  fontWeight: 600,
                }}
              >
                {item.label}
              </button>
            );
          })}
        </div>

        <button
          type="button"
          data-testid="open-export-modal"
          onClick={() => onOpenExportModal("markdown")}
          style={{
            padding: "8px 14px",
            borderRadius: "var(--radius-sm)",
            border: "1px solid var(--accent-primary)",
            background: "var(--accent-primary)",
            color: "#ffffff",
            cursor: "pointer",
            fontSize: "0.85rem",
            fontWeight: 600,
          }}
        >
          Export Markdown / JSON
        </button>
      </div>

      <div
        style={{
          fontSize: "0.85rem",
          color: "var(--text-muted)",
          fontFamily: "var(--font-mono)",
        }}
      >
        Showing {filteredNotes.length} of {notes.length} notes
      </div>

      {filteredNotes.length === 0 ? (
        <div
          style={{
            padding: "var(--space-8)",
            textAlign: "center",
            background: "var(--bg-surface)",
            border: "1px dashed var(--border-subtle)",
            borderRadius: "var(--radius-lg)",
            color: "var(--text-secondary)",
          }}
        >
          No notes match your search. Try clearing filters or create notes on the{" "}
          <button
            type="button"
            onClick={onOpenInCanvas}
            style={{
              background: "none",
              border: "none",
              color: "var(--accent-primary)",
              cursor: "pointer",
              textDecoration: "underline",
              padding: 0,
              font: "inherit",
            }}
          >
            Spatial Research Canvas
          </button>
          .
        </div>
      ) : (
        <div
          data-testid="synthesis-card-grid"
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fill, minmax(260px, 1fr))",
            gap: "var(--space-4)",
          }}
        >
          {filteredNotes.map((note) => (
            <article
              key={note.id}
              data-testid={`synthesis-card-${note.id}`}
              style={{
                display: "flex",
                flexDirection: "column",
                gap: "var(--space-2)",
                padding: "var(--space-4)",
                background: "var(--bg-surface)",
                border: "1px solid var(--border-subtle)",
                borderRadius: "var(--radius-md)",
                boxShadow: "var(--shadow-sm)",
              }}
            >
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: "8px",
                }}
              >
                <span
                  style={{
                    padding: "2px 8px",
                    borderRadius: "999px",
                    background: "var(--bg-elevated)",
                    color: KIND_ACCENT[note.kind],
                    fontSize: "0.72rem",
                    fontWeight: 600,
                    textTransform: "uppercase",
                  }}
                >
                  {note.kind}
                </span>
                <span
                  style={{
                    fontFamily: "var(--font-mono)",
                    fontSize: "0.75rem",
                    color: "var(--text-muted)",
                  }}
                >
                  {connectionCounts[note.id] ?? 0} links
                </span>
              </div>

              <h3
                style={{
                  margin: 0,
                  fontFamily: "var(--font-serif)",
                  fontSize: "1.05rem",
                  color: "var(--text-primary)",
                }}
              >
                {note.title}
              </h3>

              <p
                style={{
                  margin: 0,
                  fontSize: "0.85rem",
                  color: "var(--text-secondary)",
                  lineHeight: 1.45,
                  flex: 1,
                }}
              >
                {note.body || "No note body yet."}
              </p>

              <div
                style={{
                  display: "flex",
                  flexWrap: "wrap",
                  gap: "4px",
                  marginTop: "var(--space-1)",
                }}
              >
                {note.tags.map((tag) => (
                  <span
                    key={tag}
                    style={{
                      padding: "2px 6px",
                      borderRadius: "var(--radius-sm)",
                      background: "var(--bg-elevated)",
                      color: "var(--text-muted)",
                      fontFamily: "var(--font-mono)",
                      fontSize: "0.72rem",
                    }}
                  >
                    #{tag}
                  </span>
                ))}
              </div>

              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  marginTop: "var(--space-2)",
                  paddingTop: "var(--space-2)",
                  borderTop: "1px solid var(--border-subtle)",
                }}
              >
                <button
                  type="button"
                  onClick={onOpenInCanvas}
                  style={{
                    background: "none",
                    border: "none",
                    color: "var(--accent-secondary)",
                    cursor: "pointer",
                    fontSize: "0.8rem",
                    padding: 0,
                  }}
                >
                  View on Canvas
                </button>
                <button
                  type="button"
                  onClick={() => onDeleteNote(note.id)}
                  style={{
                    background: "none",
                    border: "none",
                    color: "var(--status-warning)",
                    cursor: "pointer",
                    fontSize: "0.8rem",
                    padding: 0,
                  }}
                >
                  Delete
                </button>
              </div>
            </article>
          ))}
        </div>
      )}
    </section>
  );
};
