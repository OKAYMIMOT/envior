import { useEffect, useState } from "react";
import { Search, Command } from "lucide-react";

export interface PaletteItem {
  id: string;
  label: string;
  category: string;
  action: () => void;
}

interface CommandPaletteProps {
  items: PaletteItem[];
}

export function CommandPalette({ items }: CommandPaletteProps) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setOpen((v) => !v);
      } else if (e.key === "Escape") {
        setOpen(false);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  if (!open) {
    return (
      <button
        className="btn-secondary"
        onClick={() => setOpen(true)}
        title="Command Palette (Ctrl+K)"
        style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12 }}
      >
        <Command size={13} /> Ctrl+K
      </button>
    );
  }

  const filtered = items.filter(
    (i) =>
      i.label.toLowerCase().includes(query.toLowerCase()) ||
      i.category.toLowerCase().includes(query.toLowerCase())
  );

  return (
    <div
      onClick={() => setOpen(false)}
      style={{
        position: "fixed",
        inset: 0,
        background: "rgba(0,0,0,0.65)",
        zIndex: 999,
        display: "flex",
        alignItems: "flex-start",
        justifyContent: "center",
        paddingTop: "12vh",
      }}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        style={{
          width: "100%",
          maxWidth: 540,
          background: "var(--bg-surface)",
          border: "1px solid var(--border-strong)",
          borderRadius: 12,
          overflow: "hidden",
          boxShadow: "0 20px 50px rgba(0,0,0,0.45)",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 10, padding: "12px 14px", borderBottom: "1px solid var(--border-subtle)" }}>
          <Search size={16} style={{ opacity: 0.6 }} />
          <input
            autoFocus
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Jump to workspace, project, or action..."
            style={{ flex: 1, background: "transparent", border: "none", outline: "none", color: "var(--text-primary)", fontSize: 14 }}
          />
          <span style={{ fontSize: 11, opacity: 0.5 }}>ESC</span>
        </div>
        <div style={{ maxHeight: 320, overflowY: "auto", padding: 6 }}>
          {filtered.slice(0, 12).map((item) => (
            <button
              key={item.id}
              onClick={() => {
                item.action();
                setOpen(false);
                setQuery("");
              }}
              style={{
                width: "100%",
                textAlign: "left",
                background: "transparent",
                border: "none",
                padding: "9px 12px",
                borderRadius: 8,
                color: "var(--text-primary)",
                cursor: "pointer",
                display: "flex",
                justifyContent: "space-between",
                fontSize: 13,
              }}
            >
              <span>{item.label}</span>
              <span style={{ fontSize: 11, opacity: 0.55 }}>{item.category}</span>
            </button>
          ))}
          {filtered.length === 0 && (
            <div style={{ padding: 16, textAlign: "center", fontSize: 13, opacity: 0.6 }}>No matching commands.</div>
          )}
        </div>
      </div>
    </div>
  );
}
