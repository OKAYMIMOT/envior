import React, { useCallback, useMemo, useRef, useState } from "react";
import type { FieldNote, FieldNoteKind, NoteConnection } from "../types/models";

const NOTE_WIDTH = 220;
const NOTE_HEIGHT = 128;

const NOTE_KIND_META: Record<
  FieldNoteKind,
  { label: string; color: string; bg: string }
> = {
  source: {
    label: "Source",
    color: "var(--accent-primary)",
    bg: "var(--bg-elevated)",
  },
  insight: {
    label: "Insight",
    color: "var(--accent-secondary)",
    bg: "var(--bg-elevated)",
  },
  question: {
    label: "Question",
    color: "var(--status-warning)",
    bg: "var(--bg-elevated)",
  },
  hypothesis: {
    label: "Hypothesis",
    color: "var(--status-success)",
    bg: "var(--bg-elevated)",
  },
};

export interface SpatialCanvasViewProps {
  notes: FieldNote[];
  connections: NoteConnection[];
  onCreateNote: (kind: FieldNoteKind, title?: string) => void;
  onMoveNote: (noteId: string, x: number, y: number) => void;
  onUpdateNote: (noteId: string, patch: { title?: string; body?: string }) => void;
  onDeleteNote: (noteId: string) => void;
  onCreateConnection: (fromNoteId: string, toNoteId: string, label?: string) => void;
  onDeleteConnection: (connectionId: string) => void;
}

export function buildBezierPath(from: FieldNote, to: FieldNote): string {
  const x1 = from.x + NOTE_WIDTH / 2;
  const y1 = from.y + NOTE_HEIGHT / 2;
  const x2 = to.x + NOTE_WIDTH / 2;
  const y2 = to.y + NOTE_HEIGHT / 2;
  const dx = Math.max(60, Math.abs(x2 - x1) * 0.45);
  const cx1 = x1 + (x2 >= x1 ? dx : -dx);
  const cx2 = x2 - (x2 >= x1 ? dx : -dx);
  return `M ${x1} ${y1} C ${cx1} ${y1}, ${cx2} ${y2}, ${x2} ${y2}`;
}

export const SpatialCanvasView: React.FC<SpatialCanvasViewProps> = ({
  notes,
  connections,
  onCreateNote,
  onMoveNote,
  onUpdateNote,
  onDeleteNote,
  onCreateConnection,
  onDeleteConnection,
}) => {
  const boardRef = useRef<HTMLDivElement | null>(null);
  const [dragging, setDragging] = useState<{
    noteId: string;
    offsetX: number;
    offsetY: number;
  } | null>(null);
  const [connectFromId, setConnectFromId] = useState<string | null>(null);

  const notesById = useMemo(
    () => new Map(notes.map((n) => [n.id, n])),
    [notes]
  );

  const handlePointerDown = useCallback(
    (event: React.PointerEvent<HTMLDivElement>, note: FieldNote) => {
      if ((event.target as HTMLElement).closest("input, textarea, button")) {
        return;
      }
      const boardRect = boardRef.current?.getBoundingClientRect();
      if (!boardRect) return;
      event.currentTarget.setPointerCapture(event.pointerId);
      setDragging({
        noteId: note.id,
        offsetX: event.clientX - boardRect.left - note.x,
        offsetY: event.clientY - boardRect.top - note.y,
      });
    },
    []
  );

  const handlePointerMove = useCallback(
    (event: React.PointerEvent<HTMLDivElement>) => {
      if (!dragging || !boardRef.current) return;
      const boardRect = boardRef.current.getBoundingClientRect();
      const nextX = Math.max(0, Math.round(event.clientX - boardRect.left - dragging.offsetX));
      const nextY = Math.max(0, Math.round(event.clientY - boardRect.top - dragging.offsetY));
      onMoveNote(dragging.noteId, nextX, nextY);
    },
    [dragging, onMoveNote]
  );

  const handlePointerUp = useCallback(() => {
    setDragging(null);
  }, []);

  const handleConnectClick = useCallback(
    (noteId: string) => {
      if (!connectFromId) {
        setConnectFromId(noteId);
        return;
      }
      if (connectFromId === noteId) {
        setConnectFromId(null);
        return;
      }
      onCreateConnection(connectFromId, noteId);
      setConnectFromId(null);
    },
    [connectFromId, onCreateConnection]
  );

  return (
    <section
      aria-label="Spatial Research Canvas"
      style={{ display: "flex", flexDirection: "column", gap: "var(--space-4)" }}
    >
      <div
        style={{
          display: "flex",
          flexWrap: "wrap",
          alignItems: "center",
          justifyContent: "space-between",
          gap: "var(--space-3)",
        }}
      >
        <div style={{ display: "flex", flexWrap: "wrap", gap: "var(--space-2)" }}>
          {(["source", "insight", "question", "hypothesis"] as FieldNoteKind[]).map(
            (kind) => (
              <button
                key={kind}
                type="button"
                onClick={() => onCreateNote(kind)}
                style={{
                  padding: "6px 12px",
                  borderRadius: "var(--radius-sm)",
                  border: "1px solid var(--border-subtle)",
                  background: "var(--bg-surface)",
                  color: NOTE_KIND_META[kind].color,
                  fontFamily: "var(--font-sans)",
                  fontSize: "0.85rem",
                  fontWeight: 600,
                  cursor: "pointer",
                }}
              >
                + {NOTE_KIND_META[kind].label}
              </button>
            )
          )}
        </div>
        <div
          style={{
            fontSize: "0.82rem",
            color: connectFromId ? "var(--accent-secondary)" : "var(--text-muted)",
            fontFamily: "var(--font-mono)",
          }}
        >
          {connectFromId
            ? "Select target note to finish connection..."
            : `${notes.length} notes · ${connections.length} connections`}
        </div>
      </div>

      <div
        ref={boardRef}
        data-testid="spatial-canvas-board"
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        style={{
          position: "relative",
          minHeight: "560px",
          background: "var(--bg-surface)",
          backgroundImage:
            "radial-gradient(var(--border-subtle) 1px, transparent 1px)",
          backgroundSize: "24px 24px",
          border: "1px solid var(--border-subtle)",
          borderRadius: "var(--radius-lg)",
          overflow: "hidden",
          userSelect: dragging ? "none" : "auto",
        }}
      >
        <svg
          data-testid="canvas-connections-svg"
          aria-label="Note Connections"
          style={{
            position: "absolute",
            inset: 0,
            width: "100%",
            height: "100%",
            pointerEvents: "none",
          }}
        >
          {connections.map((conn) => {
            const from = notesById.get(conn.fromNoteId);
            const to = notesById.get(conn.toNoteId);
            if (!from || !to) return null;
            const d = buildBezierPath(from, to);
            return (
              <g key={conn.id}>
                <path
                  d={d}
                  fill="none"
                  stroke="var(--accent-secondary)"
                  strokeWidth={2}
                  strokeLinecap="round"
                  style={{ pointerEvents: "stroke", cursor: "pointer" }}
                  onClick={() => onDeleteConnection(conn.id)}
                >
                  <title>Click to remove connection</title>
                </path>
              </g>
            );
          })}
        </svg>

        {notes.map((note) => {
          const meta = NOTE_KIND_META[note.kind];
          const isConnectingFrom = connectFromId === note.id;
          return (
            <article
              key={note.id}
              data-note-id={note.id}
              data-note-kind={note.kind}
              onPointerDown={(e) => handlePointerDown(e, note)}
              style={{
                position: "absolute",
                left: `${note.x}px`,
                top: `${note.y}px`,
                width: `${NOTE_WIDTH}px`,
                minHeight: `${NOTE_HEIGHT}px`,
                background: "var(--bg-surface)",
                border: isConnectingFrom
                  ? "2px solid var(--accent-secondary)"
                  : "1px solid var(--border-subtle)",
                borderRadius: "var(--radius-md)",
                boxShadow: "var(--shadow-sm)",
                padding: "var(--space-3)",
                cursor: dragging?.noteId === note.id ? "grabbing" : "grab",
                display: "flex",
                flexDirection: "column",
                gap: "var(--space-2)",
              }}
            >
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: "var(--space-2)",
                }}
              >
                <span
                  style={{
                    fontSize: "0.72rem",
                    fontWeight: 600,
                    textTransform: "uppercase",
                    letterSpacing: "0.04em",
                    color: meta.color,
                    background: meta.bg,
                    padding: "2px 8px",
                    borderRadius: "999px",
                  }}
                >
                  {meta.label}
                </span>
                <div style={{ display: "flex", gap: "4px" }}>
                  <button
                    type="button"
                    onClick={() => handleConnectClick(note.id)}
                    title={
                      connectFromId
                        ? "Connect to this note"
                        : "Start connection from this note"
                    }
                    style={{
                      fontSize: "0.72rem",
                      padding: "2px 6px",
                      borderRadius: "var(--radius-sm)",
                      border: "1px solid var(--border-subtle)",
                      background: isConnectingFrom
                        ? "var(--accent-secondary)"
                        : "var(--bg-canvas)",
                      color: isConnectingFrom ? "#ffffff" : "var(--text-secondary)",
                      cursor: "pointer",
                    }}
                  >
                    {isConnectingFrom ? "Cancel" : "Link"}
                  </button>
                  <button
                    type="button"
                    onClick={() => onDeleteNote(note.id)}
                    aria-label={`Delete ${note.title}`}
                    style={{
                      fontSize: "0.72rem",
                      padding: "2px 6px",
                      borderRadius: "var(--radius-sm)",
                      border: "1px solid var(--border-subtle)",
                      background: "var(--bg-canvas)",
                      color: "var(--text-muted)",
                      cursor: "pointer",
                    }}
                  >
                    ×
                  </button>
                </div>
              </div>

              <input
                type="text"
                value={note.title}
                onChange={(e) => onUpdateNote(note.id, { title: e.target.value })}
                aria-label="Note title"
                style={{
                  border: "none",
                  background: "transparent",
                  color: "var(--text-primary)",
                  fontFamily: "var(--font-serif)",
                  fontSize: "0.98rem",
                  fontWeight: 600,
                  outline: "none",
                  width: "100%",
                }}
              />

              <textarea
                value={note.body}
                onChange={(e) => onUpdateNote(note.id, { body: e.target.value })}
                placeholder="Write field note..."
                rows={2}
                aria-label="Note body"
                style={{
                  border: "none",
                  resize: "none",
                  background: "transparent",
                  color: "var(--text-secondary)",
                  fontFamily: "var(--font-sans)",
                  fontSize: "0.82rem",
                  outline: "none",
                  width: "100%",
                }}
              />
            </article>
          );
        })}
      </div>
    </section>
  );
};
