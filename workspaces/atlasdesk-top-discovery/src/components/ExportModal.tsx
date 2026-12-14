import React, { useEffect, useMemo, useState } from "react";
import type { AtlasWorkspaceState } from "../types/models";
import {
  buildJsonExport,
  buildMarkdownExport,
  type ExportFormat,
} from "../utils/exportUtils";

interface ExportModalProps {
  isOpen: boolean;
  initialFormat: ExportFormat;
  state: AtlasWorkspaceState;
  onClose: () => void;
  onExportComplete: (summary: string) => void;
}

export const ExportModal: React.FC<ExportModalProps> = ({
  isOpen,
  initialFormat,
  state,
  onClose,
  onExportComplete,
}) => {
  const [format, setFormat] = useState<ExportFormat>(initialFormat);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    setFormat(initialFormat);
    setCopied(false);
  }, [initialFormat, isOpen]);

  useEffect(() => {
    if (!isOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [isOpen, onClose]);

  const content = useMemo(
    () =>
      format === "markdown"
        ? buildMarkdownExport(state)
        : buildJsonExport(state),
    [format, state]
  );

  if (!isOpen) return null;

  const filename =
    format === "markdown" ? "atlasdesk-export.md" : "atlasdesk-export.json";

  const handleCopy = async () => {
    try {
      await navigator.clipboard?.writeText(content);
    } catch {
      // Clipboard may be unavailable in headless environments.
    }
    setCopied(true);
    onExportComplete(
      `Copied ${format.toUpperCase()} export (${content.length} chars)`
    );
  };

  const handleDownload = () => {
    const mime =
      format === "markdown" ? "text/markdown;charset=utf-8" : "application/json";
    const blob = new Blob([content], { type: mime });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
    onExportComplete(`Downloaded ${filename} (${content.length} bytes)`);
  };

  return (
    <div
      data-testid="export-modal"
      role="dialog"
      aria-modal="true"
      aria-label="Export Workspace"
      onClick={onClose}
      style={{
        position: "fixed",
        inset: 0,
        background: "rgba(15, 20, 25, 0.52)",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        padding: "var(--space-4)",
        zIndex: 60,
      }}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        style={{
          width: "min(680px, 94vw)",
          maxHeight: "82vh",
          display: "flex",
          flexDirection: "column",
          gap: "var(--space-3)",
          padding: "var(--space-6)",
          background: "var(--bg-surface)",
          border: "1px solid var(--border-subtle)",
          borderRadius: "var(--radius-lg)",
          boxShadow: "var(--shadow-sm)",
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
          }}
        >
          <h2 style={{ margin: 0, fontFamily: "var(--font-serif)" }}>
            Export Workspace
          </h2>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close Export Modal"
            style={{
              background: "var(--bg-elevated)",
              border: "1px solid var(--border-subtle)",
              borderRadius: "var(--radius-sm)",
              color: "var(--text-primary)",
              padding: "4px 10px",
              cursor: "pointer",
            }}
          >
            Close
          </button>
        </div>

        <div style={{ display: "flex", gap: "8px" }}>
          {(["markdown", "json"] as ExportFormat[]).map((tab) => {
            const active = format === tab;
            return (
              <button
                key={tab}
                type="button"
                data-testid={`export-tab-${tab}`}
                onClick={() => {
                  setFormat(tab);
                  setCopied(false);
                }}
                style={{
                  padding: "6px 14px",
                  borderRadius: "var(--radius-sm)",
                  border: "1px solid var(--border-subtle)",
                  background: active
                    ? "var(--accent-primary)"
                    : "var(--bg-elevated)",
                  color: active ? "#ffffff" : "var(--text-primary)",
                  cursor: "pointer",
                  fontFamily: "var(--font-mono)",
                  fontSize: "0.82rem",
                  fontWeight: 600,
                }}
              >
                {tab === "markdown" ? "Markdown (.md)" : "JSON (.json)"}
              </button>
            );
          })}
        </div>

        <pre
          data-testid="export-preview"
          style={{
            margin: 0,
            padding: "var(--space-4)",
            background: "var(--bg-canvas)",
            border: "1px solid var(--border-subtle)",
            borderRadius: "var(--radius-md)",
            fontFamily: "var(--font-mono)",
            fontSize: "0.8rem",
            color: "var(--text-primary)",
            overflow: "auto",
            maxHeight: "46vh",
            whiteSpace: "pre-wrap",
          }}
        >
          {content}
        </pre>

        <div
          style={{
            display: "flex",
            justifyContent: "flex-end",
            gap: "var(--space-2)",
          }}
        >
          <button
            type="button"
            data-testid="export-copy-btn"
            onClick={handleCopy}
            style={{
              padding: "8px 14px",
              borderRadius: "var(--radius-sm)",
              border: "1px solid var(--border-subtle)",
              background: "var(--bg-elevated)",
              color: "var(--text-primary)",
              cursor: "pointer",
              fontSize: "0.85rem",
            }}
          >
            {copied ? "Copied!" : "Copy to Clipboard"}
          </button>
          <button
            type="button"
            data-testid="export-download-btn"
            onClick={handleDownload}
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
            Download {filename}
          </button>
        </div>
      </div>
    </div>
  );
};
