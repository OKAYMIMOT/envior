import React, { useEffect, useMemo, useRef, useState } from "react";
import type { FieldNoteKind, WorkspaceView } from "../types/models";

export interface PaletteCommand {
  id: string;
  label: string;
  category: "Note" | "Navigation" | "Theme" | "Export";
  shortcut?: string;
  keywords: string[];
  action: () => void;
}

interface CommandPaletteProps {
  isOpen: boolean;
  onClose: () => void;
  onCreateNote: (kind: FieldNoteKind, title?: string) => void;
  onSelectView: (view: WorkspaceView) => void;
  onToggleTheme: () => void;
  onExportWorkspace: (format: "json" | "markdown") => void;
}

export const CommandPalette: React.FC<CommandPaletteProps> = ({
  isOpen,
  onClose,
  onCreateNote,
  onSelectView,
  onToggleTheme,
  onExportWorkspace,
}) => {
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const commands = useMemo<PaletteCommand[]>(
    () => [
      {
        id: "create-note-insight",
        label: "New Insight Note",
        category: "Note",
        shortcut: "N",
        keywords: ["note", "create", "insight", "new"],
        action: () => onCreateNote("insight", query.trim() || undefined),
      },
      {
        id: "create-note-source",
        label: "New Source Note",
        category: "Note",
        keywords: ["note", "create", "source", "reference"],
        action: () => onCreateNote("source", query.trim() || undefined),
      },
      {
        id: "create-note-question",
        label: "New Question Note",
        category: "Note",
        keywords: ["note", "create", "question"],
        action: () => onCreateNote("question", query.trim() || undefined),
      },
      {
        id: "create-note-hypothesis",
        label: "New Hypothesis Note",
        category: "Note",
        keywords: ["note", "create", "hypothesis"],
        action: () => onCreateNote("hypothesis", query.trim() || undefined),
      },
      {
        id: "view-today",
        label: "Switch to Today View",
        category: "Navigation",
        shortcut: "Alt+1",
        keywords: ["today", "focus", "habits", "view"],
        action: () => onSelectView("today"),
      },
      {
        id: "view-canvas",
        label: "Switch to Spatial Research Canvas",
        category: "Navigation",
        shortcut: "Alt+2",
        keywords: ["canvas", "spatial", "board", "view"],
        action: () => onSelectView("canvas"),
      },
      {
        id: "view-synthesis",
        label: "Switch to Synthesis Grid",
        category: "Navigation",
        shortcut: "Alt+3",
        keywords: ["synthesis", "grid", "search", "view"],
        action: () => onSelectView("synthesis"),
      },
      {
        id: "toggle-theme",
        label: "Toggle Theme (Warm Paper / Deep Ink)",
        category: "Theme",
        shortcut: "Alt+T",
        keywords: ["theme", "dark", "light", "warm", "ink"],
        action: onToggleTheme,
      },
      {
        id: "export-json",
        label: "Export Workspace as JSON",
        category: "Export",
        keywords: ["export", "json", "backup", "download"],
        action: () => onExportWorkspace("json"),
      },
      {
        id: "export-markdown",
        label: "Export Workspace as Markdown",
        category: "Export",
        keywords: ["export", "markdown", "md", "notes"],
        action: () => onExportWorkspace("markdown"),
      },
    ],
    [onCreateNote, onExportWorkspace, onSelectView, onToggleTheme, query]
  );

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return commands;
    return commands.filter(
      (cmd) =>
        cmd.label.toLowerCase().includes(q) ||
        cmd.category.toLowerCase().includes(q) ||
        cmd.keywords.some((kw) => kw.includes(q))
    );
  }, [commands, query]);

  useEffect(() => {
    if (isOpen) {
      setQuery("");
      setActiveIndex(0);
      inputRef.current?.focus();
    }
  }, [isOpen]);

  useEffect(() => {
    setActiveIndex(0);
  }, [query]);

  if (!isOpen) return null;

  const executeCommand = (cmd: PaletteCommand | undefined) => {
    if (!cmd) return;
    cmd.action();
    onClose();
  };

  const handleKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActiveIndex((prev) => (filtered.length ? (prev + 1) % filtered.length : 0));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActiveIndex((prev) =>
        filtered.length ? (prev - 1 + filtered.length) % filtered.length : 0
      );
    } else if (event.key === "Enter") {
      event.preventDefault();
      executeCommand(filtered[activeIndex]);
    } else if (event.key === "Escape") {
      event.preventDefault();
      onClose();
    }
  };

  return (
    <div
      className="atlas-palette-backdrop"
      data-testid="command-palette-backdrop"
      onClick={onClose}
    >
      <div
        className="atlas-palette-dialog"
        role="dialog"
        aria-modal="true"
        aria-label="Command Palette"
        data-testid="command-palette"
        onClick={(e) => e.stopPropagation()}
      >
        <input
          ref={inputRef}
          type="text"
          className="atlas-palette-input"
          placeholder="Type a command or search (notes, views, theme, export)..."
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={handleKeyDown}
          aria-label="Search commands"
        />
        <ul className="atlas-palette-list" role="listbox">
          {filtered.length === 0 ? (
            <li
              style={{
                padding: "12px",
                color: "var(--text-muted)",
                fontSize: "0.875rem",
              }}
            >
              No matching commands
            </li>
          ) : (
            filtered.map((cmd, index) => (
              <li key={cmd.id} role="option" aria-selected={index === activeIndex}>
                <button
                  type="button"
                  className="atlas-palette-item"
                  data-active={index === activeIndex ? "true" : "false"}
                  onMouseEnter={() => setActiveIndex(index)}
                  onClick={() => executeCommand(cmd)}
                >
                  <span>
                    <span style={{ color: "var(--text-muted)", marginRight: "8px" }}>
                      {cmd.category}
                    </span>
                    {cmd.label}
                  </span>
                  {cmd.shortcut && <kbd className="atlas-kbd">{cmd.shortcut}</kbd>}
                </button>
              </li>
            ))
          )}
        </ul>
      </div>
    </div>
  );
};
